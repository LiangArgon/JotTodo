"""圆角弹层：右键菜单与「⋯」详情面板。

`tk.Menu` 是 Windows 原生菜单，改不了外观（直角、灰边框）。所以这里用无边框
Toplevel + Canvas 圆角底 自己画一个，风格与主窗口一致。

两个类：
- `RoundedMenu`：分组菜单（小节标题 + 可点条目 + 分隔线）；
- `DetailPopup`：一条待办的详情面板——基础信息、全部承诺记录、以及操作按钮。
"""

from __future__ import annotations

import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from typing import Callable

from ..text import fmt
from . import theme
from .theme import RoundButton, round_rect

Item = tuple  # ("section", text) | ("item", text, cb) | ("sep",)


class RoundedPopup(tk.Toplevel):
    """无边框圆角弹层基类：负责画底、算大小、定位、点外面就关。"""

    def __init__(self, master, *, scale: float, radius: int = theme.RADIUS_MD,
                 pad: int = 8, bg: str = theme.CARD_BG) -> None:
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=theme.PAGE_BG)
        self.transient(master)
        self.scale = scale
        self._radius = int(radius * scale)
        self._pad = int(pad * scale)

        self.canvas = tk.Canvas(self, bg=theme.PAGE_BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window(
            self._pad, self._pad, anchor="nw", window=self.body
        )

        self.bind("<Escape>", lambda _e: self.close())
        # 刚弹出时的瞬时失焦不算「点外面」——否则面板会一闪就没
        self._opened_at = 0.0
        self.bind("<FocusOut>", self._maybe_close)
        # 点应用内任何地方（不只是窗口外）都关：全局监听一次点击
        self.bind_all("<Button-1>", self._on_global_click, add="+")

    # -- 显示 --
    def popup(self, x_root: int, y_root: int) -> None:
        self.update_idletasks()
        w = self.body.winfo_reqwidth() + 2 * self._pad
        h = self.body.winfo_reqheight() + 2 * self._pad
        self.canvas.configure(width=w, height=h)

        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        if h > screen_h - 60:  # 别让弹层高过屏幕
            h = max(160, screen_h - 60)
            self.canvas.configure(height=h)
        x = min(max(0, x_root), max(0, screen_w - w - 8))
        y = min(max(0, y_root), max(0, screen_h - h - 48))

        self.canvas.delete("bg")
        round_rect(
            self.canvas, 1, 1, w - 1, h - 1, self._radius,
            fill=theme.CARD_BG, outline=theme.BORDER, width=1, tags="bg",
        )
        self.canvas.tag_lower("bg")
        self.canvas.itemconfigure(self._win, width=w - 2 * self._pad)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.deiconify()
        self.lift()
        self.focus_force()
        self._opened_at = time.monotonic()

    def _maybe_close(self, _event=None) -> None:
        if time.monotonic() - self._opened_at < 0.25:
            return
        self.close()

    def _on_global_click(self, event) -> None:
        """点到弹层以外的任何地方都关（包括点主窗口里的列表、按钮）。"""
        if time.monotonic() - self._opened_at < 0.25:
            return
        if str(event.widget).startswith(str(self)):
            return
        self.close()

    def close(self) -> None:
        try:
            self.unbind_all("<Button-1>")
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass


class RoundedMenu(RoundedPopup):
    """分组菜单。"""

    def __init__(self, master, *, scale: float, items: list[Item],
                 on_close: Callable[[], None] | None = None) -> None:
        super().__init__(master, scale=scale, pad=int(6 * scale))
        self.on_close = on_close
        s = scale
        self._f = tkfont.Font(font=theme.font(10))
        self._f_section = tkfont.Font(font=theme.font(8))
        width = max(
            max(self._f.measure(i[1]), self._f_section.measure(i[1])
                if i[0] == "section" else 0)
            for i in items
            if i[0] != "sep"
        )
        self._item_w = max(int(132 * s), width + int(30 * s))

        for item in items:
            if item[0] == "sep":
                tk.Frame(self.body, bg=theme.BORDER_SOFT, height=1).pack(
                    fill="x", pady=int(4 * s), padx=int(4 * s)
                )
            elif item[0] == "section":
                tk.Label(
                    self.body, text=item[1], bg=theme.CARD_BG, fg=theme.FAINT,
                    font=theme.font(8), anchor="w",
                    padx=int(10 * s), pady=int(2 * s),
                ).pack(fill="x")
            else:
                self._add_item(item[1], item[2])

    def _add_item(self, text: str, command: Callable[[], None]) -> None:
        s = self.scale
        label = tk.Label(
            self.body, text=text, bg=theme.CARD_BG, fg=theme.TEXT,
            font=theme.font(10), anchor="w", cursor="hand2",
            padx=int(10 * s), pady=int(5 * s), width=0,
        )
        label.pack(fill="x")
        label.configure(wraplength=self._item_w)
        label.bind("<Enter>", lambda _e: label.configure(bg=theme.ACCENT_SOFT, fg=theme.ACCENT))
        label.bind("<Leave>", lambda _e: label.configure(bg=theme.CARD_BG, fg=theme.TEXT))
        label.bind("<Button-1>", lambda _e: self._invoke(command))

    def _invoke(self, command: Callable[[], None]) -> None:
        self.close()
        if self.on_close:
            self.on_close()
        command()


class DetailPopup(RoundedPopup):
    """「⋯」打开的详情面板：基础信息 + 全部承诺 + 操作。"""

    def __init__(
        self,
        master,
        *,
        scale: float,
        app,
        task,
        stars,
        now: datetime,
        on_action: Callable[[str], None],
    ) -> None:
        super().__init__(master, scale=scale, pad=int(14 * scale))
        s = scale
        self.app = app
        body = self.body
        body.configure(bg=theme.CARD_BG)

        head = tk.Frame(body, bg=theme.CARD_BG)
        head.pack(fill="x")
        tk.Label(
            head, text=f"#{task.task_id}", bg=theme.CARD_BG, fg=theme.FAINT,
            font=theme.font(9),
        ).pack(side="left", pady=(int(2 * s), 0))
        tk.Label(
            head, text=task.title, bg=theme.CARD_BG, fg=theme.TEXT,
            font=theme.font(12, "bold"), anchor="w", justify="left",
        ).pack(side="left", padx=(int(8 * s), 0))

        tk.Frame(body, bg=theme.BORDER_SOFT, height=1).pack(fill="x", pady=int(8 * s))

        status = "已完成" if task.done_at else ("已删除" if task.deleted else "未完成")
        rows = [
            ("状态", status),
            ("创建", fmt.fmt_dt(task.created_at)),
            ("ddl", fmt.fmt_dt(task.ddl)),
            ("重要", fmt.fmt_imp(task.imp)),
            ("预估", f"{task.est_min} 分钟" if task.est_min else "—"),
        ]
        if task.done_at:
            source = "补记" if task.done_at_source == "manual" else "当场打钩"
            rows.append(("完成", f"{fmt.fmt_dt(task.done_at)}（{source}）"))
        if task.spend_min:
            rows.append(("实际用时", f"{task.spend_min} 分钟"))

        grid = tk.Frame(body, bg=theme.CARD_BG)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for index, (label, value) in enumerate(rows):
            tk.Label(
                grid, text=label, bg=theme.CARD_BG, fg=theme.MUTED,
                font=theme.font(9), anchor="w", width=7,
            ).grid(row=index, column=0, sticky="w", pady=int(1 * s))
            tk.Label(
                grid, text=value, bg=theme.CARD_BG, fg=theme.TEXT,
                font=theme.font(9), anchor="w",
            ).grid(row=index, column=1, sticky="w", pady=int(1 * s))

        tk.Frame(body, bg=theme.BORDER_SOFT, height=1).pack(fill="x", pady=int(8 * s))

        tk.Label(
            body, text="承诺记录", bg=theme.CARD_BG, fg=theme.MUTED,
            font=theme.font(9), anchor="w",
        ).pack(fill="x")
        if not stars:
            tk.Label(
                body, text="（还没有许过承诺）", bg=theme.CARD_BG, fg=theme.FAINT,
                font=theme.font(9), anchor="w",
            ).pack(fill="x", pady=(int(2 * s), 0))
        # 按到期时间排序：最近的一条排最前，写清楚是「今天 / 这周 / 自定义」
        for star in sorted(stars, key=lambda st: st.expires_at):
            line = (
                f"{star.level.label}  "
                f"{fmt.fmt_dt(star.set_at)} → {fmt.fmt_dt(star.expires_at)}"
                f"  {fmt.fmt_result(star.result)}"
            )
            if star.result.value == "active":
                line += f"（剩 {fmt.fmt_remaining(star.expires_at, now)}）"
            color = theme.DANGER if star.result.value == "missed" else theme.TEXT
            tk.Label(
                body, text=line, bg=theme.CARD_BG, fg=color,
                font=theme.font(9), anchor="w", justify="left",
            ).pack(fill="x", pady=(int(2 * s), 0))

        tk.Frame(body, bg=theme.BORDER_SOFT, height=1).pack(fill="x", pady=int(8 * s))

        # 星标行：左边选档位，「撤回承诺」靠右并留出距离
        stars_row = tk.Frame(body, bg=theme.CARD_BG)
        stars_row.pack(fill="x")
        RoundButton(
            stars_row, "撤回承诺", lambda: self._run("unstar"), kind="secondary",
            scale=s, height=26, pad_x=10, bg=theme.CARD_BG,
        ).pack(side="right", padx=(int(18 * s), 0))
        tk.Label(
            stars_row, text="星标为", bg=theme.CARD_BG, fg=theme.MUTED, font=theme.font(9)
        ).pack(side="left", padx=(0, int(6 * s)))
        for text, action in (("今天", "star1"), ("这周", "star2"), ("自定义…", "star3")):
            RoundButton(
                stars_row, text, lambda a=action: self._run(a), kind="secondary",
                scale=s, height=26, pad_x=10, bg=theme.CARD_BG,
            ).pack(side="left", padx=(0, int(4 * s)))

        # 最后一行：完成相关在左，编辑/删除在右
        ops_row = tk.Frame(body, bg=theme.CARD_BG)
        ops_row.pack(fill="x", pady=(int(8 * s), 0))
        for text, action in (("删除", "remove"), ("编辑", "edit")):
            RoundButton(
                ops_row, text, lambda a=action: self._run(a), kind="secondary",
                scale=s, height=26, pad_x=10, bg=theme.CARD_BG,
            ).pack(side="right", padx=(int(4 * s), 0))
        for text, action in (("打钩", "done"), ("取消打钩", "undone")):
            RoundButton(
                ops_row, text, lambda a=action: self._run(a), kind="secondary",
                scale=s, height=26, pad_x=10, bg=theme.CARD_BG,
            ).pack(side="left", padx=(0, int(4 * s)))

        self._on_action = on_action

    def _run(self, action: str) -> None:
        self.close()
        self._on_action(action)
