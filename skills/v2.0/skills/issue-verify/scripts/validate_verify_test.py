#!/usr/bin/env python3
"""validate_verify.py items 的测试。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from validate_verify import resolve_attachment_version  # noqa: E402
SCRIPT = SCRIPT_DIR / "validate_verify.py"
PLAN = (SCRIPT_DIR / "testdata" / "plan.md").read_text(encoding="utf-8")
IMPL = (SCRIPT_DIR / "testdata" / "impl.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"
MANUAL_VERIFY = "  - 验证：打开导出菜单查看（类型：人工）"


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


class ValidateVerifyTest(unittest.TestCase):
    def test_resolve_attachment_version_requires_server_version(self) -> None:
        payload = {
            "comments": [
                {"attachments": [{"id": "z", "name": "impl.md", "version": 2}]},
                {"attachments": [{"id": "a", "name": "impl.md", "version": 1}]},
                {"attachments": [{"id": "m", "name": "review.md", "version": 1}]},
            ]
        }
        self.assertEqual(resolve_attachment_version(payload, "z"), "impl.md-v2")

    def test_resolve_attachment_version_prefers_server_version(self) -> None:
        payload = {"comments": [{"attachments": [
            {"id": "a", "name": "impl.md", "created_at": "2026-12-01T00:00:00Z", "version": "第 7 版"},
        ]}]}
        self.assertEqual(resolve_attachment_version(payload, "a"), "impl.md-v7")

    def test_resolve_attachment_version_rejects_missing_server_version(self) -> None:
        payload = {"comments": [{"attachments": [{"id": "a", "name": "impl.md"}]}]}
        with self.assertRaisesRegex(RuntimeError, "缺少产品版本字段"):
            resolve_attachment_version(payload, "a")

    def test_resolve_attachment_version_rejects_unknown_attachment(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "找不到 impl.md"):
            resolve_attachment_version({"comments": []}, "missing")

    def run_script(self, command: str, plan: str = PLAN, impl: str = IMPL, issue: str = ISSUE):
        tmp = Path(tempfile.mkdtemp())
        plan_path = tmp / "plan.md"
        impl_path = tmp / "impl.md"
        plan_path.write_text(plan, encoding="utf-8")
        impl_path.write_text(impl, encoding="utf-8")
        args = [
            sys.executable, str(SCRIPT), command, str(plan_path), str(impl_path),
            "--plan-attachment-id", "a-plan-1", "--issue", issue,
        ]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr, None

    # items

    def test_items_reads_automatic_items_without_fixed_plan_sections(self) -> None:
        plan = replace(PLAN, "## 7. 验证与验收", "## 验证")
        code, stdout, stderr, _ = self.run_script("items", plan=plan)
        self.assertEqual(code, 0, stderr)
        self.assertEqual([item["id"] for item in json.loads(stdout)["items"]], ["V1", "V3", "V4"])

    def test_items_numbers_each_acceptance_item_once(self) -> None:
        plan = replace(PLAN, MANUAL_VERIFY, MANUAL_VERIFY + "\n  - 验证：读取页面快照确认菜单项存在（类型：自动）")
        code, stdout, stderr, _ = self.run_script("items", plan=plan)
        self.assertEqual(code, 0, stderr)
        self.assertEqual([item["id"] for item in json.loads(stdout)["items"]], ["V1", "V2", "V3", "V4"])

    def test_items_does_not_require_confirmed_plan_status(self) -> None:
        plan = PLAN.replace("（状态：CONFIRMED）", "（状态：PROPOSED）")
        code, _, stderr, _ = self.run_script("items", plan=plan)
        self.assertEqual(code, 0, stderr)

    def test_items_still_requires_issue_link_and_commit(self) -> None:
        code, _, stderr, _ = self.run_script("items", issue="HTW-9999")
        self.assertEqual(code, 1)
        self.assertIn("计划与 Issue 不一致", stderr)
        code, _, stderr, _ = self.run_script("items", impl=replace(IMPL, "- Commit：3f9c2ab", "- Commit：待定"))
        self.assertEqual(code, 1)
        self.assertIn("实现文件 Commit", stderr)


if __name__ == "__main__":
    unittest.main()
