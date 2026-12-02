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

    def test_unfinished_task_becomes_a_phrase(self) -> None:
        """未完成的待办会派生一句「今天你高数了没」。"""
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            task = service.add(s, "高数")
            texts = [p.text for p in service.phrase_pool(s)]
            self.assertIn("今天你高数了没", texts)

            service.done(s, task.task.task_id)
            texts = [p.text for p in service.phrase_pool(s)]
        self.assertNotIn("今天你高数了没", texts, "完成后这句应该消失")

    def test_long_title_not_turned_into_phrase(self) -> None:
        long_title = "把计概大作业的实验报告和演示视频都整理好"
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            service.add(s, long_title)
            texts = [p.text for p in service.phrase_pool(s)]
        self.assertFalse(any(long_title in p for p in texts))

    def test_user_phrases_are_kept(self) -> None:
        (self.home / "phrases.txt").write_text("我自己写的\n", encoding="utf-8")
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            texts = [p.text for p in service.phrase_pool(s)]
        self.assertIn("我自己写的", texts)

    def test_new_defaults_are_present(self) -> None:
        for line in (
            "今日事，今日毕！",
            "反复与坚持之后，柔水终成刻刀",
            "添加[星标]，一键规划！",
            "加油，DDL战神",
            "让计划简单，让生活从容",
        ):
            self.assertIn(line, service.DEFAULT_PHRASES)

    def test_upgrade_seeds_missing_defaults_once(self) -> None:
        """老文件（只有旧默认句）升级后补上新句子；纯自定义文件不动。"""
        (self.home / "phrases.txt").write_text(
            "今天你 JOT 了没\n随手记一条\n", encoding="utf-8"
        )
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            items = service.phrases(s)
        self.assertIn("加油，DDL战神", items)
        self.assertIn("加油，DDL战神", (self.home / "phrases.txt").read_text(encoding="utf-8"))

        # 纯自定义的文件不该被塞默认句
        (self.home / "phrases.txt").write_text("只有我自己这句\n", encoding="utf-8")
        (self.home / "config.json").unlink(missing_ok=True)
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            items = service.phrases(s)
        self.assertEqual(items, ["只有我自己这句"])

    def test_legacy_task_lines_are_filtered(self) -> None:
        """旧版本会把「今天你X了没」写进文件，现在读的时候要滤掉。"""
        (self.home / "phrases.txt").write_text(
            "今天你 JOT 了没\n今天你高数了没\n我自己写的\n", encoding="utf-8"
        )
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            items = service.phrases(s)
        self.assertIn("今天你 JOT 了没", items)   # 默认那句保留
        self.assertNotIn("今天你高数了没", items)  # 历史残留滤掉
        self.assertIn("我自己写的", items)

    def test_task_phrases_weight_less(self) -> None:
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            service.add(s, "高数")
            pool = {p.text: p for p in service.phrase_pool(s)}
        self.assertLess(
            pool["今天你高数了没"].weight, pool["随手记一条"].weight,
            "待办派生的句子应该更少出现",
        )


class PhraseShare(unittest.TestCase):
    """待办派生句的总占比不能随待办条数变化。"""

    def setUp(self) -> None:
        self.home = workdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def share(self, count: int) -> float:
        home = workdir()
        try:
            with Session.open(home=home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
                for index in range(count):
                    service.add(s, f"科目{index}")
                pool = service.phrase_pool(s)
        finally:
            shutil.rmtree(home, ignore_errors=True)
        task = sum(p.weight for p in pool if p.kind == "task")
        total = sum(p.weight for p in pool)
        return task / total

    def test_share_is_constant(self) -> None:
        """待办句整组占 10%，且不随待办条数变化。"""
        two = self.share(2)
        ten = self.share(10)
        self.assertAlmostEqual(two, ten, places=3)
        self.assertAlmostEqual(two, 0.10, places=2)

    def test_stat_share_is_fifteen_percent(self) -> None:
        home = workdir()
        try:
            with Session.open(home=home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
                task = service.add(s, "写报告")
                service.star(s, task.task.task_id, 1)
                service.done(s, task.task.task_id)
                pool = service.phrase_pool(s)
        finally:
            shutil.rmtree(home, ignore_errors=True)
        stat = sum(p.weight for p in pool if p.kind == "stat")
        total = sum(p.weight for p in pool)
        self.assertAlmostEqual(stat / total, 0.15, places=2)

    def test_two_char_title_gets_extra_template(self) -> None:
        """两个字的待办名多一句「我画地为牢啊，xx！」。"""
        with Session.open(home=self.home, clock=FixedClock(t("2026-12-02 09:00"))) as s:
            service.add(s, "高数")
            service.add(s, "写实验报告")
            texts = [p.text for p in service.phrase_pool(s)]
        self.assertIn("我画地为牢啊，高数！", texts)
        self.assertIn("今天你高数了没", texts)
        self.assertFalse(any("我画地为牢啊" in t and "写实验报告" in t for t in texts))


class StatPhrases(unittest.TestCase):

    def setUp(self) -> None:
        self.home = workdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def test_remaining_counts_follow_promises(self) -> None:
        clock = FixedClock(t("2026-12-02 09:00"))
        with Session.open(home=self.home, clock=clock) as s:
            first = service.add(s, "写报告")
            second = service.add(s, "背单词")
            service.star(s, first.task.task_id, 1)   # 今天
            service.star(s, second.task.task_id, 2)  # 这周
            texts = [p.text for p in service.phrase_pool(s)]
        self.assertIn("今日待办剩余1条", texts)
        self.assertIn("本周待办剩余1条", texts)

    def test_completed_today_counted(self) -> None:
        clock = FixedClock(t("2026-12-02 09:00"))
        with Session.open(home=self.home, clock=clock) as s:
            task = service.add(s, "写报告")
            service.done(s, task.task.task_id)
            texts = [p.text for p in service.phrase_pool(s)]
        self.assertIn("今日已完成1条", texts)

    def test_no_stat_lines_without_data(self) -> None:
        clock = FixedClock(t("2026-12-02 09:00"))
        with Session.open(home=self.home, clock=clock) as s:
            texts = [p.text for p in service.phrase_pool(s)]
        self.assertFalse(any("剩余" in p or "已完成" in p for p in texts))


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
