#!/usr/bin/env python3
"""Issue Review 的收尾：生成审查文件并发布总结评论。

用法：
  python3 finish.py <issue_no> \
    --impl <impl.v<m>.md> --plan <plan.v<k>.md> --branch <分支> --commit <实现 Commit> \
    --commits <审查的 commit ...> --version <n> --body <审查记录文件> [--cleanup <操作目录>]

  python3 finish.py <issue_no> \
    --impl <impl.v<m>.md> --plan <plan.v<k>.md> --branch <分支> --commit <实现 Commit> \
    --blocked "<无法开始审查的原因>" [--cleanup <操作目录>]

第一种：校验审查记录，按 P0、P1 发现得出结论，生成 review.v<n>.md 和总结评论，发布评论并附上审查文件。
第二种：发布标题为“## Issue Review：未开始审查”的说明评论，不带附件。
第一种结论为“有阻塞问题”时，评论发布成功后把 Issue 状态改为 started_2（返工，--no-start）并读回核对；其他情况不改状态。
两种方式结束时都删除本次生成的文件和审查记录文件；给出 --cleanup 时删除该目录。

审查记录文件包含 `### 计划`、`### 缺陷`、`### 规范` 三个小节和 Agent 自定的其他小节，不写标题和头部字段。
生成的文件写在当前工作目录内的操作目录中。

退出码：0 完成；1 校验失败，未发布；2 参数或文件错误；3 multica 发布或修改状态失败。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_review import blocking_findings, conclusion_of, parse_body, render_review, render_summary  # noqa: E402

PLAN_NAME_RE = re.compile(r"^plan\.v[1-9]\d*\.md$")
IMPL_NAME_RE = re.compile(r"^impl\.v[1-9]\d*\.md$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


def validate_args(args: argparse.Namespace) -> List[str]:
    errors: List[str] = []
    if not PLAN_NAME_RE.match(args.plan):
        errors.append(f"计划文件名必须为 plan.v<n>.md：{args.plan}")
    if not IMPL_NAME_RE.match(args.impl):
        errors.append(f"实现文件名必须为 impl.v<n>.md：{args.impl}")
    if not args.branch.strip():
        errors.append("分支不能为空")
    if not COMMIT_RE.match(args.commit):
        errors.append(f"实现 Commit 必须是 7 到 40 位小写十六进制：{args.commit}")
    if args.blocked is not None:
        if not args.blocked.strip():
            errors.append("--blocked 的原因不能为空")
        return errors
    if args.version is None or args.version < 1:
        errors.append("审查需要正整数版本号 --version")
    if args.body is None:
        errors.append("审查需要审查记录文件 --body")
    if not args.commits:
        errors.append("审查需要至少一个 --commits")
    for sha in args.commits:
        if not COMMIT_RE.match(sha):
            errors.append(f"审查的 commit 必须是 7 到 40 位小写十六进制：{sha}")
    return errors


REWORK_STATUS = "started_2"


def multica(*args: str) -> object:
    proc = subprocess.run([os.environ.get("MULTICA_BIN", "multica"), *args, "--output", "json"],
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"multica {' '.join(args[:2])} 失败：{(proc.stderr or proc.stdout).strip()}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout.strip()


def sync_status(issue: str, status: str) -> str:
    """改 Issue 状态，不触发 Agent 运行，并读回核对。"""
    multica("issue", "status", issue, status, "--no-start")
    data = multica("issue", "get", issue)
    actual = data.get("status") if isinstance(data, dict) else None
    if actual != status:
        raise RuntimeError(f"Issue 状态读回不一致：期望 {status}，实际为 {actual}")
    return actual


def publish(issue: str, summary: Path, attachment: Optional[Path]) -> object:
    command = [os.environ.get("MULTICA_BIN", "multica"), "issue", "comment", "add", issue,
               "--content-file", str(summary)]
    if attachment is not None:
        command += ["--attachment", str(attachment)]
    command += ["--output", "json"]
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"发布评论失败：{(proc.stderr or proc.stdout).strip()}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout.strip()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Review 收尾：生成审查文件并发布总结评论")
    parser.add_argument("issue")
    parser.add_argument("--impl", required=True, help="审查的实现文件名")
    parser.add_argument("--plan", required=True, help="实现文件指向的计划文件名")
    parser.add_argument("--branch", required=True, help="实现文件的分支")
    parser.add_argument("--commit", required=True, help="实现文件的 Commit")
    parser.add_argument("--commits", nargs="*", default=[], help="本次审查的本 Issue commit")
    parser.add_argument("--version", type=int, help="审查文件版本号")
    parser.add_argument("--body", type=Path, help="审查记录文件")
    parser.add_argument("--blocked", help="无法开始审查的原因")
    parser.add_argument("--cleanup", type=Path, help="结束时删除的操作目录")
    args = parser.parse_args(argv)

    errors = validate_args(args)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    fields: Dict[str, str] = {"计划": args.plan, "实现": args.impl, "分支": args.branch, "Commit": args.commit}
    result: Dict[str, object] = {"issue": args.issue}
    generated: List[Path] = []
    code = 0
    try:
        if args.blocked is not None:
            out_dir = args.cleanup or Path(".")
            out_dir.mkdir(parents=True, exist_ok=True)
            summary_path = out_dir / "summary.md"
            conclusion = f"未完成：{args.blocked.strip()}"
            lines = ["## Issue Review：未开始审查", ""] + [f"- {k}：{v}" for k, v in fields.items()]
            summary_path.write_text("\n".join(lines + [f"- 结论：{conclusion}"]) + "\n", encoding="utf-8")
            generated.append(summary_path)
            result.update({"review": "未开始审查", "conclusion": conclusion})
            result["comment"] = publish(args.issue, summary_path, None)
        else:
            try:
                body = args.body.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                print(f"错误：无法读取审查记录文件：{exc}", file=sys.stderr)
                return 2
            findings, skipped = parse_body(body, errors)
            if errors:
                for error in errors:
                    print(error, file=sys.stderr)
                return 1
            out_dir = args.body.parent
            review_name = f"review.v{args.version}.md"
            review_path = out_dir / review_name
            summary_path = out_dir / "summary.md"
            fields["审查 Commit"] = ", ".join(args.commits)
            fields["结论"] = conclusion_of(findings)
            review_path.write_text(render_review(fields, body), encoding="utf-8")
            summary_fields = {k: v for k, v in fields.items() if k != "审查 Commit"}
            summary_path.write_text(render_summary(review_name, summary_fields, findings, skipped), encoding="utf-8")
            generated += [review_path, summary_path, args.body]
            result.update({
                "review": review_name,
                "conclusion": fields["结论"],
                "counts": {axis: len(rows) for axis, rows in findings.items()},
                "skipped": skipped,
                "blocking": [{"id": f.id, "level": f.level, "location": f.location, "text": f.text}
                             for f in blocking_findings(findings)],
            })
            result["comment"] = publish(args.issue, summary_path, review_path)
            if fields["结论"] == "有阻塞问题":
                result["status"] = sync_status(args.issue, REWORK_STATUS)
    except RuntimeError as exc:
        result["error"] = str(exc)
        code = 3
    finally:
        removed: List[str] = []
        for path in generated:
            if path.exists():
                path.unlink()
                removed.append(str(path))
        if args.cleanup and args.cleanup.exists():
            shutil.rmtree(args.cleanup)
            removed.append(str(args.cleanup))
        result["removed"] = removed
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
