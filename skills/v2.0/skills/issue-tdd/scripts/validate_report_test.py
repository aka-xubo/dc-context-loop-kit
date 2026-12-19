#!/usr/bin/env python3
"""validate_report.py items 的测试。"""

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
ISSUE = "HTW-2152"


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


class ValidateReportTest(unittest.TestCase):
    def run_script(self, command: str, plan: str = PLAN, name: str = "plan.v2.md", issue: str = ISSUE) -> tuple:
        tmp = Path(tempfile.mkdtemp())
        plan_path = tmp / name
        plan_path.write_text(plan, encoding="utf-8")
        proc = subprocess.run([sys.executable, str(SCRIPT), command, str(plan_path), "--issue", issue],
                              capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr

    def assert_items_ok(self, plan: str) -> None:
        code, _, stderr = self.run_script("items", plan=plan)
        self.assertEqual(code, 0, stderr)

    def test_items_parse_example(self):
        code, stdout, stderr = self.run_script("items")
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual([(i["id"], i["subsection"]) for i in result["items"]], [
            ("V1", "用户可观察结果"),
            ("V2", "用户可观察结果"),
            ("V3", "失败与边界"),
            ("V4", "失败与边界"),
        ])
        self.assertEqual(result["dev_checks"][0]["command"], "pytest tests/exporters tests/orders")

    def test_items_does_not_gate_unconfirmed_content(self):
        plan = replace(PLAN, "直接在表格软件中筛选（状态：CONFIRMED）", "直接在表格软件中筛选（状态：PROPOSED）")
        plan = replace(plan, "- 待确认项：无", "- 待确认项：\n  - 是否限制行数（影响：关键决策；阻塞：是）")
        plan = replace(plan, "拒绝导出，提示缩小筛选范围（状态：CONFIRMED）",
                       "拒绝导出，提示缩小筛选范围（状态：PROPOSED）")
        self.assert_items_ok(plan)

    def test_items_numbers_each_acceptance_item_once(self):
        plan = replace(PLAN, "  - 验证：在订单列表页打开导出菜单查看（类型：人工）",
                       "  - 验证：在订单列表页打开导出菜单查看（类型：人工）\n"
                       "  - 验证：读取页面快照确认菜单项存在（类型：自动）")
        code, stdout, stderr = self.run_script("items", plan=plan)
        self.assertEqual(code, 0, stderr)
        items = json.loads(stdout)["items"]
        self.assertEqual([(i["id"], i["type"]) for i in items],
                         [("V1", "自动"), ("V2", "自动"), ("V3", "自动"), ("V4", "自动")])
        self.assertIn("读取页面快照", items[1]["verify"])

    def test_items_rejects_other_issue(self):
        code, _, stderr = self.run_script("items", issue="HTW-9999")
        self.assertEqual(code, 1)
        self.assertIn("计划与 Issue 不一致", stderr)

    def test_items_rejects_bad_plan_name(self):
        code, _, stderr = self.run_script("items", name="plan.md")
        self.assertEqual(code, 1)
        self.assertIn("计划文件名必须为 plan.v<n>.md", stderr)

    def test_items_missing_plan_is_usage_error(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "items", "/nonexistent/plan.v1.md", "--issue", ISSUE],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
