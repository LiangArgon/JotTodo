"""命令行的端到端行为：把命令翻译成事件的规则是否正确。

对应验收判据 A1–A4、A7，以及 DESIGN 4.4 的「取消打钩后按当前时间重算」。
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jot_todo.cli.main import main  # noqa: E402
from jot_todo.core.clock import FixedClock  # noqa: E402

TZ = timezone(timedelta(hours=8))


def t(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def workdir() -> Path:
    """随机名字的数据目录（不用 tempfile.mkdtemp，理由见 test_store.workdir）。"""
    base = Path(tempfile.gettempdir())
    path = base / f"jot-cli-{os.getpid()}-{uuid.uuid4().hex[:10]}"
    path.mkdir(parents=True, exist_ok=False)
    return path


class CliCase(unittest.TestCase):
    """每个用例一个独立的数据目录 + 一台停在 09:00 的假时钟。"""

    start = "2026-12-02 09:00"

    def setUp(self) -> None:
        self.home = workdir()
        self.clock = FixedClock(t(self.start))

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def jot(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--data-dir", str(self.home), *argv], clock=self.clock)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv: str) -> str:
        code, out, err = self.jot(*argv)
        self.assertEqual(code, 0, f"命令失败：{argv} → {err}")
        return out

    def fails(self, *argv: str) -> str:
        code, _, err = self.jot(*argv)
        self.assertEqual(code, 1, f"本该报错却成功了：{argv}")
        return err

    def detail(self, task_id: str) -> dict:
        return json.loads(self.ok("show", task_id, "--json"))


class BasicFlow(CliCase):

    def test_add_then_list(self) -> None:
        self.assertIn("已记下 #1", self.ok("add", "写计概报告", "--ddl", "明天", "--imp", "4", "--est", "90"))
        out = self.ok("list")
        self.assertIn("写计概报告", out)
        self.assertIn("★★★★☆", out)
        self.assertIn("90m", out)

    def test_estimate_accepts_minutes_or_hours(self) -> None:
        """`--est 90` 是 90 分钟，`--est 1.5h` 也是 90 分钟。"""
        self.ok("add", "a", "--est", "90")
        self.ok("add", "b", "--est", "1.5h")
        self.assertEqual(self.detail("1")["estimate_minutes"], 90)
        self.assertEqual(self.detail("2")["estimate_minutes"], 90)


    def test_add_parses_ddl(self) -> None:
        self.ok("add", "a", "--ddl", "明天")
        # 明天 = 12-03 23:59
        self.assertEqual(self.detail("1")["best_before"], t("2026-12-03 23:59:59").isoformat())

    def test_default_star_window_is_end_of_today(self) -> None:
        """L1 默认窗口 = 今天 23:59:59（DESIGN 2.3）。"""
        self.ok("add", "a")
        self.ok("star", "1")
        stars = self.detail("1")["stars"]
        self.assertEqual(stars[0]["level"], 1)
        self.assertEqual(stars[0]["expires_at"], t("2026-12-02 23:59:59").isoformat())

    def test_l2_default_window_is_end_of_week(self) -> None:
        """L2 = 本周日 23:59:59；2026-12-02 是周三，本周日是 12-06。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "2")
        self.assertEqual(self.detail("1")["stars"][0]["expires_at"],
                         t("2026-12-06 23:59:59").isoformat())

    def test_explicit_window(self) -> None:
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "4h")
        self.assertEqual(self.detail("1")["stars"][0]["expires_at"],
                         t("2026-12-02 13:00").isoformat())


