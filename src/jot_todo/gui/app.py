"""图形界面层：Tkinter。

规矩：这一层**不算账、不判状态**，只做三件事——
把 `service.rows()` 的结果画成表格、把按钮点击变成 `service.*` 调用、把错误弹给用户。

所以界面和命令行看到的一定是同一份数据、同一套规则（DESIGN 第 7 节）。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk
from typing import Callable

from .. import service
from ..core.clock import SystemClock
from ..core.model import StarLevel
from ..store.session import Session
from ..text import fmt
from ..text.report import render as render_report

APP_TITLE = "JotTodo · 随手记"

#: 「重要程度」下拉
IMPORTANCE = [1, 2, 3, 4, 5]

#: ddl 输入框的下拉预设（也可以直接手打中文词条）
COMMON_DEADLINES = [
    "",
    "今天",
    "今天下午",
    "今天晚上",
    "明天",
    "明天上午",
    "后天",
    "本周五",
    "下周一",
    "3天后",
]

COLUMNS = [
    ("id", "ID", 44, "center"),
    ("title", "标题", 280, "w"),
    ("ddl", "ddl", 100, "center"),
    ("imp", "重要", 72, "center"),
    ("est", "预估", 56, "center"),
    ("status", "状态", 64, "center"),
    ("breach", "违约", 44, "center"),
    ("stars", "承诺", 130, "w"),
]


class JotApp:
    """主窗口。"""

    def __init__(self, root: tk.Tk, home=None, clock=None) -> None:
        self.root = root
        self.home = home
        self.clock = clock or SystemClock()
        self.status_var = tk.StringVar(value="")
        self.filter_var = tk.StringVar(value="未完成")
        self.stats_var = tk.BooleanVar(value=True)
        self.topmost_var = tk.BooleanVar(value=False)

        self._build_ui()
        self.refresh()

    # ------------------------------------------------------------ 界面搭建

    def _build_ui(self) -> None:
        self.root.title(APP_TITLE)
        # Tk 的字体按「点」算，会自动跟随系统缩放；而 geometry / 列宽按「像素」算，
        # 不会。两边不一致的后果就是字被放大、列宽没放大，内容全被挤出去。
        # 所以这里把像素常量统一乘一个缩放系数。
        self.scale = self.root.winfo_fpixels("1i") / 96.0

        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(int(1000 * self.scale), max(int(760 * self.scale), screen_w - 40))
        height = min(int(640 * self.scale), max(int(520 * self.scale), screen_h - 80))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(int(720 * self.scale), int(460 * self.scale))
        self.root.option_add("*Font", ("Microsoft YaHei UI", 10))

        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Treeview", rowheight=int(26 * self.scale))

        self._build_topbar()
        self._build_addbar()
        self._build_table()
        self._build_actions()
        self._build_statusbar()

    def _build_topbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 8, 10, 0))
        bar.pack(fill="x")

        ttk.Label(bar, text="JotTodo", font=("Microsoft YaHei UI", 15, "bold")).pack(side="left")
        ttk.Label(bar, text="  随手记一条，给它一个期限，到期算账").pack(side="left")

        ttk.Button(bar, text="周报", command=self.on_report).pack(side="right", padx=(6, 0))
        ttk.Checkbutton(
            bar,
            text="统计",
            variable=self.stats_var,
            command=self.on_toggle_stats,
        ).pack(side="right", padx=(6, 0))
        ttk.Checkbutton(
            bar,
            text="窗口置顶",
            variable=self.topmost_var,
            command=self.on_toggle_topmost,
        ).pack(side="right", padx=(6, 0))

        self.filter_box = ttk.Combobox(
            bar,
            textvariable=self.filter_var,
            values=["未完成", "仅有承诺", "全部"],
            width=9,
            state="readonly",
        )
        self.filter_box.pack(side="right", padx=(6, 0))
        self.filter_box.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        ttk.Label(bar, text="显示").pack(side="right")
    def _build_addbar(self) -> None:
        bar = ttk.LabelFrame(self.root, text=" 记一条 ", padding=(10, 6))
        bar.pack(fill="x", padx=10, pady=8)

        self.title_var = tk.StringVar()
        self.ddl_var = tk.StringVar()
        self.imp_var = tk.IntVar(value=3)
        self.est_var = tk.StringVar()

        # 先摆右边的固定控件，再让输入框吃掉剩下的宽度——
        # 反过来 pack 的话，输入框会把右边的 ddl / 重要 / 预估挤出窗口。
        ttk.Button(bar, text="记下", command=self.on_add).pack(side="right")

        ttk.Label(bar, text="分钟").pack(side="right", padx=(0, 8))
        est = ttk.Entry(bar, textvariable=self.est_var, width=6)
        est.pack(side="right", padx=(0, 4))
        est.bind("<Return>", lambda _e: self.on_add())
        ttk.Label(bar, text="预估").pack(side="right")

        ttk.Combobox(
            bar, textvariable=self.imp_var, values=IMPORTANCE, width=4, state="readonly"
        ).pack(side="right", padx=(0, 10))
        ttk.Label(bar, text="重要").pack(side="right")

        ddl_box = ttk.Combobox(
            bar, textvariable=self.ddl_var, values=COMMON_DEADLINES, width=11
        )
        ddl_box.pack(side="right", padx=(0, 10))
        ddl_box.bind("<Return>", lambda _e: self.on_add())
        ttk.Label(bar, text="ddl").pack(side="right")

        entry = ttk.Entry(bar, textvariable=self.title_var)
        entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        entry.bind("<Return>", lambda _e: self.on_add())
        self.title_entry = entry

    def _build_table(self) -> None:
        frame = ttk.Frame(self.root, padding=(10, 0))
        frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(
            frame,
            columns=[c[0] for c in COLUMNS],
            show="headings",
            selectmode="browse",
        )
        for key, title, width, anchor in COLUMNS:
            self.tree.heading(key, text=title, command=lambda k=key: self.sort_by(k))
            self.tree.column(
                key,
                width=int(width * self.scale),
                minwidth=int(width * self.scale * 0.7),
                anchor=anchor,
                stretch=(key == "title"),
            )

        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        self.tree.tag_configure("overdue", foreground="#c0392b")
        self.tree.tag_configure("done", foreground="#888888")
        self.tree.bind("<Double-1>", lambda _e: self.on_edit())
        self.tree.bind("<Delete>", lambda _e: self.on_remove())

    def _build_actions(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 8))
        bar.pack(fill="x")

        ttk.Label(bar, text="对选中的一条：").pack(side="left")

        ttk.Button(bar, text="今天", width=6, command=lambda: self.on_star(1)).pack(side="left", padx=2)
        ttk.Button(bar, text="这周", width=6, command=lambda: self.on_star(2)).pack(side="left", padx=2)
        ttk.Button(bar, text="自定义…", width=8, command=lambda: self.on_star(3)).pack(side="left", padx=2)

        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)

        ttk.Button(bar, text="打钩", width=6, command=self.on_done).pack(side="left", padx=2)
        ttk.Button(bar, text="取消打钩", width=8, command=self.on_undone).pack(side="left", padx=2)
        ttk.Button(bar, text="撤回承诺", width=9, command=self.on_unstar).pack(side="left", padx=2)

        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=6)

        ttk.Button(bar, text="编辑…", width=7, command=self.on_edit).pack(side="left", padx=2)
        ttk.Button(bar, text="删除…", width=7, command=self.on_remove).pack(side="left", padx=2)
        ttk.Button(bar, text="刷新", width=6, command=self.refresh).pack(side="right", padx=2)

    def _build_statusbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(10, 4, 10, 8))
        bar.pack(fill="x")
        ttk.Label(bar, textvariable=self.status_var, anchor="w").pack(side="left")

    # ------------------------------------------------------------ 数据

    def _open(self):
        return Session.open(home=self.home, clock=self.clock)

    def refresh(self) -> None:
        """重新读一遍数据并重画表格。"""
        try:
            with self._open() as session:
                settled = session.settle_due()
                mode = self.filter_var.get()
                rows = service.rows(
                    session,
                    include_done=(mode == "全部"),
                    only_starred=(mode == "仅有承诺"),
                )
                stats_on = session.stats_enabled
                now = session.now()
        except Exception as exc:  # noqa: BLE001 - 界面上不该因为读盘失败而崩
            messagebox.showerror(APP_TITLE, f"读取数据失败：{exc}")
            return

        self.stats_var.set(stats_on)
        self.tree.delete(*self.tree.get_children())
        for row in rows:
            task = row.task
            ddl = fmt.fmt_dt(task.ddl)
            if row.ddl_overdue:
                ddl += " !"
            tags = []
            if row.ddl_overdue:
                tags.append("overdue")
            if task.done_at:
                tags.append("done")
            self.tree.insert(
                "",
                "end",
                iid=task.task_id,
                values=(
                    task.task_id,
                    task.title,
                    ddl,
                    fmt.fmt_imp(task.imp),
                    f"{task.est_min}m" if task.est_min else "—",
                    row.status,
                    str(row.breaches) if row.breaches else "",
                    fmt.fmt_stars(row.stars, now),
                ),
                tags=tags,
            )

        # 统计关掉时整列隐藏，与命令行的行为一致（DESIGN 5.5）
        shown = [c[0] for c in COLUMNS if not (c[0] == "breach" and not stats_on)]
        self.tree["displaycolumns"] = shown

        message = f"{len(rows)} 条"
        if settled:
            message += f" · 刚结算了 {len(settled)} 条到期承诺"
        self.status_var.set(message)

    def selected_id(self) -> str | None:
        selection = self.tree.selection()
        return selection[0] if selection else None

    def _need_selection(self) -> str | None:
        task_id = self.selected_id()
        if task_id is None:
            messagebox.showinfo(APP_TITLE, "先在下面选一条")
        return task_id

    def _act(self, action: Callable[[Session], str]) -> None:
        """跑一个动作：开会话 → 调用 service → 落盘 → 刷新 → 报告结果。"""
        try:
            with self._open() as session:
                settled = session.settle_due()
                message = action(session)
                if settled:
                    message += f"（顺手结算了 {len(settled)} 条到期承诺）"
        except service.InputError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"操作失败：{exc}")
            return

        self.refresh()
        self.status_var.set(message)

    # ------------------------------------------------------------ 动作

    def on_add(self) -> None:
        title = self.title_var.get().strip()
        if not title:
            self.title_entry.focus_set()
            return
        est_text = self.est_var.get().strip()
        est = int(est_text) if est_text.isdigit() else None
        ddl = self.ddl_var.get().strip() or None

        def action(session: Session) -> str:
            outcome = service.add(session, title, ddl, self.imp_var.get(), est)
            text = f"已记下 #{outcome.task.task_id}「{outcome.task.title}」"
            if outcome.note:
                text += f"  ⚠ {outcome.note}"
            if outcome.ddl_passed:
                text += "  ⚠ ddl 已经过去了"
            return text

        self._act(action)
        self.title_var.set("")
        self.est_var.set("")
        self.title_entry.focus_set()

    def on_star(self, level: int) -> None:
        task_id = self._need_selection()
        if task_id is None:
            return
        window = None
        if level == 3:
            window = simpledialog.askstring(
                APP_TITLE,
                "什么时候之前做完？（例：4h / 明天下午 / 本周五上午）",
                parent=self.root,
            )
            if not window:
                return

        def action(session: Session) -> str:
            outcome = service.star(session, task_id, level, window)
            label = StarLevel(level).label
            text = (
                f"「{outcome.task.title}」承诺做到：{label}"
                f"（到期 {fmt.fmt_dt(outcome.star.expires_at)}）"
            )
            if outcome.superseded:
                text += "；同等级原有一条，已按改期处理"
            if outcome.note:
                text += f"  ⚠ {outcome.note}"
            return text

        self._act(action)

    def on_unstar(self) -> None:
        task_id = self._need_selection()
        if task_id is None:
            return
        if not messagebox.askyesno(APP_TITLE, "撤回这条的所有承诺？\n（不算违约，但会计入承诺数）"):
            return
        self._act(lambda s: f"已撤回 {len(service.unstar(s, task_id))} 条承诺")

    def on_done(self) -> None:
        task_id = self._need_selection()
        if task_id is None:
            return
        at = simpledialog.askstring(
            APP_TITLE,
            "完成时间（留空 = 现在；忘了打钩可填「今天上午」「12-01 20:00」）",
            parent=self.root,
        )
        if at is None:
            return
        spend = simpledialog.askstring(
            APP_TITLE, "实际用了多少分钟？（留空 = 不记）", parent=self.root
        )
        if spend is None:
            return

        def action(session: Session) -> str:
            outcome = service.done(
                session,
                task_id,
                at.strip() or None,
                int(spend) if spend.strip().isdigit() else None,
            )
            text = f"✓ 完成「{outcome.task.title}」"
            for change in outcome.changes:
                star = change.star
                tag = f"L{int(star.level)}「{star.level.label}」"
                if change.kind == "fulfilled":
                    text += f"；{tag}达成"
                elif change.kind == "backdated":
                    text += f"；{tag}补记时间在窗口内，已改判为达成"
                else:
                    text += f"；{tag}仍记违约"
            return text

        self._act(action)

    def on_undone(self) -> None:
        task_id = self._need_selection()
        if task_id is None:
            return

        def action(session: Session) -> str:
            task, _ = service.task_detail(session, task_id)
            changes = service.undone(session, task_id)
            text = f"已取消完成「{task.title}」"
            for change in changes:
                tag = f"L{int(change.star.level)}「{change.star.level.label}」"
                text += f"；{tag}" + ("恢复为有效" if change.kind == "restored" else "已过窗口，改判为违约")
            return text

        self._act(action)

    def on_edit(self) -> None:
        task_id = self._need_selection()
        if task_id is None:
            return
        try:
            with self._open() as session:
                task, _ = service.task_detail(session, task_id)
                title, ddl, imp, est = task.title, task.ddl, task.imp, task.est_min
        except service.InputError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        dialog = EditDialog(self.root, title, fmt.fmt_dt(ddl) if ddl else "", imp, est)
        self.root.wait_window(dialog.window)
        if not dialog.result:
            return
        new_title, new_ddl, new_imp, new_est = dialog.result

        def action(session: Session) -> str:
            service.edit(
                session,
                task_id,
                title=new_title or None,
                ddl=new_ddl or None,
                imp=new_imp,
                est=new_est,
            )
            return f"已保存 #{task_id}"

        self._act(action)

    def on_remove(self) -> None:
        task_id = self._need_selection()
        if task_id is None:
            return
        try:
            with self._open() as session:
                task = session.state.task(task_id)
                active = session.state.stars.active_for_task(task_id, session.now())
        except Exception:  # noqa: BLE001
            return

        note = ""
        if active:
            note = f"\n会连带撤回 {len(active)} 条承诺（记为「取消」，不算违约）。"
        if not messagebox.askyesno(APP_TITLE, f"删掉「{task.title}」？{note}"):
            return
        self._act(lambda s: f"已删除「{service.remove(s, task_id).task.title}」")

    def on_report(self) -> None:
        try:
            with self._open() as session:
                text = render_report(service.report(session, "week"), "week")
        except service.InputError as exc:
            messagebox.showinfo(APP_TITLE, str(exc))
            return
        TextViewer(self.root, "本周周报", text)

    def on_toggle_stats(self) -> None:
        enabled = self.stats_var.get()
        try:
            with self._open() as session:
                service.set_stats(session, enabled)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"设置失败：{exc}")
            return
        self.refresh()
        self.status_var.set(
            "统计已打开" if enabled else "统计已关闭（只关展示，记账照常）"
        )

    def on_toggle_topmost(self) -> None:
        self.root.attributes("-topmost", self.topmost_var.get())

    def sort_by(self, key: str) -> None:
        """点表头排序（只影响这一次显示，不改数据）。"""
        if key != "id":
            return  # 目前只按编号排序，其余交给 core 的风险排序
        items = list(self.tree.get_children())
        items.sort(key=lambda i: int(i) if i.isdigit() else 0)
        for index, item in enumerate(items):
            self.tree.move(item, "", index)

    # ------------------------------------------------------------ 兼容旧入口

    def run(self) -> None:
        self.root.mainloop()


class EditDialog:
    """编辑一条：标题 / ddl / 重要 / 预估。"""

    def __init__(self, parent, title: str, ddl: str, imp: int, est: int | None) -> None:
        self.result: tuple[str, str, int, int | None] | None = None
        self.window = tk.Toplevel(parent)
        self.window.title("编辑")
        self.window.transient(parent)
        self.window.grab_set()
        self.window.resizable(False, False)

        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)

        self.title_var = tk.StringVar(value=title)
        self.ddl_var = tk.StringVar(value=ddl)
        self.imp_var = tk.IntVar(value=imp)
        self.est_var = tk.StringVar(value=str(est) if est else "")

        rows = [
            ("标题", ttk.Entry(frame, textvariable=self.title_var, width=34)),
            ("ddl", ttk.Combobox(frame, textvariable=self.ddl_var, values=COMMON_DEADLINES, width=32)),
            ("重要", ttk.Combobox(frame, textvariable=self.imp_var, values=IMPORTANCE, width=6, state="readonly")),
            ("预估分钟", ttk.Entry(frame, textvariable=self.est_var, width=8)),
        ]
        for index, (label, widget) in enumerate(rows):
            ttk.Label(frame, text=label).grid(row=index, column=0, sticky="w", pady=4)
            widget.grid(row=index, column=1, sticky="w", pady=4)

        buttons = ttk.Frame(frame)
        buttons.grid(row=len(rows), column=0, columnspan=2, pady=(12, 0), sticky="e")
        ttk.Button(buttons, text="取消", command=self.window.destroy).pack(side="right")
        ttk.Button(buttons, text="保存", command=self._save).pack(side="right", padx=(0, 6))

        self.window.bind("<Return>", lambda _e: self._save())
        self.window.bind("<Escape>", lambda _e: self.window.destroy())

    def _save(self) -> None:
        est_text = self.est_var.get().strip()
        self.result = (
            self.title_var.get().strip(),
            self.ddl_var.get().strip(),
            int(self.imp_var.get()),
            int(est_text) if est_text.isdigit() else None,
        )
        self.window.destroy()


class TextViewer:
    """只读文本窗口（周报用）。"""

    def __init__(self, parent, title: str, text: str) -> None:
        self.window = tk.Toplevel(parent)
        self.window.title(title)
        self.window.geometry("560x560")
        self.window.transient(parent)

        frame = ttk.Frame(self.window, padding=10)
        frame.pack(fill="both", expand=True)

        body = tk.Text(frame, wrap="word", font=("Consolas", 10), height=30)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=body.yview)
        body.configure(yscrollcommand=scroll.set)
        body.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        body.insert("1.0", text)
        body.configure(state="disabled")

        ttk.Button(frame, text="关闭", command=self.window.destroy).pack(side="bottom", anchor="e", pady=(8, 0))


def _enable_dpi_awareness() -> None:
    """告诉 Windows 这个程序自己处理高 DPI。

    不声明的话，150% 缩放的屏幕上系统会把窗口按比例拉伸，字会发虚、
    布局还会被屏幕边缘裁掉——第一版就踩了这个坑。
    """
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
    except Exception:  # noqa: BLE001 - 非 Windows 或旧系统忽略即可
        pass


def main(home=None, clock=None) -> int:
    _enable_dpi_awareness()
    root = tk.Tk()
    JotApp(root, home=home, clock=clock)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
