"""时间词条解析（DESIGN 4.6）。

`--ddl`、`--window`、`--at` 共用这一个解析器。支持的写法：

**日期词**

    今天 / 今晚 / 明天 / 明早 / 后天
    本周X / 这周X / 周X         X = 一二三四五六日天
    下周X
    周末
    N天后 / N小时后
    4h / 90m / 3d / 3天
    12-25 / 2026-12-25
    12-25 18:00 / 2026-12-25 18:00

**时段词**（可以挂在任意日期词后面）

    上午 = 13:30      中午 = 12:00
    下午 = 18:30      晚上 / 晚 = 23:59:59

单独写日期词时，时刻默认取当天 23:59:59。

**歧义处理**（每条都有测试）

1. `本周X` / `周X` 如果这一天本周已经过去 → 顺延到下周一那一天，并返回提示；
2. `周末` 同理；
3. `12-25` 不写年份时，如果今年这个日子已经过去 → 用明年，并返回提示；
4. `今天上午` 这种指明确日的写法**不顺延**：过去就是过去，由调用方决定是警告还是报错。

所有函数都要求 `now` 由调用方注入，禁止内部调用 `datetime.now()`。
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .model import StarLevel, require_aware

#: 只写日期词时默认的时刻
END_OF_DAY = time(23, 59, 59)

#: 时段词 → 时刻。上午 13:30、下午 18:30 是本项目使用者的自定义习惯（DESIGN 4.6）
PERIODS: dict[str, time] = {
    "上午": time(13, 30),
    "中午": time(12, 0),
    "下午": time(18, 30),
    "晚上": time(23, 59, 59),
    "晚": time(23, 59, 59),
}

_DAY_OFFSETS = {"今天": 0, "明天": 1, "后天": 2}

#: 有固定时刻的日期词：词 → (天数偏移, 时刻)
_FIXED_MOMENTS = {
    "今晚": (0, time(23, 59, 59)),
    "明早": (1, time(9, 0)),
}

_WEEKDAY_CHARS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}

_DURATION = re.compile(r"^(\d+)\s*(分钟|min|m|小时|h|天|d)$")
_FULL_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_MONTH_DAY = re.compile(r"^(\d{1,2})-(\d{1,2})$")
_FULL_DATETIME = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})[ T](\d{1,2}):(\d{2})$")
_MONTH_DAY_TIME = re.compile(r"^(\d{1,2})-(\d{1,2})[ T](\d{1,2}):(\d{2})$")
_REL_DAYS = re.compile(r"^(\d+)\s*天后$")
_REL_HOURS = re.compile(r"^(\d+)\s*小时后$")
_REL_MINUTES = re.compile(r"^(\d+)\s*分钟后$")
_THIS_WEEK = re.compile(r"^(?:本|这)?周([一二三四五六日天])$")
_NEXT_WEEK = re.compile(r"^下周([一二三四五六日天])$")

#: 「明天晚上8点」「本周四晚上6:40」「下午三点半」这类带钟点的写法。
#: 日期与时段都用**穷举**而不是 `.*?`——否则「今晚8点」会被切成「今」+「晚」。
_DATE_TOKEN = (
    r"(?:下周[一二三四五六日天]|本周[一二三四五六日天]|这周[一二三四五六日天]"
    r"|周[一二三四五六日天]|周末|今天|明天|后天|今晚|明早"
    r"|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2})?"
)
_PERIOD_TOKEN = r"(?:凌晨|早上|上午|中午|下午|晚上|晚)?"
_CLOCK = re.compile(
    rf"^(?P<date>{_DATE_TOKEN}){_PERIOD_TOKEN}"
    r"(?P<hour>\d{1,2}|[一二三四五六七八九十两]{1,3})"
    r"(?P<sep>点|:|：)"
    r"(?P<minute>半|\d{1,2}分?|[一二三四五六七八九十]{1,3}分?)?$"
)

#: 中文日期：12月25日 / 2026年12月25日 / 25号
_CN_DATE = re.compile(r"^(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]$")
_DAY_ONLY = re.compile(r"^(\d{1,2})[日号]$")

#: 中文时长：半小时后 / 一小时之后 / 两天后 / 三周后 / 一个月后
_CN_DURATION = re.compile(
    r"^(?P<num>半|[一二三四五六七八九十两]+)\s*个?\s*(?P<unit>小时|钟头|天|日|周|月)后$"
)

#: 输入归一化：把口语写法折算成解析器认的形式
_NORMALIZE = (
    (re.compile(r"礼拜"), "周"),
    (re.compile(r"星期"), "周"),
    (re.compile(r"下个周"), "下周"),
    (re.compile(r"以后|之后"), "后"),
    (re.compile(r"点钟"), "点"),
)


def _normalize(text: str) -> str:
    for pattern, replacement in _NORMALIZE:
        text = pattern.sub(replacement, text)
    return text


_CN_DIGITS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}


def _to_hour(text: str) -> int:
    """`8` / `八` / `十二` / `四十` 都认。"""
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if "十" in text:
        head, _, tail = text.partition("十")
        tens = _CN_DIGITS.get(head, 1) if head else 1
        ones = _CN_DIGITS.get(tail, 0) if tail else 0
        return tens * 10 + ones
    return _CN_DIGITS.get(text, 0)


@dataclass(frozen=True)
class Resolved:
    """解析结果：时刻 + 一句可能需要告诉用户的提示。"""

    moment: datetime
    note: str = ""

    @property
    def has_note(self) -> bool:
        return bool(self.note)


def end_of_day(moment: datetime) -> datetime:
    """当天 23:59:59，保持同一时区。"""
    return moment.replace(hour=23, minute=59, second=59, microsecond=0)


def end_of_week(moment: datetime) -> datetime:
    """本周日 23:59:59；一周从周一算起（DESIGN 3.5）。"""
    monday = moment - timedelta(days=moment.weekday())
    return end_of_day(monday + timedelta(days=6))


def _at(day: date, clock: time, tz) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=tz).replace(
        hour=clock.hour, minute=clock.minute, second=clock.second, microsecond=0
    )


def _shift_years(day: date, years: int) -> date:
    """跨年时处理 2 月 29 日这类情况。"""
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 2 月 29 日 + 1 年
        return day.replace(year=day.year + years, day=28)


def _month_length(day: date) -> int:
    return calendar.monthrange(day.year, day.month)[1]


def _add_months(day: date, months: int) -> date:
    month_index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(month_index, 12)
    return date(year, month + 1, 1)


def _parse_pure_time(raw: str) -> datetime | None:
    """只处理纯时刻，返回 None 表示没听出来。"""
    m = _FULL_DATETIME.match(raw)
    if m:
        y, mo, d, h, mi = (int(x) for x in m.groups())
        return datetime(y, mo, d, h, mi)
    m = _MONTH_DAY_TIME.match(raw)
    if m:
        mo, d, h, mi = (int(x) for x in m.groups())
        return datetime(2000, mo, d, h, mi)  # 年份待补
    return None


def _parse_body(body: str, now: datetime, forward: bool = True) -> Resolved:
    """解析「日期部分」（不含时段词）。

    `forward=True` 面向未来（ddl / window）：本周X 已过就顺延，12-25 已过就按明年。
    `forward=False` 面向过去（`done --at` 补记）：不推，过去就是过去——
    否则「补记昨晚做完」会被算成明年。
    """
    tz = now.tzinfo
    today = now.date()

    # 今天 / 明天 / 后天
    if body in _DAY_OFFSETS:
        day = today + timedelta(days=_DAY_OFFSETS[body])
        return Resolved(_at(day, END_OF_DAY, tz))

    # 今晚 / 明早
    if body in _FIXED_MOMENTS:
        offset, clock = _FIXED_MOMENTS[body]
        day = today + timedelta(days=offset)
        return Resolved(_at(day, clock, tz))

    # 周末
    if body == "周末":
        sunday = today + timedelta(days=6 - now.weekday())
        moment = _at(sunday, END_OF_DAY, tz)
        if forward and moment < now:
            moment += timedelta(days=7)
            return Resolved(moment, "本周末已过，已顺延到下周末")
        return Resolved(moment)

    # 本周X / 这周X / 周X
    m = _THIS_WEEK.match(body)
    if m:
        weekday = _WEEKDAY_CHARS[m.group(1)]
        day = today + timedelta(days=weekday - now.weekday())
        moment = _at(day, END_OF_DAY, tz)
        if forward and moment < now:
            moment += timedelta(days=7)
            return Resolved(moment, f"本周{m.group(1)}已过，已顺延到下{m.group(1)}")
        return Resolved(moment)

    # 下周X
    m = _NEXT_WEEK.match(body)
    if m:
        weekday = _WEEKDAY_CHARS[m.group(1)]
        day = today + timedelta(days=7 - now.weekday() + weekday)
        return Resolved(_at(day, END_OF_DAY, tz))

    # N 天后 / 小时后 / 分钟后
    m = _REL_DAYS.match(body)
    if m:
        return Resolved(end_of_day(now + timedelta(days=int(m.group(1)))))
    m = _REL_HOURS.match(body)
    if m:
        return Resolved(now + timedelta(hours=int(m.group(1))))
    m = _REL_MINUTES.match(body)
    if m:
        return Resolved(now + timedelta(minutes=int(m.group(1))))

    # 中文时长：半小时后 / 一小时之后 / 两天后 / 三周后 / 一个月后
    m = _CN_DURATION.match(body)
    if m:
        num_text = m.group("num")
        unit = m.group("unit")
        amount = 0.5 if num_text == "半" else float(_to_hour(num_text))
        if unit in ("小时", "钟头"):
            return Resolved(now + timedelta(hours=amount))
        if unit in ("天", "日"):
            return Resolved(end_of_day(now + timedelta(days=amount)))
        if unit == "周":
            return Resolved(end_of_day(now + timedelta(days=7 * amount)))
        # 月按 30 天近似，够用且不自作聪明
        return Resolved(end_of_day(now + timedelta(days=30 * amount)), "「一个月」按 30 天算")

    # 12月25日 / 2026年12月25日 / 25号
    m = _CN_DATE.match(body)
    if m:
        year_text, month_text, day_text = m.groups()
        year = int(year_text) if year_text else now.year
        moment = _at(date(year, int(month_text), int(day_text)), END_OF_DAY, tz)
        if not year_text and forward and moment < now:
            target = _shift_years(date(year, int(month_text), int(day_text)), 1)
            return Resolved(
                _at(target, END_OF_DAY, tz), f"{month_text}月{day_text}日今年已过，按明年算"
            )
        return Resolved(moment)

    m = _DAY_ONLY.match(body)
    if m:
        day = int(m.group(1))
        base = date(now.year, now.month, 1)
        days = _month_length(base)
        moment = _at(base.replace(day=min(day, days)), END_OF_DAY, tz)
        if forward and moment < now:
            nxt = _add_months(base, 1)
            moment = _at(nxt.replace(day=min(day, _month_length(nxt))), END_OF_DAY, tz)
            return Resolved(moment, f"{day} 号这个月已过，按下个月算")
        return Resolved(moment)

    # 时长写法：4h / 90m / 3d / 3天
    m = _DURATION.match(body)
    if m:
        amount = int(m.group(1))
        unit = m.group(2)
        if unit in ("分钟", "min", "m"):
            return Resolved(now + timedelta(minutes=amount))
        if unit in ("小时", "h"):
            return Resolved(now + timedelta(hours=amount))
        return Resolved(now + timedelta(days=amount))

    # 完整日期 2026-12-25
    m = _FULL_DATE.match(body)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        return Resolved(_at(date(y, mo, d), END_OF_DAY, tz))

    # 12-25（年份要推断）
    m = _MONTH_DAY.match(body)
    if m:
        mo, d = (int(x) for x in m.groups())
        moment = _at(date(now.year, mo, d), END_OF_DAY, tz)
        if forward and moment < now:
            return Resolved(
                _at(_shift_years(date(now.year, mo, d), 1), END_OF_DAY, tz),
                f"{mo}-{d} 今年已经过去，已按明年算",
            )
        return Resolved(moment)

    raise ValueError(f"看不懂这个时间：{body!r}")


def resolve(spec: str, now: datetime, forward: bool = True) -> Resolved:
    """把词条解析成具体时刻。看不懂就抛 ValueError。

    `forward=False` 用于补记类场景（`done --at`）：过去的时间就按过去算，
    不会因为「今年已经过去」被推到明年。
    """
    require_aware(now, "当前时刻")
    raw = _normalize(spec.strip())
    if not raw:
        raise ValueError("时间词条不能为空")

    # 1) 纯时刻写法（带冒号的），先试，避免被时段词误伤
    pure = _parse_pure_time(raw)
    if pure is not None:
        if pure.year == 2000:  # 来自 12-25 18:00 这种，补年份
            candidate = pure.replace(year=now.year, tzinfo=now.tzinfo)
            if forward and candidate < now:
                year = now.year + 1
                try:
                    candidate = pure.replace(year=year, tzinfo=now.tzinfo)
                except ValueError:  # 2 月 29 日
                    candidate = pure.replace(year=year, day=28, tzinfo=now.tzinfo)
                return Resolved(candidate, f"{raw} 今年已经过去，已按明年算")
            return Resolved(candidate)
        return Resolved(pure.replace(tzinfo=now.tzinfo))

    # 2) 只写时段词，意为「今天 + 这个时段」
    if raw in PERIODS:
        return Resolved(_at(now.date(), PERIODS[raw], now.tzinfo))

    # 2.5) 带具体钟点：明天晚上8点 / 本周四晚上6:40 / 下午三点半 / 8点
    point = _CLOCK.match(raw)
    if point:
        date_part = (point.group("date") or "").strip()
        minute_text = point.group("minute")
        # 时段词被日期词吃掉了（「今晚」「明晚」），但它本身表示傍晚
        evening = "晚" in date_part
        period_word = next(
            (w for w in ("凌晨", "早上", "上午", "中午", "下午", "晚上") if w in raw),
            None,
        )

        if date_part:
            base = _parse_body(date_part, now, forward)
        else:
            base = Resolved(end_of_day(now))

        hour = _to_hour(point.group("hour"))
        if minute_text is None:
            minute = 0
        elif minute_text == "半":
            minute = 30
        else:
            digits = minute_text.rstrip("分")
            minute = int(digits) if digits.isdigit() else _to_hour(digits)

        roll_days = 0
        if (evening or period_word == "晚上") and hour == 12:
            # 「今晚12点」「晚上12点半」说的是午夜，不是中午：记为次日 00:xx
            hour, roll_days = 0, 1
        elif (evening or period_word in ("下午", "晚上")) and hour < 12:
            hour += 12
        elif period_word == "中午" and hour < 11:
            hour += 12
        elif period_word == "凌晨" and hour == 12:
            hour = 0
        elif hour == 24 and minute == 0:
            # 「24点」「明天24:00」= 次日零点
            hour, roll_days = 0, 1

        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError(f"钟点超出范围：{spec.strip()!r}（小时 0–24，分钟 0–59）")

        moment = base.moment.replace(
            hour=hour, minute=minute, second=0, microsecond=0
        ) + timedelta(days=roll_days)
        note = base.note
        if forward and not date_part and moment < now:
            # 只说「8点」而今天 8 点已过 → 按明天算
            moment += timedelta(days=1)
            note = "今天这个钟点已经过了，按明天算"
        return Resolved(moment, note)

    # 3) 拆出末尾的时段词，例如「今天下午」「本周五上午」
    for word in sorted(PERIODS, key=len, reverse=True):
        if raw.endswith(word) and len(raw) > len(word):
            candidate_body = raw[: -len(word)].strip()
            try:
                parsed_body = _parse_body(candidate_body, now, forward)
            except ValueError:
                continue
            period = PERIODS[word]
            # 时段词覆盖时刻，日期沿用 body 的结果
            return Resolved(
                parsed_body.moment.replace(
                    hour=period.hour, minute=period.minute, second=period.second
                ),
                parsed_body.note,
            )

    # 4) 没有时段词，按日期部分解析
    return _parse_body(raw, now, forward)


def resolve_window(spec: str | None, level: StarLevel, now: datetime) -> Resolved:
    """星标窗口的到期时刻。

    等级决定默认窗口，`--window` 可覆盖（DESIGN 2.3）：
    L1 = 今天 23:59:59，L2 = 本周日 23:59:59，L3 必须显式给出。
    """
    if spec:
        resolved = resolve(spec, now)
    elif level is StarLevel.L1:
        resolved = Resolved(end_of_day(now))
    elif level is StarLevel.L2:
        resolved = Resolved(end_of_week(now))
    else:
        raise ValueError("L3（自定义）必须用 --window 给出到期时间")

    if resolved.moment <= now:
        raise ValueError(
            f"星标的到期时刻必须晚于现在（现在 {now:%H:%M}，"
            f"「{spec or level.label}」解析得到 {resolved.moment:%m-%d %H:%M}）；"
            "窗口已经关闭的承诺没有意义"
        )
    return resolved