class CommitLifecycle(CliCase):

    def test_done_before_expiry_fulfils(self) -> None:
        self.ok("add", "a")
        self.ok("star", "1", "--level", "2")
        self.clock.advance(hours=2)
        out = self.ok("done", "1")
        self.assertIn("承诺达成", out)
        star = self.detail("1")["stars"][0]
        self.assertEqual(star["result"], "fulfilled")
        self.assertEqual(star["settled_at"], t("2026-12-02 11:00").isoformat())

    def test_expired_promise_is_settled_on_next_command(self) -> None:
        """A5：窗口过了之后，下一次命令开头把星标结算成违约。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "4h")   # 13:00 到期
        self.clock.advance(hours=5)                                # → 14:00

        code, out, err = self.jot("list")
        self.assertEqual(code, 0)
        self.assertIn("已结算 1 条到期星标，违约 +1", out)

        star = self.detail("1")["stars"][0]
        self.assertEqual(star["result"], "missed")
        # 记账时刻是原到期时刻，不是现在
        self.assertEqual(star["settled_at"], t("2026-12-02 13:00").isoformat())

    def test_same_level_restar_is_reschedule_not_breach(self) -> None:
        """A4：同等级再星标 = 改期，旧记录 superseded，违约不增加。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "1")
        self.clock.advance(hours=1)
        self.ok("star", "1", "--level", "1")

        stars = self.detail("1")["stars"]
        self.assertEqual([s["result"] for s in stars], ["superseded", "active"])

    def test_multi_level_coexist(self) -> None:
        """A3：L1 与 L2 并存。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "2")
        self.ok("star", "1", "--level", "1")
        results = [s["result"] for s in self.detail("1")["stars"]]
        self.assertEqual(results, ["active", "active"])

    def test_unstar_is_cancelled_not_breach(self) -> None:
        self.ok("add", "a")
        self.ok("star", "1", "--level", "2")
        self.ok("unstar", "1")
        self.assertEqual(self.detail("1")["stars"][0]["result"], "cancelled")

    def test_undone_after_expiry_becomes_breach(self) -> None:
        """A7：打钩后又取消，且窗口已过 → 改判违约，洗不掉。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "4h")   # 13:00 到期
        self.ok("done", "1")                                       # 09:00 完成 → 达成
        self.assertEqual(self.detail("1")["stars"][0]["result"], "fulfilled")

        self.clock.advance(hours=5)                                # 14:00
        out = self.ok("undone", "1")
        self.assertIn("改判为违约", out)
        star = self.detail("1")["stars"][0]
        self.assertEqual(star["result"], "missed")
        self.assertEqual(star["settled_at"], t("2026-12-02 13:00").isoformat())

    def test_undone_inside_window_restores_active(self) -> None:
        self.ok("add", "a")
        self.ok("star", "1", "--level", "2")
        self.ok("done", "1")
        self.clock.advance(hours=1)
        self.assertIn("恢复为有效", self.ok("undone", "1"))
        self.assertEqual(self.detail("1")["stars"][0]["result"], "active")


class Rejections(CliCase):

    def test_unknown_task(self) -> None:
        self.assertIn("找不到任务", self.fails("done", "99"))

    def test_l3_requires_window(self) -> None:
        self.ok("add", "a")
        self.assertIn("必须用 --window", self.fails("star", "1", "--level", "3"))

    def test_window_in_the_past_is_rejected(self) -> None:
        self.ok("add", "a")
        self.assertIn("必须晚于现在", self.fails("star", "1", "--level", "3", "--window", "0m"))

    def test_cannot_star_a_finished_task(self) -> None:
        self.ok("add", "a")
        self.ok("done", "1")
        self.assertIn("已完成", self.fails("star", "1"))

    def test_cannot_finish_twice(self) -> None:
        self.ok("add", "a")
        self.ok("done", "1")
        self.assertIn("已经完成", self.fails("done", "1"))

    def test_undone_without_done(self) -> None:
        self.ok("add", "a")
        self.assertIn("还没完成", self.fails("undone", "1"))

    def test_bad_time_spec(self) -> None:
        self.assertIn("看不懂这个时间", self.fails("add", "a", "--ddl", "下辈子"))


