"""图形界面冒烟测试：窗口能建、能画、按钮背后的动作能跑通。

界面层没有自己的业务逻辑（都调 `service`），所以这里只验证「接线」：
点「记下」→ 列表多一行；给个期限 → 那一行出现承诺；关统计 → 违约列消失；
每行的「⋯」和右键菜单都指向同一个回调。
没有桌面环境时整组跳过。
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
        # 放到屏幕外而不是 withdraw：withdraw 之后控件拿不到真实宽度，
        # 命中测试之类的用例就没法验证了。
        self.root.geometry("1000x700+4000+4000")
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

    # ------------------------------------------------------------ 基本接线

    def test_add_shows_a_row(self) -> None:
        self.add("写计概报告", "明天")
        self.assertEqual(len(self.app.rows), 1)
        row = self.app.rows[0]
        self.assertEqual(row.title, "写计概报告")
        self.assertEqual(row.task.ddl, t("2026-12-03 23:59:59"))

    def test_entry_cleared_after_add(self) -> None:
        self.add("a")
        self.assertEqual(self.app.title_var.get(), "")

    def test_star_shows_promise_in_row(self) -> None:
        self.add("a")
        self.app.on_star(1, "1")
        self.root.update()
        self.assertEqual(len(self.app.rows[0].stars), 1)
        self.assertEqual(int(self.app.rows[0].stars[0].level), 1)

    def test_status_bar_reports_action(self) -> None:
        self.add("a")
        self.assertIn("已记下", self.app.status_var.get())

    # ------------------------------------------------------------ 每行的「⋯」与右键

    def test_rows_expose_menu_and_activate(self) -> None:
        """每行的「⋯」与右键各走各的回调（⋯ = 详情面板，右键 = 菜单）。"""
        self.add("a")
        self.assertTrue(callable(self.app.list.on_menu))
        self.assertTrue(callable(self.app.list.on_detail))
        self.assertTrue(callable(self.app.list.on_activate))

    def test_detail_panel_lists_promises(self) -> None:
        """「⋯」弹出的详情面板要能看到这条的全部承诺。"""
        self.add("a")
        self.app.on_star(1, "1")
        self.app._show_detail("1", 200, 200)
        self.root.update()

        tops = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertTrue(tops, "没有弹出详情面板")

        texts: list[str] = []

        def walk(widget) -> None:
            for child in widget.winfo_children():
                if isinstance(child, tk.Label):
                    texts.append(str(child.cget("text")))
                walk(child)

        for top in tops:
            walk(top)
            top.destroy()
        joined = " ".join(texts)
        self.assertIn("承诺记录", joined)
        self.assertIn("今天", joined)  # 档位用「今天 / 这周」这类具体时间，而不是「1 级」

    def test_filter_labels(self) -> None:
        self.assertIn("当前待办", self.app.filter_chips)

    def test_hit_test_finds_the_row(self) -> None:
        """点击命中测试：落在第一行上应认出是哪一条。"""
        self.add("a")
        self.root.update()
        header = self.app.list._header_h()
        row_h = self.app.list._row_h()
        task_id, part = self.app.list._hit(int(60 * self.app.scale), header + row_h // 2)
        self.assertEqual(task_id, "1")
        self.assertIn(part, ("row", "chip"))

    def test_chip_area_reports_chip_not_row(self) -> None:
        """回归：行底色覆盖整行，点「⋯」时必须先认出 chip，否则只会选中行。"""
        self.add("a")
        self.root.update()
        lst = self.app.list
        if lst.winfo_width() < 200:  # 窗口还没排版好（隐藏窗口时可能如此）
            self.skipTest("列表宽度尚未确定")
        y = lst._header_h() + lst._row_h() // 2
        x = lst.winfo_width() - int(23 * lst.scale)
        task_id, part = lst._hit(x, y)
        self.assertEqual(task_id, "1")
        self.assertEqual(part, "chip")

    def test_level_filter_by_promise_tier(self) -> None:
        """「当前待办 · 今天」只留下一档为「今天」的条目。"""
        self.add("a")
        self.app.on_star(1, "1")          # 今天
        self.app.on_filter("当前待办")
        self.app.star_level = 1
        self.app.refresh()
        self.assertEqual([r.title for r in self.app.rows], ["a"])

        self.add("b")
        self.app.on_star(2, "2")          # 这周
        self.app.star_level = 2
        self.app.refresh()
        self.assertEqual([r.title for r in self.app.rows], ["b"])

    def test_chip_keeps_arrow_after_hover(self) -> None:
        """悬停重绘不能把「▾」擦掉——父类的 _paint 只画矩形和文字。"""
        chip = self.app.filter_chips["当前待办"]
        chip.event_generate("<Enter>")
        self.root.update()
        texts = [
            chip.itemcget(item, "text")
            for item in chip.find_all()
            if chip.type(item) == "text"
        ]
        self.assertIn("▾", "".join(texts))

    def test_clicking_inside_app_closes_popup(self) -> None:
        """点主窗口里的任何地方都要关掉弹层（不只是点到窗口外）。"""
        import time

        self.add("a")
        self.app._show_detail("1", 200, 200)
        self.root.update()
        tops = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertTrue(tops, "详情面板没弹出")

        time.sleep(0.3)  # 躲开 0.25s 防抖
        self.app.list.event_generate("<ButtonPress-1>", x=120, y=200)
        self.root.update()
        still = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(still, [], "点到应用内区域时弹层应当关闭")

    def test_selected_row_keeps_highlight(self) -> None:
        """回归：整行透明命中框必须画在底色之前，否则选中色被盖掉。"""
        self.add("a")
        self.app.list.select("1")
        self.root.update()
        colours = [
            self.app.list.itemcget(item, "fill")
            for item in self.app.list.find_all()
            if self.app.list.type(item) == "polygon"
        ]
        self.assertIn("#EDF3FE", colours)  # ACCENT_SOFT

    def test_estimate_entered_in_hours(self) -> None:
        """界面里填 1.5，存进去是 90 分钟。"""
        self.app.est_var.set("1.5")
        self.app.title_var.set("a")
        self.app.on_add()
        self.root.update()
        self.assertEqual(self.app.rows[0].task.est_min, 90)

    def test_header_click_cycles_through_three_states(self) -> None:
        for name in ("a", "b", "c"):
            self.add(name)

        self.app._on_sort("id")          # 升序
        self.assertEqual([r.title for r in self.app.rows], ["a", "b", "c"])

        self.app._on_sort("id")          # 降序
        self.assertEqual([r.title for r in self.app.rows], ["c", "b", "a"])

        self.app._on_sort("id")          # 第三下：回到默认顺序
        self.assertIsNone(self.app.sort_col)
        self.assertEqual(len(self.app.rows), 3)

    def test_guide_mentions_three_state_sort(self) -> None:
        """指南里必须写清「点第三下恢复默认」。"""
        from jot_todo.gui import guide

        text = guide.plain_text()
        self.assertIn("第三次恢复默认", text)
        self.assertIn("星标", text)

    def test_level_chip_text_shows_tier(self) -> None:
        """胶囊上写的是「当前待办 · 今天」，不是「1 级」。"""
        chip = self.app.filter_chips["当前待办"]
        self.assertIn("今天", chip.text)
        self.assertNotIn("级", chip.text)

    def test_clicking_a_row_selects_it_and_enables_buttons(self) -> None:
        self.add("a")
        self.app.list.select("1")
        self.assertEqual(self.app.selected_id(), "1")
        self.assertTrue(self.app.buttons["done"].enabled)

    # ------------------------------------------------------------ 过滤与开关

    def test_filter_switches_between_open_and_all(self) -> None:
        self.add("a")
        self.app.on_star(1, "1")

        self.app.on_filter("仅有承诺")
        self.assertEqual(len(self.app.rows), 1)

        self.app.on_filter("未完成")
        self.assertEqual(len(self.app.rows), 1)

    def test_stats_toggle_hides_breach_column(self) -> None:
        self.add("a")
        self.assertTrue(self.app.list.show_breach)
        self.assertTrue(self.app.stats_chip.selected)

        self.app.on_toggle_stats()
        self.root.update()
        self.assertFalse(self.app.list.show_breach)
        self.assertFalse(self.app.stats_chip.selected)

        self.app.on_toggle_stats()
        self.root.update()
        self.assertTrue(self.app.list.show_breach)

    # ------------------------------------------------------------ 与命令行共用数据

    def test_done_through_service_refreshes_view(self) -> None:
        from jot_todo import service
        from jot_todo.store.session import Session

        self.add("a")
        self.app.on_star(1, "1")

        with Session.open(home=self.home, clock=self.clock) as session:
            service.done(session, "1")
        self.app.refresh()
        self.root.update()

        self.assertEqual(self.app.rows, [])  # 默认只看未完成

        self.app.on_filter("全部")
        self.assertEqual(self.app.rows[0].status, "已完成")

    def test_gui_reads_what_cli_wrote(self) -> None:
        """命令行写的数据，界面刷新后能看到（同一份 events.jsonl）。"""
        from jot_todo import service
        from jot_todo.store.session import Session

        with Session.open(home=self.home, clock=self.clock) as session:
            service.add(session, "命令行记的")
        self.app.refresh()
        self.root.update()
        self.assertEqual([r.title for r in self.app.rows], ["命令行记的"])


if __name__ == "__main__":
    unittest.main()
