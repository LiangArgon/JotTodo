"""第 3 步演示：忘了打钩，也能把承诺救回来。

对应验收判据 A13：今天 15:00 对一条「今天下午」星标的任务执行
`done --at 今天中午`，结算改判为达成，报告里记为「手动补记」。

时间用 FixedClock 拨动，所以随时可以复现。

运行：python examples/demo_step3.py
"""

from __future__ import annotations

import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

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


def run(clock: FixedClock, home: Path, *argv: str) -> None:
    print(f"\n> jot {' '.join(argv)}")
    main(["--data-dir", str(home), *argv], clock=clock)


def main_demo() -> int:
    home = Path(tempfile.gettempdir()) / f"jot-demo3-{uuid.uuid4().hex[:8]}"
    home.mkdir(parents=True, exist_ok=True)
    clock = FixedClock(t("2026-12-02 09:00"))  # 周三早上

    rule("09:00  记一条，说清「今天下午」要交")
    run(clock, home, "add", "交计概报告", "--ddl", "今天下午", "--imp", "5", "--est", "120")

    rule("同时给它一个「四小时内」的承诺")
    run(clock, home, "star", "1", "--level", "3", "--window", "4h")

    rule("13:30  打开程序：承诺已过期，自动结算成违约")
    clock.set(t("2026-12-02 13:30"))
    run(clock, home, "list")

    rule("13:30  其实我 12:00 就做完了，只是忘了打钩 → 补记，改判为达成")
    run(clock, home, "done", "1", "--at", "今天中午", "--spend", "95")

    rule("看这条的账：承诺被改判为达成，且注明是补记")
    run(clock, home, "show", "1")

    rule("再记一条，演示删除保护")
    run(clock, home, "add", "顺手记的一条")
    run(clock, home, "star", "2", "--level", "1")
    run(clock, home, "rm", "2", "--yes")

    print()
    print("── 一句话：纸质本只能记「我做了」，记不了「我答应过什么、什么时候答应的」。")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main_demo())
