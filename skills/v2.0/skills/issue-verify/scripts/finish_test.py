#!/usr/bin/env python3
"""finish.py 的测试。用假的 multica 记录发布和属性写入，不访问真实 Issue。"""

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
TESTDATA = SCRIPT_DIR / "testdata"
PLAN = (TESTDATA / "plan.md").read_text(encoding="utf-8")
IMPL = (TESTDATA / "impl.md").read_text(encoding="utf-8")
BODY = (TESTDATA / "verify-body.md").read_text(encoding="utf-8")
VERIFY = (TESTDATA / "verify.md").read_text(encoding="utf-8")
SUMMARY = (TESTDATA / "summary.md").read_text(encoding="utf-8")
ISSUE = "HTW-2152"
URL = "https://orders.example.test"
V3_RESULT = "  - 命令或请求：`GET https://orders.example.test/orders/export?format=pdf`\n  - 结果：通过"

FAKE_MULTICA = """#!/bin/sh
case "$1 $2 $3" in
  "issue comment add")
    printf '%s\\n' "$@" > "$FAKE_LOG.comment"
    prev=""
    for arg in "$@"; do
      case "$prev" in
        --content-file) cp "$arg" "$FAKE_LOG.summary" ;;
        --attachment) cp "$arg" "$FAKE_LOG.verify" ;;
      esac
      prev="$arg"
    done
    if [ -n "$FAKE_FAIL_COMMENT" ]; then echo "server error" >&2; exit 1; fi
    echo '{"id": "c-1"}' ;;
  "issue comment list")
    if [ -n "$FAKE_FAIL_COMMENT_LIST" ]; then echo "comment list error" >&2; exit 1; fi
    echo '{"comments":[
      {"id":"c-impl-1","type":"comment","created_at":"2026-12-01T00:00:00Z","attachments":[{"id":"a-impl-1","name":"impl.md","content_type":"text/markdown"}]},
      {"id":"c-plan","type":"comment","created_at":"2026-12-01T00:00:00Z","attachments":[{"id":"a-plan-1","name":"plan.md","content_type":"text/markdown"}]},
      {"id":"c-impl-2","type":"comment","created_at":"2026-12-02T00:00:00Z","attachments":[{"id":"a-impl-2","name":"impl.md","content_type":"text/markdown"}]},
      {"id":"c-impl-3","type":"comment","created_at":"2026-12-03T00:00:00Z","attachments":[{"id":"a-impl-3","name":"impl.md","content_type":"text/markdown"}]},
      {"id":"c-verify-1","type":"comment","created_at":"2026-12-01T00:00:00Z","attachments":[{"id":"v-0","name":"verify.md","content_type":"text/markdown"}]},
      {"id":"c-verify-2","type":"comment","created_at":"2026-12-02T00:00:00Z","attachments":[{"id":"v-2","name":"verify.md","content_type":"text/markdown"}]},
      {"id":"c-verify-3","type":"comment","created_at":"2026-12-03T00:00:00Z","attachments":[{"id":"v-3","name":"verify.md","content_type":"text/markdown"}]},
      {"id":"c-verify-4","type":"comment","created_at":"2026-12-04T00:00:00Z","attachments":[{"id":"v-4","name":"verify.md","content_type":"text/markdown"}]},
      {"id":"c-1","type":"comment","created_at":"2026-12-05T00:00:00Z","attachments":[{"id":"v-1","name":"verify.md","content_type":"text/markdown"}]}
    ]}' ;;
  "issue property set")
    prev=""
    for arg in "$@"; do
      [ "$prev" = "--value" ] && printf '%s' "$arg" > "$FAKE_LOG.property"
      prev="$arg"
    done
    echo '{}' ;;
  "issue status "*)
    printf '%s\\n' "$@" > "$FAKE_LOG.status"
    echo '{}' ;;
  "issue get "*)
    value=$(sed -n 4p "$FAKE_LOG.status" 2>/dev/null)
    [ -n "$FAKE_STATUS_READBACK" ] && value="$FAKE_STATUS_READBACK"
    printf '{"identifier": "%s", "status": "%s"}\\n' "$3" "$value" ;;
  "issue property list")
    value=$(cat "$FAKE_LOG.property" 2>/dev/null)
    [ -n "$FAKE_READBACK" ] && value="$FAKE_READBACK"
    printf '[{"name": "需求验收结论", "type": "text", "value": "%s", "display": "%s"}]\\n' "$value" "$value" ;;
esac
"""


