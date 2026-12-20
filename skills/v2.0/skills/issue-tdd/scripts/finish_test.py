#!/usr/bin/env python3
"""finish.py 的测试。用临时仓库和本地裸仓库作为远端，用假的 multica 记录发布参数。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "finish.py"
ISSUE = "HTW-2152"
BODY = """### 实现说明

新增 Excel 导出。

### Agent-run checks

- `pytest tests`：passed
"""

FAKE_MULTICA = """#!/bin/sh
case "$1 $2" in
  "issue status")
    printf '%s\\n' "$@" > "$FAKE_MULTICA_LOG.status"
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
    --attachment) cp "$arg" "$FAKE_MULTICA_LOG.impl" ;;
  esac
  prev="$arg"
done
if [ -n "$FAKE_MULTICA_FAIL" ]; then echo "server error" >&2; exit 1; fi
echo '{"id": "c-1"}'
"""


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class FinishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.remote = self.tmp / "remote.git"
        sh(self.tmp, "git", "init", "--bare", "-q", str(self.remote))
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.repo = self.work
        sh(self.repo, "git", "init", "-q", "-b", "1202")
        sh(self.repo, "git", "config", "user.email", "t@example.com")
        sh(self.repo, "git", "config", "user.name", "t")
        sh(self.repo, "git", "remote", "add", "origin", str(self.remote))
        (self.repo / "app.py").write_text("print(1)\n", encoding="utf-8")
        sh(self.repo, "git", "add", "app.py")
        sh(self.repo, "git", "commit", "-q", "-m", "init")
        sh(self.repo, "git", "push", "-q", "origin", "HEAD")
        self.base = sh(self.repo, "git", "rev-parse", "--short", "HEAD")
        self.ops = self.work / ".op"
        self.ops.mkdir()
        self.body = self.ops / "impl-body.md"
        self.body.write_text(BODY, encoding="utf-8")
        self.fake = self.tmp / "multica"
        self.fake.write_text(FAKE_MULTICA, encoding="utf-8")
        self.fake.chmod(0o755)
        self.log = self.tmp / "multica.log"

    def run_finish(self, conclusion: str = "全部通过", files=("app.py",), fail_publish: bool = False,
                   readback: str = "", **extra):
        env = dict(os.environ, MULTICA_BIN=str(self.fake), FAKE_MULTICA_LOG=str(self.log))
        if fail_publish:
            env["FAKE_MULTICA_FAIL"] = "1"
        if readback:
            env["FAKE_STATUS_READBACK"] = readback
        args = [sys.executable, str(SCRIPT), ISSUE,
                "--plan", extra.get("plan", "plan.v2.md"), "--title", "新增 订单导出 Excel 格式",
                "--version", "3",
                "--conclusion", conclusion, "--body", str(self.body), "--cleanup", str(self.ops)]
        if files:
            args += ["--files", *files]
        proc = subprocess.run(args, cwd=self.work, env=env, capture_output=True, text=True, encoding="utf-8")
        result = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return proc.returncode, result, proc.stderr

    def status_call(self):
        path = Path(str(self.log) + ".status")
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else None

    def test_all_passed_moves_issue_to_in_review(self):
        self.change()
        code, result, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.status_call(), ["issue", "status", ISSUE, "in_review", "--no-start", "--output", "json"])
        self.assertEqual(result["status"], "in_review")

    def test_incomplete_keeps_issue_in_progress(self):
        self.change()
        self.body.write_text(BODY.replace("passed", "failed"), encoding="utf-8")
        code, result, stderr = self.run_finish(conclusion="未完成：pytest 失败")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(self.status_call()[3:5], ["in_progress", "--no-start"])
        self.assertEqual(result["status"], "in_progress")

    def test_push_failure_keeps_issue_in_progress(self):
        self.change()
        sh(self.repo, "git", "remote", "set-url", "origin", str(self.tmp / "missing.git"))
        code, result, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        self.assertEqual(result["conclusion"], "未完成：push 失败")
        self.assertEqual(result["status"], "in_progress")

    def test_publish_failure_does_not_change_status(self):
        self.change()
        code, _, _ = self.run_finish(fail_publish=True)
        self.assertEqual(code, 3)
        self.assertIsNone(self.status_call())

    def test_status_readback_mismatch_is_reported(self):
        self.change()
        code, result, _ = self.run_finish(readback="todo")
        self.assertEqual(code, 3)
        self.assertIn("读回不一致", result["error"])
        self.assertEqual(result["comment"], {"id": "c-1"})

    def skill(self) -> str:
        return (SCRIPT.parent.parent / "SKILL.md").read_text(encoding="utf-8")

    def step(self, skill: str, title: str) -> str:
        start = skill.index(title)
        ends = [i for i in (skill.find("\n### ", start + 1), skill.find("\n## ", start + 1)) if i != -1]
        return skill[start:min(ends)] if ends else skill[start:]

    def test_skill_moves_issue_to_in_progress_after_deciding_to_implement(self):
        skill = self.skill()
        command = "multica issue status <issue_no> in_progress --no-start"
        self.assertEqual(skill.count(command), 1)
        self.assertIn(command, self.step(skill, "### 2. 判断能否实现"))
        self.assertGreater(skill.index(command), skill.index("**未进入实现**"))

    def test_overlap_with_existing_changes_is_decided_in_step_2(self):
        skill = self.skill()
        step2 = self.step(skill, "### 2. 判断能否实现")
        self.assertIn("git status --porcelain", step2)
        self.assertLess(step2.index("git status --porcelain"), step2.index("**未进入实现**"))
        self.assertIn("列出冲突文件", step2[:step2.index("**未进入实现**")])
        self.assertNotIn("停止并报告该文件", self.step(skill, "### 3. 记录开始状态"))

    def test_mid_implementation_conflict_reports_status_left_in_progress(self):
        skill = self.skill()
        step4 = self.step(skill, "### 4. 实现") + self.step(skill, "#### 停止条件")
        self.assertIn("已有改动", step4)
        self.assertIn("状态停在 `in_progress`", step4)
        self.assertIn("人工调整", step4)

    def test_general_stop_rule_excludes_mid_implementation_conflict(self):
        stop = self.step(self.skill(), "#### 停止条件")
        general = next(line for line in stop.splitlines() if line.startswith("停下时不擅自改变业务目标"))
        # 通用规则要求发布实现文件，中途发现已有改动冲突时不提交、不发评论，通用规则必须排除这种情况。
        self.assertIn("中途才发现要修改已有改动文件时除外", general)

    def test_files_option_refers_to_step_recording_existing_changes(self):
        step6 = self.step(self.skill(), "### 6. 提交并发布")
        self.assertIn("不列第 2 步记下的已有改动", step6)
        self.assertNotIn("第 3 步记下的已有改动", self.skill())

    def remote_head(self) -> str:
        return sh(self.remote, "git", "rev-parse", "--short", "1202")

    def change(self) -> None:
        (self.repo / "app.py").write_text("print(2)\n", encoding="utf-8")

    def test_all_passed_commits_pushes_and_publishes(self):
        self.change()
        code, result, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        head = sh(self.repo, "git", "rev-parse", "--short", "HEAD")
        self.assertTrue(result["committed"])
        self.assertTrue(result["pushed"])
        self.assertEqual(self.remote_head(), head)
        self.assertEqual(sh(self.repo, "git", "log", "-1", "--format=%s"), f"{ISSUE}: 新增 订单导出 Excel 格式")
        impl = Path(str(self.log) + ".impl").read_text(encoding="utf-8")
        self.assertIn("## 实现结果", impl)
        self.assertIn(f"- Commit：{head}", impl)
        self.assertIn("- 分支：1202", impl)
        self.assertIn(f"- 远端：{self.remote}", impl)
        self.assertIn("### Agent-run checks", impl)
        summary = Path(str(self.log) + ".summary").read_text(encoding="utf-8")
        self.assertTrue(summary.startswith("## Issue TDD：impl.v3.md"))
        self.assertFalse(self.ops.exists())

    def test_incomplete_commits_but_does_not_push(self):
        self.change()
        report = BODY.replace("passed", "failed")
        self.body.write_text(report, encoding="utf-8")
        code, result, stderr = self.run_finish(conclusion="未完成：pytest 失败")
        self.assertEqual(code, 0, stderr)
        self.assertTrue(result["committed"])
        self.assertFalse(result["pushed"])
        self.assertEqual(self.remote_head(), self.base)
        self.assertIn("- 结论：未完成：pytest 失败", Path(str(self.log) + ".impl").read_text(encoding="utf-8"))

    def test_only_listed_files_are_committed(self):
        self.change()
        (self.repo / "AGENTS.md").write_text("local\n", encoding="utf-8")
        code, _, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        self.assertEqual(sh(self.repo, "git", "show", "--name-only", "--format=", "HEAD"), "app.py")
        self.assertIn("AGENTS.md", sh(self.repo, "git", "status", "--porcelain"))

    def test_no_change_does_not_commit(self):
        code, result, stderr = self.run_finish(files=())
        self.assertEqual(code, 0, stderr)
        self.assertFalse(result["committed"])
        self.assertEqual(result["commit"], self.base)

    def test_push_rejected_marks_incomplete(self):
        other = self.tmp / "other"
        sh(self.tmp, "git", "clone", "-q", "-b", "1202", str(self.remote), str(other))
        sh(other, "git", "config", "user.email", "o@example.com")
        sh(other, "git", "config", "user.name", "o")
        (other / "b.txt").write_text("b\n", encoding="utf-8")
        sh(other, "git", "add", "b.txt")
        sh(other, "git", "commit", "-q", "-m", "other")
        sh(other, "git", "push", "-q", "origin", "HEAD")
        self.change()
        code, result, stderr = self.run_finish()
        self.assertEqual(code, 0, stderr)
        self.assertFalse(result["pushed"])
        self.assertEqual(result["conclusion"], "未完成：push 失败")
        self.assertIn("push_error", result)
        self.assertIn("- 结论：未完成：push 失败", Path(str(self.log) + ".impl").read_text(encoding="utf-8"))

    def test_all_passed_with_failed_check_is_rejected_before_any_operation(self):
        self.change()
        self.body.write_text(BODY.replace("passed", "failed"), encoding="utf-8")
        code, _, stderr = self.run_finish()
        self.assertEqual(code, 1)
        self.assertIn("不能有 failed 或 not run 的检查", stderr)
        self.assertEqual(sh(self.repo, "git", "rev-parse", "--short", "HEAD"), self.base)
        self.assertFalse(self.log.exists())
        self.assertTrue(self.body.exists())

    def test_body_without_checks_is_rejected(self):
        self.body.write_text("### 实现说明\n\n改了。\n", encoding="utf-8")
        code, _, stderr = self.run_finish()
        self.assertEqual(code, 1)
        self.assertIn("Agent-run checks", stderr)

    def test_bad_arguments_are_rejected(self):
        for kwargs, message in (({"plan": "plan.md"}, "计划文件名"),):
            with self.subTest(kwargs=kwargs):
                code, _, stderr = self.run_finish(**kwargs)
                self.assertEqual(code, 1)
                self.assertIn(message, stderr)

    def test_bad_conclusion_is_rejected(self):
        code, _, stderr = self.run_finish(conclusion="基本完成")
        self.assertEqual(code, 1)
        self.assertIn("结论必须以", stderr)

    def test_publish_failure_reports_error_and_cleans_up(self):
        self.change()
        code, result, _ = self.run_finish(fail_publish=True)
        self.assertEqual(code, 3)
        self.assertIn("发布评论失败", result["error"])
        self.assertTrue(result["pushed"])
        self.assertFalse(self.ops.exists())


if __name__ == "__main__":
    unittest.main()
