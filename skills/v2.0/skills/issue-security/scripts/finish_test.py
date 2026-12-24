#!/usr/bin/env python3

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from validate_security_test import valid_result

SCRIPT = Path(__file__).with_name("finish.py")

FAKE_MULTICA = r"""#!/bin/sh
printf '%s\n' "$@" > "$FAKE_MULTICA_LOG"
summary=""
attachment_index=0
prev=""
for arg in "$@"; do
  if [ "$prev" = "--content-file" ]; then
    summary="$arg"
    cp "$arg" "$FAKE_MULTICA_LOG.summary"
  fi
  if [ "$prev" = "--attachment" ]; then
    attachment_index=$((attachment_index + 1))
    cp "$arg" "$FAKE_MULTICA_LOG.attachment$attachment_index"
  fi
  prev="$arg"
done
if [ -n "$FAKE_MULTICA_FAIL" ]; then echo "server error" >&2; exit 1; fi
echo '{"id":"c-1","attachments":[{"id":"a-1"},{"id":"a-2"}]}'
"""


class FinishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.ops = self.tmp / ".op"
        self.ops.mkdir()
        self.fake = self.tmp / "multica"
        self.fake.write_text(FAKE_MULTICA, encoding="utf-8")
        self.fake.chmod(0o755)
        self.log = self.tmp / "multica.log"
        self.result = self.ops / "security-result.json"
        self.result.write_text(json.dumps(valid_result(), ensure_ascii=False), encoding="utf-8")

    def run_finish(self, *extra: str, fail: bool = False):
        env = dict(os.environ, MULTICA_BIN=str(self.fake), FAKE_MULTICA_LOG=str(self.log))
        if fail:
            env["FAKE_MULTICA_FAIL"] = "1"
        args = [
            sys.executable,
            str(SCRIPT),
            "HTW-2152",
            "--impl",
            "impl.v1.md",
            "--plan",
            "plan.v2.md",
            "--branch",
            "issue/HTW-2152",
            "--commit",
            "3f9c2ab",
            "--commits",
            "3f9c2ab",
            "--version",
            "1",
            "--result",
            str(self.result),
            "--cleanup",
            str(self.ops),
            *extra,
        ]
        return subprocess.run(args, cwd=self.tmp, env=env, capture_output=True, text=True, encoding="utf-8")

    def test_publishes_versioned_report_and_json(self):
        proc = self.run_finish()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["report"], "security.v1.md")
        self.assertEqual(result["result_file"], "security-result.v1.json")
        self.assertEqual(Path(f"{self.log}.attachment1").read_text(encoding="utf-8").splitlines()[0], "# Issue Security")
        self.assertIn('"schema_version": "1.0"', Path(f"{self.log}.attachment2").read_text(encoding="utf-8"))
        self.assertFalse(self.ops.exists())

    def test_blocked_publishes_without_attachments(self):
        proc = self.run_finish("--blocked", "找不到本 Issue 的 commit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("未开始安全审查", Path(f"{self.log}.summary").read_text(encoding="utf-8"))
        self.assertFalse(Path(f"{self.log}.attachment1").exists())

    def test_publish_failure_is_reported(self):
        proc = self.run_finish(fail=True)
        self.assertEqual(proc.returncode, 3)
        self.assertIn("multica issue comment 失败", proc.stdout)

    def test_invalid_result_is_reported_as_validation_error(self):
        self.result.write_text("{}", encoding="utf-8")
        proc = self.run_finish()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("缺少顶层字段", proc.stdout)


if __name__ == "__main__":
    unittest.main()
