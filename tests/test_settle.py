"""到期结算：只结算到期的、幂等、归属正确、堆里残留被跳过。

对应验收判据 A5。
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.core.clock import FixedClock  # noqa: E402
from jot_todo.core.model import Star, StarLevel, StarResult  # noqa: E402
from jot_todo.core.settle import StarBook  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def put(
    book: StarBook,
    star_id: str,
    expires_at: str,
    *,
    set_at: str = "2026-12-01 09:00",
    task_id: str = "t1",
    level: StarLevel = StarLevel.L3,
    result: StarResult = StarResult.ACTIVE,
) -> Star:
    s = Star(
        star_id=star_id,
        task_id=task_id,
        level=level,
        window_spec="4h",
        set_at=t(set_at),
        expires_at=t(expires_at),
        result=result,
    )
    return book.add(s)


class SettleExpired(unittest.TestCase):

    def test_only_expired_are_settled(self) -> None:
        """4 小时窗口的星标在 5 小时后结算，本周末的那条不受影响。"""
        book = StarBook()
        due = put(book, "due", "2026-12-01 13:00")                       # 4 小时
        later = put(book, "later", "2026-12-06 23:59:59", level=StarLevel.L2)  # 本周

        clock = FixedClock(t("2026-12-01 09:00"))
        self.assertEqual(book.settle(clock.now()), [], "还没到期，不应结算")

        clock.advance(hours=5)  # → 14:00
        settled = book.settle(clock.now())

        self.assertEqual([s.star_id for s in settled], ["due"])
        self.assertIs(due.result, StarResult.MISSED)
        self.assertEqual(due.settled_at, t("2026-12-01 13:00"))
        self.assertIs(later.result, StarResult.ACTIVE)
        self.assertEqual(book.breaches(), 1)

    def test_settled_at_is_expiry_not_now(self) -> None:
        """隔了一周才打开程序，违约仍记在原到期时刻（DESIGN 4.2 / 5.1）。"""
        book = StarBook()
        s = put(book, "s", "2026-12-01 13:00")
        clock = FixedClock(t("2026-12-08 20:00"))  # 一周后才打开
        book.settle(clock.now())
        self.assertEqual(s.result, StarResult.MISSED)
        self.assertEqual(s.settled_at, s.expires_at)
        self.assertNotEqual(s.settled_at, clock.now())

    def test_settle_is_idempotent(self) -> None:
        """同一条星标只结算一次，重复调用不会重复记违约。"""
        book = StarBook()
        put(book, "s", "2026-12-01 13:00")
        now = t("2026-12-01 14:00")
        self.assertEqual(len(book.settle(now)), 1)
        self.assertEqual(book.settle(now), [])
        self.assertEqual(book.breaches(), 1)

    def test_boundary_at_expiry_is_settled(self) -> None:
        """now 正好等于 expires_at 就要结算（与 is_active 的半开区间一致）。"""
        book = StarBook()
        put(book, "s", "2026-12-01 13:00")
        self.assertEqual(len(book.settle(t("2026-12-01 13:00"))), 1)

    def test_lazy_deletion_skips_already_settled(self) -> None:
        """堆里的残留记录（已取消的）被跳过，不重复记违约。"""
        book = StarBook()
        s = put(book, "s", "2026-12-01 13:00")
        s.result = StarResult.CANCELLED  # 模拟手动取消：堆里的记录不会被删掉
        s.settled_at = t("2026-12-01 12:00")
        self.assertEqual(book.settle(t("2026-12-01 14:00")), [])
        self.assertIs(s.result, StarResult.CANCELLED)
        self.assertEqual(book.breaches(), 0)

    def test_multi_level_coexist_settles_independently(self) -> None:
        """L1 与 L2 并存，L1 到期只结算 L1（DESIGN 2.3）。"""
        book = StarBook()
        l1 = put(book, "l1", "2026-12-01 23:59:59", level=StarLevel.L1)
        l2 = put(book, "l2", "2026-12-06 23:59:59", level=StarLevel.L2)

        self.assertEqual(book.settle(t("2026-12-01 23:59:59")), [l1])
        self.assertIs(l2.result, StarResult.ACTIVE)
        self.assertEqual(len(book.active(t("2026-12-02 08:00"))), 1)

    def test_count_by_result(self) -> None:
        book = StarBook()
        put(book, "a", "2026-12-01 13:00")
        put(book, "b", "2026-12-01 14:00")
        put(book, "c", "2026-12-06 23:59:59", level=StarLevel.L2)
        book.settle(t("2026-12-01 15:00"))
        counts = book.count_by_result()
        self.assertEqual(counts[StarResult.MISSED], 2)
        self.assertEqual(counts[StarResult.ACTIVE], 1)


class QueryByTask(unittest.TestCase):

    def test_active_for_task_returns_all_levels(self) -> None:
        book = StarBook()
        put(book, "l1", "2026-12-01 23:59:59", level=StarLevel.L1)
        put(book, "l2", "2026-12-06 23:59:59", level=StarLevel.L2)
        put(book, "other", "2026-12-06 23:59:59", task_id="t2")
        stars = book.active_for_task("t1", t("2026-12-01 12:00"))
        self.assertEqual([s.star_id for s in stars], ["l1", "l2"])

    def test_get_unknown_star_raises(self) -> None:
        with self.assertRaises(KeyError):
            StarBook().get("nope")


if __name__ == "__main__":
    unittest.main()
