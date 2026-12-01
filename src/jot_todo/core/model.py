"""核心数据结构：任务、星标，以及「这条星标现在还作不作数」的判定。

本模块是纯逻辑：不读写文件、不获取当前时间（`now` 一律由调用方传入）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, IntEnum

MAX_IMPORTANCE = 5


def require_aware(when: datetime, what: str = "时刻") -> None:
    """要求时间带时区。

    理由：naive datetime 与 aware datetime 比较会抛 TypeError，而磁盘上存的是
    带偏移的 ISO8601。这里提前拦住，比让错误在别处炸开更容易排查。
    """
    if not isinstance(when, datetime):
        raise TypeError(f"{what}必须是 datetime，收到 {type(when).__name__}")
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError(f"{what}必须带时区（例如 +08:00），收到 naive 时间 {when!r}")


class StarLevel(IntEnum):
    """星标等级。等级只决定**默认窗口**，可被 `--window` 覆盖。"""

    L1 = 1  # 今天
    L2 = 2  # 这周
    L3 = 3  # 自定义

    @property
    def label(self) -> str:
        return {1: "今天", 2: "这周", 3: "自定义"}[self.value]


class StarResult(str, Enum):
    """一条星标的结算结果（DESIGN 4.1 的状态机）。"""

    ACTIVE = "active"          # 有效，等待完成或到期
    FULFILLED = "fulfilled"    # 到期前完成
    MISSED = "missed"          # 到期仍未完成
    SUPERSEDED = "superseded"  # 同等级被重新星标（改期），不算违约
    CANCELLED = "cancelled"    # 手动取消，不算违约但计入达成率分母
    ABANDONED = "abandoned"    # 任务被删除，算违约


#: 计入「违约」的结果：**只有「到期没做完」这一种**（DESIGN 5.2 / v0.7）
#: 手动取消、删除任务都只是「撤回承诺」，不计违约；`abandoned` 仅为兼容旧日志保留，
#: 从 v0.7 起不再产生。
BREACH_RESULTS: tuple[StarResult, ...] = (StarResult.MISSED,)

#: 计入「承诺数 N」（达成率分母）的结果（统计口径 5.2）
COMMITMENT_RESULTS: tuple[StarResult, ...] = (
    StarResult.FULFILLED,
    StarResult.MISSED,
    StarResult.CANCELLED,
    StarResult.ABANDONED,  # 历史遗留
)


def is_active(star: "Star", now: datetime) -> bool:
    """这条星标此刻是否仍然有效。

    两个条件缺一不可：

    1. 状态仍是 `active`——已被结算为 missed / cancelled 的记录，即使时间
       还落在窗口内也不算数；
    2. 当前时刻落在**半开区间** `[set_at, expires_at)` 内——
       `now == expires_at` 的那一刻即视为到期（DESIGN 2.1）。
    """
    if star.result is not StarResult.ACTIVE:
        return False
    return star.set_at <= now < star.expires_at


def is_breach(star: "Star") -> bool:
    """这条星标是否已构成一次违约。"""
    return star.result in BREACH_RESULTS


def counts_for_commitment(star: "Star") -> bool:
    """这条星标是否计入达成率分母。"""
    return star.result in COMMITMENT_RESULTS


@dataclass
class Task:
    """一件事。"""

    task_id: str
    title: str
    created_at: datetime
    ddl: datetime | None = None
    imp: int = 3
    est_min: int | None = None
    done_at: datetime | None = None
    deleted: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)
    #: 实际用时（分钟），只在 `done --spend` 给出时才有值（DESIGN 5.4）
    spend_min: int | None = None
    #: `auto`（当场打钩）或 `manual`（事后补记），不参与构造与相等比较
    done_at_source: str | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        require_aware(self.created_at, "任务的创建时刻")
        if self.ddl is not None:
            require_aware(self.ddl, "ddl")
        if not 1 <= self.imp <= MAX_IMPORTANCE:
            raise ValueError(f"重要性必须在 1..{MAX_IMPORTANCE}，收到 {self.imp}")
        if self.est_min is not None and self.est_min <= 0:
            raise ValueError(f"预估用时必须为正的分钟数，收到 {self.est_min}")

    @property
    def is_open(self) -> bool:
        """还没完成、也还没被删掉——只有这种任务允许被星标。"""
        return self.done_at is None and not self.deleted

    def mark_done(self, done_at: datetime, now: datetime, source: str = "auto") -> None:
        """打钩。

        `now` 由调用方传入（通常就是 `clock.now()`），这样「不能填未来」这条
        校验也可以在测试里被固定住。
        """
        require_aware(done_at, "完成时刻")
        require_aware(now, "当前时刻")
        if source not in ("auto", "manual"):
            raise ValueError(f"source 只能是 auto / manual，收到 {source}")
        if self.done_at is not None:
            raise ValueError("该任务已完成，不能重复打钩（要改时间请先 undone）")
        if done_at > now:
            raise ValueError("完成时刻不能是未来")
        if done_at < self.created_at:
            raise ValueError("完成时刻不能早于任务创建时刻")
        self.done_at = done_at
        self.done_at_source = source


@dataclass
class Star:
    """一份承诺：在 `expires_at` 之前完成某个任务。

    它不是任务上的一个布尔字段——「这条星标现在还作不作数」由
    `is_active(star, now)` 按时间判定（DESIGN 2.1 / 2.2）。
    """

    star_id: str
    task_id: str
    level: StarLevel
    window_spec: str
    set_at: datetime
    expires_at: datetime
    result: StarResult = StarResult.ACTIVE
    #: 结算时刻。到期结算时**等于 expires_at**，不是程序打开的时刻（DESIGN 5.1）
    settled_at: datetime | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        require_aware(self.set_at, "星标的许下时刻")
        require_aware(self.expires_at, "星标的到期时刻")
        if self.expires_at <= self.set_at:
            raise ValueError(
                "星标的到期时刻必须晚于许下时刻："
                f"set_at={self.set_at.isoformat()} expires_at={self.expires_at.isoformat()}"
            )

    @property
    def is_settled(self) -> bool:
        return self.result is not StarResult.ACTIVE

    def __str__(self) -> str:
        window = f"{self.set_at:%m-%d %H:%M:%S} → {self.expires_at:%m-%d %H:%M:%S}"
        return f"L{self.level.value}「{self.level.label}」{window}"
