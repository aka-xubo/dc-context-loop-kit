#!/usr/bin/env python3
"""finish.py 的测试。用假的 multica 记录发布参数，不访问真实 Issue。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPT = SCRIPT_DIR / "finish.py"
BODY = (SCRIPT_DIR / "testdata" / "review-body.md").read_text(encoding="utf-8")
REVIEW = (SCRIPT_DIR / "testdata" / "review.md").read_text(encoding="utf-8")
SUMMARY = (SCRIPT_DIR / "testdata" / "summary.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"

FAKE_MULTICA = """#!/bin/sh
case "$1 $2 $3" in
  "issue comment list")
    printf '{"comments":[
      {"id":"c-impl-2","type":"comment","created_at":"2026-12-01T00:00:00Z","attachments":[{"id":"impl-2","name":"impl.md","content_type":"text/markdown; charset=utf-8"}]},
      {"id":"c-impl-3","type":"comment","created_at":"2026-12-02T00:00:00Z","attachments":[{"id":"impl-3","name":"impl.md","content_type":"text/markdown"}]},
      {"id":"c-old","type":"comment","created_at":"2026-12-03T00:00:00Z","attachments":[{"id":"impl-1","name":"impl.md","content_type":"TEXT/MARKDOWN"}]},
      {"id":"c-review-1","type":"comment","created_at":"2026-12-04T00:00:00Z","attachments":[{"id":"review-0","name":"review.md","content_type":"text/markdown"}]},
      {"id":"c-review-2","type":"comment","created_at":"2026-12-05T00:00:00Z","attachments":[{"id":"review-2","name":"review.md","content_type":"text/markdown"}]},
      {"id":"c-review-3","type":"comment","created_at":"2026-12-06T00:00:00Z","attachments":[{"id":"review-3","name":"review.md","content_type":"text/markdown"}]},
      {"id":"c-review-4","type":"comment","created_at":"2026-12-07T00:00:00Z","attachments":[{"id":"review-1","name":"review.md","content_type":"text/markdown"}]}
    ]}\\n'
    exit 0 ;;
  "issue property set")
    for arg in "$@"; do
      [ "$prev" = "--value" ] && printf '%s' "$arg" > "$FAKE_MULTICA_LOG.property"
      prev="$arg"
    done
    echo '{}'
    exit 0 ;;
  "issue property list")
    value=$(cat "$FAKE_MULTICA_LOG.property" 2>/dev/null)
    printf '[{"name":"代码审查结论","display":"%s"}]\\n' "$value"
    exit 0 ;;
esac
case "$1 $2" in
  "issue status")
    printf '%s\\n' "$@" > "$FAKE_MULTICA_LOG.status"
    if [ -n "$FAKE_STATUS_FAIL" ]; then echo "unknown status" >&2; exit 1; fi
    echo '{}'
    exit 0 ;;
  "issue get")
    value=$(sed -n 4p "$FAKE_MULTICA_LOG.status" 2>/dev/null)
    [ -n "$FAKE_STATUS_READBACK" ] && value="$FAKE_STATUS_READBACK"
    printf '{"identifier": "%s", "status": "%s"}\\n' "$3" "$value"
    exit 0 ;;
esac
printf '%s\\n' "$@" > "$FAKE_MULTICA_LOG"
for arg in "$@"; do
  case "$prev" in
    --content-file) cp "$arg" "$FAKE_MULTICA_LOG.summary" ;;
    --attachment) cp "$arg" "$FAKE_MULTICA_LOG.review" ;;
  esac
  prev="$arg"
