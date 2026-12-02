"""图形界面冒烟测试：窗口能建、表能画、按钮背后的动作能跑通。

界面层没有自己的业务逻辑（都调 `service`），所以这里只验证「接线」对不对：
点「记下」→ 表格多一行；点「今天做完」→ 那一行出现 L1 承诺；关掉统计 → 违约列消失。
没有桌面环境时整组跳过。
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.core.clock import FixedClock  # noqa: E402

try:
    import tkinter as tk
except Exception:  # pragma: no cover - 没装 tkinter
    tk = None  # type: ignore[assignment]

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def workdir() -> Path:
    base = Path(tempfile.gettempdir())
    path = base / f"jot-gui-{os.getpid()}-{uuid.uuid4().hex[:10]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def display_available() -> bool:
    if tk is None:
        return False
    try:
        probe = tk.Tk()
        probe.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(display_available(), "没有可用的桌面环境，跳过界面测试")
class GuiSmoke(unittest.TestCase):

    def setUp(self) -> None:
        from jot_todo.gui.app import JotApp

        self.home = workdir()
        self.root = tk.Tk()
        self.root.withdraw()  # 测试时不真的把窗口弹到用户脸上
        self.clock = FixedClock(t("2026-12-02 09:00"))
        self.app = JotApp(self.root, home=self.home, clock=self.clock)
        self.root.update()

    def tearDown(self) -> None:
        try:
            self.root.destroy()
        finally:
            shutil.rmtree(self.home, ignore_errors=True)

    def add(self, title: str, ddl: str = "") -> None:
        self.app.title_var.set(title)
        self.app.ddl_var.set(ddl)
        self.app.on_add()
        self.root.update()

    def test_add_shows_a_row(self) -> None:
        self.add("写计概报告", "明天")
        items = self.app.tree.get_children()
        self.assertEqual(len(items), 1)
        values = self.app.tree.item(items[0], "values")
        self.assertEqual(values[0], "1")
        self.assertEqual(values[1], "写计概报告")
        self.assertTrue(values[2].startswith("12-03"))

    def test_entry_cleared_after_add(self) -> None:
        self.add("a")
        self.assertEqual(self.app.title_var.get(), "")

    def test_star_shows_promise_in_row(self) -> None:
        self.add("a")
        item = self.app.tree.get_children()[0]
        self.app.tree.selection_set(item)
        self.app.on_star(1)
        self.root.update()
        values = self.app.tree.item(item, "values")
        self.assertIn("L1", values[-1])

    def test_stats_toggle_hides_breach_column(self) -> None:
        self.add("a")
        self.assertIn("breach", self.app.tree["displaycolumns"])

        self.app.stats_var.set(False)
        self.app.on_toggle_stats()
        self.root.update()
        self.assertNotIn("breach", self.app.tree["displaycolumns"])

        self.app.stats_var.set(True)
        self.app.on_toggle_stats()
        self.root.update()
        self.assertIn("breach", self.app.tree["displaycolumns"])

    def test_filter_switches_between_open_and_all(self) -> None:
        self.add("a")
        item = self.app.tree.get_children()[0]
        self.app.tree.selection_set(item)
        self.app.on_star(1)

        self.app.filter_var.set("仅有承诺")
        self.app.refresh()
        self.root.update()
        self.assertEqual(len(self.app.tree.get_children()), 1)

        self.app.filter_var.set("全部")
        self.app.refresh()
        self.root.update()
        self.assertGreaterEqual(len(self.app.tree.get_children()), 1)

    def test_done_without_dialog_writes_through_service(self) -> None:
        """跳过对话框，直接验证「打钩」这条接线：service.done → 刷新后星标列消失。"""
        from jot_todo import service
        from jot_todo.store.session import Session

        self.add("a")
        item = self.app.tree.get_children()[0]
        self.app.tree.selection_set(item)
        self.app.on_star(1)

        with Session.open(home=self.home, clock=self.clock) as session:
            service.done(session, item)
        self.app.refresh()
        self.root.update()

        # 默认只看未完成，所以它应当从表里消失
        self.assertEqual(self.app.tree.get_children(), ())

        self.app.filter_var.set("全部")
        self.app.refresh()
        self.root.update()
        values = self.app.tree.item(item, "values")
        self.assertEqual(values[5], "已完成")
        self.assertEqual(values[-1], "")  # 承诺已结算，不再显示

    def test_status_bar_reports_action(self) -> None:
        self.add("a")
        self.assertIn("已记下", self.app.status_var.get())


if __name__ == "__main__":
    unittest.main()
