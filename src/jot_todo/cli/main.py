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
from pathlib import Path
from typing import Any, Callable

from ..core import parse
from ..core.model import StarLevel, StarResult, is_breach
from ..core.state import STAR_ADD, STAR_SETTLE, TASK_ADD, TASK_DONE, TASK_UNDONE, State
from ..store.session import Session
from . import format as fmt

PROG = "jot"


class UserError(Exception):
    """可以直接展示给用户的错误。"""


# ----------------------------- 小工具 -----------------------------


def require_task(session: Session, raw_id: str):
    try:
        return session.state.task(raw_id.lstrip("#"))
    except KeyError as exc:
        raise UserError(exc.args[0] if exc.args else "找不到该任务") from None


def parse_time(spec: str, now, what: str):
    try:
        return parse.resolve(spec, now)
    except ValueError as exc:
        raise UserError(f"{what}：{exc}") from None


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
    ddl = parse_time(args.ddl, now, "--ddl") if args.ddl else None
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

    if args.json:
        payload = []
        for task in tasks:
            active = session.state.stars.active_for_task(task.task_id, now)
            payload.append(
                {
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
            )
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
        rows.append(
            [
                task.task_id,
                task.title,
                ddl,
                fmt.fmt_imp(task.imp),
                f"{task.est_min}m" if task.est_min else "—",
                status,
                fmt.fmt_stars(active, now),
            ]
        )
    print(fmt.table(["ID", "标题", "ddl", "重要", "预估", "状态", "星标"], rows))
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
        expires = parse.resolve_window(args.window, level, now)
    except ValueError as exc:
        raise UserError(str(exc)) from None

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
        raise UserError(f"#{task.task_id} 已经完成了（要改完成时间请先 `{PROG} undone {task.task_id}`）")

    session.emit(TASK_DONE, task=task.task_id, done_at=now.isoformat(), done_at_source="auto")
    print(f"✓ 完成「{task.title}」")

    for star in session.state.stars.for_task(task.task_id):
        if star.result is not StarResult.ACTIVE:
            continue
        # 能走到这里说明还没到期（到期的已在 settle_due 里结算成 missed）
        emit_settle(session, star, StarResult.FULFILLED, now, "done")
        print(f"  L{int(star.level)}「{star.level.label}」承诺达成 ✓")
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


HANDLERS: dict[str, Callable[[Session, argparse.Namespace], int]] = {
    "add": cmd_add,
    "list": cmd_list,
    "show": cmd_show,
    "star": cmd_star,
    "unstar": cmd_unstar,
    "done": cmd_done,
    "undone": cmd_undone,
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

    p = sub.add_parser("undone", help="取消打钩")
    p.add_argument("id")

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
            if settled:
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
