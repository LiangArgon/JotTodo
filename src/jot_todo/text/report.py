"""报告渲染：把 `core.stats.Report` 变成人能读的文字。

只做排版，不做计算——所有数字都来自 `core/stats.py`，这样口径只有一处。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..core.stats import Report

WEEKDAYS = "一二三四五六日"


def _rate(report: Report) -> str:
    return "—" if report.rate is None else f"{report.rate * 100:.1f}%"


def _delta(value: float | None) -> str:
    """估时偏差按小时显示（内部存的是分钟）。"""
    if value is None:
        return "—"
    hours = value / 60
    sign = "+" if hours >= 0 else "−"
    return f"{sign}{abs(hours):.1f} 小时"


def _pad(text: str, width: int = 10) -> str:
    """按「显示宽度」补空格：中文算 2，让各行的数值对齐。"""
    used = sum(2 if ord(ch) > 127 else 1 for ch in text)
    return text + " " * max(1, width - used)

def render(report: Report, kind: str = "week") -> str:
    """渲染成 Markdown（终端里看也很整齐，贴进文档直接能用）。"""
    label = "周报" if kind == "week" else "月报"
    start, end = report.start, report.end

    lines: list[str] = []
    lines.append(f"JotTodo {label} · {report.title}")
    lines.append("")
    if kind == "week":
        last = end - timedelta(days=1)  # end 是下周一零点，显示时退回本周日
        span = (
            f"{start:%Y-%m-%d}（周{WEEKDAYS[start.weekday()]}）"
            f" ～ {last:%Y-%m-%d}（周{WEEKDAYS[last.weekday()]}）"
        )
    else:
        span = f"{start:%Y-%m-%d} ～ {end:%Y-%m-%d}（不含）"
    lines.append(span)
    lines.append("")

    if report.commitments == 0 and report.ddl_met + report.ddl_missed == 0:
        lines.append("这一期没有记录：没有许下承诺，也没有 ddl 到期。")
        lines.append("")
        return "\n".join(lines)

    # 不再用表格：竖线在窄窗口里会打断阅读，改成「标签 + 数值」的分组
    lines.append(_pad("承诺数") + f"{report.commitments} 条")
    lines.append(_pad("达成率") + _rate(report))
    lines.append(_pad("　达成") + str(report.fulfilled))
    lines.append(_pad("　违约") + str(report.missed))
    lines.append(_pad("　撤回") + str(report.cancelled))
    lines.append(_pad("　改期") + str(report.superseded))
    lines.append("")
    lines.append(
        _pad("ddl 到期")
        + f"{report.ddl_met + report.ddl_missed} 条"
        + f"（按时 {report.ddl_met}，超期 {report.ddl_missed}）"
    )
    lines.append(_pad("手动补记") + f"{report.manual} 次")
    lines.append(
        _pad("估时偏差") + f"{_delta(report.est_median_delta)}（样本 {report.est_samples} 条）"
    )
    lines.append(_pad("完成任务") + f"{report.tasks_done} 条")
    lines.append("")

    # 一句人话总结
    if report.commitments:
        parts = [f"你许下 {report.commitments} 次承诺，做到 {report.fulfilled} 次"]
        if report.missed:
            parts.append(f"没做到 {report.missed} 次")
        if report.cancelled:
            parts.append(f"撤回 {report.cancelled} 次")
        lines.append("，".join(parts) + "。")
        if report.manual:
            lines.append(
                f"其中 {report.manual} 次是事后补记的完成时间——"
                "这类数据靠自觉，报告里单列出来供你判断。"
            )
        lines.append("")
    return "\n".join(lines)
