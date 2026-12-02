"""业务层的小功能：顶部语录、周报排版。

这两块不涉及窗口，所以和 GUI 测试分开，跑得快。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo import service  # noqa: E402
from jot_todo.core import stats  # noqa: E402
from jot_todo.core.clock import FixedClock  # noqa: E402
from jot_todo.store.session import Session  # noqa: E402
from jot_todo.text.report import render  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def workdir() -> Path:
    base = Path(tempfile.gettempdir())
    path = base / f"jot-svc-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


class Phrases(unittest.TestCase):

    def setUp(self) -> None:
        self.home = workdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def test_creates_default_file_on_first_read(self) -> None:
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            items = service.phrases(s)
        self.assertIn("今天你 JOT 了没", items)
        self.assertIn("随手记一条", items)
        self.assertTrue((self.home / "phrases.txt").exists())

    def test_user_can_customize(self) -> None:
        path = self.home / "phrases.txt"
        path.write_text("# 我的\n自己加的一句\n", encoding="utf-8")
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            self.assertEqual(service.phrases(s), ["自己加的一句"])

    def test_ignores_blank_and_comments(self) -> None:
        (self.home / "phrases.txt").write_text("\n\n# x\n  a  \n\nb\n", encoding="utf-8")
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            self.assertEqual(service.phrases(s), ["a", "b"])

    def test_new_task_becomes_a_phrase(self) -> None:
        """记一条「高数」，语录库里就多一句「今天你高数了没」。"""
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            service.add(s, "高数")
            items = service.phrases(s)
        self.assertIn("今天你高数了没", items)

    def test_phrase_added_once_only(self) -> None:
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            service.add(s, "高数")
            service.add(s, "高数")
            items = service.phrases(s)
        self.assertEqual(items.count("今天你高数了没"), 1)

    def test_long_title_not_turned_into_phrase(self) -> None:
        long_title = "把计概大作业的实验报告和演示视频都整理好"
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            service.add(s, long_title)
            items = service.phrases(s)
        self.assertFalse(any("今天你" in p and long_title in p for p in items))

    def test_existing_phrases_are_kept(self) -> None:
        """追加新句子，不能把用户自己写的冲掉。"""
        (self.home / "phrases.txt").write_text("我自己写的\n", encoding="utf-8")
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            service.add(s, "背单词")
            items = service.phrases(s)
        self.assertIn("我自己写的", items)
        self.assertIn("今天你背单词了没", items)


class ReportLayout(unittest.TestCase):

    def build(self) -> str:
        home = workdir()
        try:
            clock = FixedClock(t("2026-12-02 09:00"))
            with Session.open(home=home, clock=clock) as s:
                task = service.add(s, "写报告")
                service.star(s, task.task.task_id, 2)
                service.done(s, task.task.task_id)
                report = service.report(s, "week")
                return render(report, "week")
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def test_no_pipe_separators(self) -> None:
        """周报不再用表格：竖线会打断阅读。"""
        text = self.build()
        self.assertNotIn("|", text)

    def test_keeps_key_labels(self) -> None:
        text = self.build()
        self.assertIn("承诺数", text)
        self.assertIn("达成率", text)
        self.assertIn("100.0%", text)


class EstimateInHours(unittest.TestCase):

    def test_list_shows_hours(self) -> None:
        from jot_todo.text import fmt

        self.assertEqual(fmt.fmt_hours(90), "1.5h")
        self.assertEqual(fmt.fmt_hours(120), "2h")
        self.assertEqual(fmt.fmt_hours(None), "—")


if __name__ == "__main__":
    unittest.main()
