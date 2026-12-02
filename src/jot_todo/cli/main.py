"""命令行入口：把命令翻译成事件，再交给 store 落盘。

一条命令的流程：

    settle_due()   先把到期的星标结算掉（结果也进日志）
    handler()      做业务，追加事件
    flush()        统一落盘（中途报错则整批丢弃）

退出码：0 成功，1 业务错误（找不到 id、时间看不懂、状态不允许）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..core import parse, stats
from ..core.model import StarLevel, StarResult, is_breach
from ..core.state import (
    STAR_ADD,
    STAR_SETTLE,
    TASK_ADD,
    TASK_DONE,
    TASK_EDIT,
    TASK_RM,
    TASK_UNDONE,
    State,
)
from ..store.session import Session
from . import format as fmt
from .report import render as render_report

PROG = "jot"

#: 删除确认可以接受的「是」：y / yes / 1 / 是（「否」是除这些以外的一切，含直接回车）
CONFIRM_YES = frozenset({"y", "yes", "1", "是", "确认"})


class UserError(Exception):
    """可以直接展示给用户的错误。"""


# ----------------------------- 小工具 -----------------------------


def require_task(session: Session, raw_id: str):
    try:
        return session.state.task(raw_id.lstrip("#"))
    except KeyError as exc:
        raise UserError(exc.args[0] if exc.args else "找不到该任务") from None


def parse_time(spec: str, now, what: str, forward: bool = True) -> parse.Resolved:
    """解析时间词条；看不懂就转成用户能读的错误。顺延之类的提示直接给出。

    `forward=False` 用于补记（`done --at`）：过去的时刻按过去算，不会被推到明年。
    """
    try:
        resolved = parse.resolve(spec, now, forward=forward)
    except ValueError as exc:
        raise UserError(f"{what}：{exc}") from None
    if resolved.has_note:
        print(f"提示：{resolved.note}", file=sys.stderr)
    return resolved


FIELD_LABEL = {"title": "标题", "ddl": "ddl", "imp": "重要程度", "est_min": "预估用时"}


def sort_key(task, session: Session, now):
    """排序：有星标的排前面，然后是「离到期最近」、ddl、重要程度（DESIGN 第 8 节）。"""
    active = session.state.stars.active_for_task(task.task_id, now)
    soonest = min((s.expires_at for s in active), default=None)
    risk = (soonest - now).total_seconds() if soonest else float("inf")
    ddl = (task.ddl - now).total_seconds() if task.ddl else float("inf")
    order = int(task.task_id) if task.task_id.isdigit() else 0
    return (0 if active else 1, risk, ddl, -task.imp, order)


def emit_settle(session: Session, star, result: StarResult, settled_at, reason: str) -> None:
    session.emit(
        STAR_SETTLE,
        star=star.star_id,
        result=result.value,
        settled_at=settled_at.isoformat() if settled_at else None,
        reason=reason,
    )


# ----------------------------- 子命令 -----------------------------


def cmd_add(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    ddl = parse_time(args.ddl, now, "--ddl").moment if args.ddl else None
    if ddl is not None and ddl < now:
        print(f"提示：ddl {fmt.fmt_dt(ddl)} 已经过去了，记下来没问题，但这条一出生就超期", file=sys.stderr)
    task_id = session.state.next_task_id()
    session.emit(
        TASK_ADD,
        task=task_id,
        title=args.title,
        created_at=now.isoformat(),
        ddl=ddl.isoformat() if ddl else None,
        imp=args.imp,
        est_min=args.est,
    )
    extra = f"，ddl {fmt.fmt_dt(ddl)}" if ddl else ""
    print(f"已记下 #{task_id}「{args.title}」{extra}")
    print(f"  想圈出时间就说：{PROG} star {task_id} --level 1")
    return 0


def cmd_list(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    tasks = [t for t in session.state.visible_tasks() if args.all or t.done_at is None]
    if args.star:
        tasks = [t for t in tasks if session.state.stars.active_for_task(t.task_id, now)]

    breach_counts = stats.task_breach_counts(session.state) if session.stats_enabled else {}

    if args.json:
        payload = []
        for task in tasks:
            active = session.state.stars.active_for_task(task.task_id, now)
            item: dict[str, Any] = {
                "id": task.task_id,
                "title": task.title,
                "best_before": task.ddl.isoformat() if task.ddl else None,
                "importance": task.imp,
                "estimate_minutes": task.est_min,
                "done_at": task.done_at.isoformat() if task.done_at else None,
                "stars": [
                    {
                        "level": int(s.level),
                        "expires_at": s.expires_at.isoformat(),
                        "remaining_seconds": int((s.expires_at - now).total_seconds()),
                    }
                    for s in active
                ],
            }
            if session.stats_enabled:
                item["breaches"] = breach_counts.get(task.task_id, 0)
            payload.append(item)
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0

    if not tasks:
        hint = "没有星标中的待办" if args.star else "没有待办，随手记一条吧"
        print(f"（{hint}）")
        return 0

    rows = []
    for task in sorted(tasks, key=lambda t: sort_key(t, session, now)):
        active = session.state.stars.active_for_task(task.task_id, now)
        ddl = fmt.fmt_dt(task.ddl)
        if task.ddl and task.done_at is None and task.ddl <= now:
            ddl += " !"
        status = "已完成" if task.done_at else ("已删除" if task.deleted else "未完成")
        row = [
            task.task_id,
            task.title,
            ddl,
            fmt.fmt_imp(task.imp),
            f"{task.est_min}m" if task.est_min else "—",
            status,
        ]
        if session.stats_enabled:  # 统计关掉时不显示违约（DESIGN 5.5）
            count = breach_counts.get(task.task_id, 0)
            row.append(str(count) if count else "")
        row.append(fmt.fmt_stars(active, now))
        rows.append(row)

    headers = ["ID", "标题", "ddl", "重要", "预估", "状态"]
    if session.stats_enabled:
        headers.append("违约")
    headers.append("星标")
    print(fmt.table(headers, rows))
    return 0


def cmd_show(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    task = require_task(session, args.id)
    stars = session.state.stars.for_task(task.task_id)

    if args.json:
        print(
            json.dumps(
                {
                    "id": task.task_id,
                    "title": task.title,
                    "created_at": task.created_at.isoformat(),
                    "best_before": task.ddl.isoformat() if task.ddl else None,
                    "importance": task.imp,
                    "estimate_minutes": task.est_min,
                    "done_at": task.done_at.isoformat() if task.done_at else None,
                    "done_at_source": task.done_at_source,
                    "spend_min": task.spend_min,
                    "deleted": task.deleted,
                    "stars": [
                        {
                            "id": s.star_id,
                            "level": int(s.level),
                            "window": s.window_spec,
                            "set_at": s.set_at.isoformat(),
                            "expires_at": s.expires_at.isoformat(),
                            "result": s.result.value,
                            "settled_at": s.settled_at.isoformat() if s.settled_at else None,
                        }
                        for s in stars
                    ],
                },
                ensure_ascii=False,
                indent=1,
            )
        )
        return 0

    status = "已完成" if task.done_at else ("已删除" if task.deleted else "未完成")
    print(f"#{task.task_id}  {task.title}")
    print(f"  状态    {status}")
    print(f"  创建    {fmt.fmt_dt(task.created_at)}")
    print(f"  ddl     {fmt.fmt_dt(task.ddl)}")
    print(f"  重要    {fmt.fmt_imp(task.imp)}")
    print(f"  预估    {task.est_min}m" if task.est_min else "  预估    —")
    if task.done_at:
        source = "补记" if task.done_at_source == "manual" else "当场打钩"
        print(f"  完成    {fmt.fmt_dt(task.done_at)}（{source}）")
        if task.spend_min:
            print(f"  实际用时 {task.spend_min}m")
    if not stars:
        print("  星标    （没有许过承诺）")
        return 0
    print("  星标：")
    for star in stars:
        line = (
            f"    {star.star_id}  L{int(star.level)}「{star.level.label}」"
            f"  {fmt.fmt_dt(star.set_at)} → {fmt.fmt_dt(star.expires_at)}"
            f"  {fmt.fmt_result(star.result)}"
        )
        if star.result is StarResult.ACTIVE:
            line += f"（还剩 {fmt.fmt_remaining(star.expires_at, now)}）"
        print(line)
    return 0


def cmd_star(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    task = require_task(session, args.id)
    if not task.is_open:
        raise UserError(f"#{task.task_id} 已完成或已删除，不能再加星标")

    level = StarLevel(args.level)
    try:
        resolved = parse.resolve_window(args.window, level, now)
    except ValueError as exc:
        raise UserError(str(exc)) from None
    if resolved.has_note:
        print(f"提示：{resolved.note}", file=sys.stderr)
    expires = resolved.moment

    superseded = [
        old
        for old in session.state.stars.active_for_task(task.task_id, now)
        if old.level is level
    ]
    for old in superseded:
        emit_settle(session, old, StarResult.SUPERSEDED, now, "overwritten")

    star_id = session.state.next_star_id()
    session.emit(
        STAR_ADD,
        star=star_id,
        task=task.task_id,
        level=int(level),
        window_spec=args.window or level.label,
        set_at=now.isoformat(),
        expires_at=expires.isoformat(),
    )
    print(f"#{task.task_id}「{task.title}」→ L{int(level)}「{level.label}」")
    print(f"  到期 {fmt.fmt_dt(expires)}，还剩 {fmt.fmt_remaining(expires, now)}")
    if superseded:
        print(f"  （同等级原有一条，已按改期处理，不计违约）")
    return 0


def cmd_unstar(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    task = require_task(session, args.id)
    targets = [
        s
        for s in session.state.stars.active_for_task(task.task_id, now)
        if args.level is None or int(s.level) == args.level
    ]
    if not targets:
        raise UserError(f"#{task.task_id} 没有可取消的星标")
    for star in targets:
        emit_settle(session, star, StarResult.CANCELLED, now, "manual")
        print(f"已取消 #{task.task_id} 的 L{int(star.level)}「{star.level.label}」（不计违约，但计入达成率分母）")
    return 0


def cmd_done(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    task = require_task(session, args.id)
    if task.done_at is not None:
        raise UserError(
            f"#{task.task_id} 已经完成了"
            f"（要改完成时间请先 `{PROG} undone {task.task_id}`）"
        )

    if getattr(args, "at", None):
        # 补记是面向过去的，不能让「今年已过去」被推到明年
        done_at = parse_time(args.at, now, "--at", forward=False).moment
        source = "manual"
        # DESIGN 4.3：不能填未来，也不能早于任务创建时刻
        if done_at > now:
            raise UserError(
                f"完成时刻不能是未来（现在 {now:%m-%d %H:%M}，"
                f"--at 解析得到 {done_at:%m-%d %H:%M}）"
            )
        if done_at < task.created_at:
            raise UserError(
                f"完成时刻不能早于任务创建时刻"
                f"（这条记于 {task.created_at:%m-%d %H:%M}，"
                f"--at 解析得到 {done_at:%m-%d %H:%M}）"
            )
    else:
        done_at = now
        source = "auto"

    spend = getattr(args, "spend", None)
    if spend is not None and spend <= 0:
        raise UserError("--spend 必须是正数分钟")

    session.emit(
        TASK_DONE,
        task=task.task_id,
        done_at=done_at.isoformat(),
        done_at_source=source,
        spend_min=spend,
    )
    head = f"✓ 完成「{task.title}」"
    if source == "manual":
        head += f"（补记于 {done_at:%m-%d %H:%M}）"
    print(head)

    for star in session.state.stars.for_task(task.task_id):
        label = f"L{int(star.level)}「{star.level.label}」"
        if star.result is StarResult.ACTIVE:
            if done_at < star.expires_at:
                emit_settle(session, star, StarResult.FULFILLED, done_at, "done")
                print(f"  {label}承诺达成 ✓")
            else:  # 兜底：正常情况下到期项已在 settle_due 里结算过
                emit_settle(session, star, StarResult.MISSED, star.expires_at, "expired")
                print(f"  {label}窗口已过，仍是违约")
        elif star.result is StarResult.MISSED and done_at < star.expires_at:
            # 补记的完成时刻落在窗口内 → 改判为达成（DESIGN 4.3 第 3 条）
            emit_settle(session, star, StarResult.FULFILLED, done_at, "backdated")
            print(f"  {label}补记时间在窗口内，已改判为达成 ✓")
        elif star.result is StarResult.MISSED:
            # 补记的时间也在窗口外：如实说明救不回来，别让人以为补记能洗白
            print(
                f"  {label}窗口 {fmt.fmt_dt(star.expires_at)} 就到期了，"
                f"补记的 {fmt.fmt_dt(done_at)} 仍然在外 → 仍记违约"
            )
    return 0


def cmd_undone(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    task = require_task(session, args.id)
    if task.done_at is None:
        raise UserError(f"#{task.task_id} 还没完成，不用取消")

    session.emit(TASK_UNDONE, task=task.task_id)
    print(f"已取消完成「{task.title}」")

    for star in session.state.stars.for_task(task.task_id):
        if star.result is not StarResult.FULFILLED:
            continue
        if now < star.expires_at:
            # 还在窗口内：恢复为有效
            emit_settle(session, star, StarResult.ACTIVE, None, "undone")
            print(f"  L{int(star.level)}「{star.level.label}」恢复为有效")
        else:
            # 已经过窗口：改判为违约（防「先打钩再取消」，DESIGN 4.4）
            emit_settle(session, star, StarResult.MISSED, star.expires_at, "expired")
            print(f"  L{int(star.level)}「{star.level.label}」窗口已过，改判为违约")
    return 0


def cmd_edit(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    task = require_task(session, args.id)
    title_before = task.title

    changes: list[tuple[str, object]] = []
    if getattr(args, "title", None) is not None:
        if not args.title.strip():
            raise UserError("标题不能为空")
        changes.append(("title", args.title))
    if getattr(args, "ddl", None) is not None:
        changes.append(("ddl", parse_time(args.ddl, now, "--ddl").moment.isoformat()))
    if getattr(args, "imp", None) is not None:
        changes.append(("imp", int(args.imp)))
    if getattr(args, "est", None) is not None:
        if args.est <= 0:
            raise UserError("--est 必须是正数分钟")
        changes.append(("est_min", int(args.est)))

    if not changes:
        raise UserError("没说要改什么，可以加 --title / --ddl / --imp / --est")

    for field, value in changes:
        session.emit(TASK_EDIT, task=task.task_id, field=field, value=value)

    print(f"已修改 #{task.task_id}「{title_before}」：")
    for field, value in changes:
        if field == "ddl" and isinstance(value, str):
            shown: object = fmt.fmt_dt(datetime.fromisoformat(value))
        else:
            shown = value
        print(f"  {FIELD_LABEL.get(field, field)} → {shown}")
    return 0


def cmd_rm(session: Session, args: argparse.Namespace) -> int:
    now = session.now()
    task = require_task(session, args.id)
    if task.deleted:
        raise UserError(f"#{task.task_id} 已经删过了")

    active = session.state.stars.active_for_task(task.task_id, now)
    print(f"将删除 #{task.task_id}「{task.title}」")
    if active:
        print(f"  连带撤回 {len(active)} 条仍然有效的承诺：")
        for star in active:
            print(
                f"    L{int(star.level)}「{star.level.label}」"
                f"{fmt.fmt_dt(star.expires_at)} 到期 → 记作「取消」"
            )
        print("  取消不算违约，但会计入承诺数，达成率会受影响（DESIGN 5.2）")

    if not args.yes:
        # 非交互环境（管道、脚本、CI）没有 stdin 可问，直接拒绝，避免误删（A16）
        if sys.stdin is None or not sys.stdin.isatty():
            print("错误：非交互环境删除必须加 --yes", file=sys.stderr)
            return 2
        try:
            answer = input("确认删除？[y/N]（也可以输入 1 表示是、0 表示否） ")
        except EOFError:
            print("错误：没有读到输入，删除已取消", file=sys.stderr)
            return 2
        if answer.strip().lower() not in CONFIRM_YES:
            print("已取消，什么都没删")
            return 2

    for star in active:
        # 删除任务 = 撤回承诺，与手动 unstar 同性质：不计违约（DESIGN 4.5 / 5.2）
        emit_settle(session, star, StarResult.CANCELLED, now, "task_removed")
    session.emit(TASK_RM, task=task.task_id, confirmed=True)
    print(f"已删除 #{task.task_id}")
    return 0


def cmd_report(session: Session, args: argparse.Namespace) -> int:
    if not session.stats_enabled:
        print(
            f"错误：统计已关闭。要恢复：{PROG} config --stats on",
            file=sys.stderr,
        )
        return 2  # DESIGN 6.1：被开关拒绝的退出码

    now = session.now()
    month = getattr(args, "month", None)
    if month is not None:
        try:
            bucket = stats.month_bounds(now, month or None)
        except ValueError as exc:
            raise UserError(str(exc)) from None
        kind = "month"
        title = f"{bucket[0].year} 年 {bucket[0].month} 月"
    else:
        bucket = stats.week_bounds(now)
        kind = "week"
        title = stats.iso_week_label(bucket[0])

    report = stats.build_report(session.state, bucket, title, now)

    if getattr(args, "json", False):
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=1))
        return 0

    text = render_report(report, kind)
    out = getattr(args, "out", None)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
        print(f"报告已写入 {out}")
    else:
        print(text)
    return 0


def cmd_config(session: Session, args: argparse.Namespace) -> int:
    choice = getattr(args, "stats", None)
    if choice is None:
        print(f"统计展示：{'开' if session.stats_enabled else '关'}")
        print(f"数据目录：{session.store.home}")
        print(f"  打开统计：{PROG} config --stats on")
        print(f"  关闭统计：{PROG} config --stats off")
        return 0

    enabled = choice == "on"
    session.set_config(stats_enabled=enabled)
    print(f"统计展示已{'打开' if enabled else '关闭'}。")
    if not enabled:
        print("  注意：关的是展示，不是记账——结算事件照常写进日志，重新打开后历史还在。")
    return 0


HANDLERS: dict[str, Callable[[Session, argparse.Namespace], int]] = {
    "add": cmd_add,
    "list": cmd_list,
    "show": cmd_show,
    "star": cmd_star,
    "unstar": cmd_unstar,
    "done": cmd_done,
    "undone": cmd_undone,
    "edit": cmd_edit,
    "rm": cmd_rm,
    "report": cmd_report,
    "config": cmd_config,
}


# ----------------------------- 参数与入口 -----------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="JotTodo：随手记一条，给它一个期限，到期自动记账。",
    )
    parser.add_argument("--data-dir", help="数据目录（默认 ~/.jottodo，或 $JOTTODO_HOME）")
    sub = parser.add_subparsers(dest="command", required=True, metavar="命令")

    p = sub.add_parser("add", help="记一条")
    p.add_argument("title", help="待办内容")
    p.add_argument("--ddl", help="截止时间：4h / 今天 / 2026-12-05 / '2026-12-05 18:00'")
    p.add_argument("--imp", type=int, default=3, choices=range(1, 6), metavar="1-5", help="重要程度，默认 3")
    p.add_argument("--est", type=int, help="预估用时（分钟）")

    p = sub.add_parser("list", help="看清单")
    p.add_argument("--star", action="store_true", help="只看有星标的")
    p.add_argument("--all", action="store_true", help="连已完成的也列出来")
    p.add_argument("--json", action="store_true", help="机器可读输出")

    p = sub.add_parser("show", help="看一条的详情")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("star", help="给它一个期限（许下承诺）")
    p.add_argument("id")
    p.add_argument("--level", type=int, default=1, choices=(1, 2, 3), help="1 今天 / 2 这周 / 3 自定义")
    p.add_argument("--window", help="到期时间，例如 4h、明天、'2026-12-05 18:00'")

    p = sub.add_parser("unstar", help="取消承诺")
    p.add_argument("id")
    p.add_argument("--level", type=int, choices=(1, 2, 3), help="只取消某一等级")

    p = sub.add_parser("done", help="打钩")
    p.add_argument("id")
    p.add_argument("--at", help="补记完成时间，例如 今天上午 / 昨天下午 / 12-01 20:00")
    p.add_argument("--spend", type=int, metavar="分钟", help="实际用时（第 4 步的估时偏差会用到）")

    p = sub.add_parser("undone", help="取消打钩")
    p.add_argument("id")

    p = sub.add_parser("edit", help="改内容 / ddl / 重要程度 / 预估用时")
    p.add_argument("id")
    p.add_argument("--title", help="新的标题")
    p.add_argument("--ddl", help="新的截止时间（写法同 add）")
    p.add_argument("--imp", type=int, choices=range(1, 6), metavar="1-5", help="新的重要程度")
    p.add_argument("--est", type=int, metavar="分钟", help="新的预估用时")

    p = sub.add_parser("rm", help="删掉（默认会先问一次）")
    p.add_argument("id")
    p.add_argument("--yes", action="store_true", help="跳过确认，直接删")

    p = sub.add_parser("report", help="周报 / 月报")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--week", action="store_true", help="本周（默认）")
    group.add_argument(
        "--month",
        nargs="?",
        const="",
        metavar="YYYY-MM",
        help="某个月；不带参数表示本月",
    )
    p.add_argument("--out", metavar="文件", help="把报告写到文件")
    p.add_argument("--json", action="store_true", help="机器可读输出")

    p = sub.add_parser("config", help="看 / 改设置")
    p.add_argument("--stats", choices=("on", "off"), help="统计展示开关")

    return parser


def main(argv: list[str] | None = None, clock: Any = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):  # 某些终端不支持重设，忽略即可
                pass

    args = build_parser().parse_args(argv)
    wants_json = bool(getattr(args, "json", False))
    handler = HANDLERS[args.command]

    try:
        with Session.open(
            home=Path(args.data_dir) if args.data_dir else None, clock=clock
        ) as session:
            settled = session.settle_due()
            if settled and session.stats_enabled:
                breaches = sum(1 for star in settled if is_breach(star))
                line = f"（已结算 {len(settled)} 条到期星标，违约 +{breaches}）"
                print(line, file=sys.stderr if wants_json else sys.stdout)
            return handler(session, args) or 0
    except UserError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyError as exc:
        print(f"错误：{exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
