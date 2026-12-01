"""第 1 步演示：星标到期会自动消失，违约记在原到期时刻。

对应验收判据 A5：

    造一条 `--window 4h` 的星标，把时间注入到 5 小时后：
    星标消失、违约 +1、`settled_at` 等于原 `expires_at`

运行：python examples/demo_step1.py
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.core.clock import FixedClock  # noqa: E402
from jot_todo.core.model import Star, StarLevel, StarResult, Task, is_active  # noqa: E402
from jot_todo.core.settle import StarBook  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def rule(title: str = "") -> None:
    print()
    print("─" * 62)
    if title:
        print(title)
        print("─" * 62)


def show_active(book: StarBook, now: datetime) -> None:
    stars = book.active(now)
    if not stars:
        print("   （此刻没有任何有效的星标）")
        return
    for s in stars:
        left = s.expires_at - now
        hours = left.total_seconds() / 3600
        print(f"   有效  {s}   还剩 {hours:.1f} 小时")


def main() -> int:
    clock = FixedClock(t("2026-12-01 09:00"))
    book = StarBook()

    rule("09:00  随手记一条，并许下两份承诺")
    task = Task(
        task_id="t1",
        title="写计概报告",
        created_at=clock.now(),
        ddl=t("2026-12-01 18:30"),  # jot --ddl 今天下午
        imp=4,
        est_min=90,
    )
    print(f"   jot \"{task.title}\" --ddl 今天下午 --imp 4 --est 90")
    print(f"   ddl = {task.ddl:%Y-%m-%d %H:%M}（今天下午 18:30）")

    today = Star(
        star_id="s-today",
        task_id=task.task_id,
        level=StarLevel.L1,
        window_spec="今天",
        set_at=clock.now(),
        expires_at=t("2026-12-01 23:59:59"),
    )
    four_hours = Star(
        star_id="s-4h",
        task_id=task.task_id,
        level=StarLevel.L3,
        window_spec="4h",
        set_at=clock.now(),
        expires_at=t("2026-12-01 13:00"),
    )
    print()
    print(f"   jot star t1 --level 1          → {today}")
    print(f"   jot star t1 --level 3 --window 4h → {four_hours}")
    book.add(today)
    book.add(four_hours)

    rule("此刻（09:00）有效星标")
    show_active(book, clock.now())

    rule("时间推进 5 小时 → 14:00（4 小时窗口已过 1 小时）")
    now = clock.advance(hours=5)
    print(f"   now = {now:%Y-%m-%d %H:%M}")

    settled = book.settle(now)
    print(f"\n   结算了 {len(settled)} 条：")
    for s in settled:
        print(f"     {s}  →  {s.result.value}")
        print(f"       记账时刻 settled_at = {s.settled_at:%Y-%m-%d %H:%M}"
              f"（= 原到期时刻，不是现在 {now:%H:%M}）")

    rule("此刻（14:00）有效星标")
    show_active(book, now)
    print(f"\n   4 小时那条还在有效吗？ is_active = {is_active(four_hours, now)}")

    rule("再推进到 12-02 00:00，今天那条也到期")
    now = clock.advance(hours=10)
    print(f"   now = {now:%Y-%m-%d %H:%M}")
    settled = book.settle(now)
    for s in settled:
        print(f"   {s} → {s.result.value}")

    rule("账本")
    counts = book.count_by_result()
    print(f"   有效 {counts[StarResult.ACTIVE]} 条")
    print(
        f"   违约 {book.breaches()} 条"
        f"（missed {counts[StarResult.MISSED]} + abandoned {counts[StarResult.ABANDONED]}）"
    )
    print()
    print("   两份承诺，0 份做到，2 份违约。")
    print("   纸质本只记得你写了什么，不记得你答应过什么。")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
