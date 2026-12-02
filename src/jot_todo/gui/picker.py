"""时间选择器：用下拉框选年月日时分，替代手打时间词条。

参照手机日历那种「滚轮选择」的形态，做成 6 个下拉 + 一排快捷按钮。
返回一个具体的 datetime，调用方再交给 `service` —— 服务层仍然只认 ISO 字符串，
所以选择器和「手打中文词条」走的是同一个入口。
"""

from __future__ import annotations

import calendar
import tkinter as tk
from datetime import datetime, timedelta
from tkinter import ttk
from typing import Callable

from . import theme
from .popup import RoundedPopup
from .theme import RoundButton


class TimePicker(RoundedPopup):
    """年月日 + 时分 + 快捷项。"""

    def __init__(
        self,
        master,
        *,
        scale: float,
        initial: datetime,
        title: str = "选择时间",
        with_time: bool = True,
    ) -> None:
        super().__init__(master, scale=scale, pad=int(16 * scale))
        s = scale
        self.result: datetime | None = None
        self.with_time = with_time
        body = self.body
        body.configure(bg=theme.CARD_BG)

        tk.Label(
            body, text=title, bg=theme.CARD_BG, fg=theme.TEXT,
            font=theme.font(11, "bold"), anchor="w",
        ).pack(fill="x", pady=(0, int(8 * s)))

        now = initial or datetime.now()
        self.year_var = tk.StringVar(value=str(now.year))
        self.month_var = tk.StringVar(value=str(now.month))
        self.day_var = tk.StringVar(value=str(now.day))
        self.hour_var = tk.StringVar(value=f"{now.hour:02d}")
        self.minute_var = tk.StringVar(value=f"{now.minute // 5 * 5:02d}")

        row = tk.Frame(body, bg=theme.CARD_BG)
        row.pack(fill="x")

        def label(text: str) -> None:
            tk.Label(row, text=text, bg=theme.CARD_BG, fg=theme.MUTED,
                     font=theme.font(9)).pack(side="left", padx=(int(6 * s), int(3 * s)))

        this_year = datetime.now().year
        self.year_box = ttk.Combobox(
            row, textvariable=self.year_var, width=5, state="readonly",
            values=[str(y) for y in range(this_year - 1, this_year + 4)],
        )
        self.year_box.pack(side="left")
        label("年")

        self.month_box = ttk.Combobox(
            row, textvariable=self.month_var, width=3, state="readonly",
            values=[str(m) for m in range(1, 13)],
        )
        self.month_box.pack(side="left")
        label("月")

        self.day_box = ttk.Combobox(
            row, textvariable=self.day_var, width=3, state="readonly", values=[],
        )
        self.day_box.pack(side="left")
        label("日")

        if with_time:
            self.hour_box = ttk.Combobox(
                row, textvariable=self.hour_var, width=3, state="readonly",
                values=[f"{h:02d}" for h in range(24)],
            )
            self.hour_box.pack(side="left")
            label("时")
            self.minute_box = ttk.Combobox(
                row, textvariable=self.minute_var, width=3, state="readonly",
                values=[f"{m:02d}" for m in range(0, 60, 5)],
            )
            self.minute_box.pack(side="left")
            label("分")

        self.year_box.bind("<<ComboboxSelected>>", lambda _e: self._fill_days())
        self.month_box.bind("<<ComboboxSelected>>", lambda _e: self._fill_days())
        self._fill_days()

        quick = tk.Frame(body, bg=theme.CARD_BG)
        quick.pack(fill="x", pady=(int(10 * s), 0))
        tk.Label(quick, text="快捷", bg=theme.CARD_BG, fg=theme.MUTED,
                 font=theme.font(9)).pack(side="left", padx=(0, int(6 * s)))
        for text, moment in self._quick_choices(now):
            RoundButton(
                quick, text, lambda m=moment: self._apply(m), kind="secondary",
                scale=s, height=26, pad_x=10, bg=theme.CARD_BG,
            ).pack(side="left", padx=(0, int(4 * s)))

        buttons = tk.Frame(body, bg=theme.CARD_BG)
        buttons.pack(fill="x", pady=(int(12 * s), 0))
        RoundButton(buttons, "取消", self._cancel, kind="secondary",
                    scale=s, height=30, pad_x=14, bg=theme.CARD_BG).pack(side="right")
        RoundButton(buttons, "确定", self._confirm, kind="primary",
                    scale=s, height=30, pad_x=16, bg=theme.CARD_BG).pack(
            side="right", padx=(0, int(6 * s))
        )

    # -- 内部 --
    @staticmethod
    def _quick_choices(now: datetime) -> list[tuple[str, datetime]]:
        today = now.replace(second=0, microsecond=0)
        monday = today - timedelta(days=today.weekday())
        friday = (monday + timedelta(days=4)).replace(hour=23, minute=59)
        return [
            ("今天上午", today.replace(hour=13, minute=30)),   # 与词条表口径一致
            ("今天下午", today.replace(hour=18, minute=30)),
            ("今晚", today.replace(hour=23, minute=59)),
            ("明天", (today + timedelta(days=1)).replace(hour=23, minute=59)),
            ("本周五", friday),
        ]

    def _fill_days(self) -> None:
        year = int(self.year_var.get())
        month = int(self.month_var.get())
        days = calendar.monthrange(year, month)[1]
        self.day_box.configure(values=[str(d) for d in range(1, days + 1)])
        if int(self.day_var.get()) > days:
            self.day_var.set(str(days))

    def _apply(self, moment: datetime) -> None:
        self.year_var.set(str(moment.year))
        self.month_var.set(str(moment.month))
        self._fill_days()
        self.day_var.set(str(moment.day))
        if self.with_time:
            self.hour_var.set(f"{moment.hour:02d}")
            self.minute_var.set(f"{moment.minute // 5 * 5:02d}")

    def _confirm(self) -> None:
        year = int(self.year_var.get())
        month = int(self.month_var.get())
        day = min(int(self.day_var.get()), calendar.monthrange(year, month)[1])
        if self.with_time:
            hour = int(self.hour_var.get())
            minute = int(self.minute_var.get())
        else:
            hour, minute = 23, 59
        self.result = datetime(year, month, day, hour, minute)
        self.close()

    def _cancel(self) -> None:
        self.result = None
        self.close()

    # -- 对外 --
    @classmethod
    def ask(
        cls,
        master,
        *,
        scale: float,
        initial: datetime,
        title: str = "选择时间",
        with_time: bool = True,
    ) -> datetime | None:
        dialog = cls(
            master, scale=scale, initial=initial, title=title, with_time=with_time
        )
        dialog.popup(master.winfo_rootx() + 120, master.winfo_rooty() + 120)
        master.wait_window(dialog)
        return dialog.result


def iso_minute(moment: datetime) -> str:
    """转成解析器认识的写法：`2026-12-05 18:00`。"""
    return moment.strftime("%Y-%m-%d %H:%M")
