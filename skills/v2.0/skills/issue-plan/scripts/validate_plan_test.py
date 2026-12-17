#!/usr/bin/env python3
"""validate_plan.py 的测试。以 references/plan-example.md 为合格样例，逐项改坏验证报错。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
SCRIPT = SCRIPT_DIR / "validate_plan.py"
REQUIREMENTS = SKILL_DIR / "references" / "plan-requirements.md"
EXAMPLE = (SKILL_DIR / "references" / "plan-example.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"

PENDING_LINE = "  - 筛选结果超过 5 万行时是否拒绝导出（影响：关键决策；阻塞：是）"
GOAL_PENDING = "要导出成什么格式？（影响：目标、预期结果；阻塞：是）"
DECISION_PROPOSED = "（状态：PROPOSED）"
DECISION_CONFIRMED = "（状态：CONFIRMED）"


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


def confirmed_example() -> str:
    text = replace(EXAMPLE, DECISION_PROPOSED, DECISION_CONFIRMED)
    return replace(text, "- 待确认项：\n" + PENDING_LINE, "- 待确认项：无")


class ValidatePlanTest(unittest.TestCase):
    def run_script(self, text: str, complexity: int = 2, basis: str = "前后端两处常规改动",
                   name: str = "plan.v1.md", revisions: tuple = ()) -> tuple:
        tmp = Path(tempfile.mkdtemp())
        plan = tmp / name
        plan.write_text(text, encoding="utf-8")
        summary = tmp / "summary.md"
        args = [sys.executable, str(SCRIPT), str(plan), "--requirements", str(REQUIREMENTS), "--issue", ISSUE,
                "--complexity", str(complexity), "--complexity-basis", basis, "--summary-out", str(summary)]
        for item in revisions:
            args += ["--revision", item]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr, summary

    def run_no_plan(self, pending: list) -> tuple:
        summary = Path(tempfile.mkdtemp()) / "summary.md"
        args = [sys.executable, str(SCRIPT), "--no-plan", "--issue", ISSUE, "--summary-out", str(summary)]
        for item in pending:
            args += ["--pending", item]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr, summary

    def assert_fails(self, text: str, message: str, complexity: int = 2, name: str = "plan.v1.md") -> None:
        code, _, stderr, summary = self.run_script(text, complexity, name=name)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)
        self.assertFalse(summary.exists(), "校验失败时不应写出总结评论")

    def test_example_passes_with_scores(self) -> None:
        code, stdout, stderr, summary = self.run_script(EXAMPLE)
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual(result["clarity"], {"score": 2, "basis": "关键决策"})
        self.assertEqual(result["complexity"]["score"], 2)
        self.assertEqual(result["complexity"]["basis"], "前后端两处常规改动；未命中上限规则")
        self.assertEqual(result["verifiability"], {"score": 2, "basis": "自动 3 项，人工 1 项，未知 0 项"})
        self.assertEqual(result["version"], 1)
        comment = summary.read_text(encoding="utf-8")
        self.assertTrue(comment.startswith("## Issue Plan：plan.v1.md\n\n| 指标 | 分数 | 依据 |\n"))
        self.assertIn("| 清晰度 | 2 | 关键决策 |", comment)
        self.assertTrue(comment.endswith("### 待确认项\n\n- 筛选结果超过 5 万行时是否拒绝导出（影响：关键决策；阻塞：是）\n"))

    def test_later_version(self) -> None:
        code, stdout, stderr, _ = self.run_script(EXAMPLE, name="plan.v2.md")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(json.loads(stdout)["version"], 2)

    def test_revision_summary(self) -> None:
        revision = "7. 验证与验收新增“导出按钮与订单页其他操作按钮样式一致”（依据：c-101）"
        code, _, stderr, summary = self.run_script(EXAMPLE, name="plan.v2.md", revisions=(revision,))
        self.assertEqual(code, 0, stderr)
        self.assertTrue(summary.read_text(encoding="utf-8").startswith("## Issue Plan：plan.v2.md\n\n"))
        self.assertIn(f"### 本次修订\n\n- {revision}\n\n### 待确认项", summary.read_text(encoding="utf-8"))

    def test_revision_requires_basis(self) -> None:
        code, _, stderr, _ = self.run_script(EXAMPLE, name="plan.v2.md", revisions=("新增按钮样式验收项",))
        self.assertEqual(code, 1, stderr)
        self.assertIn("--revision 格式必须为", stderr)

    def test_revision_requires_previous_version(self) -> None:
        code, _, stderr, _ = self.run_script(EXAMPLE, revisions=("新增按钮样式验收项（依据：c-101）",))
        self.assertEqual(code, 1, stderr)
        self.assertIn("计划版本至少为 2", stderr)

    def test_plan_file_name(self) -> None:
        self.assert_fails(EXAMPLE, "计划文件名必须为 plan.v<n>.md", name="HTW-2152-plan.md")

    def test_all_confirmed_and_automated_scores_three(self) -> None:
        text = replace(confirmed_example(), "  - 验证：在订单列表页打开导出菜单查看（类型：人工）",
                       "  - 验证：`web/orders/ExportMenu.test.tsx:shows_excel_option`（类型：自动）")
        code, stdout, stderr, summary = self.run_script(text, complexity=3, basis="按现有导出器范式新增")
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual(result["clarity"], {"score": 3, "basis": "所有阻塞项已确认"})
        self.assertEqual(result["verifiability"]["score"], 3)
        self.assertIn("### 待确认项\n\n- 无\n", summary.read_text(encoding="utf-8"))

    def test_all_manual_scores_verifiability_one(self) -> None:
        text = EXAMPLE.replace("（类型：自动）", "（类型：人工）")
        code, stdout, stderr, _ = self.run_script(text)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(json.loads(stdout)["verifiability"]["score"], 1)

    def test_plan_with_unconfirmed_goal_is_rejected(self) -> None:
        text = replace(EXAMPLE, "直接在表格软件中筛选（状态：CONFIRMED）", "直接在表格软件中筛选（状态：PROPOSED）")
        text = replace(text, PENDING_LINE, PENDING_LINE + "\n  - 目标是否为导出 Excel（影响：目标；阻塞：是）")
        self.assert_fails(text, "目标或预期结果未确认时不写计划，改用 --no-plan")

    def test_no_plan_summary(self) -> None:
        code, stdout, stderr, summary = self.run_no_plan([GOAL_PENDING, "导出入口放在哪个页面？（影响：包含；阻塞：是）"])
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertIsNone(result["version"])
        self.assertEqual(result["clarity"], {"score": 1, "basis": "目标、预期结果未确定"})
        self.assertEqual(result["complexity"]["score"], 1)
        self.assertEqual(result["verifiability"]["score"], 1)
        comment = summary.read_text(encoding="utf-8")
        self.assertTrue(comment.startswith("## Issue Plan：未生成计划\n\n| 指标 | 分数 | 依据 |\n"))
        self.assertIn(f"### 待确认项\n\n- {GOAL_PENDING}\n", comment)

    def test_no_plan_requires_goal_pending(self) -> None:
        code, _, stderr, summary = self.run_no_plan(["导出入口放在哪个页面？（影响：包含；阻塞：是）"])
        self.assertEqual(code, 1, stderr)
        self.assertIn("至少需要一条影响 目标或预期结果", stderr)
        self.assertFalse(summary.exists())

    def test_no_plan_rejects_bad_pending_format(self) -> None:
        code, _, stderr, _ = self.run_no_plan([GOAL_PENDING, "导出入口放在哪个页面？"])
        self.assertEqual(code, 1, stderr)
        self.assertIn("待确认项格式必须为", stderr)

    def test_complexity_over_cap(self) -> None:
        text = replace(EXAMPLE, "- 数据与旧数据：无（状态：CONFIRMED）",
                       "- 数据与旧数据：订单表新增 export_format 列，旧数据回填 csv（状态：CONFIRMED）")
        self.assert_fails(text, "复杂度 3 超过上限 2：数据与旧数据不是“无”（上限 2）", complexity=3)

    def test_unknown_entry_caps_complexity_at_one(self) -> None:
        text = replace(EXAMPLE, "（状态：CONFIRMED）\n- 当前数据流",
                       "（状态：UNKNOWN）\n- 当前数据流")
        text = replace(text, PENDING_LINE, PENDING_LINE + "\n  - 导出入口在哪里（影响：当前入口；阻塞：是）")
        self.assert_fails(text, "复杂度 2 超过上限 1", complexity=2)

    def test_unconfirmed_blocking_item_must_be_pending(self) -> None:
        text = replace(EXAMPLE, "- 待确认项：\n" + PENDING_LINE, "- 待确认项：无")
        self.assert_fails(text, "阻塞项“关键决策”为 UNKNOWN 或 PROPOSED，必须出现在待确认项中")

    def test_pending_marked_non_blocking_is_rejected(self) -> None:
        text = replace(EXAMPLE, "（影响：关键决策；阻塞：是）", "（影响：关键决策；阻塞：否）")
        self.assert_fails(text, "阻塞项“关键决策”为 UNKNOWN 或 PROPOSED")

    def test_missing_source_marker(self) -> None:
        text = replace(EXAMPLE, "直接在表格软件中筛选（状态：CONFIRMED）", "直接在表格软件中筛选")
        self.assert_fails(text, "“目标”的值缺少状态标记")

    def test_marker_on_unmarked_label_is_rejected(self) -> None:
        text = replace(EXAMPLE, "- 目标角色：订单后台的运营人员", "- 目标角色：订单后台的运营人员（状态：CONFIRMED）")
        self.assert_fails(text, "“目标角色”不需要状态标记")

    def test_invalid_status(self) -> None:
        text = replace(EXAMPLE, "直接在表格软件中筛选（状态：CONFIRMED）", "直接在表格软件中筛选（状态：EXPLICIT）")
        self.assert_fails(text, "状态标记只能是")

    def test_section_order(self) -> None:
        text = replace(EXAMPLE, "## 3. 范围", "## 3. 范围界定")
        self.assert_fails(text, "章节必须依次为")

    def test_label_removed(self) -> None:
        text = replace(EXAMPLE, "- 用户问题：当前只能导出 CSV，用 Excel 打开时中文乱码，需要手工转换编码\n", "")
        self.assert_fails(text, "1. 需求定义：标签必须依次为")

    def test_verification_line_required(self) -> None:
        text = replace(EXAMPLE, "  - 验证：调用 `GET /orders/export?format=pdf`，检查状态码和错误信息（类型：自动）\n", "")
        self.assert_fails(text, "下必须恰好有一行验证")

    def test_unknown_verification_must_be_typed_unknown(self) -> None:
        text = replace(EXAMPLE, "  - 验证：用空筛选结果调用 Excel 导出器，解析写出的文件，只有表头行（类型：自动）",
                       "  - 验证：未知：没有测试夹具（类型：自动）")
        self.assert_fails(text, "验证内容为“未知：”时类型必须为 未知")

    def test_rejects_removed_steps_section(self) -> None:
        text = replace(EXAMPLE, "## 7. 验证与验收\n", "## 7. 实施步骤\n\n### 步骤 1：新增 Excel 导出器\n\n## 7. 验证与验收\n")
        self.assert_fails(text, "章节必须依次为")

    def test_diagram_outside_flow(self) -> None:
        text = replace(EXAMPLE, "## 6. 文件与模块影响\n", "## 6. 文件与模块影响\n\n```mermaid\ngraph TD\n```\n")
        self.assert_fails(text, "图示只能出现在 5. 推荐方案")

    def test_diagram_in_flow_passes(self) -> None:
        text = replace(EXAMPLE, "- 流程说明：无", "- 流程说明：\n\n```mermaid\ngraph TD\n  A[菜单] --> B[接口]\n```\n")
        code, _, stderr, _ = self.run_script(text)
        self.assertEqual(code, 0, stderr)

    def test_issue_mismatch(self) -> None:
        text = replace(EXAMPLE, "> Issue：HTW-2152", "> Issue：HTW-1")
        self.assert_fails(text, "第三行必须是“> Issue：HTW-2152”")


if __name__ == "__main__":
    unittest.main()
