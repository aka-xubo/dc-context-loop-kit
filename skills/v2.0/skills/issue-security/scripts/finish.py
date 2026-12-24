#!/usr/bin/env python3
"""校验安全审查正文，发布总结评论和版本化 Markdown 报告。"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_security import parse_body  # noqa: E402

COMMIT_RE = re.compile(r"[0-9a-f]{7,40}")


def validate_args(args: argparse.Namespace) -> None:
    if not args.issue.strip():
        raise ValueError("缺少 Issue 编号")
    if args.blocked is not None:
        if not args.blocked.strip():
            raise ValueError("--blocked 的原因不能为空")
        return
    if not re.fullmatch(r"plan\.v[1-9]\d*\.md", args.plan or ""):
        raise ValueError("--plan 必须为 plan.v<n>.md")
    if not re.fullmatch(r"impl\.v[1-9]\d*\.md", args.impl or ""):
        raise ValueError("--impl 必须为 impl.v<n>.md")
    if not (args.branch or "").strip():
        raise ValueError("缺少分支 --branch")
    if not COMMIT_RE.fullmatch(args.commit or ""):
        raise ValueError("--commit 必须是 7 到 40 位小写十六进制")
    if not args.commits or not all(COMMIT_RE.fullmatch(sha) for sha in args.commits):
        raise ValueError("--commits 需要至少一个有效的审查 Commit")
    if not args.version or args.version < 1:
        raise ValueError("--version 必须是正整数")
    if not args.body:
        raise ValueError("缺少审查记录 --body")


def publish(issue: str, summary: Path, report: Path | None) -> Any:
    args = [os.environ.get("MULTICA_BIN", "multica"), "issue", "comment", "add", issue,
            "--content-file", str(summary)]
    if report:
        args.extend(["--attachment", str(report)])
    proc = subprocess.run([*args, "--output", "json"], capture_output=True, text=True, encoding="utf-8")
    if proc.returncode:
        raise RuntimeError(f"multica issue comment 失败：{(proc.stderr or proc.stdout).strip()}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout.strip()


def finish(args: argparse.Namespace, out: Path, result: dict[str, Any]) -> None:
    fields = {"计划": args.plan, "实现": args.impl, "分支": args.branch, "实现 Commit": args.commit}
    metadata = [f"- {key}：{value}" for key, value in fields.items() if value]
    report = None
    if args.blocked is not None:
        result["conclusion"] = f"未完成：{args.blocked.strip()}"
        summary = ["## Issue Security：未开始安全审查", "", *metadata, f"- 结论：{result['conclusion']}"]
    else:
        body = args.body.read_text(encoding="utf-8")
        review = parse_body(body)
        report = out / f"security.v{args.version}.md"
        totals = [f"- {key}：{value}" for key, value in review.totals().items()]
        header = [
            "# Issue Security", "", f"- Issue：{args.issue}", f"- 报告版本：{report.name}",
            *metadata, f"- 审查 Commit：{', '.join(args.commits)}", *totals,
        ]
        report.write_text("\n".join(header) + "\n\n" + body.strip() + "\n", encoding="utf-8")
        summary = [f"## Issue Security：{report.name}", "", *metadata, *totals]
        if review.pending:
            summary.extend(["", "### 缺失证据", ""])
            summary.extend(f"- {number}：{evidence}" for number, evidence in review.pending.items())
        result.update(
            report=report.name,
            conclusion=review.conclusion,
            counts={
                "confirmed": len(review.confirmed),
                "needs_validation": len(review.pending),
                "rejected": review.rejected,
            },
            checks=dict(Counter(review.checks.values())),
            scope_complete=review.complete,
        )
    summary_path = out / "summary.md"
    summary_path.write_text("\n".join(summary) + "\n", encoding="utf-8")
    result["comment"] = publish(args.issue, summary_path, report)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Security 收尾")
    parser.add_argument("issue")
    parser.add_argument("--impl")
    parser.add_argument("--plan")
    parser.add_argument("--branch")
    parser.add_argument("--commit")
    parser.add_argument("--commits", nargs="+")
    parser.add_argument("--version", type=int)
    parser.add_argument("--body", type=Path)
    parser.add_argument("--blocked")
    parser.add_argument("--cleanup", type=Path)
    args = parser.parse_args(argv)
    result: dict[str, Any] = {"issue": args.issue, "removed": []}
    code = 0
    try:
        validate_args(args)
        parent = args.cleanup or (args.body.parent if args.body else Path("."))
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as directory:
            finish(args, Path(directory), result)
        if args.cleanup:
            shutil.rmtree(args.cleanup)
            result["removed"].append(str(args.cleanup))
        elif args.body and args.blocked is None:
            args.body.unlink()
            result["removed"].append(str(args.body))
    except (ValueError, OSError, RuntimeError) as exc:
        result["error"] = str(exc)
        code = 1 if isinstance(exc, ValueError) else 2 if isinstance(exc, OSError) else 3
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
