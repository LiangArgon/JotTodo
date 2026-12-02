"""图形界面层：Tkinter。

规矩：这一层**不算账、不判状态**，只做三件事——
把 `service.rows()` 的结果画出来、把点击变成 `service.*` 调用、把错误弹给用户。

视觉上对齐 DeepSeek Harness 的界面语言：浅灰底、白色圆角卡片、品牌蓝主按钮、
克制的灰阶文字（色值与圆角取自它的设计令牌，见 `theme.py`）。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timedelta
from tkinter import messagebox, simpledialog, ttk
from typing import Callable

from .. import service
from ..core.clock import SystemClock
from ..core.model import StarLevel
from ..store.session import Session
from ..text import fmt
from ..text.report import render as render_report
from . import theme
from .picker import TimePicker, iso_minute
from .popup import DetailPopup, RoundedMenu, RoundedPopup
from .theme import Chip, Card, RoundButton, SplitChip
from .widgets import TaskList

APP_TITLE = "JotTodo · 随手记"

IMPORTANCE = [1, 2, 3, 4, 5]

COMMON_DEADLINES = [
    "",
    "今天上午",
    "今天下午",
    "今天晚上",
    "明天",
    "明天上午",
    "本周五",
    "下周一",
    "3天后",
    "自定义…",
]


COLUMNS: list[tuple[str, str, int, str]] = [
    ("id", "ID", 40, "center"),
    ("title", "标题", 220, "w"),
    ("ddl", "ddl", 116, "center"),
    ("imp", "重要", 84, "center"),
    ("est", "预估", 56, "center"),
    ("status", "状态", 64, "center"),
    ("breach", "违约", 46, "center"),
    ("stars", "承诺", 184, "w"),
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

        self.rows: list[service.Row] = []
        self.sort_col: str | None = None
        self.sort_desc = False
        self.stats_on = True
        self.search_var = tk.StringVar()

        self._build_ui()
        self._load_phrases()
        self.refresh()

    # ------------------------------------------------------------ 界面搭建

    def _build_ui(self) -> None:
        self.root.title(APP_TITLE)
        # Tk 的字体按「点」算，会自动跟随系统缩放；geometry / 列宽按「像素」算不会。
        # 两边不一致的后果是字被放大、列宽没放大，内容全被挤出去。
        self.scale = self.root.winfo_fpixels("1i") / 96.0
        s = self.scale

        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(int(1020 * s), max(int(780 * s), screen_w - 40))
        height = min(int(660 * s), max(int(540 * s), screen_h - 80))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(int(760 * s), int(520 * s))
        self.root.configure(bg=theme.PAGE_BG)

        self._build_header()
        self._build_add_card()
        self._build_list_card()
        self._build_actions()
        self._build_status()

    def _build_header(self) -> None:
        s = self.scale
        bar = tk.Frame(self.root, bg=theme.PAGE_BG)
        bar.pack(fill="x", padx=int(18 * s), pady=(int(14 * s), int(6 * s)))

        left = tk.Frame(bar, bg=theme.PAGE_BG)
        left.pack(side="left")
        tk.Label(
            left, text="JotTodo", bg=theme.PAGE_BG, fg=theme.TEXT,
            font=theme.font(17, "bold"),
        ).pack(side="left")
        # 这句是轮换的「语录」，点一下换一条；内容来自数据目录里的 phrases.txt
        self.phrase_var = tk.StringVar(value="随手记一条")
        self.phrase_label = tk.Label(
            left, textvariable=self.phrase_var, bg=theme.PAGE_BG,
            fg=theme.MUTED, font=theme.font(9), cursor="hand2",
        )
        self.phrase_label.pack(side="left", padx=(int(8 * s), 0), pady=(int(4 * s), 0))
        self.phrase_label.bind("<Button-1>", lambda _e: self._next_phrase())

        self.guide_chip = Chip(
            left, "📖 指南", self._show_guide, scale=s, height=24, pad_x=8,
            bg=theme.PAGE_BG,
        )
        self.guide_chip.pack(side="left", padx=(int(10 * s), 0), pady=(int(2 * s), 0))

        right = tk.Frame(bar, bg=theme.PAGE_BG)
        right.pack(side="right")

        self.report_btn = RoundButton(
            right, "周报", self.on_report, kind="ghost", scale=s,
            height=30, pad_x=14, bg=theme.PAGE_BG,
        )
        self.report_btn.pack(side="right", padx=(int(8 * s), 0))

        self.topmost_chip = Chip(
            right, "置顶", self.on_toggle_topmost, scale=s, height=30,
            pad_x=12, bg=theme.PAGE_BG,
        )
        self.topmost_chip.pack(side="right", padx=(int(6 * s), 0))

        self.stats_chip = Chip(
            right, "统计", self.on_toggle_stats, scale=s, height=30,
            pad_x=12, bg=theme.PAGE_BG, selected=True,
        )
        self.stats_chip.pack(side="right", padx=(int(6 * s), 0))

        filters = tk.Frame(right, bg=theme.PAGE_BG)
        filters.pack(side="right", padx=(0, int(10 * s)))
        self.filter_chips: dict[str, tk.Widget] = {}
        self.star_level: int | None = 1  # None = 全部档位
        for name in ("未完成", "当前待办", "全部"):
            if name == "当前待办":
                # 文字点一下切到这个模式，右边小箭头单独弹档位菜单
                chip: tk.Widget = SplitChip(
                    filters, "当前待办 · 今天", lambda: self.on_filter("当前待办"),
                    self._show_level_menu, scale=s, height=30, pad_x=12,
                    bg=theme.PAGE_BG,
                )
            else:
                chip = Chip(
                    filters, name, lambda n=name: self.on_filter(n), scale=s,
                    height=30, pad_x=12, selected=(name == "未完成"), bg=theme.PAGE_BG,
                )
            chip.pack(side="left", padx=(0, int(4 * s)))
            self.filter_chips[name] = chip

    def _build_add_card(self) -> None:
        s = self.scale
        self.add_card = Card(self.root, scale=s, pad=int(10 * s), radius=theme.RADIUS_MD)
        self.add_card.pack(fill="x", padx=int(18 * s), pady=(int(4 * s), int(10 * s)))
        body = self.add_card.body
        body.configure(bg=theme.CARD_BG)

        self.title_var = tk.StringVar()
        self.ddl_var = tk.StringVar()
        self.imp_var = tk.IntVar(value=3)
        self.est_var = tk.StringVar()

        inner = tk.Frame(body, bg=theme.CARD_BG)
        inner.pack(fill="x")
        inner.columnconfigure(0, weight=1)

        self.title_entry = tk.Entry(
            inner, textvariable=self.title_var, relief="flat",
            bg="#F4F5F9", fg=theme.TEXT, insertbackground=theme.TEXT,
            font=theme.font(11), highlightthickness=1,
            highlightbackground="#EDEFF5", highlightcolor=theme.ACCENT,
        )
        self.title_entry.grid(row=0, column=0, sticky="ew", ipady=int(6 * s), padx=(0, int(10 * s)))
        self.title_entry.bind("<Return>", lambda _e: self.on_add())

        def label(parent, text):
            return tk.Label(parent, text=text, bg=theme.CARD_BG, fg=theme.MUTED, font=theme.font(9))

        def combo(parent, var, values, width, readonly=False):
            box = ttk.Combobox(
                parent, textvariable=var, values=values, width=width,
                state="readonly" if readonly else "normal", font=theme.font(10),
            )
            box.bind("<Return>", lambda _e: self.on_add())
            return box

        label(inner, "ddl").grid(row=0, column=1, padx=(0, int(4 * s)))
        self.ddl_box = combo(inner, self.ddl_var, COMMON_DEADLINES, 10)
        self.ddl_box.grid(row=0, column=2, padx=(0, int(10 * s)))
        self.ddl_box.bind("<<ComboboxSelected>>", self._on_ddl_picked)

        label(inner, "重要").grid(row=0, column=3, padx=(0, int(4 * s)))
        combo(inner, self.imp_var, IMPORTANCE, 3, readonly=True).grid(
            row=0, column=4, padx=(0, int(10 * s))
        )

        label(inner, "预估").grid(row=0, column=5, padx=(0, int(4 * s)))
        est = tk.Entry(
            inner, textvariable=self.est_var, relief="flat", width=5,
            bg="#F4F5F9", fg=theme.TEXT, insertbackground=theme.TEXT,
            font=theme.font(10), highlightthickness=1,
            highlightbackground="#EDEFF5", highlightcolor=theme.ACCENT,
        )
        est.grid(row=0, column=6, ipady=int(5 * s))
        est.bind("<Return>", lambda _e: self.on_add())
        label(inner, "小时").grid(row=0, column=7, padx=(int(4 * s), int(10 * s)))

        self.add_btn = RoundButton(
            inner, "记下", self.on_add, kind="primary", scale=s,
            height=32, pad_x=18, bg=theme.CARD_BG,
        )
        self.add_btn.grid(row=0, column=8)

    def _build_list_card(self) -> None:
        s = self.scale
        self.list_card = Card(
            self.root, scale=s, pad=int(6 * s), radius=theme.RADIUS_MD, autosize=False
        )
        self.list_card.pack(fill="both", expand=True, padx=int(18 * s))
        self.list_card.body.configure(bg=theme.CARD_BG)

        holder = tk.Frame(self.list_card.body, bg=theme.CARD_BG)
        holder.pack(fill="both", expand=True)

        self.list = TaskList(
            holder,
            scale=s,
            columns=COLUMNS,
            on_select=self._on_row_selected,
            on_menu=self._show_menu,
            on_detail=self._show_detail,
            on_activate=lambda task_id: self.on_edit(task_id),
            on_sort=self._on_sort,
        )
        self.scroll = ttk.Scrollbar(holder, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=self.scroll.set)
        self.list.pack(side="left", fill="both", expand=True)
        self.scroll.pack(side="right", fill="y")

        self.list.bind("<Delete>", lambda _e: self.on_remove())

    def _build_actions(self) -> None:
        s = self.scale
        self.action_card = Card(self.root, scale=s, pad=int(8 * s), radius=theme.RADIUS_MD)
        self.action_card.pack(fill="x", padx=int(18 * s), pady=(int(10 * s), int(6 * s)))
        bar = self.action_card.body
        bar.configure(bg=theme.CARD_BG)

        tk.Label(
            bar, text="将这条星标为", bg=theme.CARD_BG, fg=theme.MUTED, font=theme.font(9)
        ).pack(side="left", padx=(0, int(8 * s)))

        self.buttons: dict[str, RoundButton] = {}

        def add(key: str, text: str, command: Callable[[], None], kind="secondary") -> None:
            btn = RoundButton(
                bar, text, command, kind=kind, scale=s, height=30, pad_x=10,
                bg=theme.CARD_BG,
            )
            btn.pack(side="left", padx=(0, int(5 * s)))
            self.buttons[key] = btn

        add("l1", "今天", lambda: self.on_star(1))
        add("l2", "这周", lambda: self.on_star(2))
        add("l3", "自定义", lambda: self.on_star(3))
        tk.Frame(bar, bg=theme.BORDER_SOFT, width=1).pack(
            side="left", fill="y", padx=int(5 * s), pady=int(2 * s)
        )
        add("done", "打钩", self.on_done)
        add("undone", "取消", self.on_undone)
        add("unstar", "撤回", self.on_unstar)
        tk.Frame(bar, bg=theme.BORDER_SOFT, width=1).pack(
            side="left", fill="y", padx=int(5 * s), pady=int(2 * s)
        )
        add("edit", "编辑", self.on_edit)
        add("rm", "删除", self.on_remove)

        self.refresh_btn = RoundButton(
            bar, "刷新", self.refresh, kind="ghost", scale=s, height=30, pad_x=10,
            bg=theme.CARD_BG,
        )
        self.refresh_btn.pack(side="right")

    def _build_status(self) -> None:
        s = self.scale
        bar = tk.Frame(self.root, bg=theme.PAGE_BG)
        bar.pack(fill="x", padx=int(20 * s), pady=(0, int(10 * s)))
        tk.Label(
            bar, textvariable=self.status_var, bg=theme.PAGE_BG, fg=theme.MUTED,
            font=theme.font(9), anchor="w",
        ).pack(side="left")
        self.path_label = tk.Label(
            bar, text="", bg=theme.PAGE_BG, fg=theme.FAINT, font=theme.font(9), anchor="e"
        )
        self.path_label.pack(side="right")

    # ------------------------------------------------------------ 数据

    def _open(self):
        return Session.open(home=self.home, clock=self.clock)

    def refresh(self) -> None:
        try:
            with self._open() as session:
                settled = session.settle_due()
                mode = self.filter_var.get()
                rows = service.rows(
                    session,
                    include_done=(mode == "全部"),
                    only_starred=(mode == "当前待办"),
                )
                if mode == "当前待办" and self.star_level is not None:
                    rows = [
                        r for r in rows
                        if any(int(st.level) == self.star_level for st in r.stars)
                    ]
                stats_on = session.stats_enabled
                now = session.now()
                home = session.store.home
        except Exception as exc:  # noqa: BLE001 - 界面上不该因为读盘失败而崩
            messagebox.showerror(APP_TITLE, f"读取数据失败：{exc}")
            return

        rows = self._sort_rows(rows)
        self.rows = rows
        self.stats_on = stats_on
        # 内容装得下就把滚动条收起来，别让人以为还能滑
        if self.list.needs_scroll():
            self.scroll.pack(side="right", fill="y")
        else:
            self.scroll.pack_forget()
        self.stats_chip.set_selected(stats_on)
        self._last_now = now
        self.list.set_rows(
            rows, now, show_breach=stats_on,
            sort_col=self.sort_col, sort_desc=self.sort_desc,
        )
        self.path_label.configure(text=f"数据目录 {home}")

        message = f"{len(rows)} 条"
        if settled:
            message += f" · 刚结算了 {len(settled)} 条到期承诺"
        self.status_var.set(message)
        self._update_actions()

    def _load_phrases(self) -> None:
        """语录池随数据变：未完成的待办、剩余承诺数、今日完成数都在里面。"""
        try:
            with self._open() as session:
                self.pool = service.phrase_pool(session)
        except Exception:  # noqa: BLE001 - 读不到就用默认
            self.pool = [service.Phrase(text=p) for p in service.DEFAULT_PHRASES]
        self._next_phrase()

    def _next_phrase(self) -> None:
        import random

        pool = [p for p in getattr(self, "pool", []) if p.text != self.phrase_var.get()]
        if not pool:
            pool = [service.Phrase(text=p) for p in service.DEFAULT_PHRASES]
        picked = random.choices(pool, weights=[max(p.weight, 0.01) for p in pool], k=1)[0]
        self.phrase_var.set(picked.text)

    def _show_guide(self) -> None:
        """指南正文在 gui/guide.py，改那里就行，不用碰界面代码。"""
        from . import guide as guide_text

        s = self.scale
        pop = RoundedPopup(self.root, scale=s, pad=int(16 * s))
        body = pop.body
        body.configure(bg=theme.CARD_BG)

        tk.Label(
            body, text=guide_text.TITLE, bg=theme.CARD_BG, fg=theme.TEXT,
            font=theme.font(13, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, int(8 * s)))

        holder = tk.Frame(body, bg=theme.CARD_BG)
        holder.pack(fill="both", expand=True)

        # 行数按屏幕高度算，别让指南长到屏幕外面去
        line_h = max(1, tkfont.Font(font=theme.font(9)).metrics("linespace"))
        max_lines = max(8, int(self.root.winfo_screenheight() * 0.6 / line_h))
        view = tk.Text(
            holder, wrap="char", width=62, height=min(26, max_lines),
            bg=theme.CARD_BG, fg=theme.TEXT, relief="flat", bd=0,
            font=theme.font(9), padx=int(4 * s), pady=int(2 * s),
            insertbackground=theme.TEXT, highlightthickness=0,
        )
        scroll = ttk.Scrollbar(holder, orient="vertical", command=view.yview)
        view.configure(yscrollcommand=scroll.set)
        view.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        view.tag_configure(
            "h", font=theme.font(10, "bold"), foreground=theme.ACCENT,
            spacing1=int(10 * s), spacing3=int(2 * s),
        )
        view.tag_configure(
            "b", font=theme.font(9), foreground=theme.TEXT,
            lmargin1=int(10 * s), lmargin2=int(24 * s), spacing3=int(3 * s),
        )
        for name, lines in guide_text.SECTIONS:
            view.insert("end", name + "\n", "h")
            for line in lines:
                # 用不换行空格把「·」和正文粘在一起，否则偶尔会单独占一行
                view.insert("end", "·\u00a0" + line + "\n", "b")
        view.configure(state="disabled")
        view.yview_moveto(0)

        chip = self.guide_chip
        pop.popup(chip.winfo_rootx(), chip.winfo_rooty() + chip.winfo_height() + 4)
    def _on_sort(self, column: str) -> None:
        """点表头：第一次升序，再点同列翻转。"""
        if self.sort_col != column:
            self.sort_col = column
            self.sort_desc = False
        elif not self.sort_desc:
            self.sort_desc = True
        else:
            self.sort_col = None  # 第三下：回到默认顺序
            self.sort_desc = False
        self.refresh()

    def _sort_rows(self, rows: list[service.Row]) -> list[service.Row]:
        if self.sort_col is None:
            return rows  # 默认：有承诺的在前、到期近的在前（service.rows 已经排好）
        column = self.sort_col

        def key(row: service.Row):
            task = row.task
            if column == "id":
                return int(task.task_id) if task.task_id.isdigit() else 0
            if column == "title":
                return task.title
            if column == "ddl":
                return task.ddl.timestamp() if task.ddl else float("inf")
            if column == "imp":
                return task.imp
            if column == "est":
                return task.est_min or 0
            if column == "status":
                return row.status
            if column == "breach":
                return row.breaches
            if column == "stars":
                return min(
                    (star.expires_at.timestamp() for star in row.stars),
                    default=float("inf"),
                )
            return 0

        return sorted(rows, key=key, reverse=self.sort_desc)

    def _on_row_selected(self, task_id: str | None) -> None:
        self._update_actions()

    def _update_actions(self) -> None:
        has_selection = self.selected_id() is not None
        for key, btn in self.buttons.items():
            btn.set_enabled(has_selection)

    def selected_id(self) -> str | None:
        return self.list.selected

    def _need_selection(self) -> str | None:
        task_id = self.selected_id()
        if task_id is None:
            self.status_var.set("先在列表里点一条")
        return task_id

    def _act(self, action: Callable[[Session], str]) -> None:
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

    # ------------------------------------------------------------ 右键菜单

    def _show_menu(self, task_id: str, x_root: int, y_root: int) -> None:
        """右键：圆角分组菜单。"""
        def star(level: int):
            return lambda: self.on_star(level, task_id)

        items = [
            ("section", "星标"),
            ("item", "今天做完", star(1)),
            ("item", "这周做完", star(2)),
            ("item", "自定义期限…", star(3)),
            ("sep",),
            ("item", "打钩…", lambda: self.on_done(task_id)),
            ("item", "取消打钩", lambda: self.on_undone(task_id)),
            ("item", "撤回承诺", lambda: self.on_unstar(task_id)),
            ("sep",),
            ("item", "编辑…", lambda: self.on_edit(task_id)),
            ("item", "删除…", lambda: self.on_remove(task_id)),
        ]
        menu = RoundedMenu(self.root, scale=self.scale, items=items)
        menu.popup(x_root, y_root)

    def _show_detail(self, task_id: str, x_root: int, y_root: int) -> None:
        """「⋯」：这条的详情面板——基础信息、全部承诺记录、以及全部操作。"""
        try:
            with self._open() as session:
                task, stars = service.task_detail(session, task_id)
                now = session.now()
        except (service.InputError, KeyError):
            return

        popup = DetailPopup(
            self.root,
            scale=self.scale,
            app=self,
            task=task,
            stars=stars,
            now=now,
            on_action=lambda action: self._detail_action(task_id, action),
        )
        popup.popup(x_root, y_root)

    def _detail_action(self, task_id: str, action: str) -> None:
        if action == "star1":
            self.on_star(1, task_id)
        elif action == "star2":
            self.on_star(2, task_id)
        elif action == "star3":
            self.on_star(3, task_id)
        elif action == "done":
            self.on_done(task_id)
        elif action == "undone":
            self.on_undone(task_id)
        elif action == "unstar":
            self.on_unstar(task_id)
        elif action == "edit":
            self.on_edit(task_id)
        elif action == "remove":
            self.on_remove(task_id)

    def on_filter(self, name: str) -> None:
        self.filter_var.set(name)
        for key, chip in self.filter_chips.items():
            chip.set_selected(key == name)
        self.refresh()

    def _show_level_menu(self) -> None:
        """「当前待办 ▾」里选只看哪一档承诺。"""
        from ..core.model import StarLevel

        def pick(level: int | None):
            def apply() -> None:
                self.star_level = level
                chip = self.filter_chips["当前待办"]
                label = "全部" if level is None else StarLevel(level).label
                chip.set_text(f"当前待办 · {label}")  # type: ignore[attr-defined]
                if self.filter_var.get() != "当前待办":
                    self.on_filter("当前待办")
                else:
                    self.refresh()
            return apply

        items = [("section", "只看哪一档承诺")]
        for level in (1, 2, 3):
            items.append(("item", StarLevel(level).label, pick(level)))
        items.append(("sep",))
        items.append(("item", "全部档位", pick(None)))

        chip = self.filter_chips["当前待办"]
        menu = RoundedMenu(self.root, scale=self.scale, items=items)
        menu.popup(
            chip.winfo_rootx(), chip.winfo_rooty() + chip.winfo_height() + 4
        )

    # ------------------------------------------------------------ 时间选择

    def _on_ddl_picked(self, _event=None) -> None:
        """输入框的 ddl 下拉里选了「自定义…」→ 打开时间选择器。"""
        if self.ddl_var.get() != "自定义…":
            return
        picked = TimePicker.ask(
            self.root, scale=self.scale,
            initial=datetime.now() + timedelta(days=1), title="截止时间",
        )
        self.ddl_var.set(iso_minute(picked) if picked else "")

    def _ask_time(self, title: str, initial: datetime) -> str | None:
        picked = TimePicker.ask(
            self.root, scale=self.scale, initial=initial, title=title
        )
        return iso_minute(picked) if picked else None

    def _ask_done_at(self) -> tuple[bool, str | None]:
        """问「什么时候完成的」：现在，还是选一个过去的时刻（补记）。"""
        choice: dict[str, object] = {"ok": False, "value": None}
        menu_ref: dict[str, object] = {}

        def now_choice() -> None:
            choice["ok"] = True
            choice["value"] = None

        def pick_choice() -> None:
            picked = TimePicker.ask(
                self.root, scale=self.scale,
                initial=datetime.now().replace(hour=12, minute=0, second=0, microsecond=0),
                title="完成时间（补记）",
            )
            if picked is not None:
                choice["ok"] = True
                choice["value"] = iso_minute(picked)

        menu = RoundedMenu(
            self.root, scale=self.scale,
            items=[
                ("section", "完成时间"),
                ("item", "现在", now_choice),
                ("item", "选择时间…（补记）", pick_choice),
            ],
        )
        menu_ref["m"] = menu
        menu.popup(self.root.winfo_rootx() + int(240 * self.scale),
                   self.root.winfo_rooty() + int(260 * self.scale))
        self.root.wait_window(menu)
        return bool(choice["ok"]), choice["value"]  # type: ignore[return-value]

    # ------------------------------------------------------------ 动作

    def on_add(self) -> None:
        title = self.title_var.get().strip()
        if not title:
            self.title_entry.focus_set()
            return
        est_text = self.est_var.get().strip().replace("h", "").replace("小时", "")
        est_min: int | None = None
        if est_text:
            try:
                est_min = int(round(float(est_text) * 60))
            except ValueError:
                est_min = None
        ddl = self.ddl_var.get().strip() or None

        def action(session: Session) -> str:
            outcome = service.add(session, title, ddl, self.imp_var.get(), est_min)
            self.pool = service.phrase_pool(session)  # 新待办会变成一句语录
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

    def on_star(self, level: int, task_id: str | None = None) -> None:
        task_id = task_id or self._need_selection()
        if task_id is None:
            return
        window = None
        if level == 3:
            window = self._ask_time(
                "什么时候之前做完？", datetime.now() + timedelta(hours=2)
            )
            if window is None:
                return

        def action(session: Session) -> str:
            outcome = service.star(session, task_id, level, window)
            text = (
                f"「{outcome.task.title}」承诺：{StarLevel(level).label}"
                f"（到期 {fmt.fmt_dt(outcome.star.expires_at)}）"
            )
            if outcome.superseded:
                text += "；同等级原有一条，已按改期处理"
            if outcome.note:
                text += f"  ⚠ {outcome.note}"
            return text

        self._act(action)

    def on_unstar(self, task_id: str | None = None) -> None:
        task_id = task_id or self._need_selection()
        if task_id is None:
            return
        if not messagebox.askyesno(APP_TITLE, "撤回这条的所有承诺？\n（不算违约，但会计入承诺数）"):
            return
        self._act(lambda s: f"已撤回 {len(service.unstar(s, task_id))} 条承诺")

    def on_done(self, task_id: str | None = None) -> None:
        task_id = task_id or self._need_selection()
        if task_id is None:
            return
        ok, at = self._ask_done_at()
        if not ok:
            return
        spend = simpledialog.askstring(
            APP_TITLE, "实际用了多少分钟？（留空 = 不记）", parent=self.root
        )
        if spend is None:
            return

        def action(session: Session) -> str:
            outcome = service.done(
                session, task_id, at,
                int(spend) if spend.strip().isdigit() else None,
            )
            text = f"✓ 完成「{outcome.task.title}」"
            for change in outcome.changes:
                tag = f"L{int(change.star.level)}「{change.star.level.label}」"
                if change.kind == "fulfilled":
                    text += f"；{tag}达成"
                elif change.kind == "backdated":
                    text += f"；{tag}补记时间在窗口内，已改判为达成"
                else:
                    text += f"；{tag}仍记违约"
            return text

        self._act(action)

    def on_undone(self, task_id: str | None = None) -> None:
        task_id = task_id or self._need_selection()
        if task_id is None:
            return

        def action(session: Session) -> str:
            task, _ = service.task_detail(session, task_id)
            changes = service.undone(session, task_id)
            text = f"已取消完成「{task.title}」"
            for change in changes:
                tag = f"L{int(change.star.level)}「{change.star.level.label}」"
                text += f"；{tag}" + (
                    "恢复为有效" if change.kind == "restored" else "已过窗口，改判为违约"
                )
            return text

        self._act(action)

    def on_edit(self, task_id: str | None = None) -> None:
        task_id = task_id or self._need_selection()
        if task_id is None:
            return
        try:
            with self._open() as session:
                task, _ = service.task_detail(session, task_id)
                title, ddl, imp, est = task.title, task.ddl, task.imp, task.est_min
        except service.InputError as exc:
            messagebox.showerror(APP_TITLE, str(exc))
            return

        dialog = EditDialog(
            self.root, title, fmt.fmt_dt(ddl) if ddl else "", imp, est,
            scale=self.scale,
        )
        self.root.wait_window(dialog.window)
        if not dialog.result:
            return
        new_title, new_ddl, new_imp, new_est = dialog.result

        def action(session: Session) -> str:
            service.edit(
                session, task_id, title=new_title or None,
                ddl=new_ddl or None, imp=new_imp, est=new_est,
            )
            return f"已保存 #{task_id}"

        self._act(action)

    def on_remove(self, task_id: str | None = None) -> None:
        task_id = task_id or self._need_selection()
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
        TextViewer(self.root, "本周周报", text, scale=self.scale)

    def on_toggle_stats(self) -> None:
        enabled = not self.stats_on
        try:
            with self._open() as session:
                service.set_stats(session, enabled)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_TITLE, f"设置失败：{exc}")
            return
        self.refresh()
        self.status_var.set("统计已打开" if enabled else "统计已关闭（只关展示，记账照常）")

    def on_toggle_topmost(self) -> None:
        state = not self.topmost_var.get()
        self.topmost_var.set(state)
        self.topmost_chip.set_selected(state)
        self.root.attributes("-topmost", state)
        self.status_var.set("窗口已置顶" if state else "取消置顶")


class EditDialog:
    """编辑一条：标题 / ddl / 重要 / 预估。"""

    def __init__(self, parent, title: str, ddl: str, imp: int, est: int | None,
                 scale: float = 1.0) -> None:
        self.result: tuple[str, str, int, int | None] | None = None
        s = scale
        self._scale = scale
        self.window = tk.Toplevel(parent)
        self.window.title("编辑")
        self.window.configure(bg=theme.PAGE_BG)
        self.window.transient(parent)
        self.window.grab_set()
        self.window.resizable(False, False)

        card = Card(self.window, scale=s, pad=int(12 * s))
        card.pack(fill="both", expand=True, padx=int(8 * s), pady=int(8 * s))
        frame = card.body
        frame.configure(bg=theme.CARD_BG)

        self.title_var = tk.StringVar(value=title)
        self.ddl_var = tk.StringVar(value=ddl)
        self.imp_var = tk.IntVar(value=imp)
        self.est_var = tk.StringVar(value=f"{est / 60:.2f}".rstrip("0").rstrip(".") if est else "")

        # ddl 不再手打，统一用时间选择器
        ddl_row = tk.Frame(frame, bg=theme.CARD_BG)
        tk.Entry(
            ddl_row, textvariable=self.ddl_var, width=18, relief="flat",
            bg="#F4F5F9", fg=theme.TEXT, font=theme.font(10),
            state="readonly", readonlybackground="#F4F5F9",
        ).pack(side="left", ipady=int(3 * s))
        RoundButton(
            ddl_row, "选择…", self._pick_ddl, kind="secondary",
            scale=s, height=26, pad_x=10, bg=theme.CARD_BG,
        ).pack(side="left", padx=(int(6 * s), 0))

        rows = [
            ("标题", tk.Entry(frame, textvariable=self.title_var, width=32, relief="flat",
                             bg="#F4F5F9", fg=theme.TEXT, font=theme.font(10))),
            ("ddl", ddl_row),
            ("重要", ttk.Combobox(frame, textvariable=self.imp_var, values=IMPORTANCE,
                                 width=4, state="readonly")),
            ("预估(小时)", tk.Entry(frame, textvariable=self.est_var, width=8, relief="flat",
                                bg="#F4F5F9", fg=theme.TEXT, font=theme.font(10))),
        ]
        for index, (text, widget) in enumerate(rows):
            tk.Label(
                frame, text=text, bg=theme.CARD_BG, fg=theme.MUTED, font=theme.font(9)
            ).grid(row=index, column=0, sticky="w", pady=int(5 * s), padx=(0, int(8 * s)))
            widget.grid(row=index, column=1, sticky="ew", pady=int(5 * s), ipady=int(3 * s))

        buttons = tk.Frame(frame, bg=theme.CARD_BG)
        buttons.grid(row=len(rows), column=0, columnspan=2, pady=(int(10 * s), 0), sticky="e")
        RoundButton(buttons, "取消", self.window.destroy, kind="secondary",
                    scale=s, height=30, bg=theme.CARD_BG).pack(side="right")
        RoundButton(buttons, "保存", self._save, kind="primary",
                    scale=s, height=30, bg=theme.CARD_BG).pack(
            side="right", padx=(0, int(6 * s))
        )

        self.window.bind("<Return>", lambda _e: self._save())
        self.window.bind("<Escape>", lambda _e: self.window.destroy())

    def _pick_ddl(self) -> None:
        try:
            initial = datetime.strptime(self.ddl_var.get().strip(), "%m-%d %H:%M")
            initial = initial.replace(year=datetime.now().year)
        except ValueError:
            initial = datetime.now() + timedelta(days=1)
        picked = TimePicker.ask(
            self.window, scale=self._scale, initial=initial, title="截止时间"
        )
        if picked is not None:
            self.ddl_var.set(picked.strftime("%m-%d %H:%M"))

    def _save(self) -> None:
        est_text = self.est_var.get().strip().replace("h", "").replace("小时", "")
        est_min = None
        if est_text:
            try:
                est_min = int(round(float(est_text) * 60))
            except ValueError:
                est_min = None
        self.result = (
            self.title_var.get().strip(),
            self.ddl_var.get().strip(),
            int(self.imp_var.get()),
            est_min,
        )
        self.window.destroy()


class TextViewer:
    """只读文本窗口（周报用）。"""

    def __init__(self, parent, title: str, text: str, scale: float = 1.0) -> None:
        s = scale
        self.window = tk.Toplevel(parent)
        self.window.title(title)
        self.window.geometry(f"{int(560 * s)}x{int(560 * s)}")
        self.window.configure(bg=theme.PAGE_BG)
        self.window.transient(parent)

        card = Card(self.window, scale=s, pad=int(14 * s))
        card.pack(fill="both", expand=True, padx=int(8 * s), pady=int(8 * s))
        frame = card.body
        frame.configure(bg=theme.CARD_BG)

        body = tk.Text(
            frame, wrap="word", font=theme.font(9, family=theme.FAMILY),
            bg=theme.CARD_BG, fg=theme.TEXT, relief="flat",
            insertbackground=theme.TEXT, padx=int(6 * s), pady=int(4 * s),
        )
        scroll = ttk.Scrollbar(frame, orient="vertical", command=body.yview)
        body.configure(yscrollcommand=scroll.set)
        body.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        body.insert("1.0", text)
        body.configure(state="disabled")


def _enable_dpi_awareness() -> None:
    """告诉 Windows 这个程序自己处理高 DPI。

    不声明的话，150% 缩放的屏幕上系统会把窗口按比例拉伸，字会发虚、
    布局还会被屏幕边缘裁掉。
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
