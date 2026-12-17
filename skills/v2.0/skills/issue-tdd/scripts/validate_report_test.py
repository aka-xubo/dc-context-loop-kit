#!/usr/bin/env python3
"""validate_report.py 的测试。以 testdata 中的计划、实现文件和总结评论为合格样例，逐项改坏验证报错。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPT = SCRIPT_DIR / "validate_report.py"
PLAN = (SCRIPT_DIR / "testdata" / "plan.v2.md").read_text(encoding="utf-8")
REPORT = (SCRIPT_DIR / "testdata" / "impl.v1.md").read_text(encoding="utf-8")
SUMMARY = (SCRIPT_DIR / "testdata" / "summary.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"

V4_ROW = ("| S3 | 筛选结果为空时只导出表头 | V4 | `XlsxExporter.write` | `tests/exporters/test_xlsx_exporter.py:test_empty` "
          "| 不覆盖接口层的空筛选 | failed | passed |")
DEV_CHECK = "- `pytest tests/exporters tests/orders`：passed"
DECISION = "拒绝导出，提示缩小筛选范围（状态：CONFIRMED）"
CHANGED = ("- `tests/orders/test_export_api.py:test_export_unknown_format`：断言错误信息为“仅支持 csv” "
           "→ 断言错误信息为“不支持的导出格式”（依据：V3）")


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


class ValidateReportTest(unittest.TestCase):
    def run_script(self, command: str, plan: str = PLAN, report: str = REPORT,
                   name: str = "plan.v2.md", impl_name: str = "impl.v1.md", issue: str = ISSUE) -> tuple:
        tmp = Path(tempfile.mkdtemp())
        self.summary = tmp / "summary.md"
        plan_path = tmp / name
        plan_path.write_text(plan, encoding="utf-8")
        args = [sys.executable, str(SCRIPT), command, str(plan_path)]
        if command == "check":
            impl_path = tmp / impl_name
            impl_path.write_text(report, encoding="utf-8")
            args.append(str(impl_path))
        args += ["--issue", issue]
        if command == "check":
            args += ["--summary-out", str(self.summary)]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr

    def assert_items_fail(self, plan: str, message: str, **kwargs) -> None:
        code, _, stderr = self.run_script("items", plan=plan, **kwargs)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)

    def assert_check_fails(self, report: str, message: str, plan: str = PLAN, **kwargs) -> None:
        code, _, stderr = self.run_script("check", plan=plan, report=report, **kwargs)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)
        self.assertFalse(self.summary.exists(), "校验失败时不应写出总结评论")

    # items

    def test_items_numbers_scored_subsections_only(self):
        code, stdout, stderr = self.run_script("items")
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual([(i["id"], i["subsection"], i["type"]) for i in result["items"]], [
            ("V1", "用户可观察结果", "自动"),
            ("V2", "用户可观察结果", "人工"),
            ("V3", "失败与边界", "自动"),
            ("V4", "失败与边界", "自动"),
        ])
        self.assertNotIn("（状态：", result["items"][0]["text"])
        self.assertNotIn("steps", result)
        self.assertEqual(result["dev_checks"][0]["command"], "pytest tests/exporters tests/orders")
        self.assertEqual(result["title"], "新增 订单导出 Excel 格式")

    def test_items_rejects_unconfirmed_goal(self):
        plan = replace(PLAN, "直接在表格软件中筛选（状态：CONFIRMED）", "直接在表格软件中筛选（状态：PROPOSED）")
        self.assert_items_fail(plan, "准入：“目标”必须为 CONFIRMED")

    def test_items_rejects_blocking_pending(self):
        plan = replace(PLAN, "- 待确认项：无", "- 待确认项：\n  - 是否限制行数（影响：关键决策；阻塞：是）")
        self.assert_items_fail(plan, "准入：存在阻塞的待确认项")

    def test_items_rejects_proposed_decision(self):
        plan = replace(PLAN, DECISION, "拒绝导出，提示缩小筛选范围（状态：PROPOSED）")
        self.assert_items_fail(plan, "准入：“关键决策”未经用户确认，不能实现")

    def test_items_rejects_proposed_acceptance(self):
        plan = replace(PLAN, "列与 CSV 一致（状态：CONFIRMED）\n  - 验证",
                       "列与 CSV 一致（状态：PROPOSED）\n  - 验证")
        self.assert_items_fail(plan, "准入：验收项未经用户确认，不能实现")

    def test_items_allows_unknown_existing_pattern(self):
        plan = replace(PLAN, "新格式按同一接口实现（状态：CONFIRMED）", "新格式按同一接口实现（状态：UNKNOWN）")
        code, _, stderr = self.run_script("items", plan=plan)
        self.assertEqual(code, 0, stderr)

    def test_items_rejects_other_issue(self):
        self.assert_items_fail(PLAN, "计划与 Issue 不一致", issue="HTW-9999")

    def test_items_rejects_bad_plan_name(self):
        self.assert_items_fail(PLAN, "计划文件名必须为 plan.v<n>.md", name="plan.md")

    def test_items_missing_plan_is_usage_error(self):
        proc = subprocess.run([sys.executable, str(SCRIPT), "items", "/nonexistent/plan.v1.md", "--issue", ISSUE],
                              capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(proc.returncode, 2)

    # check

    def test_check_accepts_example(self):
        code, stdout, stderr = self.run_script("check")
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual(result["sliced"], ["V1", "V3", "V4"])
        self.assertEqual(result["commit"], "3f9c2ab")
        self.assertEqual(result["slices"], {"passed": 4, "total": 4})
        self.assertEqual(self.summary.read_text(encoding="utf-8"), SUMMARY)

    def test_check_rejects_bad_impl_name(self):
        self.assert_check_fails(REPORT, "实现文件名必须为 impl.v<n>.md", impl_name="report.md")

    def test_check_summary_counts_failed_green(self):
        report = replace(REPORT, "| 不覆盖接口层的空筛选 | failed | passed |", "| 不覆盖接口层的空筛选 | failed | failed |")
        report = replace(report, "- 结论：全部通过", "- 结论：未完成：本机无法启动测试数据库")
        code, _, stderr = self.run_script("check", report=report)
        self.assertEqual(code, 0, stderr)
        summary = self.summary.read_text(encoding="utf-8")
        self.assertTrue(summary.endswith("- 结论：未完成：本机无法启动测试数据库\n- 切片：3/4 通过\n"))

    def test_check_accepts_changed_test_based_on_confirmed_label(self):
        code, _, stderr = self.run_script("check", report=replace(REPORT, "（依据：V3）", "（依据：失败路径）"))
        self.assertEqual(code, 0, stderr)

    def test_check_accepts_no_changed_tests(self):
        code, _, stderr = self.run_script("check", report=replace(REPORT, CHANGED, "- 无"))
        self.assertEqual(code, 0, stderr)

    def test_check_rejects_changed_test_without_basis(self):
        report = replace(REPORT, CHANGED, "- `tests/orders/test_export_api.py:test_export_unknown_format`：改了错误信息")
        self.assert_check_fails(report, "修改的已有测试的格式必须为")

    def test_check_rejects_changed_test_with_unknown_item(self):
        self.assert_check_fails(replace(REPORT, "（依据：V3）", "（依据：V9）"), "修改已有测试的依据在计划中不存在：V9")

    def test_check_rejects_changed_test_with_unconfirmed_basis(self):
        self.assert_check_fails(replace(REPORT, "（依据：V3）", "（依据：让测试通过）"),
                                "修改已有测试的依据必须是计划中的 V<k>，或有 CONFIRMED 值的标签")

    def test_check_rejects_empty_changed_tests_section(self):
        self.assert_check_fails(replace(REPORT, CHANGED + "\n", ""), "修改的已有测试没有内容时写“- 无”")

    def test_check_runs_admission_first(self):
        plan = replace(PLAN, DECISION, "拒绝导出，提示缩小筛选范围（状态：PROPOSED）")
        self.assert_check_fails(REPORT, "准入：“关键决策”未经用户确认", plan=plan)

    def test_check_accepts_item_without_slice(self):
        report = replace(REPORT, V4_ROW + "\n", "").replace("| S4 |", "| S3 |")
        code, _, stderr = self.run_script("check", report=report)
        self.assertEqual(code, 0, stderr)

    def test_check_accepts_slice_for_any_verify_type(self):
        row = "| S5 | 导出菜单出现选项 | V2 | `ExportMenu` | `web/orders/ExportMenu.test.tsx:test_option` | 不覆盖样式 | failed | passed |"
        report = replace(REPORT, "| passed |\n\n### Agent-run checks", "| passed |\n" + row + "\n\n### Agent-run checks")
        code, _, stderr = self.run_script("check", report=report)
        self.assertEqual(code, 0, stderr)

    def test_check_rejects_unknown_item(self):
        self.assert_check_fails(replace(REPORT, "| V4 |", "| V9 |"), "关联验收项在计划中不存在：V9")

    def test_check_rejects_bad_item_link(self):
        self.assert_check_fails(replace(REPORT, "| V4 |", "| 步骤1 |"),
                                "关联验收项必须是 V<k>、review.v<n>.md:<R|D|G><k> 或“无”")

    def test_check_accepts_review_finding_link(self):
        code, _, stderr = self.run_script("check", report=replace(REPORT, "| V4 |", "| review.v1.md:D2 |"))
        self.assertEqual(code, 0, stderr)

    def test_check_rejects_bad_review_finding_link(self):
        self.assert_check_fails(replace(REPORT, "| V4 |", "| review.v1.md:X1 |"),
                                "关联验收项必须是 V<k>、review.v<n>.md:<R|D|G><k> 或“无”")

    def test_check_rejects_non_sequential_slice_id(self):
        self.assert_check_fails(replace(REPORT, "| S4 |", "| S7 |"), "切片编号必须从 S1 连续递增")

    def test_check_accepts_satisfied_red_with_reason_only(self):
        report = replace(REPORT, "| 不覆盖接口层的空筛选 | failed |", "| 不覆盖接口层的空筛选 | 已满足 |")
        self.assert_check_fails(report, "S3 的红只能是 failed 或“已满足（原因）”")

    def test_check_rejects_passed_red(self):
        report = replace(REPORT, "| 不覆盖接口层的空筛选 | failed |", "| 不覆盖接口层的空筛选 | passed |")
        self.assert_check_fails(report, "S3 的红只能是 failed")

    def test_check_rejects_all_passed_with_failed_green(self):
        report = replace(REPORT, "| 不覆盖接口层的空筛选 | failed | passed |", "| 不覆盖接口层的空筛选 | failed | failed |")
        self.assert_check_fails(report, "结论为“全部通过”时，不能有绿为 failed 的切片")

    def test_check_accepts_incomplete_with_failed_green(self):
        report = replace(REPORT, "| 不覆盖接口层的空筛选 | failed | passed |", "| 不覆盖接口层的空筛选 | failed | failed |")
        report = replace(report, "- 结论：全部通过", "- 结论：未完成：本机无法启动测试数据库")
        report = replace(report, "- `pytest tests/exporters/test_xlsx_exporter.py`：passed",
                         "- `pytest tests/exporters/test_xlsx_exporter.py`：failed")
        code, _, stderr = self.run_script("check", report=report)
        self.assertEqual(code, 0, stderr)

    def test_check_rejects_incomplete_without_reason(self):
        self.assert_check_fails(replace(REPORT, "- 结论：全部通过", "- 结论：未完成"), "结论只能是")

    def test_check_rejects_bad_check_status(self):
        report = replace(REPORT, DEV_CHECK, "- `pytest tests/exporters tests/orders`：not run")
        self.assert_check_fails(report, "检查状态只能是 passed、failed")

    def test_check_rejects_baseline_failure_status(self):
        report = replace(REPORT, DEV_CHECK, "- `pytest tests/exporters tests/orders`：failed（基线已失败：tests/orders/test_legacy.py:test_sync）")
        self.assert_check_fails(report, "检查状态只能是 passed、failed")

    def test_check_rejects_all_passed_with_not_run_check(self):
        report = replace(REPORT, DEV_CHECK, "- `pytest tests/exporters tests/orders`：not run（测试数据库不可用）")
        self.assert_check_fails(report, "结论为“全部通过”时，不能有")

    def test_check_rejects_missing_dev_check(self):
        self.assert_check_fails(replace(REPORT, DEV_CHECK + "\n", ""),
                                "开发验证的命令没有出现在 Agent-run checks 中：pytest tests/exporters tests/orders")

    def test_check_rejects_bad_commit(self):
        self.assert_check_fails(replace(REPORT, "- Commit：3f9c2ab", "- Commit：无"), "Commit 必须是 7 到 40 位")

    def test_check_rejects_bad_base(self):
        self.assert_check_fails(replace(REPORT, "- 起点：a1b2c3d", "- 起点：<sha>"), "起点必须是 7 到 40 位")

    def test_check_rejects_missing_base(self):
        self.assert_check_fails(replace(REPORT, "- 起点：a1b2c3d\n", ""), "实现文件头部字段必须依次为")

    def test_check_rejects_placeholder_branch(self):
        report = replace(REPORT, "- 分支：agent/dino/e1b255c12773", "- 分支：<当前分支>")
        self.assert_check_fails(report, "分支必须写当前分支名")

    def test_check_rejects_full_ref_branch(self):
        report = replace(REPORT, "- 分支：agent/dino/e1b255c12773", "- 分支：refs/heads/agent/dino/e1b255c12773")
        self.assert_check_fails(report, "分支必须写当前分支名")

    def test_check_rejects_other_plan_version(self):
        self.assert_check_fails(replace(REPORT, "- 计划：plan.v2.md", "- 计划：plan.v1.md"), "计划必须是本次使用的 plan.v2.md")

    def test_check_rejects_placeholder_remote(self):
        report = replace(REPORT, "- 远端：https://git.example.com/shop/orders.git", "- 远端：<目标仓库的远端地址>")
        self.assert_check_fails(report, "远端必须写目标仓库的远端地址")

    def test_check_rejects_section_order(self):
        report = replace(REPORT, "### Agent-run checks", "### 检查")
        self.assert_check_fails(report, "实现文件小节必须依次为")


if __name__ == "__main__":
    unittest.main()
