"""状态：把只追加的事件日志重放成「当前状态」。

设计要点（DESIGN 3.1）：

- 事件只有七种，全部 `kind` + 业务字段；
- `star_settle` 是「当前状态的声明」，同一条星标可以出现多次，**以最后一条为准**，
  因此撤销、改判、重算都只追加事件，不改历史；
- 重放只信任日志内容，不做业务校验（校验发生在写日志之前）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from .model import Star, StarLevel, StarResult, Task
from .settle import StarBook

# ---- 事件类型 ----
TASK_ADD = "task_add"
TASK_EDIT = "task_edit"
TASK_DONE = "task_done"
TASK_UNDONE = "task_undone"
TASK_RM = "task_rm"
STAR_ADD = "star_add"
STAR_SETTLE = "star_settle"

KINDS: frozenset[str] = frozenset(
    {TASK_ADD, TASK_EDIT, TASK_DONE, TASK_UNDONE, TASK_RM, STAR_ADD, STAR_SETTLE}
)


def dt(value: str) -> datetime:
    """把 ISO8601 字符串还原成带时区的时间。"""
    return datetime.fromisoformat(value)


@dataclass
class State:
    """某一时刻的全部状态。"""

    tasks: dict[str, Task] = field(default_factory=dict)
    stars: StarBook = field(default_factory=StarBook)

    # ---------- 重放 ----------

    def apply(self, event: dict[str, Any]) -> None:
        """应用一条事件。未知 kind 直接报错，避免静默吞掉数据。"""
        kind = event.get("kind")
        if kind not in KINDS:
            raise ValueError(f"未知事件类型：{kind!r}")

        if kind == TASK_ADD:
            task_id = str(event["task"])
            self.tasks[task_id] = Task(
                task_id=task_id,
                title=event["title"],
                created_at=dt(event["created_at"]),
                ddl=dt(event["ddl"]) if event.get("ddl") else None,
                imp=int(event.get("imp", 3)),
                est_min=event.get("est_min"),
                tags=tuple(event.get("tags") or ()),
            )
        elif kind == TASK_EDIT:
            task = self.task(event["task"])
            field = event["field"]
            value = event["value"]
            # 事件里存的是 JSON 可表达的值，回到对象时要还原类型
            if field == "ddl":
                value = dt(value) if value else None
            elif field in ("imp", "est_min", "spend_min"):
                value = int(value) if value is not None else None
            setattr(task, field, value)
        elif kind == TASK_DONE:
            task = self.task(event["task"])
            task.done_at = dt(event["done_at"])
            task.done_at_source = event.get("done_at_source", "auto")
            task.spend_min = (
                int(event["spend_min"]) if event.get("spend_min") is not None else None
            )
        elif kind == TASK_UNDONE:
            task = self.task(event["task"])
            task.done_at = None
            task.done_at_source = None
        elif kind == TASK_RM:
            self.task(event["task"]).deleted = True
        elif kind == STAR_ADD:
            self.stars.add(
                Star(
                    star_id=event["star"],
                    task_id=str(event["task"]),
                    level=StarLevel(int(event["level"])),
                    window_spec=event.get("window_spec", ""),
                    set_at=dt(event["set_at"]),
                    expires_at=dt(event["expires_at"]),
                )
            )
        elif kind == STAR_SETTLE:
            star = self.stars.get(event["star"])
            star.result = StarResult(event["result"])
            star.settled_at = dt(event["settled_at"]) if event.get("settled_at") else None
            star.reason = event.get("reason", "")

    def apply_all(self, events: Iterable[dict[str, Any]]) -> None:
        for event in events:
            self.apply(event)

    # ---------- 查询 ----------

    def task(self, task_id: str | int) -> Task:
        key = str(task_id)
        try:
            return self.tasks[key]
        except KeyError:
            raise KeyError(f"找不到任务 #{key}") from None

    def visible_tasks(self) -> list[Task]:
        return [t for t in self.tasks.values() if not t.deleted]

    def next_task_id(self) -> str:
        numbers = [int(k) for k in self.tasks if k.isdigit()]
        return str(max(numbers, default=0) + 1)

    def next_star_id(self) -> str:
        numbers = [
            int(s.star_id[1:])
            for s in self.stars
            if s.star_id.startswith("s") and s.star_id[1:].isdigit()
        ]
        return f"s{max(numbers, default=0) + 1}"

    # ---------- 快照（序列化是纯函数，不涉及 I/O） ----------

    def to_dict(self) -> dict[str, Any]:
        return {
            "tasks": [
                {
                    "task_id": t.task_id,
                    "title": t.title,
                    "created_at": t.created_at.isoformat(),
                    "ddl": t.ddl.isoformat() if t.ddl else None,
                    "imp": t.imp,
                    "est_min": t.est_min,
                    "done_at": t.done_at.isoformat() if t.done_at else None,
                    "done_at_source": t.done_at_source,
                    "spend_min": t.spend_min,
                    "deleted": t.deleted,
                    "tags": list(t.tags),
                }
                for t in self.tasks.values()
            ],
            "stars": [
                {
                    "star_id": s.star_id,
                    "task_id": s.task_id,
                    "level": int(s.level),
                    "window_spec": s.window_spec,
                    "set_at": s.set_at.isoformat(),
                    "expires_at": s.expires_at.isoformat(),
                    "result": s.result.value,
                    "settled_at": s.settled_at.isoformat() if s.settled_at else None,
                    "reason": s.reason,
                }
                for s in self.stars
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "State":
        state = cls()
        for row in data.get("tasks", []):
            task = Task(
                task_id=str(row["task_id"]),
                title=row["title"],
                created_at=dt(row["created_at"]),
                ddl=dt(row["ddl"]) if row.get("ddl") else None,
                imp=int(row.get("imp", 3)),
                est_min=row.get("est_min"),
                done_at=dt(row["done_at"]) if row.get("done_at") else None,
                deleted=bool(row.get("deleted", False)),
                tags=tuple(row.get("tags") or ()),
                spend_min=int(row["spend_min"]) if row.get("spend_min") is not None else None,
            )
            task.done_at_source = row.get("done_at_source")
            state.tasks[task.task_id] = task
        for row in data.get("stars", []):
            state.stars.add(
                Star(
                    star_id=row["star_id"],
                    task_id=str(row["task_id"]),
                    level=StarLevel(int(row["level"])),
                    window_spec=row.get("window_spec", ""),
                    set_at=dt(row["set_at"]),
                    expires_at=dt(row["expires_at"]),
                    result=StarResult(row.get("result", "active")),
                    settled_at=dt(row["settled_at"]) if row.get("settled_at") else None,
                    reason=row.get("reason", ""),
                )
            )
        return state
