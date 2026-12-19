#!/usr/bin/env python3
"""validate_plan.py 的行为测试。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("validate_plan.py")
EXAMPLE = (SCRIPT.parent.parent / "references" / "plan-example.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


class ValidatePlanTest(unittest.TestCase):
    def run_script(
        self,
        text: str,
        *,
        clarity: int = 2,
        clarity_basis: str = "目标明确，仍有一条业务规则待定",
        complexity: int = 2,
        complexity_basis: str = "跨前后端两个模块，已有导出器范式可复用",
        verifiability: int = 2,
        verifiability_basis: str = "主要目标可自动验证，入口展示需要人工观察",
        name: str = "plan.v1.md",
    ) -> tuple[int, str, str, Path]:
        tmp = Path(tempfile.mkdtemp())
        plan = tmp / name
        plan.write_text(text, encoding="utf-8")
        summary = tmp / "summary.md"
        args = [
            sys.executable, str(SCRIPT), str(plan), "--issue", ISSUE,
            "--clarity", str(clarity), "--clarity-basis", clarity_basis,
            "--complexity", str(complexity), "--complexity-basis", complexity_basis,
            "--verifiability", str(verifiability), "--verifiability-basis", verifiability_basis,
            "--summary-out", str(summary),
        ]
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, proc.stdout, proc.stderr, summary

    def assert_fails(self, text: str, message: str, **kwargs: object) -> None:
        code, _, stderr, summary = self.run_script(text, **kwargs)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)
        self.assertFalse(summary.exists())

    def test_example_passes_with_model_scores(self) -> None:
        code, stdout, stderr, summary = self.run_script(EXAMPLE)
        self.assertEqual(code, 0, stderr)
        result = json.loads(stdout)
        self.assertEqual(result["clarity"], {"score": 2, "basis": "目标明确，仍有一条业务规则待定"})
        self.assertEqual(result["complexity"]["score"], 2)
        self.assertEqual(result["verifiability"],
                         {"score": 2, "basis": "主要目标可自动验证，入口展示需要人工观察；自动 5 项，人工 1 项，未知 0 项"})
        self.assertEqual(result["version"], 1)
        self.assertIn("| 清晰度 | 2 | 目标明确，仍有一条业务规则待定 |",
                      summary.read_text(encoding="utf-8"))

    def test_later_version(self) -> None:
        code, stdout, stderr, _ = self.run_script(EXAMPLE, name="plan.v2.md")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(json.loads(stdout)["version"], 2)

    def test_unconfirmed_goal_is_allowed(self) -> None:
        text = replace(EXAMPLE, "直接在表格软件中筛选", "直接在表格软件中筛选（状态：PROPOSED）")
        text = replace(text, "（影响：业务规则；阻塞：是）",
                       "（影响：业务规则；阻塞：是）\n  - 导出格式是否确定为 Excel（影响：目标；阻塞：是）")
        code, _, stderr, _ = self.run_script(text, clarity=1, clarity_basis="目标仍有关键假设")
        self.assertEqual(code, 0, stderr)

    def test_open_blocking_item_must_be_pending(self) -> None:
        text = replace(EXAMPLE, "- 待确认项：\n  - 筛选结果超过 5 万行时是否拒绝导出（影响：业务规则；阻塞：是）",
                       "- 待确认项：无")
        self.assert_fails(text, "阻塞项“业务规则”标为 PROPOSED 或 UNKNOWN，必须出现在待确认项")

    def test_open_blocking_item_may_be_marked_non_blocking(self) -> None:
        text = replace(EXAMPLE, "（影响：业务规则；阻塞：是）", "（影响：业务规则；阻塞：否）")
        code, _, stderr, _ = self.run_script(text)
        self.assertEqual(code, 0, stderr)

    def test_blocking_labels_match_requirements(self) -> None:
        sys.path.insert(0, str(SCRIPT.parent))
        import validate_plan
        rows = (SCRIPT.parent.parent / "references" / "plan-requirements.md").read_text(encoding="utf-8").splitlines()
        blocking = [cells[0] for cells in ([c.strip() for c in r.strip("|").split("|")] for r in rows
                                           if r.startswith("| ") and not r.startswith("| 标签") and "---" not in r)
                    if len(cells) == 4 and cells[3] == "是"]
        self.assertEqual(validate_plan.BLOCKING_LABELS, blocking)

    def test_invalid_status(self) -> None:
        text = replace(EXAMPLE, "直接在表格软件中筛选", "直接在表格软件中筛选（状态：EXPLICIT）")
        self.assert_fails(text, "状态标记只能是")

    def test_unknown_value_requires_unknown_status(self) -> None:
        text = replace(EXAMPLE, "- 当前入口：`src/orders/export_controller.py:export_orders` 处理 `GET /orders/export?format=csv`",
                       "- 当前入口：未知：缺少代码入口信息")
        self.assert_fails(text, "值为“未知：”时状态必须是 UNKNOWN")

    def test_pending_item_format_is_checked(self) -> None:
        text = replace(EXAMPLE, "  - 筛选结果超过 5 万行时是否拒绝导出（影响：业务规则；阻塞：是）",
                       "  - 筛选结果超过 5 万行时是否拒绝导出")
        self.assert_fails(text, "待确认项格式必须为")

    def test_multiple_verifications_are_allowed(self) -> None:
        text = replace(EXAMPLE, "  - 验证：在订单列表页打开导出菜单查看（类型：人工）",
                       "  - 验证：在订单列表页打开导出菜单查看（类型：人工）\n"
                       "  - 验证：读取页面快照确认菜单项存在（类型：自动）")
        code, _, stderr, _ = self.run_script(text)
        self.assertEqual(code, 0, stderr)

    def test_verification_is_required(self) -> None:
        text = replace(EXAMPLE, "  - 验证：调用 `GET /orders/export?format=pdf`，检查状态码和错误信息（类型：自动）\n", "")
        self.assert_fails(text, "至少需要一行验证")

    def test_file_section_can_be_plain_text(self) -> None:
        old = """| 文件或模块 | 操作 | 责任 |
