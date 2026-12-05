"""结算：把所有已经到期的星标判为违约。

## 为什么要用堆

如果每次命令开头都把所有星标扫一遍（`O(n)`），任务一多就会越来越慢，而且
绝大多数星标根本没到期，扫了也是白扫。

这里按 `expires_at` 维护一个**最小堆**：

- 新星标入堆：`O(log n)`；
- 结算：只弹出堆顶真正到期的那些，本次到期 k 条即 `O(k log n)`，
  没到期的记录完全不碰。

## 堆里的残留记录（惰性删除）

星标被改判（`superseded`）、手动取消（`cancelled`）、删除任务（`abandoned`）
之后，它在堆里的那一条并不会被删除——从中间删堆元素代价高。做法是**弹出时
校验一次状态**：已经不是 `active` 的，直接丢弃。这是堆的常规用法。
"""

from __future__ import annotations

import heapq
from datetime import datetime
from typing import Iterable, Iterator

from .model import (
    BREACH_RESULTS,
    Star,
    StarResult,
    is_active,
    require_aware,
)


class StarBook:
    """一本星标账。负责保存星标、按任务查询、以及到期结算。"""

    __slots__ = ("_stars", "_heap")

    def __init__(self) -> None:
        self._stars: dict[str, Star] = {}
        #: 最小堆，元素为 (expires_at, star_id)
        self._heap: list[tuple[datetime, str]] = []

    # ---------- 基本容器行为 ----------

    def add(self, star: Star) -> Star:
        """星标入账并入堆。"""
        if star.star_id in self._stars:
            raise ValueError(f"星标 id 重复：{star.star_id}")
        self._stars[star.star_id] = star
        heapq.heappush(self._heap, (star.expires_at, star.star_id))
        return star

    def get(self, star_id: str) -> Star:
        try:
            return self._stars[star_id]
        except KeyError:
            raise KeyError(f"找不到星标：{star_id}") from None

    def __len__(self) -> int:
        return len(self._stars)

    def __iter__(self) -> Iterator[Star]:
        return iter(self._stars.values())

    # ---------- 查询 ----------

    def for_task(self, task_id: str) -> list[Star]:
        """某任务的全部星标，按许下时刻排序。"""
        return sorted(
            (s for s in self._stars.values() if s.task_id == task_id),
            key=lambda s: s.set_at,
        )

    def active_by_task(self, now: datetime) -> dict[str, list[Star]]:
        """一次扫描，按任务分好组。

        清单页要给每个任务找它的有效星标；逐个任务去扫全表是 O(任务×星标)，
        2000 条时会明显变慢。这里只扫一遍，O(星标)。
        """
        grouped: dict[str, list[Star]] = {}
        for star in self._stars.values():
            if is_active(star, now):
                grouped.setdefault(star.task_id, []).append(star)
        return grouped

    def active_for_task(self, task_id: str, now: datetime) -> list[Star]:
        """某任务此刻仍然有效的星标（可能有多条，对应多等级并存）。"""
        return [s for s in self.for_task(task_id) if is_active(s, now)]

    def active(self, now: datetime) -> list[Star]:
        """此刻所有仍然有效的星标，按到期时刻从早到晚排序。"""
        return sorted(
            (s for s in self._stars.values() if is_active(s, now)),
            key=lambda s: s.expires_at,
        )

    def settleable(self, now: datetime) -> int:
        """堆里还有多少条「到期时刻已过」的残留记录（诊断用，不代表都是待结算）。"""
        return sum(1 for expires_at, _ in self._heap if expires_at <= now)

    # ---------- 结算 ----------

    def settle(self, now: datetime) -> list[Star]:
        """把到期且仍 `active` 的星标结算为 `missed`，返回本次结算的列表。

        注意 `settled_at` 取的是 **`expires_at`**，不是 `now`：离线一周后
        再打开程序，违约仍然记在它真正发生的那一刻所在的周（DESIGN 4.2 / 5.1）。
        """
        require_aware(now, "结算时刻")
        settled: list[Star] = []
        while self._heap and self._heap[0][0] <= now:
            _, star_id = heapq.heappop(self._heap)
            star = self._stars[star_id]
            if star.result is not StarResult.ACTIVE:
                continue  # 已被改判或取消：堆里的残留，丢掉
            star.result = StarResult.MISSED
            star.settled_at = star.expires_at
            star.reason = "expired"
            settled.append(star)
        return settled

    # ---------- 统计（第 4 步会扩展成完整口径） ----------

    def count_by_result(self) -> dict[StarResult, int]:
        """按结算结果计数。"""
        counts = {result: 0 for result in StarResult}
        for star in self._stars.values():
            counts[star.result] += 1
        return counts

    def breaches(self) -> int:
        """违约次数 = missed + abandoned（DESIGN 5.2）。"""
        return sum(1 for s in self._stars.values() if s.result in BREACH_RESULTS)

    def breaches_of(self, stars: Iterable[Star]) -> int:
        return sum(1 for s in stars if s.result in BREACH_RESULTS)
