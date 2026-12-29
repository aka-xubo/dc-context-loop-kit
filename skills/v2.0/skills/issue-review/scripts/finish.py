#!/usr/bin/env python3
"""Issue Review 的收尾：生成审查文件并发布总结评论。

用法：
  python3 finish.py <issue_no> \
    --impl <impl.md> --impl-attachment-id <附件 ID> \
    --plan <plan.md> --plan-attachment-id <附件 ID> \
    --branch <分支> --commit <实现 Commit> \
    --commits <审查的 commit ...> --body <审查记录文件> [--cleanup <操作目录>]

  python3 finish.py <issue_no> \
    --impl <impl.md> --impl-attachment-id <附件 ID> \
    --plan <plan.md> --branch <分支> --commit <实现 Commit> \
    --blocked "<无法开始审查的原因>" [--cleanup <操作目录>]

第一种：校验审查记录，按 P0、P1 发现得出结论，生成 review.md 和总结评论，发布评论并附上审查文件，
把“代码审查结论”写成“<通过|不通过>|impl.md-v<n>|review.md-v<n>”。
第二种：发布标题为“## Issue Review：未开始审查”的说明评论，不带附件，
把“代码审查结论”写成“未完成|impl.md-v<n>”。
第一种结论为“有阻塞问题”时，属性写入成功后把 Issue 状态改为 in_progress（--no-start）并读回核对；其他情况不改状态。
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
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_review import blocking_findings, conclusion_of, level_totals, parse_body, render_review, render_summary  # noqa: E402

PLAN_NAME_RE = re.compile(r"^plan\.md$")
IMPL_NAME_RE = re.compile(r"^impl\.md$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
PROPERTY = "代码审查结论"
FAILED_STATUS = "in_progress"


def validate_args(args: argparse.Namespace) -> List[str]:
    errors: List[str] = []
    if not PLAN_NAME_RE.match(args.plan):
        errors.append(f"计划文件名必须为 plan.md：{args.plan}")
    if not (args.impl_attachment_id or "").strip():
        errors.append("实现附件 ID 不能为空")
    if args.blocked is None and not (args.plan_attachment_id or "").strip():
        errors.append("计划附件 ID 不能为空")
    if not IMPL_NAME_RE.match(args.impl):
        errors.append(f"实现文件名必须为 impl.md：{args.impl}")
    if not args.branch.strip():
        errors.append("分支不能为空")
    if not COMMIT_RE.match(args.commit):
        errors.append(f"实现 Commit 必须是 7 到 40 位小写十六进制：{args.commit}")
    if args.blocked is not None:
        if not args.blocked.strip():
            errors.append("--blocked 的原因不能为空")
        return errors
    if args.body is None:
        errors.append("审查需要审查记录文件 --body")
    if not args.commits:
        errors.append("审查需要至少一个 --commits")
    for sha in args.commits:
        if not COMMIT_RE.match(sha):
            errors.append(f"审查的 commit 必须是 7 到 40 位小写十六进制：{sha}")
    return errors


def multica(*args: str, error: str = "") -> object:
    proc = subprocess.run([os.environ.get("MULTICA_BIN", "multica"), *args, "--output", "json"],
                          capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        action = error or f"multica {' '.join(args[:2])} "
        raise RuntimeError(f"{action}失败：{(proc.stderr or proc.stdout).strip()}")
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


def sync_property(issue: str, value: str) -> str:
    multica("issue", "property", "set", issue, "--name", PROPERTY, "--value", value)
    rows = multica("issue", "property", "list", issue)
    actual = next(
        (
            row.get("display") or row.get("value")
            for row in rows
            if isinstance(row, dict) and row.get("name") == PROPERTY
        ),
        None,
    ) if isinstance(rows, list) else None
    if actual != value:
        raise RuntimeError(f"{PROPERTY}读回不一致：期望 {value}，实际为 {actual}")
    return actual


def _first_value(data: Dict[str, Any], keys: Tuple[str, ...]) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return None


def _comment_rows(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("comments", "data", "items", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
        if isinstance(value, dict):
            rows = _comment_rows(value)
            if rows:
                return rows
    return []


def _attachment_rows(payload: Any) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            attachments = _first_value(value, ("attachments", "files"))
            if isinstance(attachments, list):
                rows.extend(row for row in attachments if isinstance(row, dict))
            for nested in value.values():
                if isinstance(nested, (dict, list)):
                    visit(nested)
        elif isinstance(value, list):
            for nested in value:
                visit(nested)

    visit(payload)
    return rows


def _attachment_version(attachment: Dict[str, Any], filename: str) -> str:
    value = _first_value(attachment, ("version", "display_version", "version_number", "attachment_version"))
    if value in (None, ""):
        raise RuntimeError(f"{filename} 附件缺少产品版本字段")
    match = re.fullmatch(r"\s*(?:v)?([1-9]\d*)\s*", str(value), re.IGNORECASE)
    if not match:
        raise RuntimeError(f"{filename} 附件版本字段无法解析：{value}")
    return f"{filename}-v{int(match.group(1))}"


def _find_attachment(payload: Any, filename: str, attachment_id: Optional[str] = None) -> Dict[str, Any]:
    candidates = [
        attachment for attachment in _attachment_rows(payload)
        if _first_value(attachment, ("name", "filename", "file_name", "original_name")) == filename
    ]
    if attachment_id is not None:
        candidates = [
            attachment for attachment in candidates
            if str(_first_value(attachment, ("id", "attachment_id", "file_id"))) == str(attachment_id)
        ]
    if not candidates:
        suffix = f"，附件 ID：{attachment_id}" if attachment_id else ""
        raise RuntimeError(f"评论附件中找不到 {filename}{suffix}")
    return candidates[0]


def resolve_attachment_version(payload: Any, attachment_id: str, filename: str) -> str:
    return _attachment_version(_find_attachment(payload, filename, attachment_id), filename)


def resolve_published_attachment_version(issue: str, published: Any, filename: str) -> str:
    try:
        return _attachment_version(_find_attachment(published, filename), filename)
    except RuntimeError:
        comment_id = _first_value(published, ("id", "comment_id", "commentId")) if isinstance(published, dict) else None
        if comment_id is None:
            raise
        comments = multica("issue", "comment", "list", issue, "--full")
        rows = _comment_rows(comments)
        matched = next(
            (
                row for row in rows
                if str(_first_value(row, ("id", "comment_id", "commentId"))) == str(comment_id)
            ),
            None,
        )
        if matched is None:
            raise RuntimeError(f"发布评论中找不到 {filename} 附件")
        return _attachment_version(_find_attachment(matched, filename), filename)


def publish(issue: str, summary: Path, attachment: Optional[Path]) -> object:
    args = ["issue", "comment", "add", issue, "--content-file", str(summary)]
    if attachment is not None:
        args += ["--attachment", str(attachment)]
    return multica(*args, error="发布评论")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Review 收尾：生成审查文件并发布总结评论")
    parser.add_argument("issue")
    parser.add_argument("--impl", required=True, help="审查的实现文件名")
    parser.add_argument("--impl-attachment-id", required=True, help="本次审查使用的 impl.md 附件 ID")
    parser.add_argument("--plan", required=True, help="实现文件指向的计划文件名")
    parser.add_argument("--plan-attachment-id", help="从 impl.md 读取的计划附件 ID")
    parser.add_argument("--branch", required=True, help="实现文件的分支")
    parser.add_argument("--commit", required=True, help="实现文件的 Commit")
    parser.add_argument("--commits", nargs="*", default=[], help="本次审查的本 Issue commit")
    parser.add_argument("--body", type=Path, help="审查记录文件")
    parser.add_argument("--blocked", help="无法开始审查的原因")
    parser.add_argument("--cleanup", type=Path, help="结束时删除的操作目录")
    args = parser.parse_args(argv)

    errors = validate_args(args)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    result: Dict[str, object] = {"issue": args.issue}
    generated: List[Path] = []
    code = 0
    try:
        impl_version = resolve_attachment_version(
            multica("issue", "comment", "list", args.issue, "--full"),
            args.impl_attachment_id,
            args.impl,
        )
        fields: Dict[str, str] = {
            "计划": args.plan, "计划附件 ID": args.plan_attachment_id,
            "实现": args.impl, "实现附件版本": impl_version,
            "分支": args.branch, "Commit": args.commit,
        }
        fields = {name: value for name, value in fields.items() if value not in (None, "")}
        if args.blocked is not None:
            out_dir = args.cleanup or Path(".")
            out_dir.mkdir(parents=True, exist_ok=True)
            summary_path = out_dir / "summary.md"
            conclusion = f"未完成：{args.blocked.strip()}"
            lines = ["## Issue Review：未开始审查", ""] + [f"- {k}：{v}" for k, v in fields.items()]
            summary_path.write_text("\n".join(lines + [f"- 结论：{conclusion}"]) + "\n", encoding="utf-8")
            generated.append(summary_path)
            property_text = f"未完成|{impl_version}"
            result.update({"review": "未开始审查", "conclusion": conclusion,
                           "impl_version": impl_version, "property": property_text})
            result["comment"] = publish(args.issue, summary_path, None)
            result["property_readback"] = sync_property(args.issue, property_text)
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
            review_name = "review.md"
            review_path = out_dir / review_name
            summary_path = out_dir / "summary.md"
            fields["审查 Commit"] = ", ".join(args.commits)
            fields["结论"] = conclusion_of(findings)
            fields["级别合计"] = level_totals(findings)
            review_path.write_text(render_review(fields, body), encoding="utf-8")
            summary_fields = {k: v for k, v in fields.items() if k != "审查 Commit"}
            summary_path.write_text(render_summary(review_name, summary_fields, findings, skipped), encoding="utf-8")
            generated += [review_path, summary_path, args.body]
            result.update({
                "review": review_name,
                "conclusion": fields["结论"],
                "impl_version": impl_version,
                "counts": {name: len(rows) for name, rows in findings.items()},
                "skipped": skipped,
                "blocking": [{"id": f.id, "level": f.level, "location": f.location, "text": f.text}
                             for f in blocking_findings(findings)],
            })
            result["comment"] = publish(args.issue, summary_path, review_path)
            review_version = resolve_published_attachment_version(args.issue, result["comment"], review_name)
            property_conclusion = "不通过" if fields["结论"] == "有阻塞问题" else "通过"
            property_text = f"{property_conclusion}|{impl_version}|{review_version}"
            result.update({"review_version": review_version, "property": property_text})
            result["property_readback"] = sync_property(args.issue, property_text)
            if fields["结论"] == "有阻塞问题":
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
        if args.cleanup and args.cleanup.exists():
            shutil.rmtree(args.cleanup)
            removed.append(str(args.cleanup))
        result["removed"] = removed
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
