"""界面主题：色板、字体、圆角，以及两个自绘控件。

色值取自 DeepSeek Harness 前端的设计令牌（从安装包里找到的 `--dsw-static-*`
与 `--dsw-radius-*`）：中性色阶 #fafafa / #f5f5f5 / #e5e5e5 / #7f8287 / #3c3c3d，
品牌蓝 #4d6bfe，页面底色 #f5f6fc，圆角 8 / 12。

Tk 没有原生的圆角控件，所以这里用 Canvas 自绘：`round_rect` 画圆角矩形，
`RoundButton` 是完整的圆角按钮（含悬停/按下/禁用三态）。
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Callable

# ---- 色板（DSH 设计令牌）----
PAGE_BG = "#F5F6FC"        # 页面底色
CARD_BG = "#FFFFFF"
BORDER = "#E6E8F0"         # 卡片描边
BORDER_SOFT = "#EFF1F7"    # 行分隔线
TEXT = "#283142"           # 主文字（deepseek-900）
MUTED = "#7F8287"          # 次文字（neutral-500）
FAINT = "#A2A4A6"          # 更淡（neutral-400）

ACCENT = "#4D6BFE"         # 品牌蓝
ACCENT_HOVER = "#4176E6"   # deepseek-500
ACCENT_SOFT = "#EDF3FE"    # deepseek-50
ACCENT_TEXT = "#FFFFFF"

HOVER = "#F7F9FF"          # 行悬停
CHIP_BG = "#F2F3F7"        # 次级按钮底
CHIP_HOVER = "#E8EAF2"

DANGER = "#D64545"
WARN = "#DD8629"           # 逾期
OK = "#22C55E"

FAMILY = "Microsoft YaHei UI"
FAMILY_DIGIT = "Consolas"

RADIUS_MD = 12
RADIUS_SM = 8
RADIUS_XS = 6


def font(size: int = 10, weight: str = "normal", family: str = FAMILY) -> tuple:
    return (family, size, weight)


def round_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kwargs) -> int:
    """在 canvas 上画一个圆角矩形（用平滑多边形逼近，够用且没有依赖）。"""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class RoundButton(tk.Canvas):
    """圆角按钮：三种外观 kind = primary / secondary / ghost。"""

    def __init__(
        self,
        master,
        text: str,
        command: Callable[[], None],
        *,
        kind: str = "secondary",
        scale: float = 1.0,
        width: int | None = None,
        height: int | None = None,
        radius: int = RADIUS_SM,
        pad_x: int = 14,
        font_size: int = 10,
        bg: str | None = None,
    ) -> None:
        self.scale = scale
        self.kind = kind
        self.command = command
        self.text = text
        self.enabled = True
        self._radius = int(radius * scale)
        self._bh = int((height or 30) * scale)
        self._font = font(font_size)
        measure = tkfont.Font(font=self._font).measure(text)
        self._bw = int(width * scale) if width else measure + int(pad_x * 2 * scale)

        super().__init__(
            master,
            width=self._bw,
            height=self._bh,
            bg=bg or master.cget("bg"),
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._draw()
        self.bind("<Enter>", lambda _e: self._paint(hover=True))
        self.bind("<Leave>", lambda _e: self._paint(hover=False))
        self.bind("<ButtonPress-1>", lambda _e: self._paint(pressed=True))
        self.bind("<ButtonRelease-1>", self._on_release)

    # -- 配色 --
    def _colors(self) -> tuple[str, str, str]:
        if not self.enabled:
            return CHIP_BG, FAINT, ""
        if self.kind == "primary":
            return ACCENT, ACCENT_TEXT, ACCENT
        if self.kind == "ghost":
            return CARD_BG, MUTED, BORDER
        return CHIP_BG, TEXT, ""

    def _draw(self) -> None:
        self.delete("all")
        fill, fg, border = self._colors()
        round_rect(
            self, 1, 1, self._bw - 1, self._bh - 1, self._radius,
            fill=fill, outline=border or fill, width=1,
        )
        self.create_text(
            self._bw / 2, self._bh / 2, text=self.text, fill=fg, font=self._font
        )

    def _paint(self, hover: bool = False, pressed: bool = False) -> None:
        if not self.enabled:
            return
        self.delete("all")
        fill, fg, border = self._colors()
        if pressed:
            fill = ACCENT_HOVER if self.kind == "primary" else CHIP_HOVER
        elif hover:
            fill = ACCENT_HOVER if self.kind == "primary" else CHIP_HOVER
        round_rect(
            self, 1, 1, self._bw - 1, self._bh - 1, self._radius,
            fill=fill, outline=border or fill, width=1,
        )
        self.create_text(
            self._bw / 2, self._bh / 2, text=self.text, fill=fg, font=self._font
        )

    def _on_release(self, event) -> None:
        inside = 0 <= event.x <= self._bw and 0 <= event.y <= self._bh
        self._paint(hover=inside)
        if inside and self.enabled:
            self.command()

    def set_text(self, text: str) -> None:
        self.text = text
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()


class Chip(RoundButton):
    """可切换的小胶囊（用于「未完成 / 仅有承诺 / 全部」这类过滤）。"""

    def __init__(self, master, text, command, *, scale=1.0, selected=False, **kw):
        self.selected = selected
        super().__init__(master, text, command, kind="secondary", scale=scale, **kw)

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self._draw()

    def _colors(self) -> tuple[str, str, str]:
        if self.selected:
            return ACCENT_SOFT, ACCENT, ACCENT_SOFT
        if getattr(self, "_hover", False):
            return CHIP_HOVER, TEXT, ""
        return CHIP_BG, MUTED, ""


class SplitChip(RoundButton):
    """左边文字是主操作、右边小箭头弹菜单的胶囊（用于「当前待办 · 今天 ▾」）。"""

    def __init__(self, master, text, on_click, on_menu, *, scale=1.0,
                 selected=False, height=30, pad_x=12, arrow=18, bg=None,
                 font_size=9) -> None:
        self.on_click = on_click
        self.on_menu = on_menu
        self.selected = selected
        self._arrow = int(arrow * scale)
        self._pad = int(pad_x * scale)
        super().__init__(
            master, text, lambda: None, kind="secondary", scale=scale,
            height=height, pad_x=pad_x, font_size=font_size, bg=bg,
        )
        # 父类按文字宽度算好了，这里再给右边的箭头腾出一块
        self._bw += self._arrow
        self.configure(width=self._bw)
        self._draw()
        self.bind("<Button-1>", self._on_press, add="+")

    def _colors(self) -> tuple[str, str, str]:
        if self.selected:
            return ACCENT_SOFT, ACCENT, ACCENT_SOFT
        if getattr(self, "_hover", False):
            return CHIP_HOVER, TEXT, ""
        return CHIP_BG, MUTED, ""

    def _draw(self) -> None:
        self.delete("all")
        fill, fg, border = self._colors()
        round_rect(self, 1, 1, self._bw - 1, self._bh - 1, self._radius,
                   fill=fill, outline=border or fill, width=1)
        self.create_text(
            self._pad, self._bh / 2, text=self.text, anchor="w",
            fill=fg, font=font(9),
        )
        # 箭头区左侧一条细线，暗示「箭头这里可以单独点」
        divider = self._bw - self._arrow
        self.create_line(
            divider, self._bh * 0.32, divider, self._bh * 0.68,
            fill=fg, width=1,
        )
        self.create_text(
            divider + self._arrow / 2, self._bh / 2,
            text="▾", anchor="center", fill=fg, font=font(8),
        )

    def _paint(self, hover: bool = False, pressed: bool = False) -> None:
        """父类的 _paint 只画矩形和文字，会把小箭头擦掉——这里连箭头一起重画。"""
        self._hover = hover or pressed
        self._draw()

    def _on_press(self, event) -> None:
        if event.x >= self._bw - self._arrow:
            self.on_menu()
        else:
            self.on_click()

    def set_text(self, text: str) -> None:
        self.text = text
        measure = tkfont.Font(font=font(9)).measure(text)
        self._bw = max(int(60 * self.scale), measure + 2 * self._pad) + self._arrow
        self.configure(width=self._bw)
        self._draw()

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self._draw()


class Card(tk.Frame):
    """白色圆角卡片。

    Tk 的 Frame 画不出圆角，所以卡片内部垫一层 Canvas 画圆角底，内容放在
    Canvas 上方的 Frame 里。两种尺寸模式：

    - `autosize=True`：卡片高度跟着内容走（用在「记一条」「操作条」上）；
    - `autosize=False`：内容跟着卡片走（用在会撑满窗口的列表上）。
    """

    def __init__(self, master, *, scale: float = 1.0, pad: int = 12,
                 radius: int = RADIUS_MD, bg: str = CARD_BG,
                 autosize: bool = True) -> None:
        super().__init__(master, bg=PAGE_BG)
        self.scale = scale
        self._radius = int(radius * scale)
        self._pad = int(pad * scale)
        self.autosize = autosize

        self.canvas = tk.Canvas(self, bg=PAGE_BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window(
            self._pad, self._pad, anchor="nw", window=self.body
        )
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        if autosize:
            self.body.bind("<Configure>", self._fit_height)

    def _on_canvas_resize(self, event) -> None:
        self.canvas.delete("bg")
        round_rect(
            self.canvas, 0, 0, event.width, event.height, self._radius,
            fill=CARD_BG, outline=BORDER, width=1, tags="bg",
        )
        self.canvas.tag_lower("bg")
        self.canvas.itemconfigure(
            self._win, width=max(10, event.width - 2 * self._pad)
        )
        if not self.autosize:
            self.canvas.itemconfigure(
                self._win, height=max(10, event.height - 2 * self._pad)
            )

    def _fit_height(self, event) -> None:
        """高度跟着内容走：内容多高，卡片就多高。

        不用 `cget("height")` 比较——Canvas 默认值是 `"7c"` 这种带单位的字符串，
        直接 int() 会抛异常，异常又被 Tk 吞掉，表现为「卡片高度一直不更新」。
        """
        desired = max(10, event.height) + 2 * self._pad
        if getattr(self, "_last_height", None) != desired:
            self._last_height = desired
            self.canvas.configure(height=desired)
