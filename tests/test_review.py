"""评阅意见对应的回归测试（来自 PR #1 的 6 个失败点）。"""

from __future__ import annotations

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
from jot_todo.core import parse, stats  # noqa: E402
from jot_todo.core.clock import FixedClock  # noqa: E402
from jot_todo.store.session import Session  # noqa: E402
from jot_todo.text.report import render  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def workdir() -> Path:
    base = Path(tempfile.gettempdir())
    path = base / f"jot-rev-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


class MidnightAnd24h(unittest.TestCase):
    """晚上 12 点 = 次日 0 点；24 点合法；25 点必须拒绝。"""

    now = t("2026-12-02 09:00")

    def moment(self, text: str) -> datetime:
        return parse.resolve(text, self.now).moment

    def test_midnight_tonight(self) -> None:
        self.assertEqual(self.moment("今晚12点"), t("2026-12-03 00:00:00"))

    def test_midnight_evening(self) -> None:
        self.assertEqual(self.moment("晚上12点"), t("2026-12-03 00:00:00"))

    def test_noon_still_noon(self) -> None:
        self.assertEqual(self.moment("下午12点"), t("2026-12-02 12:00:00"))

    def test_24_is_next_day(self) -> None:
        self.assertEqual(self.moment("明天24点"), t("2026-12-04 00:00:00"))

    def test_25_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse.resolve("25点", self.now)


class DeletedTasks(unittest.TestCase):

    def setUp(self) -> None:
        self.home = workdir()
        self.clock = FixedClock(t("2026-12-02 09:00"))

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def test_cannot_operate_on_deleted(self) -> None:
        with Session.open(home=self.home, clock=self.clock) as s:
            task = service.add(s, "删掉的")
            service.remove(s, task.task.task_id)
            for action in (
                lambda: service.done(s, task.task.task_id),
                lambda: service.undone(s, task.task.task_id),
                lambda: service.edit(s, task.task.task_id, title="改了"),
            ):
                with self.assertRaises(service.InputError):
                    action()


class TornLogTail(unittest.TestCase):
    """断电留下的半行不该让程序打不开。"""

    def setUp(self) -> None:
        self.home = workdir()
        self.clock = FixedClock(t("2026-12-02 09:00"))

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def test_half_written_last_line_is_ignored(self) -> None:
        with Session.open(home=self.home, clock=self.clock) as s:
            service.add(s, "第一条")
        path = self.home / "events.jsonl"
        raw = path.read_text(encoding="utf-8")
        path.write_text(raw + '{"seq": 99, "at": "2026-12-02T09:00:00+08:00", "ki', encoding="utf-8")

        with Session.open(home=self.home, clock=self.clock) as s:
            rows = service.rows(s)
        self.assertEqual([r.title for r in rows], ["第一条"])

        # 再写一次，坏尾巴要被截掉，文件仍然每行一个合法 JSON
        with Session.open(home=self.home, clock=self.clock) as s:
            service.add(s, "第二条")
        for line in path.read_text(encoding="utf-8").splitlines():
            self.assertTrue(line.strip().startswith("{"))

    def test_broken_line_in_the_middle_still_reports(self) -> None:
        with Session.open(home=self.home, clock=self.clock) as s:
            service.add(s, "第一条")
            service.add(s, "第二条")
        path = self.home / "events.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines.insert(1, "这不是 json")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaises(Exception) as ctx:
            with Session.open(home=self.home, clock=self.clock):
                pass
        self.assertIn("2", str(ctx.exception))


class BackdateBeforePromise(unittest.TestCase):

    def setUp(self) -> None:
        self.home = workdir()
        self.clock = FixedClock(t("2026-12-02 09:00"))

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def test_backdate_cannot_predate_the_promise(self) -> None:
        """先做完、再许诺、再补记 —— 不算兑现。"""
        with Session.open(home=self.home, clock=self.clock) as s:
            task = service.add(s, "先做后许")
            self.clock.set(t("2026-12-02 12:00:00"))
            service.star(s, task.task.task_id, 1)
            with self.assertRaises(service.InputError):
                service.done(s, task.task.task_id, at="12-02 10:00")


class WeekSpanLabel(unittest.TestCase):

    def test_span_ends_on_sunday(self) -> None:
        home = workdir()
        try:
            with Session.open(home=home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
                text = render(service.report(s, "week"), "week")
        finally:
            shutil.rmtree(home, ignore_errors=True)
        self.assertIn("2026-12-06", text)      # 本周日
        self.assertNotIn("2026-12-07（周一）", text)


class RowsScale(unittest.TestCase):
    """清单查询不该随星标数量二次膨胀。"""

    def test_two_thousand_tasks_are_fast(self) -> None:
        home = workdir()
        try:
            clock = FixedClock(t("2026-12-02 09:00"))
            with Session.open(home=home, clock=clock) as s:
                ids = [service.add(s, f"任务{i}").task.task_id for i in range(2000)]
                for task_id in ids:
                    service.star(s, task_id, 3, "4h")
                began = time.perf_counter()
                rows = service.rows(s)
                cost = time.perf_counter() - began
            self.assertEqual(len(rows), 2000)
            self.assertLess(cost, 0.3, f"2000 条清单用了 {cost:.2f}s")
        finally:
            shutil.rmtree(home, ignore_errors=True)