class JsonOutput(CliCase):

    def test_list_json_is_pure_json(self) -> None:
        """加了 --json 时，结算摘要要走 stderr，stdout 必须是纯 JSON。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "4h")
        self.clock.advance(hours=5)

        code, out, err = self.jot("list", "--json")
        self.assertEqual(code, 0)
        self.assertIn("已结算", err)          # 摘要去了 stderr
        payload = json.loads(out)              # stdout 仍然可以被解析
        self.assertEqual(payload[0]["title"], "a")
        self.assertEqual(payload[0]["stars"], [])  # 星标已到期，不再是「有效」

    def test_list_star_filter(self) -> None:
        self.ok("add", "有星标的")
        self.ok("add", "没星标的")
        self.ok("star", "1")
        payload = json.loads(self.ok("list", "--star", "--json"))
        self.assertEqual([row["title"] for row in payload], ["有星标的"])


class FakeTty(io.StringIO):
    """冒充一个交互终端，用来测 `rm` 的确认流程。"""

    def isatty(self) -> bool:
        return True


class StepThreeCommands(CliCase):
    """第 3 步：时段词、补记完成时间、edit、rm。"""

    def jot_with_stdin(self, stdin, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = main(["--data-dir", str(self.home), *argv], clock=self.clock)
        return code, out.getvalue(), err.getvalue()

    # ---------- 时段词 ----------

    def test_ddl_with_period_word(self) -> None:
        self.ok("add", "a", "--ddl", "今天下午")
        self.assertEqual(self.detail("1")["best_before"], t("2026-12-02 18:30").isoformat())

    def test_window_with_period_word(self) -> None:
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "今天中午")
        self.assertEqual(self.detail("1")["stars"][0]["expires_at"],
                         t("2026-12-02 12:00").isoformat())

    # ---------- 补记完成时间 ----------

    def test_done_at_rescues_expired_promise(self) -> None:
        """A13：其实是窗口内完成的，只是忘了打钩 → 补记后改判为达成。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "4h")   # 13:00 到期
        self.clock.set(t("2026-12-02 15:00"))

        code, out, err = self.jot("done", "1", "--at", "今天中午")  # 12:00
        self.assertEqual(code, 0, err)
        self.assertIn("改判为达成", out)

        detail = self.detail("1")
        self.assertEqual(detail["stars"][0]["result"], "fulfilled")
        self.assertEqual(detail["stars"][0]["settled_at"], t("2026-12-02 12:00").isoformat())
        self.assertEqual(detail["done_at_source"], "manual")

    def test_done_at_after_expiry_does_not_rescue(self) -> None:
        """补记的时间也在窗口外 → 还是违约，补记救不回来。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "4h")   # 13:00 到期
        self.clock.set(t("2026-12-02 15:00"))

        code, _, err = self.jot("done", "1", "--at", "12-02 14:00")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.detail("1")["stars"][0]["result"], "missed")

    def test_done_at_future_rejected(self) -> None:
        self.ok("add", "a")
        self.assertIn("不能是未来", self.fails("done", "1", "--at", "明天"))

    def test_done_at_before_creation_rejected(self) -> None:
        self.ok("add", "a")  # 创建于 12-02 09:00
        self.assertIn("不能早于任务创建时刻", self.fails("done", "1", "--at", "12-01"))

    def test_spend_is_recorded(self) -> None:
        self.ok("add", "a")
        self.ok("done", "1", "--spend", "45")
        self.assertEqual(self.detail("1")["spend_min"], 45)

    def test_spend_must_be_positive(self) -> None:
        self.ok("add", "a")
        self.assertIn("正数", self.fails("done", "1", "--spend", "0"))

    # ---------- edit ----------

    def test_edit_changes_fields(self) -> None:
        self.ok("add", "a", "--imp", "2")
        self.ok("edit", "1", "--title", "改过名的", "--imp", "5", "--est", "30",
                "--ddl", "本周五")
        detail = self.detail("1")
        self.assertEqual(detail["title"], "改过名的")
        self.assertEqual(detail["importance"], 5)
        self.assertEqual(detail["estimate_minutes"], 30)
        self.assertEqual(detail["best_before"], t("2026-12-04 23:59:59").isoformat())

    def test_edit_without_fields_is_rejected(self) -> None:
        self.ok("add", "a")
        self.assertIn("没说要改什么", self.fails("edit", "1"))

    # ---------- rm ----------

    def test_rm_without_yes_in_non_tty_refuses(self) -> None:
        """A16：非交互环境不带 --yes 直接拒绝，且什么都不写。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "2")
        code, _, err = self.jot_with_stdin(io.StringIO("y\n"), "rm", "1")
        self.assertEqual(code, 2)
        self.assertIn("--yes", err)
        self.assertFalse(self.detail("1")["deleted"])
        self.assertEqual(self.detail("1")["stars"][0]["result"], "active")

    def test_rm_with_yes_cancels_promise(self) -> None:
        """A8：删除任务 = 撤回承诺，记作 cancelled，**不计违约**（v0.7 起）。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "2")
        out = self.ok("rm", "1", "--yes")
        self.assertIn("取消不算违约", out)

        detail = self.detail("1")
        self.assertTrue(detail["deleted"])
        self.assertEqual(detail["stars"][0]["result"], "cancelled")

    def test_rm_does_not_add_breach(self) -> None:
        """删除带星标的任务不会让违约数增加。"""
        self.ok("add", "留着")
        self.ok("add", "删掉")
        self.ok("star", "2", "--level", "1")
        self.ok("rm", "2", "--yes")

        detail = self.detail("2")
        self.assertEqual(detail["stars"][0]["result"], "cancelled")
        self.assertNotEqual(detail["stars"][0]["result"], "missed")
        self.assertNotEqual(detail["stars"][0]["result"], "abandoned")

    def test_rm_interactive_confirm(self) -> None:
        self.ok("add", "a")
        code, out, _ = self.jot_with_stdin(FakeTty("y\n"), "rm", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("已删除", out)

    def test_rm_confirm_accepts_one_for_yes(self) -> None:
        """确认时输入 1 等于 y。"""
        self.ok("add", "a")
        code, out, _ = self.jot_with_stdin(FakeTty("1\n"), "rm", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("已删除", out)

    def test_rm_confirm_accepts_zero_for_no(self) -> None:
        """确认时输入 0 等于 n。"""
        self.ok("add", "a")
        code, out, _ = self.jot_with_stdin(FakeTty("0\n"), "rm", "1")
        self.assertEqual(code, 2)
        self.assertIn("已取消", out)
        self.assertFalse(self.detail("1")["deleted"])

    def test_rm_interactive_cancel(self) -> None:
        self.ok("add", "a")
        code, out, _ = self.jot_with_stdin(FakeTty("n\n"), "rm", "1")
        self.assertEqual(code, 2)
        self.assertIn("已取消", out)
        self.assertFalse(self.detail("1")["deleted"])

    def test_deleted_task_disappears_from_list(self) -> None:
        self.ok("add", "留下")
        self.ok("add", "删掉")
        self.ok("rm", "2", "--yes")
        payload = json.loads(self.ok("list", "--json"))
        self.assertEqual([row["title"] for row in payload], ["留下"])


class StepFourReport(CliCase):
    """第 4 步：周报、月报、统计开关。"""

    def build_scene(self) -> None:
        """一周内：1 完成 + 1 违约 + 1 撤回 + 1 改期（外加 1 条仍有效）。"""
        self.ok("add", "完成的")
        self.ok("add", "违约的")
        self.ok("add", "撤回的")
        self.ok("add", "改期的")

        self.ok("star", "1", "--level", "2")
        self.ok("done", "1")                                   # 完成

        self.ok("star", "2", "--level", "3", "--window", "2h")  # 11:00 到期
        self.ok("star", "3", "--level", "2")
        self.ok("unstar", "3")                                  # 撤回
        self.ok("star", "4", "--level", "2")
        self.ok("star", "4", "--level", "2")                    # 改期

        self.clock.set(t("2026-12-02 13:00"))
        self.ok("list")  # 触发结算 → 「违约的」变成 missed

    def test_week_report_numbers(self) -> None:
        self.build_scene()
        out = self.ok("report", "--week")
        self.assertIn("承诺数", out)
        self.assertIn("3 条", out)      # 完成 1 + 违约 1 + 撤回 1
        self.assertIn("33.3%", out)     # 1/3
        self.assertIn("改期", out)

    def test_report_defaults_to_this_week(self) -> None:
        self.build_scene()
        self.assertEqual(self.ok("report"), self.ok("report", "--week"))

    def test_report_json(self) -> None:
        self.build_scene()
        payload = json.loads(self.ok("report", "--week", "--json"))
        self.assertEqual(payload["commitments"], 3)
        self.assertEqual(payload["fulfilled"], 1)
        self.assertEqual(payload["missed"], 1)
        self.assertEqual(payload["cancelled"], 1)
        self.assertEqual(payload["superseded"], 1)

    def test_report_month(self) -> None:
        self.build_scene()
        out = self.ok("report", "--month", "2026-12")
        self.assertIn("2026 年 12 月", out)
        payload = json.loads(self.ok("report", "--month", "2026-12", "--json"))
        self.assertEqual(payload["commitments"], 3)

    def test_report_other_month_is_empty(self) -> None:
        self.build_scene()
        out = self.ok("report", "--month", "2026-11")
        self.assertIn("这一期没有记录", out)

    def test_report_bad_month(self) -> None:
        self.assertIn("月份", self.fails("report", "--month", "2026/12"))

    def test_report_out_file(self) -> None:
        self.build_scene()
        target = self.home / "report.md"
        out = self.ok("report", "--week", "--out", str(target))
        self.assertIn("报告已写入", out)
        self.assertIn("承诺数", target.read_text(encoding="utf-8"))

    def test_empty_week_message(self) -> None:
        self.assertIn("这一期没有记录", self.ok("report", "--week"))


class StatsSwitch(CliCase):
    """统计开关：关的是展示，不是记账（DESIGN 5.5）。"""

    def test_config_shows_on_by_default(self) -> None:
        self.assertIn("统计展示：开", self.ok("config"))

    def test_stats_off_blocks_report(self) -> None:
        self.ok("config", "--stats", "off")
        code, _, err = self.jot("report", "--week")
        self.assertEqual(code, 2)
        self.assertIn("统计已关闭", err)

    def test_stats_off_hides_breach_column(self) -> None:
        self.ok("add", "a")
        self.assertIn("违约", self.ok("list"))

        self.ok("config", "--stats", "off")
        self.assertNotIn("违约", self.ok("list"))

        self.ok("config", "--stats", "on")
        self.assertIn("违约", self.ok("list"))

    def test_stats_off_still_records_settlement(self) -> None:
        """关掉统计后，到期仍然要结算并写日志，否则状态机会卡住。"""
        self.ok("add", "a")
        self.ok("star", "1", "--level", "3", "--window", "2h")
        self.ok("config", "--stats", "off")
        self.clock.set(t("2026-12-02 13:00"))

        code, out, _ = self.jot("list")
        self.assertEqual(code, 0)
        self.assertNotIn("已结算", out)  # 摘要不显示

        self.ok("config", "--stats", "on")
        detail = self.detail("1")
        self.assertEqual(detail["stars"][0]["result"], "missed")

    def test_config_persists_across_commands(self) -> None:
        self.ok("config", "--stats", "off")
        self.assertIn("统计展示：关", self.ok("config"))


if __name__ == "__main__":
    unittest.main()
