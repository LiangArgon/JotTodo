"""命令行输出：表格、时长、星标等的中文渲染。

中文在终端里占两个字符宽度，直接用 `str.ljust` 排版会歪，所以按
`east_asian_width` 自己算显示宽度。
"""

from __future__ import annotations

import unicodedata
from datetime import datetime, timedelta

from ..core.model import Star, StarResult


def disp_width(text: str) -> int:
    """字符串在等宽终端里占的列数（全角字符算 2）。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def pad(text: str, width: int, align: str = "left") -> str:
    """按显示宽度补空格。"""
    gap = max(0, width - disp_width(text))
    if align == "right":
        return " " * gap + text
    return text + " " * gap


def table(headers: list[str], rows: list[list[str]], aligns: list[str] | None = None) -> str:
    """渲染一个简单的对齐表格。"""
    if not rows:
        return ""
    aligns = aligns or ["left"] * len(headers)
    widths = [
        max(disp_width(headers[i]), *(disp_width(r[i]) for r in rows))
        for i in range(len(headers))
    ]
    lines = ["  ".join(pad(headers[i], widths[i]) for i in range(len(headers)))]
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in rows:
        lines.append("  ".join(pad(row[i], widths[i], aligns[i]) for i in range(len(row))))
    return "\n".join(lines)


def fmt_dt(moment: datetime | None) -> str:
    """`12-01 18:30`，没给就是 `—`。"""
    return f"{moment:%m-%d %H:%M}" if moment else "—"


def fmt_remaining(until: datetime, now: datetime) -> str:
    """剩余时长。已过期返回 `已过期`。"""
    left = until - now
    if left.total_seconds() <= 0:
        return "已过期"
    minutes = left.total_seconds() / 60
    if minutes < 60:
        return f"{minutes:.0f}m"
    hours = minutes / 60
    if hours < 48:
        return f"{hours:.1f}h"
    return f"{hours / 24:.1f}d"


def fmt_imp(value: int) -> str:
    """1..5 星。"""
    return "★" * value + "☆" * (5 - value)


def fmt_stars(stars: list[Star], now: datetime) -> str:
    """把某任务此刻有效的星标压成一行，例如 `L1 9.9h / L2 4.2d`。"""
    if not stars:
        return ""
    return " / ".join(
        f"L{int(s.level)} {fmt_remaining(s.expires_at, now)}" for s in stars
    )


def fmt_result(result: StarResult) -> str:
    if result is StarResult.ACTIVE:
        return "有效"
    return {
        StarResult.FULFILLED: "完成",
        StarResult.MISSED: "违约",
        StarResult.SUPERSEDED: "改期",
        StarResult.CANCELLED: "取消",
        StarResult.ABANDONED: "删任务",
    }[result]


def fmt_delta(delta: timedelta) -> str:
    total = int(delta.total_seconds())
    sign = "-" if total < 0 else ""
    total = abs(total)
    return f"{sign}{total // 3600}h{total % 3600 // 60:02d}m"


def fmt_hours(minutes: int | None) -> str:
    """预估用时：内部存分钟，界面按小时显示（支持小数）。"""
    if not minutes:
        return "—"
    hours = minutes / 60
    return f"{hours:.2f}".rstrip("0").rstrip(".") + "h"