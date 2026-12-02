"""报告渲染：把 `core.stats.Report` 变成人能读的文字。

只做排版，不做计算——所有数字都来自 `core/stats.py`，这样口径只有一处。
"""

from __future__ import annotations

from ..core.stats import Report

WEEKDAYS = "一二三四五六日"


def _rate(report: Report) -> str:
    return "—" if report.rate is None else f"{report.rate * 100:.1f}%"


def _delta(value: float | None) -> str:
    if value is None:
        return "—"
    sign = "+" if value >= 0 else "−"
    return f"{sign}{abs(value):.0f} 分钟"


def render(report: Report, kind: str = "week") -> str:
    """渲染成 Markdown（终端里看也很整齐，贴进文档直接能用）。"""
    label = "周报" if kind == "week" else "月报"
    start, end = report.start, report.end

    lines: list[str] = []
    lines.append(f"## JotTodo {label} · {report.title}")
    lines.append("")
    if kind == "week":
        span = (
            f"{start:%Y-%m-%d}（周{WEEKDAYS[start.weekday()]}）"
            f" ～ {end:%Y-%m-%d}（周{WEEKDAYS[end.weekday()]}）"
        )
    else:
        span = f"{start:%Y-%m-%d} ～ {end:%Y-%m-%d}（不含）"
    lines.append(span)
    lines.append("")

    if report.commitments == 0 and report.ddl_met + report.ddl_missed == 0:
        lines.append("这一期没有记录：没有许下承诺，也没有 ddl 到期。")
        lines.append("")
        return "\n".join(lines)

    lines.append(f"| 项目 | 数值 |")
    lines.append(f"|---|---|")
    lines.append(f"| 承诺数 | {report.commitments} 条 |")
    lines.append(f"| 　达成 | {report.fulfilled} |")
    lines.append(f"| 　违约 | {report.missed} |")
    lines.append(f"| 　撤回 | {report.cancelled} |")
    lines.append(f"| 达成率 | {_rate(report)} |")
    lines.append(f"| ddl 到期 | {report.ddl_met + report.ddl_missed} 条（按时 {report.ddl_met} / 超期 {report.ddl_missed}） |")
    lines.append(f"| 改期 | {report.superseded} 次 |")
    lines.append(f"| 手动补记 | {report.manual} 次 |")
    lines.append(
        f"| 估时偏差 | {_delta(report.est_median_delta)}（样本 {report.est_samples} 条） |"
    )
    lines.append(f"| 完成任务数 | {report.tasks_done} |")
    lines.append("")

    # 一句人话总结
    if report.commitments:
        parts = [f"你许下 {report.commitments} 次承诺，做到 {report.fulfilled} 次"]
        if report.missed:
            parts.append(f"没做到 {report.missed} 次")
        if report.cancelled:
            parts.append(f"撤回 {report.cancelled} 次")
        lines.append("> " + "，".join(parts) + "。")
        if report.manual:
            lines.append(">")
            lines.append(
                f"> 其中 {report.manual} 次是事后补记的完成时间——"
                "这类数据靠自觉，报告里单列出来供你判断。"
            )
        lines.append("")
    return "\n".join(lines)
