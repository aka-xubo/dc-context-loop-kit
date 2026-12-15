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
REVIEW = (SCRIPT_DIR / "testdata" / "review.v1.md").read_text(encoding="utf-8")
SUMMARY = (SCRIPT_DIR / "testdata" / "summary.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"
NO_PLAN = "无计划可对照：未提供计划"


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


def section(text: str, name: str) -> str:
    """返回审查文件中“### <name>”小节的完整文本（含标题，直到下一个小节或文末）。"""
    start = text.index(f"### {name}\n")
    end = text.find("\n### ", start + 1)
    return text[start:] if end == -1 else text[start:end + 1]


def set_section(text: str, name: str, body: str) -> str:
    return text.replace(section(text, name), f"### {name}\n\n{body}\n\n" if name != "规范" else f"### {name}\n\n{body}\n")


class ValidateReviewTest(unittest.TestCase):
    def run_script(
        self,
        command: str,
        impl: str = IMPL,
        plan: str = PLAN,
        review: str = REVIEW,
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

    def test_items_non_utf8_plan_skips_plan_axis(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        impl_path, plan_path = tmp / "impl.v1.md", tmp / "plan.v2.md"
        impl_path.write_text(IMPL, encoding="utf-8")
        plan_path.write_bytes(PLAN.encode("gbk"))
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "items", str(impl_path), "--plan", str(plan_path), "--issue", ISSUE],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        r = json.loads(proc.stdout)
        self.assertIsNone(r["plan"])
        self.assertIn("计划文件无法读取", r["plan_error"])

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

    def assert_check_ok(self, review: str = REVIEW, **kwargs: object) -> tuple[dict, str]:
        code, stdout, stderr, summary = self.run_script("check", review=review, **kwargs)
        self.assertEqual(code, 0, stderr)
        return json.loads(stdout), summary.read_text(encoding="utf-8")

    def assert_check_fails(self, review: str, message: str, **kwargs: object) -> None:
        code, _, stderr, summary = self.run_script("check", review=review, **kwargs)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)
        self.assertFalse(summary.exists(), "校验失败时不应写出总结评论")

    def test_check_accepts_example(self) -> None:
        result, summary = self.assert_check_ok()
        self.assertEqual(summary, SUMMARY)
        self.assertEqual(result["blocking"], ["R1", "D1"])
        self.assertEqual(result["counts"], {"R": 2, "D": 1, "G": 1})
        self.assertEqual(result["conclusion"], "有阻塞问题")
        self.assertEqual(result["review"], "review.v1.md")

    def test_check_accepts_no_findings(self) -> None:
        review = REVIEW
        for name in ["计划", "缺陷", "规范"]:
            review = set_section(review, name, "- 无")
        review = replace(review, "- 结论：有阻塞问题", "- 结论：无阻塞问题")
        result, summary = self.assert_check_ok(review)
        self.assertEqual(result["blocking"], [])
        self.assertIn("- 计划方向：0 项，最严重：无\n", summary)
        self.assertIn("- 缺陷方向：0 项，最严重：无\n", summary)
        self.assertIn("- 规范方向：0 项，最严重：无\n", summary)
        self.assertTrue(summary.endswith("### 阻塞问题\n\n- 无\n"))

    def test_check_accepts_without_plan(self) -> None:
        review = replace(REVIEW, "- 计划：plan.v2.md", f"- 计划：{NO_PLAN}")
        review = set_section(review, "计划", f"- {NO_PLAN}")
        result, summary = self.assert_check_ok(review, with_plan=False)
        self.assertEqual(result["counts"]["R"], 0)
        self.assertIn(f"- 计划：{NO_PLAN}\n", summary)
        self.assertIn(f"- 计划方向：未审查（{NO_PLAN}）\n", summary)

    def test_check_rejects_plan_rows_without_plan(self) -> None:
        review = replace(REVIEW, "- 计划：plan.v2.md", f"- 计划：{NO_PLAN}")
        self.assert_check_fails(review, "没有计划时，计划小节只能是", with_plan=False)

    def test_check_rejects_plan_name_when_plan_unavailable(self) -> None:
        self.assert_check_fails(REVIEW, "计划不可用时，审查文件的计划必须写", with_plan=False)

    def test_check_rejects_unknown_plan_basis(self) -> None:
        review = replace(REVIEW, "| 失败路径：不支持的格式返回 400 |", "| 性能目标：导出不超过 1 秒 |")
        self.assert_check_fails(review, "计划依据引用的标签在计划中不存在：性能目标")

    def test_check_accepts_v_basis(self) -> None:
        self.assert_check_ok(replace(
            REVIEW, "| 失败路径：不支持的格式返回 400 |", "| V3：请求不支持的格式时返回 400 |"
        ))

    def test_check_rejects_unknown_v_basis(self) -> None:
        review = replace(REVIEW, "| 失败路径：不支持的格式返回 400 |", "| V9：请求不支持的格式时返回 400 |")
        self.assert_check_fails(review, "计划依据引用的标签在计划中不存在：V9")

    def test_check_accepts_basis_from_any_section_but_7(self) -> None:
        for basis in ["当前限制：当前入口只接受 csv", "待确认项：无"]:
            self.assert_check_ok(replace(REVIEW, "| 失败路径：不支持的格式返回 400 |", f"| {basis} |"))

    def test_check_plan_basis_splits_on_first_colon(self) -> None:
        self.assert_check_ok(replace(
            REVIEW, "| 包含：后端新增 `format=xlsx` 导出 |", "| 包含：后端新增 `format=xlsx` 导出：补充 |"
        ))

    def test_check_rejects_blocking_smell(self) -> None:
        review = replace(REVIEW, "| G1 | P2 | 代码异味 |", "| G1 | P1 | 代码异味 |")
        self.assert_check_fails(review, "代码异味的级别不能高于 P2：G1")

    def test_check_rejects_wrong_conclusion(self) -> None:
        review = replace(REVIEW, "- 结论：有阻塞问题", "- 结论：无阻塞问题")
        self.assert_check_fails(review, "存在 P0 或 P1 时，结论必须为“有阻塞问题”")

    def test_check_rejects_blocking_conclusion_without_blocking(self) -> None:
        review = replace(REVIEW, "| R1 | P1 |", "| R1 | P2 |")
        review = replace(review, "| D1 | P0 |", "| D1 | P2 |")
        self.assert_check_fails(review, "不存在 P0 或 P1 时，结论必须为“无阻塞问题”")

    def test_check_rejects_non_sequential_id(self) -> None:
        self.assert_check_fails(replace(REVIEW, "| D1 |", "| D2 |"), "缺陷编号必须从 D1 连续递增")

    def test_check_rejects_bad_level(self) -> None:
        self.assert_check_fails(replace(REVIEW, "| R1 | P1 |", "| R1 | 高 |"), "级别只能是 P0、P1、P2、P3")

    def test_check_rejects_bad_type(self) -> None:
        self.assert_check_fails(replace(REVIEW, "| 漏实现 |", "| 未实现 |"), "计划小节类型只能是")

    def test_check_rejects_bad_standard_type(self) -> None:
        self.assert_check_fails(replace(REVIEW, "| 代码异味 |", "| 坏味道 |"), "规范小节类型只能是")

    def test_check_rejects_placeholder_cell(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "| 先写表头，再遍历 rows |", "| <修复建议> |"), "未填写"
        )

    def test_check_rejects_wrong_column_count(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "| 空结果导出返回 500 | 先写表头，再遍历 rows |", "| 先写表头，再遍历 rows |"),
            "必须有 6 列",
        )

    def test_check_accepts_header_variants(self) -> None:
        header = "| 编号 | 级别 | 位置 | 触发场景 | 影响 | 修复建议 |\n| --- | --- | --- | --- | --- | --- |"
        for variant in [
            "| 编号 | 级别 | 位置 | 触发场景 | 影响 | 修复建议 |  \n| --- | --- | --- | --- | --- | --- | ",
            "|编号|级别|位置|触发场景|影响|修复建议|\n|---|---|---|---|---|---|",
            "| 编号 | 级别 | 位置 | 触发场景 | 影响 | 修复建议 |\n| :--- | :---: | ---: | --- | :-- | --- |",
            "|编号|级别|位置|触发场景|影响|修复建议|\n|:---|:---:|---:|---|:--|---|",
        ]:
            self.assert_check_ok(replace(REVIEW, header, variant))

    def test_check_rejects_wrong_header_names(self) -> None:
        code, _, stderr, summary = self.run_script("check", review=replace(REVIEW, "| 触发场景 |", "| 场景 |"))
        self.assertEqual(code, 1, stderr)
        self.assertIn("缺陷小节表头必须为 编号、级别、位置、触发场景、影响、修复建议", stderr)
        self.assertIn("实际为 编号、级别、位置、场景、影响、修复建议", stderr)
        self.assertFalse(summary.exists())

    def test_check_rejects_bad_separator(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "| --- | --- | --- | --- | --- | --- |", "| --- | --- | --- | --- | --- |"),
            "缺陷小节表头下一行必须是 6 列的分隔行",
        )

    def test_check_accepts_angle_brackets_in_code(self) -> None:
        self.assert_check_ok(replace(
            REVIEW, "| 筛选结果为空 → `rows[0]` 抛 IndexError |", "| `List<String>` 为空 → 抛异常 |"
        ))

    def test_check_accepts_escaped_pipe(self) -> None:
        self.assert_check_ok(replace(REVIEW, "| 列定义与 CsvExporter 重复 |", "| `a \\| b` 重复 |"))

    def test_check_rejects_commit_mismatch(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "- Commit：3f9c2ab", "- Commit：1111111"), "审查文件的 Commit 必须与实现文件一致"
        )

    def test_check_rejects_branch_mismatch(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "- 分支：issue/HTW-2152", "- 分支：main"), "审查文件的分支必须与实现文件一致"
        )

    def test_check_rejects_impl_mismatch(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "- 实现：impl.v1.md", "- 实现：impl.v2.md"), "审查文件的实现必须是 impl.v1.md"
        )

    def test_check_rejects_bad_baseline(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "- 基准：origin/main（a1b2c3d；来源：项目仓库资源）", "- 基准：origin/main"),
            "基准格式必须为",
        )

    def test_check_rejects_placeholder_baseline(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "- 基准：origin/main（", "- 基准：<remote>/<base-ref>（"),
            "基准未填写",
        )

    def test_check_accepts_angle_brackets_inside_baseline_ref(self) -> None:
        self.assert_check_ok(replace(REVIEW, "- 基准：origin/main（", "- 基准：origin/feature<x>（"))

    def test_check_rejects_placeholder_standard_source(self) -> None:
        self.assert_check_fails(
            replace(REVIEW, "- `AGENTS.md`", "- `<规范文件路径>`"),
            "规范来源未填写",
        )

    def test_check_accepts_default_branch_baseline(self) -> None:
        self.assert_check_ok(replace(REVIEW, "来源：项目仓库资源", "来源：远端默认分支"))

    def test_check_rejects_section_order(self) -> None:
        defects, standards = section(REVIEW, "缺陷"), section(REVIEW, "规范")
        review = REVIEW.replace(defects, "").replace(standards, standards + "\n" + defects.rstrip("\n") + "\n")
        self.assert_check_fails(review, "文件小节必须依次为")

    def test_check_rejects_bad_review_name(self) -> None:
        self.assert_check_fails(REVIEW, "审查文件名必须为 review.v<n>.md", review_name="result.md")

    def test_check_accepts_no_standard_files(self) -> None:
        self.assert_check_ok(replace(REVIEW, "- `AGENTS.md`", "- 无（使用代码异味基线）"))

    def test_check_rejects_bad_standard_source(self) -> None:
        self.assert_check_fails(replace(REVIEW, "- `AGENTS.md`", "- AGENTS.md"), "规范来源")

    def test_check_rejects_invalid_impl(self) -> None:
        self.assert_check_fails(
            REVIEW, "Commit 必须是 7 到 40 位小写十六进制", impl=replace(IMPL, "- Commit：3f9c2ab", "- Commit：XYZ")
        )


if __name__ == "__main__":
    unittest.main()
