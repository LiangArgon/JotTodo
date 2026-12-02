"""统计：按周 / 按月分桶聚合（DESIGN 5.1 / 5.2）。

这一层是纯逻辑：给定 `State` 和一段时间区间，算出各项指标。不读文件、不打印。
时间桶一律用**本地时区**，一周从周一 00:00 起。

分桶的关键（DESIGN 5.1）：**用「事件真正发生的时刻」，而不是程序算出来的时刻**。

- `fulfilled` 记在 `done_at`（补记的就是补记的那个时刻）；
- `missed` 记在 `expires_at`（不是打开程序那天，所以离线一周也不会错位）；
- `cancelled` / `superseded` 记在 `settled_at`（结算发生的那一刻）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median

from .model import StarResult
from .state import State


# ----------------------------- 时间桶 -----------------------------


def week_bounds(now: datetime) -> tuple[datetime, datetime]:
    """`now` 所在的 ISO 周：本地周一 00:00 到下周一 00:00（左闭右开）。"""
    monday = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return monday, monday + timedelta(days=7)


def month_bounds(now: datetime, month: str | None = None) -> tuple[datetime, datetime]:
    """自然月。`month` 形如 `2026-12`，不给就是 `now` 所在的月。"""
    if month:
        try:
            year, mon = (int(x) for x in month.split("-", 1))
        except ValueError:
            raise ValueError(f"月份格式应为 YYYY-MM，例如 2026-12，收到 {month!r}") from None
        if not 1 <= mon <= 12:
            raise ValueError(f"月份必须在 01..12，收到 {month!r}")
        start = datetime(year, mon, 1, tzinfo=now.tzinfo)
    else:
        start = datetime(now.year, now.month, 1, tzinfo=now.tzinfo)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, end


def iso_week_label(start: datetime) -> str:
    """`2026 第 49 周`。"""
    year, week, _ = (start + timedelta(days=3)).isocalendar()
    return f"{year} 年第 {week} 周"


# ----------------------------- 报告 -----------------------------


@dataclass
class Report:
    """一个时间桶内的全部指标。"""

    title: str
    start: datetime
    end: datetime

    fulfilled: int = 0
    missed: int = 0
    cancelled: int = 0
    superseded: int = 0
    manual: int = 0           # done_at_source == manual 的完成数

    tasks_done: int = 0       # 本期内完成的任务数
    ddl_met: int = 0
    ddl_missed: int = 0

    est_samples: int = 0
    est_median_delta: float | None = None

    @property
    def commitments(self) -> int:
        """承诺数 N = 完成 + 违约 + 撤回（DESIGN 5.2）。"""
        return self.fulfilled + self.missed + self.cancelled

    @property
    def rate(self) -> float | None:
        """达成率；没有承诺时返回 None（报告里显示「—」而不是 0%）。"""
        return self.fulfilled / self.commitments if self.commitments else None

    @property
    def breaches(self) -> int:
        """违约次数：只有「到期没做完」。"""
        return self.missed

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "commitments": self.commitments,
            "fulfilled": self.fulfilled,
            "missed": self.missed,
            "cancelled": self.cancelled,
            "superseded": self.superseded,
            "manual": self.manual,
            "rate": self.rate,
            "tasks_done": self.tasks_done,
            "ddl_met": self.ddl_met,
            "ddl_missed": self.ddl_missed,
            "est_samples": self.est_samples,
            "est_median_delta": self.est_median_delta,
        }


def _in(bucket: tuple[datetime, datetime], moment: datetime | None) -> bool:
    if moment is None:
        return False
    start, end = bucket
    return start <= moment < end


def build_report(state: State, bucket: tuple[datetime, datetime], title: str,
                 now: datetime) -> Report:
    """把状态投影到某个时间桶上。"""
    report = Report(title=title, start=bucket[0], end=bucket[1])

    for star in state.stars:
        task = state.tasks.get(star.task_id)
        if star.result is StarResult.FULFILLED:
            moment = task.done_at if task and task.done_at else star.settled_at
            if not _in(bucket, moment):
                continue
            report.fulfilled += 1
            if task is not None and task.done_at_source == "manual":
                report.manual += 1
        elif star.result is StarResult.MISSED:
            if _in(bucket, star.settled_at or star.expires_at):
                report.missed += 1
        elif star.result is StarResult.CANCELLED:
            if _in(bucket, star.settled_at):
                report.cancelled += 1
        elif star.result is StarResult.SUPERSEDED:
            if _in(bucket, star.settled_at):
                report.superseded += 1

    deltas: list[float] = []
    for task in state.tasks.values():
        if task.deleted:
            continue
        # ddl 落在本期内的任务：按时还是超期（DESIGN 5.2）
        if _in(bucket, task.ddl):
            if task.done_at is not None and task.done_at <= task.ddl:
                report.ddl_met += 1
            elif task.done_at is not None and task.done_at > task.ddl:
                report.ddl_missed += 1
            elif task.done_at is None and now > task.ddl:
                report.ddl_missed += 1

        # 完成时刻落在本期内的任务：完成数 + 估时偏差样本
        if _in(bucket, task.done_at):
            report.tasks_done += 1
            if task.spend_min is not None and task.est_min is not None:
                deltas.append(task.spend_min - task.est_min)

    report.est_samples = len(deltas)
    report.est_median_delta = float(median(deltas)) if deltas else None
    return report


def task_breach_counts(state: State) -> dict[str, int]:
    """每个任务历史上的违约次数，给 `list` 的「违约」列用。"""
    counts: dict[str, int] = {}
    for star in state.stars:
        if star.result is StarResult.MISSED:
            counts[star.task_id] = counts.get(star.task_id, 0) + 1
    return counts
