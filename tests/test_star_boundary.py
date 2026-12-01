"""星标有效性判定：半开区间的边界。

对应验收判据 A5 的判定部分，以及 DESIGN 2.1 的「`now == expires_at` 即到期」。
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.core.model import Star, StarLevel, StarResult, is_active, is_breach  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    """把 '2026-12-01 13:00' 解析成带 +08:00 的时刻。"""
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def star(
    *,
    set_at: str = "2026-12-01 09:00",
    expires_at: str = "2026-12-01 13:00",
    result: StarResult = StarResult.ACTIVE,
) -> Star:
    return Star(
        star_id="s1",
        task_id="t1",
        level=StarLevel.L3,
        window_spec="4h",
        set_at=t(set_at),
        expires_at=t(expires_at),
        result=result,
    )


class StarWindowBoundary(unittest.TestCase):
    """窗口是半开区间 [set_at, expires_at)。"""

    def test_not_started_yet(self) -> None:
        self.assertFalse(is_active(star(), t("2026-12-01 08:59")))

    def test_just_set_is_active(self) -> None:
        """许下那一刻就算有效（左闭）。"""
        self.assertTrue(is_active(star(), t("2026-12-01 09:00")))

    def test_in_progress(self) -> None:
        self.assertTrue(is_active(star(), t("2026-12-01 11:00")))

    def test_one_microsecond_before_expiry_is_active(self) -> None:
        edge = t("2026-12-01 13:00") - timedelta(microseconds=1)
        self.assertTrue(is_active(star(), edge))

    def test_at_expiry_is_no_longer_active(self) -> None:
        """右开：正好到点即失效，不能有「13:00 还算数」的歧义。"""
        self.assertFalse(is_active(star(), t("2026-12-01 13:00")))

    def test_after_expiry_is_not_active(self) -> None:
        self.assertFalse(is_active(star(), t("2026-12-01 13:00:01")))

    def test_settled_star_is_not_active_even_inside_window(self) -> None:
        """已结算为违约的记录，即使时间还落在窗口内也不算有效。"""
        self.assertFalse(is_active(star(result=StarResult.MISSED), t("2026-12-01 11:00")))


class StarConstruction(unittest.TestCase):
    """构造期的边界保护。"""

    def test_window_must_be_positive(self) -> None:
        """到期时刻必须晚于许下时刻：窗口已经关闭的承诺没有意义。"""
        with self.assertRaises(ValueError):
            Star(
                star_id="s2",
                task_id="t1",
                level=StarLevel.L1,
                window_spec="今天",
                set_at=t("2026-12-01 09:00"),
                expires_at=t("2026-12-01 09:00"),
            )

    def test_naive_datetime_is_rejected(self) -> None:
        """naive 时间会和带时区的时间比较出错，必须提前拦住。"""
        with self.assertRaises(ValueError):
            Star(
                star_id="s3",
                task_id="t1",
                level=StarLevel.L1,
                window_spec="今天",
                set_at=datetime(2026, 12, 1, 9, 0),
                expires_at=datetime(2026, 12, 1, 23, 59),
            )


class BreachClassification(unittest.TestCase):

    def test_missed_is_the_only_breach(self) -> None:
        """违约只有一种：到期没做完（DESIGN 5.2 / v0.7）。"""
        self.assertTrue(is_breach(star(result=StarResult.MISSED)))
        self.assertFalse(is_breach(star(result=StarResult.ABANDONED)))

    def test_superseded_and_cancelled_are_not_breaches(self) -> None:
        """改期、手动取消、删除任务都不算违约，只计入承诺数（DESIGN 5.2）。"""
        self.assertFalse(is_breach(star(result=StarResult.SUPERSEDED)))
        self.assertFalse(is_breach(star(result=StarResult.CANCELLED)))
        self.assertFalse(is_breach(star(result=StarResult.FULFILLED)))


if __name__ == "__main__":
    unittest.main()
