"""业务动作层：命令行与图形界面**共用**的一套操作。

为什么要有这一层：CLI 和 GUI 如果各自实现一遍「加星标」「打钩」「补记」的规则，
两边迟早会算出不一样的账。这里把「做一件事」的完整规则（校验 + 写事件 + 结算）
收在一处，两种界面只负责把结果说给人听。

分层：`core`（纯逻辑）← `service`（业务动作）← `cli` / `gui`（界面）
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Sequence

from .core import parse, stats
from .core.model import Star, StarLevel, StarResult, Task
from .core.state import (
    STAR_ADD,
    STAR_SETTLE,
    TASK_ADD,
    TASK_DONE,
    TASK_EDIT,
    TASK_RM,
    TASK_UNDONE,
)
from .store.session import Session


class InputError(ValueError):
    """用户能看懂的业务错误。CLI 打印成一行，GUI 弹一个提示框。"""


# ------------------------------------------------------------------ 工具


def _task(session: Session, task_id: str | int) -> Task:
    key = str(task_id).lstrip("#")
    try:
        return session.state.task(key)
    except KeyError:
        raise InputError(f"找不到任务 #{key}") from None


def _settle(session: Session, star: Star, result: StarResult,
            settled_at: datetime | None, reason: str) -> None:
    session.emit(
        STAR_SETTLE,
        star=star.star_id,
        result=result.value,
        settled_at=settled_at.isoformat() if settled_at else None,
        reason=reason,
    )


def _resolve(session: Session, spec: str, what: str, forward: bool = True) -> parse.Resolved:
    try:
        return parse.resolve(spec, session.now(), forward=forward)
    except ValueError as exc:
        raise InputError(f"{what}：{exc}") from None


# ------------------------------------------------------------------ 返回值


@dataclass
class AddOutcome:
    task: Task
    note: str = ""
    ddl_passed: bool = False


@dataclass
class StarOutcome:
    task: Task
    star: Star
    superseded: list[Star] = field(default_factory=list)
    note: str = ""


@dataclass
class StarChange:
    """打钩 / 取消打钩之后，某条承诺发生了什么。"""

    star: Star
    kind: str  # fulfilled | missed | backdated | restored


@dataclass
class DoneOutcome:
    task: Task
    done_at: datetime
    source: str
    changes: list[StarChange] = field(default_factory=list)


@dataclass
class RemoveOutcome:
    task: Task
    cancelled: list[Star] = field(default_factory=list)


@dataclass
class EditOutcome:
    task: Task
    changes: list[tuple[str, object]] = field(default_factory=list)


@dataclass
class Row:
    """清单里的一行。CLI 打印它，GUI 填表格也用同一份数据。"""

    task: Task
    status: str
    breaches: int
    stars: list[Star]
    ddl_overdue: bool

    @property
    def task_id(self) -> str:
        return self.task.task_id

    @property
    def title(self) -> str:
        return self.task.title


# ------------------------------------------------------------------ 动作


def add(session: Session, title: str, ddl: str | None = None,
        imp: int = 3, est: int | None = None) -> AddOutcome:
    """记一条。"""
    now = session.now()
    if not str(title).strip():
        raise InputError("内容不能为空")
    if not 1 <= int(imp) <= 5:
        raise InputError("重要程度必须在 1..5")
    if est is not None and int(est) <= 0:
        raise InputError("预估用时必须是正数分钟")

    note = ""
    ddl_at: datetime | None = None
    if ddl:
        resolved = _resolve(session, ddl, "--ddl")
        ddl_at = resolved.moment
        note = resolved.note

    task_id = session.state.next_task_id()
    session.emit(
        TASK_ADD,
        task=task_id,
        title=str(title).strip(),
        created_at=now.isoformat(),
        ddl=ddl_at.isoformat() if ddl_at else None,
        imp=int(imp),
        est_min=int(est) if est is not None else None,
    )

    task = session.state.task(task_id)
    return AddOutcome(
        task=task,
        note=note,
        ddl_passed=bool(ddl_at and ddl_at < now),
    )


def star(session: Session, task_id: str | int, level: int = 1,
         window: str | None = None) -> StarOutcome:
    """给一件事许下一个期限。同等级再许 = 改期（不算违约）。"""
    now = session.now()
    task = _task(session, task_id)
    if not task.is_open:
        raise InputError(f"#{task.task_id} 已完成或已删除，不能再加星标")

    lv = StarLevel(int(level))
    try:
        resolved = parse.resolve_window(window, lv, now)
    except ValueError as exc:
        raise InputError(str(exc)) from None
    if resolved.has_note:
        pass  # 调用方从 note 里取，避免这一层直接打印
    expires = resolved.moment

    superseded = [
        old for old in session.state.stars.active_for_task(task.task_id, now)
        if old.level is lv
    ]
    for old in superseded:
        _settle(session, old, StarResult.SUPERSEDED, now, "overwritten")

    star_id = session.state.next_star_id()
    session.emit(
        STAR_ADD,
        star=star_id,
        task=task.task_id,
        level=int(lv),
        window_spec=window or lv.label,
        set_at=now.isoformat(),
        expires_at=expires.isoformat(),
    )
    return StarOutcome(
        task=task,
        star=session.state.stars.get(star_id),
        superseded=superseded,
        note=resolved.note,
    )


def unstar(session: Session, task_id: str | int, level: int | None = None) -> list[Star]:
    """撤回承诺：不算违约，但计入承诺数。"""
    now = session.now()
    task = _task(session, task_id)
    targets = [
        s for s in session.state.stars.active_for_task(task.task_id, now)
        if level is None or int(s.level) == int(level)
    ]
    if not targets:
        raise InputError(f"#{task.task_id} 没有可取消的星标")
    for s in targets:
        _settle(session, s, StarResult.CANCELLED, now, "manual")
        s.result = StarResult.CANCELLED
        s.settled_at = now
    return targets


def done(session: Session, task_id: str | int, at: str | None = None,
         spend: int | None = None) -> DoneOutcome:
    """打钩。`at` 用于补记：结算按「完成时刻」判，而不是打钩那一刻（DESIGN 4.3）。"""
    now = session.now()
    task = _task(session, task_id)
    if task.done_at is not None:
        raise InputError(f"#{task.task_id} 已经完成了，要改完成时间请先取消打钩")

    if at:
        done_at = _resolve(session, at, "--at", forward=False).moment
        source = "manual"
        if done_at > now:
            raise InputError(
                f"完成时刻不能是未来（现在 {now:%m-%d %H:%M}，"
                f"{at} 解析得到 {done_at:%m-%d %H:%M}）"
            )
        if done_at < task.created_at:
            raise InputError(
                f"完成时刻不能早于任务创建时刻"
                f"（这条记于 {task.created_at:%m-%d %H:%M}，"
                f"{at} 解析得到 {done_at:%m-%d %H:%M}）"
            )
    else:
        done_at = now
        source = "auto"

    if spend is not None and int(spend) <= 0:
        raise InputError("实际用时必须是正数分钟")

    session.emit(
        TASK_DONE,
        task=task.task_id,
        done_at=done_at.isoformat(),
        done_at_source=source,
        spend_min=int(spend) if spend is not None else None,
    )

    changes: list[StarChange] = []
    for st in session.state.stars.for_task(task.task_id):
        if st.result is StarResult.ACTIVE:
            if done_at < st.expires_at:
                _settle(session, st, StarResult.FULFILLED, done_at, "done")
                st.result = StarResult.FULFILLED
                st.settled_at = done_at
                changes.append(StarChange(st, "fulfilled"))
            else:  # 兜底：正常情况下到期项已在 settle_due 里结算过
                _settle(session, st, StarResult.MISSED, st.expires_at, "expired")
                st.result = StarResult.MISSED
                st.settled_at = st.expires_at
                changes.append(StarChange(st, "missed"))
        elif st.result is StarResult.MISSED and done_at < st.expires_at:
            # 补记的完成时刻落在窗口内 → 改判为达成
            _settle(session, st, StarResult.FULFILLED, done_at, "backdated")
            st.result = StarResult.FULFILLED
            st.settled_at = done_at
            changes.append(StarChange(st, "backdated"))
        elif st.result is StarResult.MISSED:
            changes.append(StarChange(st, "missed"))
    return DoneOutcome(task=task, done_at=done_at, source=source, changes=changes)


def undone(session: Session, task_id: str | int) -> list[StarChange]:
    """取消打钩。已过窗口的承诺改判为违约（DESIGN 4.4）。"""
    now = session.now()
    task = _task(session, task_id)
    if task.done_at is None:
        raise InputError(f"#{task.task_id} 还没完成，不用取消")

    session.emit(TASK_UNDONE, task=task.task_id)

    changes: list[StarChange] = []
    for st in session.state.stars.for_task(task.task_id):
        if st.result is not StarResult.FULFILLED:
            continue
        if now < st.expires_at:
            _settle(session, st, StarResult.ACTIVE, None, "undone")
            st.result = StarResult.ACTIVE
            st.settled_at = None
            changes.append(StarChange(st, "restored"))
        else:
            _settle(session, st, StarResult.MISSED, st.expires_at, "expired")
            st.result = StarResult.MISSED
            st.settled_at = st.expires_at
            changes.append(StarChange(st, "missed"))
    return changes


def edit(session: Session, task_id: str | int, title: str | None = None,
         ddl: str | None = None, imp: int | None = None,
         est: int | None = None) -> EditOutcome:
    now = session.now()
    task = _task(session, task_id)

    changes: list[tuple[str, object]] = []
    if title is not None:
        if not str(title).strip():
            raise InputError("标题不能为空")
        changes.append(("title", str(title).strip()))
    if ddl is not None:
        changes.append(("ddl", _resolve(session, ddl, "--ddl").moment.isoformat()))
    if imp is not None:
        if not 1 <= int(imp) <= 5:
            raise InputError("重要程度必须在 1..5")
        changes.append(("imp", int(imp)))
    if est is not None:
        if int(est) <= 0:
            raise InputError("预估用时必须是正数分钟")
        changes.append(("est_min", int(est)))
    if not changes:
        raise InputError("没说要改什么")

    for field_name, value in changes:
        session.emit(TASK_EDIT, task=task.task_id, field=field_name, value=value)
    return EditOutcome(task=task, changes=changes)


def remove(session: Session, task_id: str | int) -> RemoveOutcome:
    """删掉一件事。有效承诺记为「取消」——撤回，不是违约（DESIGN 4.5）。

    交互确认由界面负责：CLI 打 `[y/N]`，GUI 弹对话框。
    """
    now = session.now()
    task = _task(session, task_id)
    if task.deleted:
        raise InputError(f"#{task.task_id} 已经删过了")

    active = session.state.stars.active_for_task(task.task_id, now)
    for st in active:
        _settle(session, st, StarResult.CANCELLED, now, "task_removed")
        st.result = StarResult.CANCELLED
        st.settled_at = now
    session.emit(TASK_RM, task=task.task_id, confirmed=True)
    return RemoveOutcome(task=task, cancelled=active)


# ------------------------------------------------------------------ 查询


def rows(session: Session, include_done: bool = False,
         only_starred: bool = False) -> list[Row]:
    """清单数据：已按要求排好序，界面层只管显示。"""
    now = session.now()
    tasks = [t for t in session.state.visible_tasks() if include_done or t.done_at is None]
    if only_starred:
        tasks = [t for t in tasks if session.state.stars.active_for_task(t.task_id, now)]

    breach_counts = stats.task_breach_counts(session.state) if session.stats_enabled else {}

    def sort_key(task: Task):
        active = session.state.stars.active_for_task(task.task_id, now)
        soonest = min((s.expires_at for s in active), default=None)
        risk = (soonest - now).total_seconds() if soonest else float("inf")
        ddl = (task.ddl - now).total_seconds() if task.ddl else float("inf")
        order = int(task.task_id) if task.task_id.isdigit() else 0
        return (0 if active else 1, risk, ddl, -task.imp, order)

    out: list[Row] = []
    for task in sorted(tasks, key=sort_key):
        active = session.state.stars.active_for_task(task.task_id, now)
        status = "已完成" if task.done_at else ("已删除" if task.deleted else "未完成")
        out.append(
            Row(
                task=task,
                status=status,
                breaches=breach_counts.get(task.task_id, 0),
                stars=active,
                ddl_overdue=bool(task.ddl and task.done_at is None and task.ddl <= now),
            )
        )
    return out


def task_detail(session: Session, task_id: str | int) -> tuple[Task, list[Star]]:
    task = _task(session, task_id)
    return task, session.state.stars.for_task(task.task_id)


def report(session: Session, kind: str = "week", month: str | None = None) -> stats.Report:
    """周报 / 月报。统计关闭时抛 InputError。"""
    if not session.stats_enabled:
        raise InputError("统计已关闭，可在设置里重新打开")
    now = session.now()
    if kind == "month":
        try:
            bucket = stats.month_bounds(now, month)
        except ValueError as exc:
            raise InputError(str(exc)) from None
    else:
        bucket = stats.week_bounds(now)
    title = (
        f"{bucket[0].year} 年 {bucket[0].month} 月"
        if kind == "month"
        else stats.iso_week_label(bucket[0])
    )
    return stats.build_report(session.state, bucket, title, now)


def set_stats(session: Session, enabled: bool) -> None:
    session.set_config(stats_enabled=enabled)


# ------------------------------------------------------------------ 语录

PHRASES_FILE = "phrases.txt"

DEFAULT_PHRASES = [
    "今天你 JOT 了没",
    "随手记一条",
    "答应自己的事，记一笔",
    "一件一件，总会做完",
    "集中力量，逐个击破",
    "期待勾选的瞬间",
]

_PHRASES_HEADER = """# 顶部这句话就从这里取，一行一条，# 开头的行会被忽略。
# 想自己加词条，直接在下面添一行、保存、再打开程序即可。

