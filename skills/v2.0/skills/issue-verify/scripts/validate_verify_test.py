#!/usr/bin/env python3
"""validate_verify.py 的测试。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPT = SCRIPT_DIR / "validate_verify.py"
PLAN = (SCRIPT_DIR / "testdata" / "plan.v2.md").read_text(encoding="utf-8")
IMPL = (SCRIPT_DIR / "testdata" / "impl.v1.md").read_text(encoding="utf-8")
VERIFY = (SCRIPT_DIR / "testdata" / "verify.v1.md").read_text(encoding="utf-8")
SUMMARY = (SCRIPT_DIR / "testdata" / "summary.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


class ValidateVerifyTest(unittest.TestCase):
    def run_script(
        self,
        command: str,
        plan: str = PLAN,
        impl: str = IMPL,
        verify: str = VERIFY,
        plan_name: str = "plan.v2.md",
        impl_name: str = "impl.v1.md",
        verify_name: str = "verify.v1.md",
        issue: str = ISSUE,
    ) -> tuple[int, str, str, Path]:
        tmp = Path(tempfile.mkdtemp())
        summary = tmp / "summary.md"
        plan_path = tmp / plan_name
        impl_path = tmp / impl_name
        verify_path = tmp / verify_name
        plan_path.write_text(plan, encoding="utf-8")
        impl_path.write_text(impl, encoding="utf-8")
        verify_path.write_text(verify, encoding="utf-8")
        if command == "items":
            args = [sys.executable, str(SCRIPT), command, str(plan_path), str(impl_path)]
        elif command == "no-auto-summary":
            args = [
                sys.executable,
                str(SCRIPT),
                command,
                str(plan_path),
                str(impl_path),
                "--summary-out",
                str(summary),
            ]
        else:
            args = [
                sys.executable,
                str(SCRIPT),
                command,
                str(plan_path),
                str(impl_path),
                str(verify_path),
                "--summary-out",
                str(summary),
            ]
        args += ["--issue", issue]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr, summary

    def assert_items_fail(self, plan: str, message: str, **kwargs: object) -> None:
        code, _, stderr, _ = self.run_script("items", plan=plan, **kwargs)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)

    def assert_check_fails(self, verify: str, message: str, **kwargs: object) -> None:
        code, _, stderr, summary = self.run_script("check", verify=verify, **kwargs)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)
        self.assertFalse(summary.exists(), "校验失败时不应写出总结评论")

    def test_items_lists_only_automatic_items_and_validates_impl(self) -> None:
        code, stdout, stderr, _ = self.run_script("items")
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual([item["id"] for item in result["items"]], ["V1", "V3", "V4"])
        self.assertEqual([item["type"] for item in result["items"]], ["自动", "自动", "自动"])
        self.assertEqual(result["commit"], "3f9c2ab")

    def test_items_accepts_incomplete_impl(self) -> None:
        code, _, stderr, _ = self.run_script(
            "items",
            impl=IMPL.replace("- 结论：全部通过", "- 结论：未完成：服务未启动"),
        )
        self.assertEqual(code, 0, stderr)

    def test_items_rejects_placeholder_impl_branch(self) -> None:
        code, _, stderr, _ = self.run_script(
            "items",
            impl=IMPL.replace("- 分支：issue/HTW-2152", "- 分支：<当前分支>"),
        )
        self.assertEqual(code, 1, stderr)
        self.assertIn("实现文件分支必须写分支名", stderr)

    def test_items_accepts_agent_branch(self) -> None:
        code, _, stderr, _ = self.run_script(
            "items",
            impl=IMPL.replace("- 分支：issue/HTW-2152", "- 分支：agent/dino/e1b255c12773"),
        )
        self.assertEqual(code, 0, stderr)

    def test_items_rejects_impl_without_base(self) -> None:
        code, _, stderr, _ = self.run_script(
            "items",
            impl=IMPL.replace("- 起点：a1b2c3d\n", ""),
        )
        self.assertEqual(code, 1, stderr)
        self.assertIn("实现文件头部字段必须依次为", stderr)

    def test_items_returns_fastpath_without_automatic_item(self) -> None:
        plan = PLAN.replace("（类型：自动）", "（类型：人工）")
        code, stdout, stderr, _ = self.run_script("items", plan=plan)
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertTrue(result["fastpath"])
        self.assertEqual(result["items"], [])
        self.assertEqual(result["conclusion"], "无自动验收项")

    def test_no_auto_summary_generates_summary(self) -> None:
        plan = PLAN.replace("（类型：自动）", "（类型：人工）")
        code, stdout, stderr, summary = self.run_script("no-auto-summary", plan=plan)
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertTrue(result["fastpath"])
        self.assertEqual(result["conclusion"], "无自动验收项")
        self.assertEqual(
            summary.read_text(encoding="utf-8"),
            "\n".join(
                [
                    "## Issue Verify：无自动验收项",
                    "",
                    "- 计划：plan.v2.md",
                    "- 实现：impl.v1.md",
                    "- Commit：3f9c2ab",
                    "- 结论：无自动验收项",
                    "- 自动验收项：0 项",
                    "",
                    "本次未执行自动验收。计划中的人工或未知验收项仍需人工处理。",
                    "",
                ]
            ),
        )

    def test_no_auto_summary_rejects_plan_with_automatic_item(self) -> None:
        code, _, stderr, summary = self.run_script("no-auto-summary")
        self.assertEqual(code, 1, stderr)
        self.assertIn("计划存在自动验收项", stderr)
        self.assertFalse(summary.exists())

    def test_items_rejects_other_issue(self) -> None:
        self.assert_items_fail(PLAN, "计划第三行必须是", issue="HTW-9999")

    def test_check_accepts_access_address_example(self) -> None:
        code, stdout, stderr, summary = self.run_script("check")
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual(result["items"]["seen"], ["V1", "V3", "V4"])
        self.assertEqual(result["items"]["passed"], 3)
        self.assertEqual(result["items"]["failed"], 0)
        self.assertEqual(result["items"]["not_run"], 0)
        self.assertEqual(summary.read_text(encoding="utf-8"), SUMMARY)

    def test_check_accepts_local_start_with_preparation(self) -> None:
        verify = VERIFY.replace(
            "- 环境：https://orders.example.test",
            "- 环境：本地启动",
        ).replace(
            "- 版本：3f9c2ab（部署版本由用户提供，未核对）",
            "- 版本：3f9c2ab",
        ).replace(
            "- 无\n\n### 未提交改动",
            "- `make dev`（依据：Makefile）\n\n### 未提交改动",
        )
        code, _, stderr, _ = self.run_script("check", verify=verify)
        self.assertEqual(code, 0, stderr)

    def local_verify(self, version: str, dirty: str) -> str:
        return VERIFY.replace(
            "- 环境：https://orders.example.test",
            "- 环境：本地启动",
        ).replace(
            "- 版本：3f9c2ab（部署版本由用户提供，未核对）",
            f"- 版本：{version}",
        ).replace(
            "- 无\n\n### 未提交改动\n\n- 无",
            f"- `make dev`（依据：Makefile）\n\n### 未提交改动\n\n{dirty}",
        )

    def test_check_accepts_local_start_with_uncommitted_changes(self) -> None:
        verify = self.local_verify("3f9c2ab（含未提交改动）", "- `README.md`\n- `notes.txt`")
        code, _, stderr, _ = self.run_script("check", verify=verify)
        self.assertEqual(code, 0, stderr)

    def test_check_requires_dirty_note_when_changes_listed(self) -> None:
        verify = self.local_verify("3f9c2ab", "- `README.md`")
        self.assert_check_fails(verify, "有未提交改动时，版本必须注明")

    def test_check_rejects_dirty_note_without_changes(self) -> None:
        verify = self.local_verify("3f9c2ab（含未提交改动）", "- 无")
        self.assert_check_fails(verify, "没有未提交改动时，版本不能注明")

    def test_check_rejects_changes_in_access_address_mode(self) -> None:
        verify = VERIFY.replace("### 未提交改动\n\n- 无", "### 未提交改动\n\n- `README.md`")
        self.assert_check_fails(verify, "访问地址模式的未提交改动必须写")

    def test_check_requires_deployed_version_annotation(self) -> None:
        verify = VERIFY.replace("（部署版本由用户提供，未核对）", "")
        self.assert_check_fails(verify, "部署版本由用户提供，未核对")

    def test_check_rejects_manual_item_in_table(self) -> None:
        row = (
            "| V2 | 订单列表页：出现“导出 Excel”选项 | 人工确认页面文字 | 页面显示导出 Excel | "
            "`打开订单列表页` | 通过 |"
        )
        self.assert_check_fails(VERIFY.replace(
            "| V3 |", row + "\n| V3 |"
        ), "不是计划中的自动项：V2")

    def test_check_rejects_duplicate_and_missing_items(self) -> None:
        verify = VERIFY.replace("| V3 |", "| V1 |")
        self.assert_check_fails(verify, "验收项编号重复：V1")
        self.assertIn("自动验收项缺少：V3", self.run_script("check", verify=verify)[2])

    def test_check_rejects_unfilled_observation(self) -> None:
        verify = VERIFY.replace(
            "HTTP 400，响应正文为“不支持的导出格式”",
            "<实际观察>",
        )
        self.assert_check_fails(verify, "实际观察")

    def test_check_rejects_inconsistent_failed_conclusion(self) -> None:
        verify = VERIFY.replace(
            "| V3 | 请求不支持的格式时：返回 400 和“不支持的导出格式” | "
            "状态码为 400，错误信息包含“不支持的导出格式” | "
            "HTTP 400，响应正文为“不支持的导出格式” | "
            "`GET https://orders.example.test/orders/export?format=pdf` | 通过 |",
            "| V3 | 请求不支持的格式时：返回 400 和“不支持的导出格式” | "
            "状态码为 400，错误信息包含“不支持的导出格式” | "
            "HTTP 500 | "
            "`GET https://orders.example.test/orders/export?format=pdf` | 不通过 |",
        ).replace("- 结论：全部通过", "- 结论：不通过")
        code, _, stderr, _ = self.run_script("check", verify=verify)
        self.assertEqual(code, 0, stderr)

    def test_check_requires_incomplete_conclusion_for_unexecuted_item(self) -> None:
        verify = VERIFY.replace(
            "| `GET https://orders.example.test/orders/export?format=pdf` | 通过 |",
            "| `GET https://orders.example.test/orders/export?format=pdf` | 未执行（服务不可用） |",
        )
        self.assert_check_fails(verify, "存在未执行项时")

    def test_check_accepts_incomplete_conclusion(self) -> None:
        verify = VERIFY.replace(
            "| `GET https://orders.example.test/orders/export?format=pdf` | 通过 |",
            "| `GET https://orders.example.test/orders/export?format=pdf` | 未执行（服务不可用） |",
        ).replace("- 结论：全部通过", "- 结论：未完成：访问地址不可用")
        code, stdout, stderr, summary = self.run_script("check", verify=verify)
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual(result["items"]["not_run"], 1)
        self.assertIn("未完成：访问地址不可用", summary.read_text(encoding="utf-8"))

    def test_check_rejects_bad_verify_name(self) -> None:
        self.assert_check_fails(VERIFY, "验收文件名必须为 verify.v<n>.md", verify_name="result.md")

    def test_check_rejects_commit_mismatch(self) -> None:
        self.assert_check_fails(
            VERIFY.replace("- Commit：3f9c2ab", "- Commit：1111111"),
            "验收文件 Commit 必须与实现文件一致",
        )


if __name__ == "__main__":
    unittest.main()
