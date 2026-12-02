"""自绘的待办列表。

为什么不用 `ttk.Treeview`：Treeview 的行里塞不进按钮，也就做不出「每行一个
『⋯』」，更没法给行加圆角、悬停底色。所以这里用 Canvas 逐行画：
每一行是个圆角矩形 + 若干文字 + 右侧一个「⋯」小胶囊，
命中测试靠 canvas 的 tag，右键弹同一个菜单。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from typing import Callable

from .. import service
from ..text import fmt
from . import theme


class TaskList(tk.Canvas):
    def __init__(
        self,
        master,
        *,
        scale: float,
        columns: list[tuple[str, str, int, str]],
        on_select: Callable[[str | None], None],
        on_menu: Callable[[str, int, int], None],
        on_detail: Callable[[str, int, int], None],
        on_activate: Callable[[str], None],
        on_sort: Callable[[str], None],
    ) -> None:
        super().__init__(master, bg=theme.CARD_BG, highlightthickness=0, bd=0)
        self.scale = scale
        self.columns = columns
        self.on_select = on_select
        self.on_menu = on_menu
        self.on_detail = on_detail
        self.on_activate = on_activate
        self.on_sort = on_sort
        self.sort_col: str | None = None
        self.sort_desc = False

        self.rows: list[service.Row] = []
        self.now: datetime | None = None
        self.show_breach = True
        self.selected: str | None = None
        self.hover: str | None = None

        self._f = tkfont.Font(font=theme.font(10))
        self._f_bold = tkfont.Font(font=theme.font(10, "bold"))
        self._f_small = tkfont.Font(font=theme.font(9))
        self._f_big = tkfont.Font(font=theme.font(13, "bold"))

        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release_click)
        self.bind("<Button-3>", self._on_right_click)
        self.bind("<Double-Button-1>", self._on_double)
        self.bind("<MouseWheel>", self._on_wheel)

    # ------------------------------------------------------------ 数据

    def set_rows(self, rows: list[service.Row], now: datetime, show_breach: bool,
                 sort_col: str | None = None, sort_desc: bool = False) -> None:
        self.rows = rows
        self.now = now
        self.show_breach = show_breach
        self.sort_col = sort_col
        self.sort_desc = sort_desc
        if self.selected is not None and all(r.task_id != self.selected for r in rows):
            self.selected = None
        self.redraw()

    def select(self, task_id: str | None) -> None:
        self.selected = task_id
        self.redraw()
        self.on_select(task_id)

    # ------------------------------------------------------------ 绘制

    def _row_h(self) -> int:
        return int(38 * self.scale)

    def _header_h(self) -> int:
        return int(30 * self.scale)

    def _widths(self) -> list[int]:
        """把「标题」列撑满剩余宽度，其余按设计值。"""
        total = self.winfo_width() - int(24 * self.scale)
        keys = [c[0] for c in self.columns]
        fixed = sum(int(c[2] * self.scale) for c in self.columns if c[0] != "title")
        action = int(34 * self.scale)  # 右侧「⋯」占位
        title_w = max(int(120 * self.scale), total - fixed - action)
        out = []
        for key, _title, width, _anchor in self.columns:
            out.append(title_w if key == "title" else int(width * self.scale))
        return out

    def _x_positions(self) -> list[int]:
        pad = int(14 * self.scale)
        xs, cursor = [], pad
        for width in self._widths():
            xs.append(cursor)
            cursor += width
        return xs

    def _fit(self, text: str, width: int, font: tkfont.Font) -> str:
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…" if text else ""

    def redraw(self) -> None:
        self.delete("all")
        width = max(self.winfo_width(), 200)
        header_h = self._header_h()
        row_h = self._row_h()
        pad = int(14 * self.scale)
        xs = self._x_positions()

        # 表头：点一下按这列排序，再点一下反过来
        for (key, title, _w, anchor), x, w in zip(self.columns, xs, self._widths()):
            if key == "breach" and not self.show_breach:
                continue
            active = key == self.sort_col
            label = title
            if active:
                label = f"{title} {'↓' if self.sort_desc else '↑'}"
            self.create_text(
                x + (6 * self.scale if anchor == "w" else w / 2),
                header_h / 2,
                text=label,
                anchor="w" if anchor == "w" else "center",
                fill=theme.ACCENT if active else theme.MUTED,
                font=self._f_small,
                tags=("header", f"hcol:{key}"),
            )
        self.create_line(
            0, header_h, width, header_h, fill=theme.BORDER_SOFT, width=1, tags="header"
        )

        if not self.rows:
            self.create_text(
                width / 2,
                header_h + int(60 * self.scale),
                text="没有待办，随手记一条吧",
                fill=theme.FAINT,
                font=self._f,
            )
            self._sync_scroll(self.winfo_height(), header_h + int(120 * self.scale))
            return

        y = header_h + int(4 * self.scale)
        for row in self.rows:
            self._draw_row(row, y, row_h, width, xs)
            y += row_h

        self._sync_scroll(self.winfo_height(), y + int(6 * self.scale))

    def needs_scroll(self) -> bool:
        return getattr(self, "_content_h", 0) > getattr(self, "_viewport_h", 0) + 2

    def _sync_scroll(self, viewport: int, content: int) -> None:
        """内容不够一屏时把滚动区设成视口大小——否则能一直往上蹭。"""
        self._viewport_h = viewport
        self._content_h = content
        height = max(content, viewport, 1)
        self.configure(scrollregion=(0, 0, self.winfo_width(), height))
        if len(self.rows) != getattr(self, "_last_rows", -1):
            self._last_rows = len(self.rows)
            self.yview_moveto(0)

    def _draw_row(self, row: service.Row, y: int, row_h: int, width: int, xs: list[int]) -> None:
        now = self.now
        task = row.task
        tag = f"row:{task.task_id}"
        selected = self.selected == task.task_id
        hovered = self.hover == task.task_id

        # 整行命中区：**先画**（透明的），否则它会盖住选中/悬停的底色，
        # 让「淡蓝选中」看起来完全消失。
        self.create_rectangle(
            0, y, width, y + row_h,
            fill="", outline="", tags=(tag, "hit"),
        )

        if selected:
            bg = theme.ACCENT_SOFT
        elif hovered:
            bg = theme.HOVER
        else:
            bg = theme.CARD_BG
        if bg != theme.CARD_BG:
            theme.round_rect(
                self, 4, y + 2, width - 4, y + row_h - 2, int(theme.RADIUS_SM * self.scale),
                fill=bg, outline=bg, tags=(tag, "bgr"),
            )

        center_y = y + row_h / 2
        widths = self._widths()
        for (key, _title, _w, anchor), x, w in zip(self.columns, xs, widths):
            if key == "breach" and not self.show_breach:
                continue
            self._draw_cell(key, row, x, w, center_y, anchor, tag, now)

        # 右侧「⋯」胶囊
        chip_w = int(26 * self.scale)
        chip_h = int(22 * self.scale)
        cx2 = width - int(10 * self.scale)
        cx1 = cx2 - chip_w
        cy1 = center_y - chip_h / 2
        cy2 = center_y + chip_h / 2
        theme.round_rect(
            self, cx1, cy1, cx2, cy2, int(theme.RADIUS_XS * self.scale),
            fill=theme.ACCENT_SOFT if hovered or selected else theme.CHIP_BG,
            outline="", tags=(tag, f"chip:{task.task_id}"),
        )
        self.create_text(
            (cx1 + cx2) / 2, center_y, text="⋯",
            fill=theme.ACCENT if hovered or selected else theme.MUTED,
            font=self._f_bold, tags=(tag, f"chip:{task.task_id}"),
        )

    def _draw_cell(self, key, row, x, w, cy, anchor, tag, now) -> None:
        task = row.task
        txt_x = x + (6 * self.scale if anchor == "w" else w / 2)
        anchor_pos = "w" if anchor == "w" else "center"

        if key == "id":
            self.create_text(
                txt_x, cy, text=task.task_id, anchor="center",
                fill=theme.FAINT, font=self._f_small, tags=(tag,),
            )
        elif key == "title":
            color = theme.MUTED if task.done_at else theme.TEXT
            self.create_text(
                txt_x, cy,
                text=self._fit(task.title, w - int(12 * self.scale), self._f),
                anchor=anchor_pos, fill=color, font=self._f, tags=(tag,),
            )
        elif key == "ddl":
            text = fmt.fmt_dt(task.ddl)
            color = theme.WARN if row.ddl_overdue else theme.MUTED
            if row.ddl_overdue:
                text += " !"
            self.create_text(
                txt_x, cy, text=text, anchor=anchor_pos, fill=color,
                font=self._f_small, tags=(tag,),
            )
        elif key == "imp":
            # 按「五颗星的整块」居中，再在块内左对齐——
            # 否则 imp=1 时那颗星会贴着中心线，与 imp=3 的行错位。
            filled = "★" * int(task.imp)
            empty = "☆" * (5 - int(task.imp))
            block = self._f_small.measure("★★★★★")
            start = x if anchor == "w" else x + (w - block) / 2
            self.create_text(
                start, cy, text=filled, anchor="w", fill=theme.ACCENT,
                font=self._f_small, tags=(tag,),
            )
            self.create_text(
                start + self._f_small.measure(filled), cy, text=empty, anchor="w",
                fill="#D4D4D4", font=self._f_small, tags=(tag,),
            )
        elif key == "est":
            self.create_text(
                txt_x, cy, text=fmt.fmt_hours(task.est_min),
                anchor=anchor_pos, fill=theme.FAINT, font=self._f_small, tags=(tag,),
            )
        elif key == "status":
            self.create_text(
                txt_x, cy, text=row.status, anchor=anchor_pos,
                fill=theme.MUTED, font=self._f_small, tags=(tag,),
            )
        elif key == "breach":
            if row.breaches:
                self.create_text(
                    txt_x, cy, text=str(row.breaches), anchor="center",
                    fill=theme.DANGER, font=self._f_bold, tags=(tag,),
                )
        elif key == "stars":
            # 只写最近的那一档（今天 / 这周 / 自定义），多出来的折成 +N
            ranked = sorted(row.stars, key=lambda st: st.expires_at)
            if not ranked:
                return
            parts = [f"{ranked[0].level.label} {fmt.fmt_remaining(ranked[0].expires_at, now)}"]
            if len(ranked) > 1:
                parts.append(f"+{len(ranked) - 1}")
            text = self._fit(" · ".join(parts), w - int(48 * self.scale), self._f_small)
            self.create_text(
                txt_x, cy, text=text, anchor=anchor_pos,
                fill=theme.ACCENT, font=self._f_small, tags=(tag,),
            )

    # ------------------------------------------------------------ 交互

    def _hit(self, x: int, y: int) -> tuple[str | None, str | None]:
        """返回 (任务 id, 命中部位)：部位是 'chip' 或 'row'。

        必须先看「⋯」再看行——因为行的底色圆角矩形覆盖整行（含「⋯」的位置），
        如果按 z 序取第一个，永远命中行背景，「⋯」就点了没反应。
        """
        chips: list[str] = []
        rows: list[str] = []
        for item in self.find_overlapping(x - 1, y - 1, x + 1, y + 1):
            for tag in self.gettags(item):
                if tag.startswith("chip:"):
                    chips.append(tag[5:])
                elif tag.startswith("row:"):
                    rows.append(tag[4:])
        if chips:
            return chips[0], "chip"
        if rows:
            return rows[0], "row"
        return None, None

    def _on_motion(self, event) -> None:
        task_id, _part = self._hit(event.x, event.y)
        if task_id != self.hover:
            self.hover = task_id
            self.configure(cursor="hand2" if task_id else "arrow")
            self.redraw()

    def _on_leave(self, _event) -> None:
        if self.hover is not None:
            self.hover = None
            self.redraw()

    def _on_press(self, event) -> None:
        if event.y < self._header_h():
            for item in self.find_overlapping(event.x - 1, event.y - 1, event.x + 1, event.y + 1):
                for tag in self.gettags(item):
                    if tag.startswith("hcol:"):
                        self.on_sort(tag[5:])
                        return
            return
        task_id, _part = self._hit(event.x, event.y)
        if task_id is None:
            self.select(None)
            return
        if task_id != self.selected:
            self.select(task_id)

    def _on_release_click(self, event) -> None:
        """「⋯」在**松开**时打开详情面板。

        如果放在按下时打开，面板会在同一次点击的松开事件里被立刻关掉，
        表现就是「点了没反应」——这是第一版踩的坑。
        """
        task_id, part = self._hit(event.x, event.y)
        if task_id is not None and part == "chip":
            self.on_detail(task_id, event.x_root, event.y_root)

    def _on_right_click(self, event) -> None:
        task_id, _part = self._hit(event.x, event.y)
        if task_id is None:
            return
        self.select(task_id)
        self.on_menu(task_id, event.x_root, event.y_root)

    def _on_double(self, event) -> None:
        task_id, _part = self._hit(event.x, event.y)
        if task_id is not None:
            self.on_activate(task_id)

    def _on_wheel(self, event) -> None:
        self.yview_scroll(-1 if event.delta > 0 else 1, "units")