done
if [ -n "$FAKE_MULTICA_FAIL" ]; then echo "server error" >&2; exit 1; fi
echo '{"id":"c-1","attachments":[{"id":"review-1","name":"review.md","version":"99"}]}'
"""


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


class FinishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.ops = self.tmp / ".op"
        self.ops.mkdir()
        self.body = self.ops / "review-body.md"
        self.fake = self.tmp / "multica"
        self.fake.write_text(FAKE_MULTICA, encoding="utf-8")
        self.fake.chmod(0o755)
        self.log = self.tmp / "multica.log"

    def run_finish(self, body: str = BODY, blocked: str = None, fail_publish: bool = False,
                   readback: str = "", **overrides):
        self.ops.mkdir(exist_ok=True)
        self.body.write_text(body, encoding="utf-8")
        env = dict(os.environ, MULTICA_BIN=str(self.fake), FAKE_MULTICA_LOG=str(self.log))
        if fail_publish:
            env["FAKE_MULTICA_FAIL"] = "1"
        if readback:
            env["FAKE_STATUS_READBACK"] = readback
        if overrides.pop("fail_status", False):
            env["FAKE_STATUS_FAIL"] = "1"
        options = {"impl": "impl.md", "impl-attachment-id": "impl-1",
                   "plan": "plan.md", "plan-attachment-id": "a-plan-1",
                   "branch": "issue/HTW-2152", "commit": "3f9c2ab"}
        options.update(overrides)
        args = [sys.executable, str(SCRIPT), ISSUE]
        for name, value in options.items():
            args += [f"--{name}", value]
        if blocked is None:
            args += ["--commits", "3f9c2ab", "1a2b3c4", "--body", str(self.body)]
        else:
            args += ["--blocked", blocked]
        args += ["--cleanup", str(self.ops)]
        proc = subprocess.run(args, cwd=self.tmp, env=env, capture_output=True, text=True, encoding="utf-8")
        result = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return proc.returncode, result, proc.stderr

    def status_call(self):
        path = Path(f"{self.log}.status")
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else None

    def non_blocking_body(self) -> str:
        body = replace(BODY, "#1（P1，漏实现）", "#1（P2，漏实现）")
        return replace(body, "#3（P0）", "#3（P2）")

    def test_blocking_findings_move_issue_to_in_progress(self):
        code, result, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.status_call(), ["issue", "status", ISSUE, "in_progress", "--no-start", "--output", "json"])
        self.assertEqual(result["status"], "in_progress")

    def test_status_unchanged_without_blocking_findings_or_when_blocked(self):
        code, result, stderr = self.run_finish(self.non_blocking_body())
        self.assertEqual(code, 0, stderr)
        self.assertIsNone(self.status_call())
        self.assertNotIn("status", result)
        self.assertEqual(result["property"], "通过|impl.md-v3|review.md-v4")
        code, result, stderr = self.run_finish(blocked="fetch 失败")
        self.assertEqual(code, 0, stderr)
        self.assertIsNone(self.status_call())
        self.assertEqual(result["property"], "未完成|impl.md-v3")

    def test_publish_failure_does_not_change_status(self):
        code, _, _ = self.run_finish(fail_publish=True)
        self.assertEqual(code, 3)
        self.assertIsNone(self.status_call())

    def test_status_failure_message_keeps_space_after_command(self):
        code, result, _ = self.run_finish(fail_status=True)
        self.assertEqual(code, 3)
        self.assertTrue(result["error"].startswith("multica issue status 失败："), result["error"])
        self.assertIn("unknown status", result["error"])

    def test_status_readback_mismatch_is_reported(self):
        code, result, _ = self.run_finish(readback="in_review")
        self.assertEqual(code, 3)
        self.assertIn("读回不一致", result["error"])
        self.assertEqual(result["comment"]["id"], "c-1")

    def published(self, kind: str) -> str:
        return Path(f"{self.log}.{kind}").read_text(encoding="utf-8")

    def assert_rejected(self, body: str, message: str) -> None:
        code, _, stderr = self.run_finish(body)
        self.assertEqual(code, 1, stderr)
        self.assertIn(message, stderr)
        self.assertFalse(self.log.exists())

    def test_example_generates_review_and_summary(self):
        code, result, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.published("review"), REVIEW)
        self.assertEqual(self.published("summary"), SUMMARY)
        self.assertEqual(result["conclusion"], "有阻塞问题")
        self.assertEqual(result["property"], "不通过|impl.md-v3|review.md-v4")
        self.assertEqual(result["property_readback"], "不通过|impl.md-v3|review.md-v4")
        self.assertEqual(result["impl_version"], "impl.md-v3")
        self.assertEqual(result["review_version"], "review.md-v4")
        self.assertEqual([b["id"] for b in result["blocking"]], ["#3", "#1"])
        self.assertEqual(result["counts"], {"计划": 2, "缺陷": 1, "规范": 1})
        self.assertNotRegex(self.published("review"), r"\b[RDG][1-9]")
        self.assertFalse(self.ops.exists())

    def test_conclusion_follows_blocking_findings(self):
        code, result, stderr = self.run_finish(self.non_blocking_body())
        self.assertEqual(code, 0, stderr)
        self.assertEqual(result["conclusion"], "无阻塞问题")
        self.assertEqual(result["property"], "通过|impl.md-v3|review.md-v4")
        self.assertIn("- 结论：无阻塞问题\n- 级别合计：P0 0 · P1 0 · P2 3 · P3 1", self.published("review"))
        self.assertIn("### 阻塞问题\n\n- 无", self.published("summary"))

    def test_no_findings_counts_zero(self):
        body = "### 计划\n\n- 无\n\n### 缺陷\n\n- 无\n\n### 规范\n\n- 无\n"
        code, result, stderr = self.run_finish(body)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(result["conclusion"], "无阻塞问题")
        summary = self.published("summary")
        self.assertIn("- 级别合计：P0 0 · P1 0 · P2 0 · P3 0\n- 方向合计：计划 0 · 缺陷 0 · 规范 0", summary)
        self.assertIn("### 阻塞问题\n\n- 无", summary)

    def test_free_content_under_findings_is_kept(self):
        body = replace(BODY, "  - 修复建议：先写表头，再遍历 rows",
                       "  - 修复建议：先写表头，再遍历 rows\n  - 复现：用空筛选条件请求导出")
        code, _, stderr = self.run_finish(body)
        self.assertEqual(code, 0, stderr)
        self.assertIn("复现：用空筛选条件请求导出", self.published("review"))

    def test_prose_mentioning_level_is_not_a_finding(self):
        body = replace(BODY, "### 规范来源", "### 阅读说明\n\n按入口、核心逻辑、测试顺序阅读，P0 级问题优先核对。\n\n### 规范来源")
        code, _, stderr = self.run_finish(body)
        self.assertEqual(code, 0, stderr)

    def test_not_reviewed_axis_is_shown_in_summary(self):
        start = BODY.index("### 规范\n")
        body = BODY[:start] + "### 规范\n\n- 未审查：本次只改测试数据\n"
        code, result, stderr = self.run_finish(body)
        self.assertEqual(code, 0, stderr)
        self.assertIn("- 方向合计：计划 2 · 缺陷 1 · 规范 未审查：本次只改测试数据", self.published("summary"))
        self.assertEqual(result["skipped"], {"规范": "本次只改测试数据"})

    def test_missing_or_empty_axis_is_rejected(self):
        start = BODY.index("### 规范\n")
        self.assert_rejected(BODY[:start], "审查记录缺少小节“### 规范”")
        self.assert_rejected(BODY[:start] + "### 规范\n\n", "“### 规范”没有内容")

    def test_finding_format_is_checked(self):
        cases = [
            (replace(BODY, "- #3（P0）：", "- #3："), "发现首行必须为"),
            (replace(BODY, "- #3（P0）：", "- D1（P0）："), "发现首行必须为“- #<n>"),
            (replace(BODY, "  - 位置：`src/exporters/xlsx.py:27`\n", ""), "发现 #3 缺少位置行"),
            (replace(BODY, "- #4（P2，代码异味）", "- #4（P1，代码异味）"), "级别不能高于 P2"),
            (replace(BODY, "- #2（P3，超出范围）", "- #1（P3，超出范围）"), "发现编号 #1 重复出现"),
            (replace(BODY, "- #2（P3，超出范围）", "- #5（P3，超出范围）"), "发现编号应为 #2，实际为 #5"),
            (replace(replace(BODY, "- #1（P1，", "- #X（P1，"), "- #2（P3，", "- #1（P3，").replace("- #X（P1，", "- #2（P1，"),
             "发现编号应为 #1，实际为 #2"),
        ]
        for body, message in cases:
            with self.subTest(message=message):
                self.assert_rejected(body, message)

    def test_numbering_follows_section_order_in_file(self):
        plan_start, defect_start = BODY.index("### 计划\n"), BODY.index("### 缺陷\n")
        rule_start = BODY.index("### 规范\n")
        plan = BODY[plan_start:defect_start].replace("#1（", "#A（").replace("#2（", "#B（")
        defect = BODY[defect_start:rule_start].replace("#3（", "#1（")
        plan = plan.replace("#A（", "#2（").replace("#B（", "#3（")
        body = BODY[:plan_start] + defect + plan + BODY[rule_start:]
        code, result, stderr = self.run_finish(body)
        self.assertEqual(code, 0, stderr)
        self.assertEqual([b["id"] for b in result["blocking"]], ["#1", "#2"])

    def test_malformed_first_line_does_not_report_numbering_gap(self):
        body = replace(BODY, "- #2（P3，超出范围）：", "- #2：")
        code, _, stderr = self.run_finish(body)
        self.assertEqual(code, 1)
        self.assertIn("发现首行必须为", stderr)
        self.assertNotIn("发现编号应为", stderr)

    def test_bad_arguments_are_rejected(self):
        for overrides, message in (({"plan": "other.md"}, "计划文件名"), ({"impl": "report.md"}, "实现文件名"),
                                   ({"commit": "HEAD"}, "实现 Commit 必须是")):
            with self.subTest(overrides=overrides):
                code, _, stderr = self.run_finish(**overrides)
                self.assertEqual(code, 1)
                self.assertIn(message, stderr)

    def test_blocked_publishes_explanation_without_attachment(self):
        code, result, stderr = self.run_finish(blocked="实现 Commit 不在 origin/issue/HTW-2152 上")
        self.assertEqual(code, 0, stderr)
        summary = self.published("summary")
        self.assertTrue(summary.startswith("## Issue Review：未开始审查"))
        self.assertIn("- 结论：未完成：实现 Commit 不在 origin/issue/HTW-2152 上", summary)
        self.assertNotIn("--attachment", self.log.read_text(encoding="utf-8"))
        self.assertFalse(self.ops.exists())

    def test_blocked_requires_reason(self):
        code, _, stderr = self.run_finish(blocked=" ")
        self.assertEqual(code, 1)
        self.assertIn("原因不能为空", stderr)

    def test_publish_failure_reports_error_and_cleans_up(self):
        code, result, _ = self.run_finish(fail_publish=True)
        self.assertEqual(code, 3)
        self.assertIn("发布评论失败", result["error"])
        self.assertFalse(self.ops.exists())


if __name__ == "__main__":
    unittest.main()
