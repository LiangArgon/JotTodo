"""时间词条解析：完整词条表与歧义处理。

对应 DESIGN 4.6。基准时间取 **2026-12-02（周三）09:00**，这样本周五 = 12-04、
下周一 = 12-07、本周日 = 12-06，验算起来最直观。
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.core import parse  # noqa: E402
from jot_todo.core.model import StarLevel  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


WED = t("2026-12-02 09:00")  # 周三


class DateWords(unittest.TestCase):
    """日期词：单独使用时默认当天 23:59:59。"""

    def check(self, spec: str, expected: str) -> None:
        self.assertEqual(parse.resolve(spec, WED).moment, t(expected), spec)

    def test_relative_days(self) -> None:
        self.check("今天", "2026-12-02 23:59:59")
        self.check("明天", "2026-12-03 23:59:59")
        self.check("后天", "2026-12-04 23:59:59")

    def test_fixed_moments(self) -> None:
        """今晚 = 今天 23:59:59；明早 = 明天 09:00。"""
        self.check("今晚", "2026-12-02 23:59:59")
        self.check("明早", "2026-12-03 09:00")

    def test_this_week(self) -> None:
        self.check("本周五", "2026-12-04 23:59:59")
        self.check("这周五", "2026-12-04 23:59:59")
        self.check("周五", "2026-12-04 23:59:59")  # 省略「本」也认
        self.check("周日", "2026-12-06 23:59:59")
        self.check("周末", "2026-12-06 23:59:59")

    def test_next_week(self) -> None:
        self.check("下周一", "2026-12-07 23:59:59")
        self.check("下周日", "2026-12-13 23:59:59")

    def test_this_week_passed_rolls_forward(self) -> None:
        """本周一（11-30）已过 → 顺延到下周一，并给出提示。"""
        resolved = parse.resolve("本周一", WED)
        self.assertEqual(resolved.moment, t("2026-12-07 23:59:59"))
        self.assertTrue(resolved.has_note)

    def test_durations(self) -> None:
        self.check("4h", "2026-12-02 13:00:00")
        self.check("90m", "2026-12-02 10:30:00")
        self.check("3d", "2026-12-05 09:00:00")
        self.check("4小时后", "2026-12-02 13:00:00")
        self.check("30分钟后", "2026-12-02 09:30:00")

    def test_days_later_uses_end_of_day(self) -> None:
        self.check("3天后", "2026-12-05 23:59:59")

    def test_absolute_dates(self) -> None:
        self.check("12-25", "2026-12-25 23:59:59")
        self.check("2026-12-25", "2026-12-25 23:59:59")
        self.check("12-05 18:00", "2026-12-05 18:00:00")
        self.check("2026-12-05 18:00", "2026-12-05 18:00:00")

    def test_past_month_day_uses_next_year(self) -> None:
        """01-05 今年已经过去 → 按明年算，并提示。"""
        resolved = parse.resolve("01-05", WED)
        self.assertEqual(resolved.moment, t("2027-01-05 23:59:59"))
        self.assertTrue(resolved.has_note)


class PointInTime(unittest.TestCase):
    """带具体钟点的写法：明天晚上8点 / 下午三点半 / 八点。"""

    def check(self, spec: str, expected: str) -> None:
        self.assertEqual(parse.resolve(spec, WED).moment, t(expected), spec)

    def test_date_plus_point(self) -> None:
        self.check("明天晚上8点", "2026-12-03 20:00:00")
        self.check("明天晚上8点30分", "2026-12-03 20:30:00")
        self.check("今天下午3点", "2026-12-02 15:00:00")
        self.check("今天上午8点", "2026-12-02 08:00:00")
        self.check("今晚8点", "2026-12-02 20:00:00")

    def test_chinese_numerals(self) -> None:
        """「八」和「8」一样。"""
        self.check("明天晚上八点", "2026-12-03 20:00:00")
        self.check("明天晚上八点半", "2026-12-03 20:30:00")
        self.check("明天中午十二点", "2026-12-03 12:00:00")
        self.check("本周五下午三点", "2026-12-04 15:00:00")

    def test_bare_point_rolls_to_tomorrow(self) -> None:
        """只说「8点」，而今天 8 点已过 → 明天 8 点，并给出提示。"""
        resolved = parse.resolve("8点", WED)  # 现在是 09:00
        self.assertEqual(resolved.moment, t("2026-12-03 08:00:00"))
        self.assertTrue(resolved.has_note)

    def test_bare_point_later_today(self) -> None:
        self.assertEqual(
            parse.resolve("20点", WED).moment, t("2026-12-02 20:00:00")
        )


class PeriodWords(unittest.TestCase):
    """时段词：上午 13:30、中午 12:00、下午 18:30、晚上 23:59:59。"""

    def check(self, spec: str, expected: str) -> None:
        self.assertEqual(parse.resolve(spec, WED).moment, t(expected), spec)

    def test_today_periods(self) -> None:
        self.check("今天上午", "2026-12-02 13:30:00")
        self.check("今天中午", "2026-12-02 12:00:00")
        self.check("今天下午", "2026-12-02 18:30:00")
        self.check("今天晚上", "2026-12-02 23:59:59")

    def test_tomorrow_periods(self) -> None:
        self.check("明天上午", "2026-12-03 13:30:00")
        self.check("明天下午", "2026-12-03 18:30:00")

    def test_period_on_weekday(self) -> None:
        self.check("本周五上午", "2026-12-04 13:30:00")
        self.check("本周五下午", "2026-12-04 18:30:00")
        self.check("下周一中午", "2026-12-07 12:00:00")

    def test_period_alone_defaults_to_today(self) -> None:
        self.check("下午", "2026-12-02 18:30:00")

    def test_evening_not_confused_with_jinwan(self) -> None:
        """「今晚」不能被拆成「今」+「晚」。"""
        self.assertEqual(parse.resolve("今晚", WED).moment, t("2026-12-02 23:59:59"))

    def test_passed_period_is_not_rolled(self) -> None:
        """今天上午在下午三点看已经过去：不顺延，交给调用方处理。"""
        later = t("2026-12-02 15:00")
        self.assertEqual(parse.resolve("今天上午", later).moment, t("2026-12-02 13:30:00"))


class RichWords(unittest.TestCase):
    """更多口语词条：中文日期、礼拜、时长、冒号时刻。"""

    def check(self, spec: str, expected: str) -> None:
        self.assertEqual(parse.resolve(spec, WED).moment, t(expected), spec)

    def test_colon_clock(self) -> None:
        self.check("本周四晚上6:40", "2026-12-03 18:40:00")
        self.check("今天下午3:30", "2026-12-02 15:30:00")
        self.check("18:00", "2026-12-02 18:00:00")

    def test_chinese_minute(self) -> None:
        self.check("本周四晚上六点四十", "2026-12-03 18:40:00")
        self.check("明早八点", "2026-12-03 08:00:00")

    def test_cn_dates(self) -> None:
        self.check("12月25日", "2026-12-25 23:59:59")
        self.check("2026年12月25日", "2026-12-25 23:59:59")
        self.check("25号", "2026-12-25 23:59:59")

    def test_day_only_rolls_to_next_month(self) -> None:
        resolved = parse.resolve("1号", WED)  # 12-01 已过
        self.assertEqual(resolved.moment, t("2027-01-01 23:59:59"))
        self.assertTrue(resolved.has_note)

    def test_cn_durations(self) -> None:
        self.check("半小时后", "2026-12-02 09:30:00")
        self.check("一小时后", "2026-12-02 10:00:00")
        self.check("两天后", "2026-12-04 23:59:59")
        self.check("三周后", "2026-12-23 23:59:59")

    def test_weekday_variants(self) -> None:
        self.check("礼拜五", "2026-12-04 23:59:59")
        self.check("下个星期三", "2026-12-09 23:59:59")

    def test_bare_clock_rolls(self) -> None:
        """只说「8:30」而今天已过 → 明天。"""
        resolved = parse.resolve("8:30", WED)
        self.assertEqual(resolved.moment, t("2026-12-03 08:30:00"))
        self.assertTrue(resolved.has_note)


    def test_midnight_is_not_noon(self) -> None:
        """「今晚12点」是午夜，不是中午：记为次日 00:00（「晚上12点半」同理）。"""
        self.check("今晚12点", "2026-12-03 00:00:00")
        self.check("晚上12点", "2026-12-03 00:00:00")
        self.check("今天晚上十二点半", "2026-12-03 00:30:00")
        self.check("明天晚上12点", "2026-12-04 00:00:00")
        self.check("中午12点", "2026-12-02 12:00:00")  # 中午不受影响

    def test_hour_24_means_next_midnight(self) -> None:
        self.check("明天24点", "2026-12-04 00:00:00")
        self.check("24:00", "2026-12-03 00:00:00")


class Unparsable(unittest.TestCase):

    def test_unknown_word(self) -> None:
        with self.assertRaises(ValueError):
            parse.resolve("下辈子", WED)

    def test_empty(self) -> None:
        with self.assertRaises(ValueError):
            parse.resolve("   ", WED)

    def test_out_of_range_clock(self) -> None:
        """25点、8:75 之类不能被悄悄折算成别的时刻。"""
        for spec in ("25点", "明天25点", "8:75", "24:30"):
            with self.assertRaises(ValueError, msg=spec):
                parse.resolve(spec, WED)

    def test_naive_now(self) -> None:
        with self.assertRaises(ValueError):
            parse.resolve("今天", datetime(2026, 12, 2, 9, 0))


class Windows(unittest.TestCase):
    """星标窗口：等级默认值 + 必须晚于现在。"""

    def test_l1_default_is_end_of_today(self) -> None:
        self.assertEqual(
            parse.resolve_window(None, StarLevel.L1, WED).moment, t("2026-12-02 23:59:59")
        )

    def test_l2_default_is_end_of_week(self) -> None:
        self.assertEqual(
            parse.resolve_window(None, StarLevel.L2, WED).moment, t("2026-12-06 23:59:59")
        )

    def test_l3_requires_window(self) -> None:
        with self.assertRaises(ValueError):
            parse.resolve_window(None, StarLevel.L3, WED)

    def test_window_override(self) -> None:
        self.assertEqual(
            parse.resolve_window("今天下午", StarLevel.L1, WED).moment,
            t("2026-12-02 18:30:00"),
        )

    def test_closed_window_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse.resolve_window("今天上午", StarLevel.L3, t("2026-12-02 15:00"))

    def test_zero_duration_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse.resolve_window("0m", StarLevel.L3, WED)


if __name__ == "__main__":
    unittest.main()
