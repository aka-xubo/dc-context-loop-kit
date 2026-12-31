#!/usr/bin/env python3
"""Issue Verify 的收尾：生成验收文件，发布总结评论，写入需求验收结论。

用法：
  python3 finish.py <issue_no> --plan <plan 文件> --impl <impl 文件> \
    --plan-attachment-id <计划附件 ID> \
    --impl-attachment-id <实现附件 ID> \
    --body <验收记录文件> [--url <访问地址> [--deploy-checked]] \
    [--worktree <验收用 worktree>] [--cleanup <操作目录>]

  python3 finish.py <issue_no> --plan <plan 文件> --impl <impl 文件> \
    --plan-attachment-id <计划附件 ID> \
    --impl-attachment-id <实现附件 ID> \
    --blocked "<无法开始验收的原因>" [--worktree <验收用 worktree>] [--cleanup <操作目录>]

  python3 finish.py <issue_no> --plan <plan 文件> --impl <impl 文件> \
    --plan-attachment-id <计划附件 ID> \
    --impl-attachment-id <实现附件 ID> [--cleanup <操作目录>]

第一种：校验验收记录，按逐项结果得出结论，生成 verify.md 和总结评论，发布评论并附上验收文件。
第二种：发布标题为“## Issue Verify：未开始验收”的说明评论，不带附件，结论为“未完成：<原因>”。
第三种：只用于计划没有自动验收项时，发布标题为“## Issue Verify：无自动验收项”的评论，不带附件。

评论发布成功后，按完整评论时间线计算实现附件版本和（有报告时）验收报告版本，把结论写入 Issue 的“需求验收结论”属性并读回核对。
结论为“不通过”时，再把 Issue 状态改为 in_progress（--no-start）并读回核对；其他结论不改状态，也不改为 done。
结束时删除本次生成的文件和验收记录文件；给出 --worktree 时先移除该 worktree，给出 --cleanup 时再删除该目录。

验收记录文件只写 ### 小节，不写标题和头部字段。
退出码：0 完成；1 校验失败，未发布；2 参数或文件错误；3 发布、写入属性或修改状态失败。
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
from validate_verify import (  # noqa: E402
    REPORT_TITLE,
    UsageError,
    check_body,
    conclusion_of,
    counts_of,
    load_plan,
    parse_impl,
    property_value_with_version,
    resolve_attachment_version,
    resolve_published_attachment_version,
    render_summary,
)

PROPERTY = "需求验收结论"
FAILED_STATUS = "in_progress"


def multica(*args: str) -> object:
    proc = subprocess.run([os.environ.get("MULTICA_BIN", "multica"), *args, "--output", "json"],
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"multica {' '.join(args[:3])} 失败：{(proc.stderr or proc.stdout).strip()}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout.strip()


def publish(issue: str, summary: Path, attachment: Optional[Path]) -> object:
    args = ["issue", "comment", "add", issue, "--content-file", str(summary)]
    if attachment is not None:
        args += ["--attachment", str(attachment)]
    return multica(*args)


def sync_property(issue: str, value: str) -> str:
    multica("issue", "property", "set", issue, "--name", PROPERTY, "--value", value)
    rows = multica("issue", "property", "list", issue)
    actual = next((row.get("display") for row in rows if isinstance(row, dict) and row.get("name") == PROPERTY),
                  None) if isinstance(rows, list) else None
    if actual != value:
        raise RuntimeError(f"{PROPERTY}读回不一致：期望 {value}，实际为 {actual}")
    return actual


def sync_status(issue: str, status: str) -> str:
    """改 Issue 状态，不触发 Agent 运行，并读回核对。"""
    multica("issue", "status", issue, status, "--no-start")
    data = multica("issue", "get", issue)
    actual = data.get("status") if isinstance(data, dict) else None
    if actual != status:
        raise RuntimeError(f"Issue 状态读回不一致：期望 {status}，实际为 {actual}")
    return actual


def remove_worktree(path: Path) -> Optional[str]:
    proc = subprocess.run(["git", "-C", str(path), "worktree", "remove", "--force", str(path.resolve())],
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        return (proc.stderr or proc.stdout).strip()
    return None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Verify 收尾：生成验收文件、发布总结评论并写入需求验收结论")
    parser.add_argument("issue")
    parser.add_argument("--plan", type=Path, required=True, help="实现文件指向的计划文件")
    parser.add_argument("--impl", type=Path, required=True, help="验收的实现文件")
    parser.add_argument("--plan-attachment-id", required=True, help="从 impl.md 读取的计划附件 ID")
    parser.add_argument("--impl-attachment-id", required=True, help="本次验收使用的 impl.md 附件 ID")
    parser.add_argument("--body", type=Path, help="验收记录文件")
    parser.add_argument("--url", help="用户提供的访问地址；不给时为本地启动")
    parser.add_argument("--deploy-checked", action="store_true", help="已从服务本身确认部署版本就是实现 Commit")
    parser.add_argument("--blocked", help="无法开始验收的原因")
    parser.add_argument("--worktree", type=Path, help="结束时移除的验收用 worktree")
    parser.add_argument("--cleanup", type=Path, help="结束时删除的操作目录")
    args = parser.parse_args(argv)

    errors: List[str] = []
    records: Dict[str, Dict[str, str]] = {}
    body = ""
    try:
        plan = load_plan(args.plan, args.issue, errors)
        impl_fields = parse_impl(args.impl, plan, errors, args.plan_attachment_id)
        if impl_fields.get("结论", "").startswith("未完成"):
            errors.append(f"实现结论为“{impl_fields['结论']}”，未完成的实现不验收")
        if args.blocked is not None:
            if not args.blocked.strip():
                errors.append("--blocked 的原因不能为空")
        elif plan.automatic:
            if args.body is None:
                errors.append("计划有自动验收项，需要验收记录文件 --body")
            else:
                body = args.body.read_text(encoding="utf-8")
                records = check_body(plan, body, errors)
    except (UsageError, OSError, UnicodeDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    commit = impl_fields["Commit"]
    summary: Dict[str, object] = {
        "plan": plan.name,
        "plan_attachment_id": impl_fields["计划附件 ID"],
        "impl": args.impl.name,
        "commit": commit,
        "manual": plan.manual,
    }
    out_dir = args.cleanup or (args.body.parent if args.body else Path("."))
    result: Dict[str, object] = {"issue": args.issue}
    generated: List[Path] = []
    attachment: Optional[Path] = None
    code = 0
    try:
        impl_version = resolve_attachment_version(
            multica("issue", "comment", "list", args.issue, "--full"),
            args.impl_attachment_id,
            args.impl.name,
        )
        summary["impl_version"] = impl_version
        out_dir.mkdir(parents=True, exist_ok=True)
        if args.blocked is not None:
            reason = args.blocked.strip()
            summary.update({
                "verify": "未开始验收", "environment": "未执行", "conclusion": f"未完成：{reason}",
                "blocked_reason": reason,
                "items": {"passed": 0, "failed": 0, "not_run": len(plan.automatic), "failures": []},
            })
        elif not plan.automatic:
            summary.update({
                "verify": "无自动验收项", "environment": "未执行",
                "conclusion": "未完成：计划没有自动验收项",
                "items": {"passed": 0, "failed": 0, "not_run": 0, "failures": []},
            })
        else:
            environment = args.url or "本地启动"
            version = commit if not args.url or args.deploy_checked else f"{commit}（部署版本由用户提供，未核对）"
            summary.update({"verify": "verify.md", "environment": environment,
                            "version": version, "conclusion": conclusion_of(records),
                            "items": counts_of(records)})
            header = [REPORT_TITLE, ""] + [f"- {name}：{summary[key]}" for name, key in (
                ("计划", "plan"), ("计划附件 ID", "plan_attachment_id"),
                ("实现", "impl"), ("实现附件版本", "impl_version"),
                ("Commit", "commit"),
                ("环境", "environment"), ("版本", "version"), ("结论", "conclusion"))]
            attachment = out_dir / str(summary["verify"])
            attachment.write_text("\n".join(header) + "\n\n" + body.lstrip("\n"), encoding="utf-8")
            generated.append(attachment)
        summary_path = out_dir / "summary.md"
        summary_path.write_text(render_summary(summary), encoding="utf-8")
        generated.append(summary_path)
        if args.body:
            generated.append(args.body)
        conclusion = str(summary["conclusion"])
        result.update({key: summary[key] for key in ("verify", "environment", "version", "items") if key in summary})
        property_text = property_value_with_version(conclusion, impl_version)
        result.update({"conclusion": conclusion, "property": property_text, "manual": plan.manual,
                       "impl_version": impl_version})
        result["comment"] = publish(args.issue, summary_path, attachment)
        report_version = None
        if attachment is not None:
            report_version = resolve_published_attachment_version(
                result["comment"],
                attachment.name,
                multica("issue", "comment", "list", args.issue, "--full"),
            )
            property_text = property_value_with_version(conclusion, impl_version, report_version)
            result["report_version"] = report_version
            result["property"] = property_text
        result["property_readback"] = sync_property(args.issue, property_text)
        if conclusion == "不通过":
            result["status"] = sync_status(args.issue, FAILED_STATUS)
    except RuntimeError as exc:
        result["error"] = str(exc)
        code = 3
    finally:
        removed: List[str] = []
        for path in generated:
            if path.exists():
                path.unlink()
                removed.append(str(path))
        if args.worktree and args.worktree.exists():
            error = remove_worktree(args.worktree)
            if error:
                result["worktree_error"] = error
            else:
                removed.append(str(args.worktree))
        if args.cleanup and args.cleanup.exists():
            shutil.rmtree(args.cleanup)
            removed.append(str(args.cleanup))
        result["removed"] = removed
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
