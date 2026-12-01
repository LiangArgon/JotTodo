"""存储层：事件日志的追加、重放、快照。

对应 DESIGN 3.1 / 3.2 与验收判据 A10（坏数据行不能整份日志作废）。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.core.clock import FixedClock  # noqa: E402
from jot_todo.core.model import StarLevel, StarResult  # noqa: E402
from jot_todo.core.state import STAR_ADD, TASK_ADD, State  # noqa: E402
from jot_todo.store.session import SNAPSHOT_EVERY, EventStore, Session  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def workdir() -> Path:
    """建一个随机名字的数据目录。

    不用 `tempfile.mkdtemp`：某些受限环境（以及本机沙箱）会用它建出无法写入的
    目录，普通 `mkdir` 则正常。名字里带 pid 和随机串，保证互不冲突。
    """
    base = Path(tempfile.gettempdir())
    path = base / f"jot-test-{os.getpid()}-{uuid.uuid4().hex[:10]}"
    path.mkdir(parents=True, exist_ok=False)
    return path


class StoreRoundTrip(unittest.TestCase):

    def setUp(self) -> None:
        self.home = workdir()
        self.clock = FixedClock(t("2026-12-02 09:00"))

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def test_events_survive_reload(self) -> None:
        with Session.open(home=self.home, clock=self.clock) as s:
            s.emit(TASK_ADD, task="1", title="写计概报告", created_at=s.now().isoformat(),
                   ddl=None, imp=4, est_min=90)
            s.emit(STAR_ADD, star="s1", task="1", level=1, window_spec="今天",
                   set_at=s.now().isoformat(),
                   expires_at=t("2026-12-02 23:59:59").isoformat())

        # 新开一次会话：状态必须一模一样
        with Session.open(home=self.home, clock=self.clock) as s:
            task = s.state.task("1")
            self.assertEqual(task.title, "写计概报告")
            self.assertEqual(task.imp, 4)
            self.assertEqual(task.est_min, 90)
            star = s.state.stars.get("s1")
            self.assertIs(star.level, StarLevel.L1)
            self.assertIs(star.result, StarResult.ACTIVE)

    def test_seq_is_contiguous(self) -> None:
        with Session.open(home=self.home, clock=self.clock) as s:
            for i in range(1, 4):
                s.emit(TASK_ADD, task=str(i), title=f"t{i}", created_at=s.now().isoformat(),
                       ddl=None, imp=3, est_min=None)
        events = EventStore(self.home)._read_events()
        self.assertEqual([e["seq"] for e in events], [1, 2, 3])

    def test_failed_command_writes_nothing(self) -> None:
        """异常退出时缓冲区整批丢弃，不会留下半个命令。"""
        with self.assertRaises(RuntimeError):
            with Session.open(home=self.home, clock=self.clock) as s:
                s.emit(TASK_ADD, task="1", title="半截命令", created_at=s.now().isoformat(),
                       ddl=None, imp=3, est_min=None)
                raise RuntimeError("命令中途失败")
        self.assertFalse(EventStore(self.home).events_path.exists())

    def test_bad_line_reports_position(self) -> None:
        """坏行要报出行号，其余事件照常读（A10）。"""
        self.home.mkdir(parents=True, exist_ok=True)
        store = EventStore(self.home)
        good = {"seq": 1, "at": t("2026-12-02 09:00").isoformat(), "kind": TASK_ADD,
                "task": "1", "title": "a", "created_at": t("2026-12-02 09:00").isoformat(),
                "ddl": None, "imp": 3, "est_min": None}
        store.events_path.write_text(
            json.dumps(good, ensure_ascii=False) + "\n{坏行\n", encoding="utf-8"
        )
        with self.assertRaises(ValueError) as ctx:
            store.load()
        self.assertIn("第 2 行", str(ctx.exception))


class Snapshot(unittest.TestCase):

    def setUp(self) -> None:
        self.home = workdir()
        self.clock = FixedClock(t("2026-12-02 09:00"))

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def test_snapshot_written_and_replay_skips_covered_events(self) -> None:
        """事件过 SNAPSHOT_EVERY 条后落快照；之后读取只重放快照之后的增量。"""
        store = EventStore(self.home)
        total = SNAPSHOT_EVERY + 5
        state = State()
        # 每条事件单独 append，模拟「一条命令一两条事件」的真实节奏
        for i in range(1, total + 1):
            event = {
                "seq": i,
                "at": self.clock.now().isoformat(),
                "kind": TASK_ADD,
                "task": str(i),
                "title": f"任务{i}",
                "created_at": self.clock.now().isoformat(),
                "ddl": None,
                "imp": 3,
                "est_min": None,
            }
            state.apply(event)
            store.append([event], state, i)

        self.assertTrue(store.snapshot_path.exists(), "超过阈值应落快照")
        payload = json.loads(store.snapshot_path.read_text(encoding="utf-8"))
        # 第 200 条时刚好触发快照，之后 5 条靠重放补上
        self.assertEqual(payload["last_seq"], SNAPSHOT_EVERY)
        self.assertEqual(len(payload["tasks"]), SNAPSHOT_EVERY)

        reloaded, last_seq = store.load()
        self.assertEqual(last_seq, total)
        self.assertEqual(len(reloaded.tasks), total)

    def test_state_dict_roundtrip_keeps_star_results(self) -> None:
        with Session.open(home=self.home, clock=self.clock) as s:
            s.emit(TASK_ADD, task="1", title="a", created_at=s.now().isoformat(),
                   ddl=None, imp=3, est_min=None)
            s.emit(STAR_ADD, star="s1", task="1", level=2, window_spec="这周",
                   set_at=s.now().isoformat(),
                   expires_at=t("2026-12-06 23:59:59").isoformat())
            star = s.state.stars.get("s1")
            star.result = StarResult.MISSED
            star.settled_at = t("2026-12-06 23:59:59")
            star.reason = "expired"

        restored = State.from_dict(s.state.to_dict())
        star = restored.stars.get("s1")
        self.assertIs(star.result, StarResult.MISSED)
        self.assertEqual(star.settled_at, t("2026-12-06 23:59:59"))
        self.assertEqual(star.reason, "expired")


if __name__ == "__main__":
    unittest.main()
