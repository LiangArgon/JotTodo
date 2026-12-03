"""持久化：只追加的事件日志 + 快照 + 一次命令的会话。

文件（都在数据目录下，默认 `~/.jottodo/`）：

    events.jsonl   一行一条事件，只追加，不修改、不删除
    snapshot.json  {last_seq, tasks, stars}，每 SNAPSHOT_EVERY 条事件落一次

读取 = 加载快照 + 重放其后的事件。没有快照时重放全部。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ..core.model import Star
from ..core.state import STAR_SETTLE, State

SNAPSHOT_EVERY = 200


def data_dir() -> Path:
    """数据目录：`$JOTTODO_HOME` 优先，否则 `~/.jottodo`。"""
    override = os.environ.get("JOTTODO_HOME")
    return Path(override).expanduser() if override else Path.home() / ".jottodo"


class EventStore:
    """事件日志与快照的读写。"""

    def __init__(self, home: Path) -> None:
        self.home = Path(home)
        self.events_path = self.home / "events.jsonl"
        self.snapshot_path = self.home / "snapshot.json"
        self.config_path = self.home / "config.json"

    # ---------- 读 ----------

    def load(self) -> tuple[State, int]:
        """返回 (状态, 最后一条事件的 seq)。"""
        state = State()
        last_seq = 0

        if self.snapshot_path.exists():
            payload = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            last_seq = int(payload.get("last_seq", 0))
            state = State.from_dict(payload)

        for event in self._read_events():
            if int(event.get("seq", 0)) > last_seq:
                state.apply(event)
                last_seq = int(event["seq"])
        return state, last_seq

    def _read_events(self) -> list[dict[str, Any]]:
        if not self.events_path.exists():
            return []
        events: list[dict[str, Any]] = []
        with self.events_path.open(encoding="utf-8") as fh:
            for lineno, raw in enumerate(fh, start=1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    if not raw.endswith("\n"):
                        # 最后一行没写完（写到一半断电 / 被杀进程）：那条命令本来就没成功，
                        # 丢掉这半行即可；下次 append 前会把它截掉（见 _drop_torn_tail）
                        break
                    # 中间的坏行无法判断该怎么补：报出位置，交给人处理
                    raise ValueError(
                        f"{self.events_path} 第 {lineno} 行不是合法 JSON：{exc.msg}"
                    ) from None
        return events

    def _drop_torn_tail(self) -> None:
        """日志若不以换行结尾，说明最后一行没写完：截掉它，免得新事件接在半行后面。"""
        if not self.events_path.exists():
            return
        with self.events_path.open("rb+") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            if size == 0:
                return
            fh.seek(size - 1)
            if fh.read(1) == b"\n":
                return
            fh.seek(0)
            data = fh.read()
            fh.truncate(data.rfind(b"\n") + 1)

    # ---------- 写 ----------

    def append(self, events: list[dict[str, Any]], state: State, last_seq: int) -> None:
        if not events:
            return
        self.home.mkdir(parents=True, exist_ok=True)
        self._drop_torn_tail()
        with self.events_path.open("a", encoding="utf-8", newline="\n") as fh:
            for event in events:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")

        if last_seq - self._snapshot_seq() >= SNAPSHOT_EVERY:
            self.write_snapshot(state, last_seq)

    def write_snapshot(self, state: State, last_seq: int) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        payload = {"last_seq": last_seq, **state.to_dict()}
        tmp = self.snapshot_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.snapshot_path)  # 原子替换：写到一半断电也不会留下半个快照

    def _snapshot_seq(self) -> int:
        if not self.snapshot_path.exists():
            return 0
        try:
            return int(json.loads(self.snapshot_path.read_text(encoding="utf-8"))["last_seq"])
        except (json.JSONDecodeError, KeyError):
            return 0

    # ---------- 配置 ----------

    def load_config(self) -> dict[str, Any]:
        """配置是「设置」不是「数据」，所以单独放 config.json，不进事件日志。"""
        defaults: dict[str, Any] = {"stats_enabled": True}
        if not self.config_path.exists():
            return defaults
        try:
            stored = json.loads(self.config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return defaults
        return {**defaults, **stored}

    def save_config(self, config: dict[str, Any]) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.config_path)


class Session:
    """一次命令执行的上下文。

    用法：

        with Session.open() as s:
            s.settle_due()          # 先把到期的星标结算掉
            s.emit(TASK_ADD, ...)   # 业务事件
        # 正常退出时统一落盘；中途抛异常则整批丢弃，不会写半个命令

    这个「先在内存里攒、成功才落盘」的行为保证了一条命令要么全生效、要么全不生效。
    """

    def __init__(self, store: EventStore, clock: Any) -> None:
        self.store = store
        self.clock = clock
        self.state, self._last_seq = store.load()
        self.config = store.load_config()
        self._buffer: list[dict[str, Any]] = []
        #: 本命令启动时结算掉的那些星标，供输出摘要使用
        self.settled: list[Star] = []

    @classmethod
    def open(cls, home: Path | None = None, clock: Any = None) -> "Session":
        from ..core.clock import SystemClock

        return cls(EventStore(home or data_dir()), clock or SystemClock())

    @property
    def stats_enabled(self) -> bool:
        """统计展示开关（DESIGN 5.5）。关的是展示，不是记账。"""
        return bool(self.config.get("stats_enabled", True))

    def set_config(self, **changes: Any) -> None:
        self.config.update(changes)
        self.store.save_config(self.config)

    # ---------- 上下文管理 ----------

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self.flush()
        return False

    # ---------- 时间与事件 ----------

    def now(self):
        return self.clock.now()

    def emit(self, kind: str, **fields: Any) -> dict[str, Any]:
        """追加一条事件：先应用到内存状态，再进缓冲区。"""
        event = {
            "seq": self._last_seq + len(self._buffer) + 1,
            "at": self.now().isoformat(),
            "kind": kind,
            **fields,
        }
        self.state.apply(event)
        self._buffer.append(event)
        return event

    def settle_due(self) -> list[Star]:
        """结算所有已到期的星标，并把结果写进事件日志（DESIGN 4.2）。"""
        settled = self.state.stars.settle(self.now())
        for star in settled:
            self.emit(
                STAR_SETTLE,
                star=star.star_id,
                result=star.result.value,
                settled_at=star.settled_at.isoformat() if star.settled_at else None,
                reason=star.reason,
            )
        self.settled = settled
        return settled

    # ---------- 落盘 ----------

    def flush(self) -> None:
        if not self._buffer:
            return
        total = self._last_seq + len(self._buffer)
        self.store.append(self._buffer, self.state, total)
        self._last_seq = total
        self._buffer.clear()

    @property
    def pending(self) -> int:
        """缓冲区里还没落盘的事件条数（测试用）。"""
        return len(self._buffer)
