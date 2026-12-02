"""统计口径与分桶（DESIGN 5.1 / 5.2）。

这一层最容易出错的地方是「归到哪一周」，所以每条分桶规则都有单独用例：
完成按 `done_at`、违约按 `expires_at`、撤回与改期按 `settled_at`。
"""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.core import stats  # noqa: E402
from jot_todo.core.model import Star, StarLevel, StarResult, Task  # noqa: E402
from jot_todo.core.state import State  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


NOW = t("2026-12-02 09:00")  # 周三，本周 = 11-30（周一）～ 12-07


def make_state() -> State:
    return State()


def add_task(
    state: State,
    task_id: str,
    *,
    created="2026-11-30 09:00",
    ddl: str | None = None,
    est: int | None = None,
    spend: int | None = None,
    done: str | None = None,
    source: str | None = None,
) -> Task:
    task = Task(
        task_id=task_id,
        title=f"任务{task_id}",
        created_at=t(created),
        ddl=t(ddl) if ddl else None,
        est_min=est,
        spend_min=spend,
        done_at=t(done) if done else None,
    )
    task.done_at_source = source  # init=False 的字段，构造后再赋值
    state.tasks[task_id] = task
    return task


def add_star(
    state: State,
    star_id: str,
    task_id: str,
    *,
    set_at="2026-11-30 09:00",
    expires="2026-12-03 23:59:59",
    result=StarResult.ACTIVE,
    settled=None,
) -> Star:
    star = Star(
        star_id=star_id,
        task_id=task_id,
        level=StarLevel.L2,
        window_spec="这周",
        set_at=t(set_at),
        expires_at=t(expires),
        result=result,
        settled_at=t(settled) if settled else (t(expires) if result is StarResult.MISSED else None),
    )
    state.stars.add(star)
    return star


class Buckets(unittest.TestCase):

    def test_week_bounds_start_monday(self) -> None:
        start, end = stats.week_bounds(NOW)
        self.assertEqual(start, t("2026-11-30 00:00"))
        self.assertEqual(end, t("2026-12-07 00:00"))

    def test_week_bounds_right_open(self) -> None:
        """周日 23:59:59 属于本周，下周一 00:00 属于下周。"""
        start, end = stats.week_bounds(NOW)
        self.assertTrue(start <= t("2026-12-06 23:59:59") < end)
        self.assertFalse(start <= t("2026-12-07 00:00") < end)

    def test_month_bounds(self) -> None:
        start, end = stats.month_bounds(NOW, "2026-12")
        self.assertEqual(start, t("2026-12-01 00:00"))
        self.assertEqual(end, t("2027-01-01 00:00"))

    def test_month_bounds_default_is_current(self) -> None:
        self.assertEqual(stats.month_bounds(NOW, None)[0], t("2026-12-01 00:00"))

    def test_month_bounds_rejects_bad_format(self) -> None:
        with self.assertRaises(ValueError):
            stats.month_bounds(NOW, "2026/12")
        with self.assertRaises(ValueError):
            stats.month_bounds(NOW, "2026-13")

    def test_iso_week_label(self) -> None:
        self.assertIn("第 49 周", stats.iso_week_label(t("2026-11-30 00:00")))


