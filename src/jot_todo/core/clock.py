"""时间源。

所有需要「现在几点」的地方都必须通过 Clock 拿时间，禁止直接调 `datetime.now()`。
否则测试就无法把时间拨到「星标刚过期」的那一秒，第 1 步的核心行为也就无法验证。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from .model import require_aware


class Clock(Protocol):
    """时间源接口。任何实现了 `now()` 的对象都可以用。"""

    def now(self) -> datetime:
        """返回**带时区**的当前时刻。"""
        ...


class SystemClock:
    """真实时钟：用于命令行运行时。"""

    def now(self) -> datetime:
        return datetime.now().astimezone()


class FixedClock:
    """可手动推进的假时钟：用于测试与演示。

    使用前必须给带时区的时间，避免 naive / aware 混用导致比较抛 TypeError。
    """

    __slots__ = ("_now",)

    def __init__(self, now: datetime) -> None:
        require_aware(now, "FixedClock 的初始时刻")
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: float) -> datetime:
        """向前推进，例如 `clock.advance(hours=5)`。"""
        self._now = self._now + timedelta(**delta)
        return self._now

    def set(self, when: datetime) -> datetime:
        """跳到某个指定时刻。"""
        require_aware(when, "FixedClock.set 的时刻")
        self._now = when
        return self._now
