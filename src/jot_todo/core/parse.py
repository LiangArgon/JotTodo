"""时间词条解析。

第 2 步只实现最小子集（够把命令行跑起来）：

    Nh / Nm / Nd        相对时长，例如 4h、90m、3d
    今天 / 明天 / 后天   当日 23:59:59
    YYYY-MM-DD          当日 23:59:59
    YYYY-MM-DD HH:MM    精确时刻

第 3 步会在这里补齐完整词条表（本周X / 下周X / 时段词 上午·中午·下午·晚上 /
N 天后 等），并给出歧义处理规则（DESIGN 4.6）。所有函数都接受 `now` 注入，
禁止内部调用 `datetime.now()`。
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta

from .model import StarLevel, require_aware

_DURATION = re.compile(r"^(\d+)\s*(m|min|h|d)$", re.IGNORECASE)
_DATE_ONLY = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_DATETIME = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2}):(\d{2})$")

_RELATIVE = {"今天": 0, "明天": 1, "后天": 2}

END_OF_DAY = time(23, 59, 59)


def end_of_day(moment: datetime) -> datetime:
    """当天的 23:59:59（本地时区）。"""
    return moment.replace(hour=23, minute=59, second=59, microsecond=0)


def end_of_week(moment: datetime) -> datetime:
    """本周日 23:59:59；一周从周一算起（DESIGN 3.5）。"""
    monday = moment - timedelta(days=moment.weekday())
    return end_of_day(monday + timedelta(days=6))


def resolve(spec: str, now: datetime) -> datetime:
    """把一个时间词条解析成具体时刻。"""
    require_aware(now, "当前时刻")
    raw = spec.strip()
    if not raw:
        raise ValueError("时间词条不能为空")

    # 相对时长
    m = _DURATION.match(raw)
    if m:
        amount, unit = int(m.group(1)), m.group(2).lower()
        delta = {
            "m": timedelta(minutes=amount),
            "min": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
        }[unit]
        return now + delta

    # 今天 / 明天 / 后天
    if raw in _RELATIVE:
        return end_of_day(now + timedelta(days=_RELATIVE[raw]))

    # YYYY-MM-DD HH:MM
    m = _DATETIME.match(raw)
    if m:
        year, month, day, hour, minute = (int(x) for x in m.groups())
        return datetime(year, month, day, hour, minute, tzinfo=now.tzinfo)

    # YYYY-MM-DD
    m = _DATE_ONLY.match(raw)
    if m:
        year, month, day = (int(x) for x in m.groups())
        return datetime.combine(
            datetime(year, month, day).date(), END_OF_DAY, tzinfo=now.tzinfo
        )

    raise ValueError(
        f"看不懂这个时间：{spec!r}；"
        "目前支持 4h / 90m / 3d、今天 / 明天 / 后天、YYYY-MM-DD[ HH:MM]"
    )


def resolve_window(spec: str | None, level: StarLevel, now: datetime) -> datetime:
    """星标窗口的到期时刻。

    等级决定默认窗口，`--window` 可覆盖（DESIGN 2.3）：
    L1 = 今天 23:59:59，L2 = 本周日 23:59:59，L3 必须显式给出。
    """
    if spec:
        expires = resolve(spec, now)
    elif level is StarLevel.L1:
        expires = end_of_day(now)
    elif level is StarLevel.L2:
        expires = end_of_week(now)
    else:
        raise ValueError("L3（自定义）必须用 --window 给出到期时间")

    if expires <= now:
        raise ValueError(
            f"星标的到期时刻必须晚于现在（现在 {now:%H:%M}，解析得到 {expires:%m-%d %H:%M}）"
            "；窗口已经关闭的承诺没有意义"
        )
    return expires
