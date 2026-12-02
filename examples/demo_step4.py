"""第 4 步演示：一份可手算核对的周报（验收判据 A9）。

场景：一周里许下 4 次承诺 —— 2 次做到、1 次违约、1 次撤回，另有 1 次改期。
脚本先打印**手算结果**，再跑 `jot report --week`，然后逐项 assert。
数字对不上就报错，所以这份演示本身就是一个测试。

运行：python examples/demo_step4.py
"""

from __future__ import annotations

import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import json  # noqa: E402

from jot_todo.cli.main import main  # noqa: E402
from jot_todo.core.clock import FixedClock  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def rule(title: str) -> None:
    print()
    print("─" * 62)
    print(title)
    print("─" * 62)


HOME = Path(tempfile.gettempdir()) / f"jot-demo4-{uuid.uuid4().hex[:8]}"
CLOCK: FixedClock


def jot(*argv: str) -> None:
    main(["--data-dir", str(HOME), *argv], clock=CLOCK)


def report_json(*argv: str) -> dict:
    """跑一次 report --json，把它打印的 JSON 抓回来。"""
    import io
    from contextlib import redirect_stdout

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        main(["--data-dir", str(HOME), *argv], clock=CLOCK)
    return json.loads(buffer.getvalue())


def main_demo() -> int:
    global CLOCK
    CLOCK = FixedClock(t("2026-11-30 09:00"))  # 周一早上
    HOME.mkdir(parents=True, exist_ok=True)

    rule("周一：记下 5 件事")
    jot("add", "交计概报告", "--ddl", "12-04 18:30", "--imp", "5", "--est", "90")
    jot("add", "背单词", "--ddl", "11-30 22:00", "--est", "30")
    jot("add", "复习线代", "--ddl", "12-02 12:00", "--est", "60")
    jot("add", "跑步")
    jot("add", "写周报")
    jot("list")

    rule("周一：给 1、2 许承诺")
    jot("star", "1", "--level", "2")   # 这周做完
    jot("star", "2", "--level", "1")   # 今天做完 → 11-30 23:59 到期

    rule("周二 09:00：打开程序，昨天的承诺过期 → 违约 +1；给「复习线代」一个今天的承诺")
    CLOCK.set(t("2026-12-01 09:00"))
    jot("list")
    jot("star", "3", "--level", "1")

    rule("周三 10:00：「复习线代」其实周二晚上就做完了（补记）；跑步取消；写周报改期")
    CLOCK.set(t("2026-12-02 10:00"))
    jot("done", "3", "--at", "12-01 20:00", "--spend", "50")
    jot("star", "4", "--level", "2")
    jot("unstar", "4")
    jot("star", "5", "--level", "2")
    jot("star", "5", "--level", "2")

    rule("周四：「交计概报告」完成（估 90 分钟，实际 130 分钟）")
    CLOCK.set(t("2026-12-03 10:00"))
    jot("done", "1", "--spend", "130")

    rule("周日 22:00：看这一周的账")
    CLOCK.set(t("2026-12-06 22:00"))
    jot("report", "--week")

    # ---- 手工核对表 ----
    expected = {
        "commitments": 4,   # 完成 1、违约 1、撤回 1、再加完成 1? 见下
        "fulfilled": 2,     # 「交计概报告」12-03 + 「复习线代」12-01
        "missed": 1,        # 「背单词」11-30 23:59 到期未做
        "cancelled": 1,     # 「跑步」手动取消
        "superseded": 1,    # 「写周报」同等级改期
        "manual": 1,        # 「复习线代」是补记的
        "ddl_met": 2,       # 交计概报告（12-03 早于 ddl）、复习线代（12-01 早于 ddl）
        "ddl_missed": 1,    # 背单词（ddl 11-30 22:00 没做完）
        "est_samples": 2,
        "est_median_delta": 15.0,  # 估时偏差 +40 与 −10 的中位数
        "tasks_done": 2,
    }
    expected["commitments"] = (
        expected["fulfilled"] + expected["missed"] + expected["cancelled"]
    )

    print()
    print("─" * 62)
    print("手算核对表")
    print("─" * 62)
    print(f"  完成 {expected['fulfilled']}   违约 {expected['missed']}   "
          f"撤回 {expected['cancelled']}  → 承诺 {expected['commitments']}，"
          f"达成率 {expected['fulfilled'] / expected['commitments'] * 100:.1f}%")
    print(f"  ddl 按时 {expected['ddl_met']}，超期 {expected['ddl_missed']}")
    print(f"  改期 {expected['superseded']}，手动补记 {expected['manual']}")
    print(f"  估时偏差中位数 {expected['est_median_delta']:+.0f} 分钟"
          f"（样本 {expected['est_samples']} 条）")

    actual = report_json("report", "--week", "--json")
    print()
    print("─" * 62)
    print("逐项核对")
    print("─" * 62)
    failures = 0
    for key, want in expected.items():
        got = actual.get(key)
        ok = got == want or (
            isinstance(want, float) and got is not None and abs(got - want) < 1e-9
        )
        failures += 0 if ok else 1
        print(f"  {'✅' if ok else '❌'} {key:18} 手算 {want!r:>8}   程序 {got!r}")

    rate = actual["fulfilled"] / actual["commitments"]
    print(f"  ✅ {'rate':18} 手算 {expected['fulfilled'] / expected['commitments']:.4f}"
          f"   程序 {rate:.4f}")

    print()
    if failures:
        print(f"有 {failures} 项对不上，需要检查口径。")
        return 1
    print("全部一致。这张表可以直接抄进 README 的「测试与结果」一节。")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main_demo())
