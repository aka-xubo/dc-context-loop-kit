#!/usr/bin/env python3
"""validate_review.py 的测试。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPT = SCRIPT_DIR / "validate_review.py"
PLAN = (SCRIPT_DIR / "testdata" / "plan.v2.md").read_text(encoding="utf-8")
IMPL = (SCRIPT_DIR / "testdata" / "impl.v1.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


class ValidateReviewTest(unittest.TestCase):
    def run_script(
        self,
        command: str,
        impl: str = IMPL,
        plan: str = PLAN,
        review: str = "",
        impl_name: str = "impl.v1.md",
        plan_name: str = "plan.v2.md",
        review_name: str = "review.v1.md",
        issue: str = ISSUE,
        with_plan: bool = True,
    ) -> tuple[int, str, str, Path]:
        tmp = Path(tempfile.mkdtemp())
        summary = tmp / "summary.md"
        impl_path = tmp / impl_name
        plan_path = tmp / plan_name
        review_path = tmp / review_name
        impl_path.write_text(impl, encoding="utf-8")
        plan_path.write_text(plan, encoding="utf-8")
        review_path.write_text(review, encoding="utf-8")
        args = [sys.executable, str(SCRIPT), command, str(impl_path)]
        if command == "check":
            args.append(str(review_path))
        if with_plan:
            args += ["--plan", str(plan_path)]
        args += ["--issue", issue]
        if command == "check":
            args += ["--summary-out", str(summary)]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr, summary

    def assert_items_ok(self, **kwargs: object) -> dict:
        code, stdout, stderr, _ = self.run_script("items", **kwargs)
        self.assertEqual(code, 0, stderr)
        return json.loads(stdout)

    def assert_items_fail(self, impl: str, message: str, **kwargs: object) -> None:
        code, _, stderr, _ = self.run_script("items", impl=impl, **kwargs)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)

    def test_items_outputs_impl_target_and_plan_refs(self) -> None:
        r = self.assert_items_ok()
        self.assertEqual((r["branch"], r["commit"], r["plan"]), ("issue/HTW-2152", "3f9c2ab", "plan.v2.md"))
        self.assertEqual(r["impl"], "impl.v1.md")
        self.assertEqual(r["remote"], "https://git.example.com/shop/orders.git")
        self.assertIsNone(r["plan_error"])
        self.assertEqual([i["id"] for i in r["items"]], ["V1", "V2", "V3", "V4"])
        self.assertIn("失败路径", r["labels"])
        self.assertIn("目标", r["labels"])
        self.assertIn("包含", r["labels"])

    def test_items_accepts_incomplete_impl(self) -> None:
        self.assert_items_ok(impl=replace(IMPL, "- 结论：全部通过", "- 结论：未完成：服务未启动"))

    def test_items_accepts_any_branch(self) -> None:
        r = self.assert_items_ok(impl=replace(IMPL, "- 分支：issue/HTW-2152", "- 分支：feature/x"))
        self.assertEqual(r["branch"], "feature/x")

    def test_items_accepts_unconfirmed_plan(self) -> None:
        plan = replace(
            PLAN,
            "直接在表格软件中筛选（状态：CONFIRMED）",
            "直接在表格软件中筛选（状态：PROPOSED）",
        )
        plan = replace(plan, "- 待确认项：无", "- 待确认项：是否支持 xls（影响：范围；阻塞：是）")
        r = self.assert_items_ok(plan=plan)
        self.assertEqual(r["plan"], "plan.v2.md")

    def test_items_accepts_plan_without_automatic_item(self) -> None:
        r = self.assert_items_ok(plan=replace(PLAN, "（类型：自动）", "（类型：人工）"))
        self.assertEqual(r["plan"], "plan.v2.md")

    def test_items_without_plan_skips_plan_axis(self) -> None:
        r = self.assert_items_ok(with_plan=False)
        self.assertIsNone(r["plan"])
        self.assertIn("未提供计划", r["plan_error"])
        self.assertEqual((r["labels"], r["items"]), ([], []))

    def test_items_plan_mismatch_skips_plan_axis(self) -> None:
        r = self.assert_items_ok(issue="HTW-9999")
        self.assertIsNone(r["plan"])
        self.assertIn("Issue 不一致", r["plan_error"])
        r = self.assert_items_ok(plan_name="plan.v3.md")
        self.assertIsNone(r["plan"])
        self.assertIn("与实现文件的计划 plan.v2.md 不一致", r["plan_error"])

    def test_items_plan_without_verification_skips_plan_axis(self) -> None:
        plan = PLAN.split("## 7. 验证与验收")[0]
        r = self.assert_items_ok(plan=plan)
        self.assertIsNone(r["plan"])
        self.assertIn("计划缺少 7. 验证与验收", r["plan_error"])

    def test_items_rejects_bad_impl_name(self) -> None:
        self.assert_items_fail(IMPL, "实现文件名必须为 impl.v<n>.md", impl_name="result.md")

    def test_items_rejects_bad_commit(self) -> None:
        self.assert_items_fail(
            replace(IMPL, "- Commit：3f9c2ab", "- Commit：XYZ"),
            "Commit 必须是 7 到 40 位小写十六进制",
        )

    def test_items_rejects_missing_branch(self) -> None:
        self.assert_items_fail(
            replace(IMPL, "- 分支：issue/HTW-2152\n", ""),
            "实现文件缺少字段：分支",
        )

    def test_items_rejects_placeholder_remote(self) -> None:
        self.assert_items_fail(
            replace(IMPL, "- 远端：https://git.example.com/shop/orders.git", "- 远端：<目标仓库>"),
            "实现文件字段未填写：远端",
        )

    def test_items_missing_impl_is_usage_error(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "items", str(tmp / "impl.v1.md"), "--issue", ISSUE],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)


if __name__ == "__main__":
    unittest.main()
