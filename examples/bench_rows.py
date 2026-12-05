"""清单一页的耗时实验：为什么要把「按任务找星标」改成一次扫描。

出题/评阅时常见的问题是「你用了最小堆，可它真的更快吗」。
这个脚本只测 `service.rows()`——清单页每次刷新都要跑一遍的路径。

    python examples/bench_rows.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo import service
from jot_todo.core.clock import FixedClock
from jot_todo.store.session import Session

TZ = timezone(timedelta(hours=8))


def build(home: Path, count: int) -> None:
    clock = FixedClock(datetime(2026, 12, 2, 9, 0, tzinfo=TZ))
    with Session.open(home=home, clock=clock) as session:
        for index in range(count):
            task = service.add(session, f"任务{index}")
            service.star(session, task.task.task_id, 3, "4h")


def measure(home: Path, count: int) -> float:
    clock = FixedClock(datetime(2026, 12, 2, 9, 0, tzinfo=TZ))
    with Session.open(home=home, clock=clock) as session:
        began = time.perf_counter()
        service.rows(session)
        return (time.perf_counter() - began) * 1000


def main() -> None:
    print(f"{'条数':>6}  {'清单耗时(ms)':>12}")
    previous = None
    for count in (500, 1000, 2000):
        # 不用 TemporaryDirectory：个别受限环境里它建出的目录不可写
        home = Path(tempfile.gettempdir()) / f"jot-bench-{uuid.uuid4().hex[:8]}"
        try:
            build(home, count)
            cost = measure(home, count)
        finally:
            shutil.rmtree(home, ignore_errors=True)
        ratio = "" if previous is None else f"   （×{cost / previous:.1f}）"
        print(f"{count:>6}  {cost:>12.1f}{ratio}")
        previous = cost
    print("\n线性增长说明清单只扫一遍星标；若接近 ×4，说明又退回了「每个任务扫全表」。")


if __name__ == "__main__":
    main()