"""


def phrases(session: Session) -> list[str]:
    """读数据目录里的 phrases.txt；没有就按默认内容创建一份，方便用户自己改。"""
    path = session.store.home / PHRASES_FILE
    if not path.exists():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                _PHRASES_HEADER + "\n".join(DEFAULT_PHRASES) + "\n", encoding="utf-8"
            )
        except OSError:
            return list(DEFAULT_PHRASES)

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return list(DEFAULT_PHRASES)

    picked = [
        line.strip()
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    ]
    # 旧版本会把待办标题追加成「今天你X了没」并落盘；现在改成按未完成待办动态生成。
    # 顺手把文件里这些残留（以及被删掉的旧默认句）清掉，用户自己写的句子不动。
    cleaned_lines: list[str] = []
    dirty = False
    for raw in lines:
        text = raw.strip()
        if text in LEGACY_DEFAULTS or (
            text and text not in DEFAULT_PHRASES and _looks_like_task_phrase(text)
        ):
            dirty = True
            continue
        cleaned_lines.append(raw)
    if dirty:
        # 迁移旧文件时，把当前默认句里缺的补上（顺便把新增的两句带过来）
        present = {line.strip() for line in cleaned_lines}
        for default in DEFAULT_PHRASES:
            if default not in present:
                cleaned_lines.append(default)
        try:
            path.write_text("\n".join(cleaned_lines).rstrip("\n") + "\n", encoding="utf-8")
        except OSError:
            pass
        # 迁移之后立刻按新内容返回，别让第一次读的人少看到几句
        kept = [
            line.strip()
            for line in cleaned_lines
            if line.strip() and not line.strip().startswith("#")
        ]

    kept = [
        line for line in picked
        if line in DEFAULT_PHRASES or not _looks_like_task_phrase(line)
    ]
    kept = [line for line in kept if line not in LEGACY_DEFAULTS]
    return kept or list(DEFAULT_PHRASES)


#: 由待办标题派生的句子——两个模板，都只在待办未完成时出现
PHRASE_TEMPLATES = (
    "今天你{title}了没",
    "别忘了{title}",
)
#: 只有两个字的待办名才好意思用这一句（「我画地为牢啊，高数！」）
PHRASE_TEMPLATE_TWO_CHAR = "我画地为牢啊，{title}！"
#: 太长的标题塞进语录会变成一句念不完的话，超过这个长度就不生成
PHRASE_MAX_TITLE = 12
#: 静态句子（含用户自己写的）的权重基准
PHRASE_STATIC_WEIGHT = 1.0
#: 待办派生句整组占语录池的目标比例（不论有几条待办、几个模板）
PHRASE_TASK_SHARE = 0.10
#: 统计句整组占语录池的目标比例
PHRASE_STAT_SHARE = 0.15

_TASK_PHRASE = re.compile(r"^今天你.+了没$")


def _looks_like_task_phrase(text: str) -> bool:
    return bool(_TASK_PHRASE.match(text))


#: 早期版本写在默认语录里、后来被删掉的三句——遇到就从文件里清掉
LEGACY_DEFAULTS = {
    "先记下来，再想怎么做",
    "写下来就成功了一半",
    "别让它只是个念头",
}


@dataclass
class Phrase:
    """一条可以显示在顶部的句子，带出现权重。"""

    text: str
    weight: float = PHRASE_STATIC_WEIGHT
    kind: str = "static"  # static | task | stat


def phrase_pool(session: Session) -> list[Phrase]:
    """语录池 = 静态句子 + 未完成待办派生的句子 + 实时统计句。

    两类动态句子按**目标占比**分配权重（待办句 10%、统计句 15%），
    所以不论有几条待办、几句统计，它们的合计份额都是稳定的。
    """
    static = [Phrase(text=text) for text in phrases(session)]
    base = sum(p.weight for p in static) or PHRASE_STATIC_WEIGHT

    state = session.state
    now = session.now()

    task_phrases: list[Phrase] = []
    for task in state.visible_tasks():
        if task.done_at is not None:
            continue
        title = task.title.strip()
        if 1 <= len(title) <= PHRASE_MAX_TITLE:
            for template in PHRASE_TEMPLATES:
                task_phrases.append(Phrase(template.format(title=title), 0.0, "task"))
            if len(title) == 2:
                task_phrases.append(
                    Phrase(PHRASE_TEMPLATE_TWO_CHAR.format(title=title), 0.0, "task")
                )

    stat_phrases: list[Phrase] = []
    today_left = this_week_left = 0
    for task in state.visible_tasks():
        for star in state.stars.active_for_task(task.task_id, now):
            if int(star.level) == int(StarLevel.L1):
                today_left += 1
            elif int(star.level) == int(StarLevel.L2):
                this_week_left += 1
    if today_left:
        stat_phrases.append(Phrase(f"今日待办剩余{today_left}条", 0.0, "stat"))
    if this_week_left:
        stat_phrases.append(Phrase(f"本周待办剩余{this_week_left}条", 0.0, "stat"))

    done_today = sum(
        1
        for task in state.tasks.values()
        if task.done_at is not None and task.done_at.date() == now.date()
    )
    if done_today:
        stat_phrases.append(Phrase(f"今日已完成{done_today}条", 0.0, "stat"))

    # 按「实际存在的那几类」分账：某类为空时，它的份额不会被别类白吃掉，
    # 这样每一类只要出现，占比就是既定的（待办 10%、统计 15%）。
    shares = 0.0
    if task_phrases:
        shares += PHRASE_TASK_SHARE
    if stat_phrases:
        shares += PHRASE_STAT_SHARE
    rest = 1.0 - shares
    grand = base / rest if rest > 0.01 else base

    if task_phrases:
        each = grand * PHRASE_TASK_SHARE / len(task_phrases)
        for phrase in task_phrases:
            phrase.weight = each
    if stat_phrases:
        each = grand * PHRASE_STAT_SHARE / len(stat_phrases)
        for phrase in stat_phrases:
            phrase.weight = each

    return static + task_phrases + stat_phrases

# ------------------------------------------------------------------ 查询


def rows(session: Session, include_done: bool = False,
         only_starred: bool = False) -> list[Row]:
    """清单数据：已按要求排好序，界面层只管显示。"""
    now = session.now()
    tasks = [t for t in session.state.visible_tasks() if include_done or t.done_at is None]
    if only_starred:
        tasks = [t for t in tasks if session.state.stars.active_for_task(t.task_id, now)]

    breach_counts = stats.task_breach_counts(session.state) if session.stats_enabled else {}

    def sort_key(task: Task):
        active = session.state.stars.active_for_task(task.task_id, now)
        soonest = min((s.expires_at for s in active), default=None)
        risk = (soonest - now).total_seconds() if soonest else float("inf")
        ddl = (task.ddl - now).total_seconds() if task.ddl else float("inf")
        order = int(task.task_id) if task.task_id.isdigit() else 0
        return (0 if active else 1, risk, ddl, -task.imp, order)

    out: list[Row] = []
    for task in sorted(tasks, key=sort_key):
        active = session.state.stars.active_for_task(task.task_id, now)
        status = "已完成" if task.done_at else ("已删除" if task.deleted else "未完成")
        out.append(
            Row(
                task=task,
                status=status,
                breaches=breach_counts.get(task.task_id, 0),
                stars=active,
                ddl_overdue=bool(task.ddl and task.done_at is None and task.ddl <= now),
            )
        )
    return out


def task_detail(session: Session, task_id: str | int) -> tuple[Task, list[Star]]:
    task = _task(session, task_id)
    return task, session.state.stars.for_task(task.task_id)


def report(session: Session, kind: str = "week", month: str | None = None) -> stats.Report:
    """周报 / 月报。统计关闭时抛 InputError。"""
    if not session.stats_enabled:
        raise InputError("统计已关闭，可在设置里重新打开")
    now = session.now()
    if kind == "month":
        try:
            bucket = stats.month_bounds(now, month)
        except ValueError as exc:
            raise InputError(str(exc)) from None
    else:
        bucket = stats.week_bounds(now)
    title = (
        f"{bucket[0].year} 年 {bucket[0].month} 月"
        if kind == "month"
        else stats.iso_week_label(bucket[0])
    )
    return stats.build_report(session.state, bucket, title, now)


def set_stats(session: Session, enabled: bool) -> None:
    session.set_config(stats_enabled=enabled)


# ------------------------------------------------------------------ 语录

PHRASES_FILE = "phrases.txt"

DEFAULT_PHRASES = [
    "今天你 JOT 了没",
    "随手记一条",
    "答应自己的事，记一笔",
    "一件一件，总会做完",
    "集中力量，逐个击破",
    "期待勾选的瞬间",
]

_PHRASES_HEADER = """# 顶部这句话就从这里取，一行一条，# 开头的行会被忽略。
# 想自己加词条，直接在下面添一行、保存、再打开程序即可。