class Counting(unittest.TestCase):

    def test_fulfilled_uses_done_at(self) -> None:
        """完成归到 `done_at` 所在的周，跟 settled_at 无关。"""
        state = make_state()
        add_task(state, "1", done="2026-12-01 10:00", source="auto")
        add_star(state, "s1", "1", result=StarResult.FULFILLED, settled="2026-12-20 10:00")

        within = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(within.fulfilled, 1)
        # 换到不含 12-01 的周，就不该算进去
        later = stats.week_bounds(t("2026-12-20 09:00"))
        report = stats.build_report(state, later, "下一周", t("2026-12-20 09:00"))
        self.assertEqual(report.fulfilled, 0)

    def test_missed_uses_expiry_not_open_time(self) -> None:
        """到期在 12-08（下周）的星标，算下一周，不算本周。"""
        state = make_state()
        add_task(state, "1")
        add_star(state, "s1", "1", expires="2026-12-08 23:59:59", result=StarResult.MISSED)

        this_week = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(this_week.missed, 0)

        next_week = stats.build_report(
            state, stats.week_bounds(t("2026-12-09 09:00")), "下周", t("2026-12-09 09:00")
        )
        self.assertEqual(next_week.missed, 1)

    def test_cancelled_uses_settled_at(self) -> None:
        state = make_state()
        add_task(state, "1")
        add_star(state, "s1", "1", result=StarResult.CANCELLED, settled="2026-12-02 08:00")
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.cancelled, 1)

    def test_active_stars_are_not_counted(self) -> None:
        state = make_state()
        add_task(state, "1")
        add_star(state, "s1", "1")  # 仍有效
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.commitments, 0)

    def test_rate_and_commitments(self) -> None:
        """达成率 = 完成 / (完成 + 违约 + 撤回)。"""
        state = make_state()
        for i, (result, settled) in enumerate(
            [
                (StarResult.FULFILLED, "2026-12-01 10:00"),
                (StarResult.MISSED, "2026-12-02 23:59:59"),
                (StarResult.CANCELLED, "2026-12-02 08:00"),
            ],
            start=1,
        ):
            add_task(state, str(i), done="2026-12-01 10:00" if result is StarResult.FULFILLED else None)
            add_star(
                state,
                f"s{i}",
                str(i),
                expires="2026-12-02 23:59:59",
                result=result,
                settled=settled,
            )

        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.commitments, 3)
        self.assertEqual(report.fulfilled, 1)
        self.assertEqual(report.missed, 1)
        self.assertEqual(report.cancelled, 1)
        self.assertAlmostEqual(report.rate, 1 / 3)
        self.assertEqual(report.breaches, 1)

    def test_rate_is_none_without_commitments(self) -> None:
        state = make_state()
        add_task(state, "1")
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertIsNone(report.rate)

    def test_manual_backdating_counted(self) -> None:
        state = make_state()
        add_task(state, "1", done="2026-12-01 10:00", source="manual")
        add_star(state, "s1", "1", result=StarResult.FULFILLED, settled="2026-12-01 10:00")
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.fulfilled, 1)
        self.assertEqual(report.manual, 1)


class DeadlineStats(unittest.TestCase):

    def test_ddl_bucketed_by_ddl(self) -> None:
        state = make_state()
        add_task(state, "1", ddl="2026-12-04 23:59:59", done="2026-12-03 10:00")  # 按时
        add_task(state, "2", ddl="2026-12-02 23:59:59", done="2026-12-04 10:00")  # 超期
        add_task(state, "3", ddl="2026-12-01 23:59:59")                          # 未完成且已过
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.ddl_met, 1)
        self.assertEqual(report.ddl_missed, 2)

    def test_ddl_in_future_is_not_missed_yet(self) -> None:
        state = make_state()
        add_task(state, "1", ddl="2026-12-05 23:59:59")
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.ddl_missed, 0)

    def test_deleted_tasks_excluded(self) -> None:
        state = make_state()
        task = add_task(state, "1", ddl="2026-12-01 23:59:59")
        task.deleted = True
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.ddl_missed, 0)


class EstimateDeviation(unittest.TestCase):

    def test_median_of_samples(self) -> None:
        state = make_state()
        add_task(state, "1", est=60, spend=90, done="2026-12-01 10:00")   # +30
        add_task(state, "2", est=30, spend=20, done="2026-12-02 10:00")   # −10
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.est_samples, 2)
        self.assertEqual(report.est_median_delta, 10.0)

    def test_samples_without_spend_are_skipped(self) -> None:
        state = make_state()
        add_task(state, "1", est=60, done="2026-12-01 10:00")  # 没填 spend
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.est_samples, 0)
        self.assertIsNone(report.est_median_delta)

    def test_tasks_done_counted(self) -> None:
        state = make_state()
        add_task(state, "1", done="2026-12-01 10:00")
        add_task(state, "2", done="2026-12-02 10:00")
        report = stats.build_report(state, stats.week_bounds(NOW), "本周", NOW)
        self.assertEqual(report.tasks_done, 2)


class BreachCounts(unittest.TestCase):

    def test_per_task_counts(self) -> None:
        state = make_state()
        add_task(state, "1")
        add_star(state, "s1", "1", expires="2026-12-01 23:59:59", result=StarResult.MISSED)
        add_star(state, "s2", "1", expires="2026-12-02 23:59:59", result=StarResult.MISSED)
        add_star(state, "s3", "1", expires="2026-12-03 23:59:59")
        self.assertEqual(stats.task_breach_counts(state), {"1": 2})


if __name__ == "__main__":
    unittest.main()