def replace(text: str, old: str, new: str) -> str:
    assert old in text, f"样例中找不到：{old}"
    return text.replace(old, new)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


class FinishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.ops = self.tmp / ".op"
        self.fake = self.tmp / "multica"
        self.fake.write_text(FAKE_MULTICA, encoding="utf-8")
        self.fake.chmod(0o755)
        self.log = self.tmp / "multica"

    def run_finish(self, *extra: str, body: str = BODY, plan: str = PLAN, impl: str = IMPL,
                   impl_attachment_id: str = "a-impl-2", env_extra: dict = None,
                   with_body: bool = True):
        self.ops.mkdir(exist_ok=True)
        (self.ops / "plan.md").write_text(plan, encoding="utf-8")
        (self.ops / "impl.md").write_text(impl, encoding="utf-8")
        args = [sys.executable, str(SCRIPT), ISSUE,
                "--plan", str(self.ops / "plan.md"), "--impl", str(self.ops / "impl.md"),
                "--plan-attachment-id", "a-plan-1",
                "--impl-attachment-id", impl_attachment_id]
        if with_body:
            (self.ops / "verify-body.md").write_text(body, encoding="utf-8")
            args += ["--body", str(self.ops / "verify-body.md")]
        args += [*extra, "--cleanup", str(self.ops)]
        env = dict(os.environ, MULTICA_BIN=str(self.fake), FAKE_LOG=str(self.log), **(env_extra or {}))
        proc = subprocess.run(args, cwd=self.tmp, env=env, capture_output=True, text=True, encoding="utf-8")
        result = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return proc.returncode, result, proc.stderr

    def published(self, suffix: str) -> str:
        return Path(f"{self.log}.{suffix}").read_text(encoding="utf-8")

    def property_written(self) -> bool:
        return Path(f"{self.log}.property").exists()

    def status_call(self):
        path = Path(f"{self.log}.status")
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else None

    def failed_body(self) -> str:
        failed = replace(BODY, "  - 实际观察：HTTP 400，响应正文为“不支持的导出格式”", "  - 实际观察：HTTP 500")
        return replace(failed, V3_RESULT, V3_RESULT.replace("结果：通过", "结果：不通过"))

    def test_failed_verification_moves_issue_to_in_progress(self) -> None:
        code, result, stderr = self.run_finish(body=self.failed_body())
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.status_call(), ["issue", "status", ISSUE, "in_progress", "--no-start", "--output", "json"])
        self.assertEqual(result["status"], "in_progress")
        self.assertEqual(result["property_readback"], "不通过|impl.md-v2|verify.md-v5")

    def test_other_conclusions_do_not_change_status(self) -> None:
        not_run = replace(self.failed_body(), "结果：不通过", "结果：未执行（测试数据无法准备）")
        cases = {
            "通过": dict(),
            "未完成": dict(body=not_run),
            "未开始验收": dict(extra=("--blocked", "应用启动失败"), with_body=False),
            "无自动验收项": dict(plan=PLAN.replace("（类型：自动）", "（类型：人工）"), with_body=False),
        }
        for name, kwargs in cases.items():
            with self.subTest(name=name):
                Path(f"{self.log}.status").unlink(missing_ok=True)
                code, result, stderr = self.run_finish(*kwargs.pop("extra", ()), **kwargs)
                self.assertEqual(code, 0, stderr)
                self.assertIsNone(self.status_call())
                self.assertNotIn("status", result)

    def test_publish_failure_does_not_change_status(self) -> None:
        code, _, _ = self.run_finish(body=self.failed_body(), env_extra={"FAKE_FAIL_COMMENT": "1"})
        self.assertEqual(code, 3)
        self.assertIsNone(self.status_call())

    def test_status_readback_mismatch_is_reported(self) -> None:
        code, result, _ = self.run_finish(body=self.failed_body(), env_extra={"FAKE_STATUS_READBACK": "in_review"})
        self.assertEqual(code, 3)
        self.assertIn("Issue 状态读回不一致", result["error"])
        self.assertEqual(result["property_readback"], "不通过|impl.md-v2|verify.md-v5")

    def test_example_generates_verify_file_and_summary(self) -> None:
        code, result, stderr = self.run_finish("--url", URL)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.published("verify"), VERIFY)
        self.assertEqual(self.published("summary"), SUMMARY)
        self.assertEqual(result["conclusion"], "通过")
        self.assertEqual(result["property_readback"], "通过|impl.md-v2|verify.md-v5")
        self.assertFalse(self.ops.exists())

    def test_local_mode_writes_commit_as_version(self) -> None:
        code, result, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        verify = self.published("verify")
        self.assertIn("- 环境：本地启动\n- 版本：3f9c2ab\n", verify)

    def test_checked_deployment_writes_commit_as_version(self) -> None:
        code, _, stderr = self.run_finish("--url", URL, "--deploy-checked")
        self.assertEqual(code, 0, stderr)
        self.assertIn("- 版本：3f9c2ab\n", self.published("verify"))

    def test_conclusion_follows_item_results(self) -> None:
        failed = replace(BODY, "  - 实际观察：HTTP 400，响应正文为“不支持的导出格式”", "  - 实际观察：HTTP 500")
        failed = replace(failed, V3_RESULT, V3_RESULT.replace("结果：通过", "结果：不通过"))
        code, result, stderr = self.run_finish(body=failed)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(result["conclusion"], "不通过")
        self.assertEqual(self.published("property"), "不通过|impl.md-v2|verify.md-v5")
        self.assertIn("- V3：请求不支持的格式时：返回 400 和“不支持的导出格式”：HTTP 500", self.published("summary"))

        not_run = replace(failed, "结果：不通过", "结果：未执行（测试数据无法准备）")
        code, result, stderr = self.run_finish(body=not_run)
        self.assertEqual(code, 0, stderr)
        self.assertEqual(result["conclusion"], "未完成：V3 未执行")
        self.assertEqual(self.published("property"), "未完成|impl.md-v2|verify.md-v5")

    def test_record_errors_are_rejected_before_publishing(self) -> None:
        cases = {
            "自动验收项 V4 没有出现在验收记录中": BODY[:BODY.index("- V4：")],
            "验收项 V2 不是自动项": BODY + "- V2：订单列表页\n  - 结果：通过\n",
            "验收项 V9 在计划中不存在": BODY + "- V9：额外检查\n  - 结果：通过\n",
            "验收项 V1 出现了多次": BODY + "- V1：重复\n  - 结果：通过\n",
            "验收项 V3 缺少结果行": replace(BODY, "\n  - 结果：通过\n- V4", "\n- V4"),
            "验收项 V3 的结果只能是": replace(BODY, V3_RESULT, V3_RESULT.replace("通过", "基本通过")),
            "验收记录不写标题和头部字段": "## 验收结果\n\n" + BODY,
        }
        for message, body in cases.items():
            with self.subTest(message=message):
                code, _, stderr = self.run_finish(body=body)
                self.assertEqual(code, 1, stderr)
                self.assertIn(message, stderr)
                self.assertFalse(Path(f"{self.log}.comment").exists())
                self.assertTrue((self.ops / "verify-body.md").exists())

    def test_incomplete_implementation_is_rejected(self) -> None:
        impl = replace(IMPL, "- 结论：通过", "- 结论：未完成：push 失败")
        code, _, stderr = self.run_finish(impl=impl)
        self.assertEqual(code, 1)
        self.assertIn("未完成的实现不验收", stderr)
        self.assertFalse(Path(f"{self.log}.comment").exists())

    def test_plan_must_belong_to_issue(self) -> None:
        code, _, stderr = self.run_finish(plan=replace(PLAN, "> Issue：HTW-2152", "> Issue：HTW-9999"))
        self.assertEqual(code, 1)
        self.assertIn("计划与 Issue 不一致", stderr)

    def test_blocked_publishes_explanation_without_attachment(self) -> None:
        code, result, stderr = self.run_finish("--blocked", "应用启动失败：端口被占用", with_body=False)
        self.assertEqual(code, 0, stderr)
        summary = self.published("summary")
        self.assertTrue(summary.startswith("## Issue Verify：未开始验收\n"))
        self.assertIn("- 结论：未完成：应用启动失败：端口被占用", summary)
        self.assertIn("- 自动验收项：0/3 通过", summary)
        self.assertNotIn("--attachment", self.published("comment"))
        self.assertEqual(self.published("property"), "未完成|impl.md-v2")

        code, _, stderr = self.run_finish("--blocked", "  ", with_body=False)
        self.assertEqual(code, 1)
        self.assertIn("原因不能为空", stderr)

    def test_plan_without_automatic_items(self) -> None:
        plan = PLAN.replace("（类型：自动）", "（类型：人工）")
        code, result, stderr = self.run_finish(plan=plan, with_body=False)
        self.assertEqual(code, 0, stderr)
        summary = self.published("summary")
        self.assertTrue(summary.startswith("## Issue Verify：无自动验收项\n"))
        self.assertIn("- 人工或未知验收项：4 项，本技能未执行，需要人工验收", summary)
        self.assertNotIn("--attachment", self.published("comment"))
        self.assertEqual(self.published("property"), "未完成|impl.md-v2")

    def test_automatic_items_require_body(self) -> None:
        code, _, stderr = self.run_finish(with_body=False)
        self.assertEqual(code, 1)
        self.assertIn("需要验收记录文件 --body", stderr)
        self.assertIn("需要验收记录文件 --body", stderr)

    def test_publish_failure_skips_property_and_cleans_up(self) -> None:
        code, result, _ = self.run_finish(env_extra={"FAKE_FAIL_COMMENT": "1"})
        self.assertEqual(code, 3)
        self.assertIn("server error", result["error"])
        self.assertFalse(self.property_written())
        self.assertFalse(self.ops.exists())

    def test_impl_version_is_calculated_from_same_name_attachment_order(self) -> None:
        code, result, stderr = self.run_finish(impl_attachment_id="a-impl-3")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(result["impl_version"], "impl.md-v3")
        self.assertEqual(self.published("property"), "通过|impl.md-v3|verify.md-v5")

    def test_version_lookup_failure_skips_publish_and_property(self) -> None:
        code, result, _ = self.run_finish(env_extra={"FAKE_FAIL_COMMENT_LIST": "1"})
        self.assertEqual(code, 3)
        self.assertIn("comment list error", result["error"])
        self.assertFalse(Path(f"{self.log}.comment").exists())
        self.assertFalse(self.property_written())

    def test_property_readback_mismatch_is_reported(self) -> None:
        code, result, _ = self.run_finish(env_extra={"FAKE_READBACK": "待验收"})
        self.assertEqual(code, 3)
        self.assertIn("读回不一致", result["error"])
        self.assertEqual(result["comment"], {"id": "c-1"})

    def test_worktree_is_removed(self) -> None:
        repo = self.tmp / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "a")
        worktree = self.ops / "app"
        self.ops.mkdir(exist_ok=True)
        git(repo, "worktree", "add", "-q", "--detach", str(worktree), "HEAD")
        code, result, stderr = self.run_finish("--worktree", str(worktree))
        self.assertEqual(code, 0, stderr)
        self.assertIn(str(worktree), result["removed"])
        self.assertNotIn(str(worktree.resolve()), git(repo, "worktree", "list"))


if __name__ == "__main__":
    unittest.main()