"""


def phrases(session: Session) -> list[str]:
    """读数据目录里的 phrases.txt；没有就按默认内容创建一份，方便用户自己改。"""
    path = session.store.home / PHRASES_FILE
    if not path.exists():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                _PHRASES_HEADER + "\n".join(DEFAULT_PHRASES) + "\n", encoding="utf-8"
            )
        except OSError:
            return list(DEFAULT_PHRASES)

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return list(DEFAULT_PHRASES)

    picked = [
        line.strip()
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    ]
    # 旧版本会把待办标题追加成「今天你X了没」并落盘；现在改成按未完成待办动态生成。
    # 顺手把文件里这些残留（以及被删掉的旧默认句）清掉，用户自己写的句子不动。
    cleaned_lines: list[str] = []
    dirty = False
    for raw in lines:
        text = raw.strip()
        if text in LEGACY_DEFAULTS or (
            text and text not in DEFAULT_PHRASES and _looks_like_task_phrase(text)
        ):
            dirty = True
            continue
        cleaned_lines.append(raw)
    if dirty:
        # 迁移旧文件时，把当前默认句里缺的补上（顺便把新增的两句带过来）
        present = {line.strip() for line in cleaned_lines}
        for default in DEFAULT_PHRASES:
            if default not in present:
                cleaned_lines.append(default)
        try:
            path.write_text("\n".join(cleaned_lines).rstrip("\n") + "\n", encoding="utf-8")
        except OSError:
            pass
        # 迁移之后立刻按新内容返回，别让第一次读的人少看到几句
        kept = [
            line.strip()
            for line in cleaned_lines
            if line.strip() and not line.strip().startswith("#")
        ]

    kept = [
        line for line in picked
        if line in DEFAULT_PHRASES or not _looks_like_task_phrase(line)
    ]
    kept = [line for line in kept if line not in LEGACY_DEFAULTS]
    return kept or list(DEFAULT_PHRASES)


#: 由待办标题派生的句子——两个模板，都只在待办未完成时出现
PHRASE_TEMPLATES = (
    "今天你{title}了没",
    "别忘了{title}",
)
#: 只有两个字的待办名才好意思用这一句（「我画地为牢啊，高数！」）
PHRASE_TEMPLATE_TWO_CHAR = "我画地为牢啊，{title}！"
#: 太长的标题塞进语录会变成一句念不完的话，超过这个长度就不生成
PHRASE_MAX_TITLE = 12
#: 静态句子（含用户自己写的）的权重基准
PHRASE_STATIC_WEIGHT = 1.0
#: 待办派生句整组占语录池的目标比例（不论有几条待办、几个模板）
PHRASE_TASK_SHARE = 0.10
#: 统计句整组占语录池的目标比例
PHRASE_STAT_SHARE = 0.15

_TASK_PHRASE = re.compile(r"^今天你.+了没$")


def _looks_like_task_phrase(text: str) -> bool:
    return bool(_TASK_PHRASE.match(text))


#: 早期版本写在默认语录里、后来被删掉的三句——遇到就从文件里清掉
LEGACY_DEFAULTS = {
    "先记下来，再想怎么做",
    "写下来就成功了一半",
    "别让它只是个念头",
}


@dataclass
class Phrase:
    """一条可以显示在顶部的句子，带出现权重。"""

    text: str
    weight: float = PHRASE_STATIC_WEIGHT
    kind: str = "static"  # static | task | stat


# ------------------------------------------------------------------ 查询


def rows(session: Session, include_done: bool = False,
         only_starred: bool = False) -> list[Row]:
    """清单数据：已按要求排好序，界面层只管显示。"""
    now = session.now()
    tasks = [t for t in session.state.visible_tasks() if include_done or t.done_at is None]
    if only_starred:
        tasks = [t for t in tasks if session.state.stars.active_for_task(t.task_id, now)]

    breach_counts = stats.task_breach_counts(session.state) if session.stats_enabled else {}

    def sort_key(task: Task):
        active = session.state.stars.active_for_task(task.task_id, now)
        soonest = min((s.expires_at for s in active), default=None)
        risk = (soonest - now).total_seconds() if soonest else float("inf")
        ddl = (task.ddl - now).total_seconds() if task.ddl else float("inf")
        order = int(task.task_id) if task.task_id.isdigit() else 0
        return (0 if active else 1, risk, ddl, -task.imp, order)

    out: list[Row] = []
    for task in sorted(tasks, key=sort_key):
        active = session.state.stars.active_for_task(task.task_id, now)
        status = "已完成" if task.done_at else ("已删除" if task.deleted else "未完成")
        out.append(
            Row(
                task=task,
                status=status,
                breaches=breach_counts.get(task.task_id, 0),
                stars=active,
                ddl_overdue=bool(task.ddl and task.done_at is None and task.ddl <= now),
            )
        )
    return out


def task_detail(session: Session, task_id: str | int) -> tuple[Task, list[Star]]:
    task = _task(session, task_id)
    return task, session.state.stars.for_task(task.task_id)


def report(session: Session, kind: str = "week", month: str | None = None) -> stats.Report:
    """周报 / 月报。统计关闭时抛 InputError。"""
    if not session.stats_enabled:
        raise InputError("统计已关闭，可在设置里重新打开")
    now = session.now()
    if kind == "month":
        try:
            bucket = stats.month_bounds(now, month)
        except ValueError as exc:
            raise InputError(str(exc)) from None
    else:
        bucket = stats.week_bounds(now)
    title = (
        f"{bucket[0].year} 年 {bucket[0].month} 月"
        if kind == "month"
        else stats.iso_week_label(bucket[0])
    )
    return stats.build_report(session.state, bucket, title, now)


def set_stats(session: Session, enabled: bool) -> None:
    session.set_config(stats_enabled=enabled)


# ------------------------------------------------------------------ 语录

PHRASES_FILE = "phrases.txt"

DEFAULT_PHRASES = [
    "今天你 JOT 了没",
    "随手记一条",
    "答应自己的事，记一笔",
    "一件一件，总会做完",
    "集中力量，逐个击破",
    "期待勾选的瞬间",
]

_PHRASES_HEADER = """# 顶部这句话就从这里取，一行一条，# 开头的行会被忽略。
# 想自己加词条，直接在下面添一行、保存、再打开程序即可。