| --- | --- | --- |
| 导出器模块 `src/exporters/` | 新增 | 新增 Excel 导出器，实现 `Exporter` 接口，列定义复用 `src/exporters/csv_exporter.py:CsvExporter` |
| `src/orders/export_controller.py` | 修改 | 按 `format` 选择导出器 |
| `web/orders/ExportMenu.tsx` | 修改 | 新增“导出 Excel”选项 |
| `requirements.txt` | 修改 | 新增 `openpyxl` 依赖 |"""
        text = replace(EXAMPLE, old, "相关模块：导出器、订单控制器和订单列表前端。实现阶段根据代码确定具体文件。")
        code, _, stderr, _ = self.run_script(text)
        self.assertEqual(code, 0, stderr)

    def test_invalid_score_is_rejected_by_cli(self) -> None:
        code, _, stderr, summary = self.run_script(EXAMPLE, clarity=4)
        self.assertEqual(code, 2)
        self.assertIn("--clarity", stderr)
        self.assertFalse(summary.exists())

    def test_empty_score_basis_is_rejected(self) -> None:
        self.assert_fails(EXAMPLE, "--verifiability-basis 不能为空", verifiability_basis=" ")

    def test_section_order(self) -> None:
        text = replace(EXAMPLE, "## 3. 范围", "## 3. 范围界定")
        self.assert_fails(text, "章节必须依次为")

    def test_label_removed(self) -> None:
        text = replace(EXAMPLE, "- 用户问题：当前只能导出 CSV，用 Excel 打开时中文乱码，需要手工转换编码\n", "")
        self.assert_fails(text, "1. 需求定义：标签必须依次为")

    def test_unknown_verification_must_be_typed_unknown(self) -> None:
        text = replace(EXAMPLE, "  - 验证：用空筛选结果调用 Excel 导出器，解析写出的文件，只有表头行（类型：自动）",
                       "  - 验证：未知：没有测试夹具（类型：自动）")
        self.assert_fails(text, "验证内容为“未知：”时类型必须为 未知")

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
