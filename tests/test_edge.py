"""边界与异常输入：这一组专门挑「平时不会发生、发生了就难看」的情况。

覆盖四类：
1. 时间边界（半开区间、跨零点、跨周）；
2. 输入边界（空标题、超长、带换行、非法数字）；
3. 文件边界（坏数据行、数据目录不可用）；
4. 规模边界（几百条数据下的排序与结算）。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo import service  # noqa: E402
from jot_todo.core import stats  # noqa: E402
from jot_todo.core.clock import FixedClock  # noqa: E402
from jot_todo.core.model import StarResult  # noqa: E402
from jot_todo.store.session import Session  # noqa: E402
from jot_todo.text.report import render  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def workdir() -> Path:
    base = Path(tempfile.gettempdir())
    path = base / f"jot-edge-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


class Base(unittest.TestCase):
    start = "2026-12-02 09:00"

    def setUp(self) -> None:
        self.home = workdir()
        self.clock = FixedClock(t(self.start))

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def session(self) -> Session:
        return Session.open(home=self.home, clock=self.clock)


class TimeBoundaries(Base):

    def test_done_exactly_at_expiry_is_missed(self) -> None:
        """半开区间：到期那一秒才打钩，算超时（set_at <= now < expires_at）。"""
        with self.session() as s:
            task = service.add(s, "掐点")
            service.star(s, task.task.task_id, 3, "4h")  # 13:00 到期
            self.clock.set(t("2026-12-02 13:00:00"))
            outcome = service.done(s, task.task.task_id)
            stars = s.state.stars.for_task(task.task.task_id)
        self.assertEqual(stars[0].result, StarResult.MISSED)

    def test_done_one_second_before_expiry_is_fulfilled(self) -> None:
        with self.session() as s:
            task = service.add(s, "掐点")
            service.star(s, task.task.task_id, 3, "4h")
            self.clock.set(t("2026-12-02 12:59:59"))
            service.done(s, task.task.task_id)
            stars = s.state.stars.for_task(task.task.task_id)
        self.assertEqual(stars[0].result, StarResult.FULFILLED)

    def test_cross_midnight_settles_with_original_expiry(self) -> None:
        """23:59:59 到期、次日 00:00 打开：违约算前一天，settled_at 不变。"""
        with self.session() as s:
            task = service.add(s, "跨零点")
            service.star(s, task.task.task_id, 1)  # 当天 23:59:59
            self.clock.set(t("2026-12-03 00:00:00"))
            settled = s.settle_due()
            star = s.state.stars.for_task(task.task.task_id)[0]
        self.assertEqual(len(settled), 1)
        self.assertEqual(star.result, StarResult.MISSED)
        self.assertEqual(star.settled_at, t("2026-12-02 23:59:59"))

    def test_week_boundary_buckets(self) -> None:
        """周一 00:00:00 完成的任务算新的一周（承诺要跨到那一周才不算超时）。"""
        with self.session() as s:
            self.clock.set(t("2026-12-06 23:00:00"))  # 周日晚上
            task = service.add(s, "跨周")
            service.star(s, task.task.task_id, 3, "3天后")  # 12-09 23:59 到期
            self.clock.set(t("2026-12-07 00:00:00"))       # 下周一零点
            service.done(s, task.task.task_id)

            this_week = stats.week_bounds(t("2026-12-06 23:00:00"))
            next_week = stats.week_bounds(t("2026-12-08 09:00"))
            before = stats.build_report(s.state, this_week, "本周", self.clock.now())
            after = stats.build_report(s.state, next_week, "下周", self.clock.now())
        self.assertEqual(before.fulfilled, 0)
        self.assertEqual(after.fulfilled, 1)


class InputBoundaries(Base):

    def test_blank_title_rejected(self) -> None:
        with self.session() as s:
            with self.assertRaises(service.InputError):
                service.add(s, "   ")

    def test_deleted_task_cannot_be_done_or_edited(self) -> None:
        with self.session() as s:
            service.add(s, "a")
            service.remove(s, "1")
        with self.session() as s:
            for action in (
                lambda: service.done(s, "1"),
                lambda: service.edit(s, "1", title="b"),
            ):
                with self.assertRaises(service.InputError):
                    action()

    def test_deleted_done_task_cannot_be_undone(self) -> None:
        with self.session() as s:
            service.add(s, "a")
            service.done(s, "1")
            service.remove(s, "1")
        with self.session() as s:
            with self.assertRaises(service.InputError):
                service.undone(s, "1")

    def test_long_title_accepted(self) -> None:
        title = "很长" * 100
        with self.session() as s:
            task = service.add(s, title)
        self.assertEqual(task.task.title, title)

    def test_title_newline_is_flattened(self) -> None:
        """换行会把 jsonl 和界面排版弄乱，入库前压成空格。"""
        with self.session() as s:
            task = service.add(s, "第一行\n第二行\t带制表符")
        self.assertNotIn("\n", task.task.title)
        self.assertNotIn("\t", task.task.title)

    def test_edit_title_newline_is_flattened(self) -> None:
        with self.session() as s:
            task = service.add(s, "x")
            service.edit(s, task.task.task_id, title="a\nb")
            self.assertEqual(s.state.tasks[task.task.task_id].title, "a b")

    def test_zero_estimate_rejected(self) -> None:
        with self.session() as s:
            with self.assertRaises(service.InputError):
                service.add(s, "x", est=0)

    def test_huge_estimate_is_fine(self) -> None:
        with self.session() as s:
            task = service.add(s, "x", est=6000)
        self.assertEqual(task.task.est_min, 6000)

    def test_unknown_id(self) -> None:
        with self.session() as s:
            with self.assertRaises(service.InputError):
                service.done(s, "999")

    def test_finish_twice(self) -> None:
        with self.session() as s:
            task = service.add(s, "x")
            service.done(s, task.task.task_id)
            with self.assertRaises(service.InputError):
                service.done(s, task.task.task_id)

    def test_remove_twice(self) -> None:
        with self.session() as s:
            task = service.add(s, "x")
            service.remove(s, task.task.task_id)
            with self.assertRaises(service.InputError):
                service.remove(s, task.task.task_id)


class FileBoundaries(Base):

    def test_home_points_to_a_file(self) -> None:
        """数据目录位置是个文件时，要明确报错，而不是静默丢数据。"""
        bogus = self.home / "not-a-dir"
        bogus.write_text("x", encoding="utf-8")
        with self.assertRaises(Exception):
            with Session.open(home=bogus, clock=self.clock) as s:
                service.add(s, "x")

    def test_broken_event_line_reports_position(self) -> None:
        path = self.home / "events.jsonl"
        path.write_text(
            '{"seq": 1, "at": "2026-12-02T09:00:00+08:00", "kind": "task_add", '
            '"task": "1", "title": "a", "created_at": "2026-12-02T09:00:00+08:00", '
            '"ddl": null, "imp": 3, "est_min": null}\n'
            "这不是 json\n",
            encoding="utf-8",
        )
        with self.assertRaises(Exception) as ctx:
            with Session.open(home=self.home, clock=self.clock) as s:
                pass
        self.assertIn("2", str(ctx.exception))  # 报错里要有行号

    def test_torn_last_line_is_dropped(self) -> None:
        """最后一行没写完（断电 / 被杀进程）：丢掉半行照常打开，下次写入前截掉它。"""
        with self.session() as s:
            service.add(s, "a")
        path = self.home / "events.jsonl"
        good = path.read_bytes()
        path.write_bytes(good + b'{"seq": 2, "kind": "task_a')
        with self.session() as s:
            self.assertEqual([t.title for t in s.state.visible_tasks()], ["a"])
            service.add(s, "b")
        with self.session() as s:
            self.assertEqual([t.title for t in s.state.visible_tasks()], ["a", "b"])
        self.assertTrue(path.read_bytes().startswith(good))
        for line in path.read_text(encoding="utf-8").splitlines():
            json.loads(line)  # 半行已被截掉，剩下每行都是完整 JSON

    def test_empty_week_report(self) -> None:
        with self.session() as s:
            report = service.report(s, "week")
            text = render(report, "week")
        self.assertIn("这一期没有记录", text)
        self.assertNotIn("|", text)
        # 周报区间显示到本周日，而不是「（不含的）下周一」
        self.assertIn("2026-11-30（周一） ～ 2026-12-06（周日）", text)


class Scale(Base):

    def test_hundreds_of_items_stay_fast(self) -> None:
        """500 条任务 + 500 条承诺：结算与列表都要在一秒内。"""
        with self.session() as s:
            ids = []
            for index in range(500):
                ids.append(service.add(s, f"任务{index}").task.task_id)
            for task_id in ids:
                service.star(s, task_id, 3, "4h")

            began = time.perf_counter()
            self.clock.set(t("2026-12-02 14:00:00"))
            settled = s.settle_due()
            rows = service.rows(s)
            cost = time.perf_counter() - began

        self.assertEqual(len(settled), 500)
        self.assertEqual(len(rows), 500)
        self.assertLess(cost, 1.0, f"结算+列表用了 {cost:.2f}s，太慢")

    def test_button_mash_keeps_state_consistent(self) -> None:
        """连续打钩/取消多次，最终状态与日志重放一致。"""
        with self.session() as s:
            task = service.add(s, "反复")
            service.star(s, task.task.task_id, 2)
            for _ in range(3):
                service.done(s, task.task.task_id)
                service.undone(s, task.task.task_id)

        with self.session() as s:
            reloaded = s.state.tasks[task.task.task_id]
            star = s.state.stars.for_task(task.task.task_id)[0]
        self.assertIsNone(reloaded.done_at)
        self.assertEqual(star.result, StarResult.ACTIVE)


if __name__ == "__main__":
    unittest.main()
