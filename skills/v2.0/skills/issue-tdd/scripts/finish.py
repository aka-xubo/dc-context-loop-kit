#!/usr/bin/env python3
"""Issue TDD 的收尾：提交、推送、生成实现文件并发布总结评论。

用法：
  python3 finish.py <issue_no> \
    --plan <plan.md> --plan-attachment-id <附件 ID> --title <计划标题> \
    --conclusion <结论> --body <实现记录文件> \
    [--files <本次改动的文件> ...] [--repo <目标仓库>] [--cleanup <操作目录>]

步骤：
  1. 校验结论和实现记录，不通过时退出，不做任何 Git 或 Issue 操作；
  2. 在目标仓库只暂存 --files 列出的文件并提交，没有改动时不提交；
  3. 结论为“全部通过”时 push 当前分支；push 失败时结论改为“未完成：push 失败”；结论为“未完成”时不 push；
  4. 读取分支、HEAD 和远端地址，生成 impl.md 和总结评论；
  5. 用 multica 发布总结评论并附上实现文件；
  6. 评论发布成功后改 Issue 状态（--no-start）并读回核对：结论为“全部通过”时改为 in_review，否则为 in_progress；
  7. 删除实现文件、总结评论和实现记录文件；给出 --cleanup 时删除该目录。

实现记录文件包含 `### Agent-run checks` 小节和 Agent 自定的其他小节，不写标题和头部字段。
实现文件和总结评论写在实现记录文件所在目录，该目录必须位于当前工作目录内。

退出码：0 完成；1 校验失败，未做任何操作；2 参数或文件错误；3 Git 或 multica 操作失败，结果 JSON 中列出已完成的步骤。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_report import (  # noqa: E402
    CONCLUSION_RE, PLAN_NAME_RE, REPORT_TITLE, check_checks, render_summary, split_report,
)


class StepError(Exception):
    pass


def run(args: List[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8")


def git(repo: Path, *args: str) -> str:
    proc = run(["git", *args], repo)
    if proc.returncode != 0:
        raise StepError(f"git {' '.join(args)} 失败：{(proc.stderr or proc.stdout).strip()}")
    return proc.stdout.strip()


def validate(args: argparse.Namespace, body: str) -> List[str]:
    errors: List[str] = []
    if not PLAN_NAME_RE.match(args.plan):
        errors.append(f"计划文件名必须为 plan.md：{args.plan}")
    if not args.plan_attachment_id.strip():
        errors.append("计划附件 ID 不能为空")
    if not args.title.strip():
        errors.append("计划标题不能为空")
    if not CONCLUSION_RE.match(args.conclusion):
        errors.append(f"结论必须以“全部通过”或“未完成：<原因>”开头，实际为 {args.conclusion}")
    _, sections = split_report([REPORT_TITLE, *body.splitlines()], errors)
    problems = check_checks(sections.get("Agent-run checks", []), errors)
    if args.conclusion.startswith("全部通过") and problems:
        errors.append(f"结论为“全部通过”时，不能有 failed 或 not run 的检查：{'；'.join(problems)}")
    return errors


def commit(repo: Path, files: List[str], message: str) -> bool:
    if files:
        git(repo, "add", "--", *files)
    if run(["git", "diff", "--cached", "--quiet"], repo).returncode == 0:
        return False
    git(repo, "commit", "-m", message)
    return True


def sync_status(multica: str, issue: str, status: str) -> str:
    """改 Issue 状态，不触发 Agent 运行，并读回核对。"""
    proc = run([multica, "issue", "status", issue, status, "--no-start", "--output", "json"], Path.cwd())
    if proc.returncode != 0:
        raise StepError(f"修改 Issue 状态失败：{(proc.stderr or proc.stdout).strip()}")
    proc = run([multica, "issue", "get", issue, "--output", "json"], Path.cwd())
    if proc.returncode != 0:
        raise StepError(f"读回 Issue 状态失败：{(proc.stderr or proc.stdout).strip()}")
    try:
        actual = json.loads(proc.stdout).get("status")
    except (json.JSONDecodeError, AttributeError):
        actual = None
    if actual != status:
        raise StepError(f"Issue 状态读回不一致：期望 {status}，实际为 {actual}")
    return actual


def render_impl(fields: Dict[str, str], body: str) -> str:
    header = [REPORT_TITLE, ""] + [f"- {name}：{value}" for name, value in fields.items()]
    return "\n".join(header) + "\n\n" + body.strip() + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue TDD 收尾：提交、推送、生成实现文件并发布总结评论")
    parser.add_argument("issue")
    parser.add_argument("--plan", required=True, help="本次使用的计划文件名")
    parser.add_argument("--plan-attachment-id", required=True, help="本次使用的计划附件 ID")
    parser.add_argument("--title", required=True, help="计划标题，用于 commit message")
    parser.add_argument("--conclusion", required=True)
    parser.add_argument("--body", type=Path, required=True, help="实现记录文件")
    parser.add_argument("--files", nargs="*", default=[], help="本次改动的文件，相对目标仓库")
    parser.add_argument("--repo", type=Path, default=Path("."), help="目标仓库，默认当前目录")
    parser.add_argument("--cleanup", type=Path, help="结束时删除的操作目录")
    args = parser.parse_args(argv)

    try:
        body = args.body.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"错误：无法读取实现记录文件：{exc}", file=sys.stderr)
        return 2
    errors = validate(args, body)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    multica = os.environ.get("MULTICA_BIN", "multica")
    out_dir = args.body.parent
    impl_path = out_dir / "impl.md"
    summary_path = out_dir / "summary.md"
    result: Dict[str, object] = {"issue": args.issue, "impl": impl_path.name, "committed": False, "pushed": False}
    conclusion = args.conclusion
    code = 0
    try:
        result["committed"] = commit(args.repo, args.files, f"{args.issue}: {args.title}")
        if conclusion.startswith("全部通过"):
            push = run(["git", "push", "origin", "HEAD"], args.repo)
            if push.returncode == 0:
                result["pushed"] = True
            else:
                result["push_error"] = (push.stderr or push.stdout).strip()
                conclusion = "未完成：push 失败"
        fields = {
            "计划": args.plan,
            "计划附件 ID": args.plan_attachment_id,
            "远端": git(args.repo, "remote", "get-url", "origin"),
            "分支": git(args.repo, "branch", "--show-current"),
            "Commit": git(args.repo, "rev-parse", "--short", "HEAD"),
            "结论": conclusion,
        }
        result.update({"branch": fields["分支"], "commit": fields["Commit"], "conclusion": conclusion})
        impl_path.write_text(render_impl(fields, body), encoding="utf-8")
        summary_path.write_text(render_summary({
            "impl": impl_path.name, "plan": args.plan, "branch": fields["分支"],
            "plan_attachment_id": args.plan_attachment_id,
            "commit": fields["Commit"], "conclusion": conclusion,
        }), encoding="utf-8")
        publish = run([multica, "issue", "comment", "add", args.issue,
                       "--content-file", str(summary_path), "--attachment", str(impl_path),
                       "--output", "json"], Path.cwd())
        if publish.returncode != 0:
            raise StepError(f"发布评论失败：{(publish.stderr or publish.stdout).strip()}")
        try:
            result["comment"] = json.loads(publish.stdout)
        except json.JSONDecodeError:
            result["comment"] = publish.stdout.strip()
        target = "in_review" if conclusion.startswith("全部通过") else "in_progress"
        result["status"] = sync_status(multica, args.issue, target)
    except StepError as exc:
        result["error"] = str(exc)
        code = 3
    finally:
        removed: List[str] = []
        for path in (impl_path, summary_path, args.body):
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
