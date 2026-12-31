#!/usr/bin/env python3

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("finish.py")

BODY = """### 审查范围
- 基线：1111111
- 头 Commit：3f9c2ab
- 覆盖完整：是
#### 纳入文件
- `src/auth.py`：reviewed，检查输入和授权
#### 排除文件
- 无
#### 未覆盖文件
- 无

### 威胁模型
#### 资产
- 租户数据
#### 攻击者
- 已认证低权限租户用户
#### 边界和数据流
- HTTP -> API -> 数据库
#### 假设
- 认证中间件在入口运行

### 覆盖清单
- `src/auth.py`：reviewed，检查输入和授权

### 安全检查
- 身份与授权：reviewed，检查对象级授权（证据：src/auth.py:10-40）

### 正式发现
- 无

### 待确认项
- 无

### 结论和限制
- 门禁级别：HIGH
- 结论：通过
- 说明：当前范围内没有达到 HIGH 门禁级别的已确认发现
"""

FAKE_MULTICA = r"""#!/bin/sh
printf '%s\n' "$@" > "$FAKE_MULTICA_LOG"
if [ "$1" = "issue" ] && [ "$2" = "property" ] && [ "$3" = "set" ]; then
  prev=""
  for arg in "$@"; do
    if [ "$prev" = "--value" ]; then printf '%s' "$arg" > "$FAKE_MULTICA_LOG.property"; fi
    prev="$arg"
  done
  echo '{}'
  exit 0
fi
if [ "$1" = "issue" ] && [ "$2" = "property" ] && [ "$3" = "list" ]; then
  value=""
  [ -f "$FAKE_MULTICA_LOG.property" ] && value=$(cat "$FAKE_MULTICA_LOG.property")
  printf '[{"name":"安全审查结论","display":"%s"}]\n' "$value"
  exit 0
fi
if [ "$1" = "issue" ] && [ "$2" = "comment" ] && [ "$3" = "list" ]; then
  echo '{"comments":[
    {"id":"c-impl-1","type":"comment","created_at":"2026-12-01T00:00:00Z","attachments":[{"id":"a-impl-2","name":"impl.md","content_type":"text/markdown"}]},
    {"id":"c-impl-2","type":"comment","created_at":"2026-12-02T00:00:00Z","attachments":[{"id":"a-impl-3","name":"impl.md","content_type":"text/markdown"}]},
    {"id":"c-old","type":"comment","created_at":"2026-12-03T00:00:00Z","attachments":[{"id":"a-impl-1","name":"impl.md","content_type":"text/markdown"}]},
    {"id":"c-security","type":"comment","created_at":"2026-12-04T00:00:00Z","attachments":[{"id":"a-1","name":"security.md","content_type":"text/markdown"}]}
  ]}'
  exit 0
fi
prev=""
attachment_index=0
for arg in "$@"; do
  if [ "$prev" = "--content-file" ]; then cp "$arg" "$FAKE_MULTICA_LOG.summary"; fi
  if [ "$prev" = "--attachment" ]; then
    attachment_index=$((attachment_index + 1))
    cp "$arg" "$FAKE_MULTICA_LOG.attachment$attachment_index"
  fi
  prev="$arg"
done
if [ -n "$FAKE_MULTICA_FAIL" ]; then echo "server error" >&2; exit 1; fi
echo '{"id":"c-1","attachments":[{"id":"a-1","name":"security.md","version":99}]}'
"""


class FinishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.ops = self.tmp / ".op"
        self.ops.mkdir()
        self.body = self.ops / "security-body.md"
        self.body.write_text(BODY, encoding="utf-8")
        self.fake = self.tmp / "multica"
        self.fake.write_text(FAKE_MULTICA, encoding="utf-8")
        self.fake.chmod(0o755)
        self.log = self.tmp / "multica.log"

    def run_finish(self, *extra: str, fail: bool = False):
        env = dict(os.environ, MULTICA_BIN=str(self.fake), FAKE_MULTICA_LOG=str(self.log))
        if fail:
            env["FAKE_MULTICA_FAIL"] = "1"
        args = [
            sys.executable, str(SCRIPT), "HTW-2152",
            "--impl", "impl.md", "--impl-attachment-id", "a-impl-1",
            "--plan", "plan.md", "--plan-attachment-id", "a-plan-1",
            "--branch", "issue/HTW-2152", "--commit", "3f9c2ab",
            "--commits", "3f9c2ab",
            "--body", str(self.body), "--cleanup", str(self.ops), *extra,
        ]
        return subprocess.run(args, cwd=self.tmp, env=env, capture_output=True, text=True, encoding="utf-8")

    def test_publishes_fixed_markdown_report(self):
        proc = self.run_finish()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["report"], "security.md")
        self.assertEqual(result["property"], "通过|impl.md-v3|security.md-v1")
        attachment = Path(f"{self.log}.attachment1").read_text(encoding="utf-8")
        self.assertIn("# Issue Security", attachment)
        self.assertFalse(Path(f"{self.log}.attachment2").exists())
        self.assertFalse(self.ops.exists())

    def test_blocked_publishes_without_attachments(self):
        proc = self.run_finish("--blocked", "找不到本 Issue 的 commit")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["property"], "未完成|impl.md-v3")
        self.assertIn("未开始安全审查", Path(f"{self.log}.summary").read_text(encoding="utf-8"))
        self.assertFalse(Path(f"{self.log}.attachment1").exists())

    def test_publish_failure_is_reported(self):
        proc = self.run_finish(fail=True)
        self.assertEqual(proc.returncode, 3)
        self.assertIn("multica issue comment 失败", proc.stdout)

    def test_invalid_markdown_is_reported_before_publish(self):
        self.body.write_text(BODY.replace("### 安全检查", "### 检查"), encoding="utf-8")
        proc = self.run_finish()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("审查记录缺少小节", proc.stdout)


if __name__ == "__main__":
    unittest.main()