"""


def phrases(session: Session) -> list[str]:
    """读数据目录里的 phrases.txt；没有就按默认内容创建一份，方便用户自己改。"""
    path = session.store.home / PHRASES_FILE
    if not path.exists():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                _PHRASES_HEADER + "\n".join(DEFAULT_PHRASES) + "\n", encoding="utf-8"
            )
        except OSError:
            return list(DEFAULT_PHRASES)

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return list(DEFAULT_PHRASES)

    picked = [
        line.strip()
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    ]
    # 旧版本会把待办标题追加成「今天你X了没」并落盘；现在改成按未完成待办动态生成。
    # 顺手把文件里这些残留（以及被删掉的旧默认句）清掉，用户自己写的句子不动。
    cleaned_lines: list[str] = []
    dirty = False
    for raw in lines:
        text = raw.strip()
        if text in LEGACY_DEFAULTS or (
            text and text not in DEFAULT_PHRASES and _looks_like_task_phrase(text)
        ):
            dirty = True
            continue
        cleaned_lines.append(raw)
    if dirty:
        # 迁移旧文件时，把当前默认句里缺的补上（顺便把新增的两句带过来）
        present = {line.strip() for line in cleaned_lines}
        for default in DEFAULT_PHRASES:
            if default not in present:
                cleaned_lines.append(default)
        try:
            path.write_text("\n".join(cleaned_lines).rstrip("\n") + "\n", encoding="utf-8")
        except OSError:
            pass
        # 迁移之后立刻按新内容返回，别让第一次读的人少看到几句
        kept = [
            line.strip()
            for line in cleaned_lines
            if line.strip() and not line.strip().startswith("#")
        ]

    kept = [
        line for line in picked
        if line in DEFAULT_PHRASES or not _looks_like_task_phrase(line)
    ]
    kept = [line for line in kept if line not in LEGACY_DEFAULTS]
    return kept or list(DEFAULT_PHRASES)


#: 记一条待办时，顺手往语录库塞一句「今天你 xxx 了没」
PHRASE_TEMPLATE = "今天你{title}了没"
#: 太长的标题塞进语录会变成一句话念不完，超过这个长度就不收了
PHRASE_MAX_TITLE = 12


def _remember_phrase(session: Session, title: str) -> None:
    """把新待办揉进语录库；重复的不再加，写不进去也不影响记待办。"""
    text = PHRASE_TEMPLATE.format(title=title)
    path = session.store.home / PHRASES_FILE
    phrases(session)  # 保证文件存在（第一次会自动创建）
    try:
        existing = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if any(line.strip() == text for line in existing):
        return
    try:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except OSError:
        return
