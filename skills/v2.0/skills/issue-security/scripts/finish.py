#!/usr/bin/env python3
"""校验安全审查正文，发布总结评论和 Markdown 报告。"""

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
PROPERTY = "安全审查结论"


def validate_args(args: argparse.Namespace) -> None:
    if not args.issue.strip():
        raise ValueError("缺少 Issue 编号")
    if args.blocked is not None:
        if not args.blocked.strip():
            raise ValueError("--blocked 的原因不能为空")
        return
    if not re.fullmatch(r"plan\.md", args.plan or ""):
        raise ValueError("--plan 必须为 plan.md")
    if not (args.plan_attachment_id or "").strip():
        raise ValueError("缺少 --plan-attachment-id")
    if not re.fullmatch(r"impl\.md", args.impl or ""):
        raise ValueError("--impl 必须为 impl.md")
    if not (args.branch or "").strip():
        raise ValueError("缺少分支 --branch")
    if not COMMIT_RE.fullmatch(args.commit or ""):
        raise ValueError("--commit 必须是 7 到 40 位小写十六进制")
    if not args.commits or not all(COMMIT_RE.fullmatch(sha) for sha in args.commits):
        raise ValueError("--commits 需要至少一个有效的审查 Commit")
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


def _first_value(data: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return None


def _attachment_rows(payload: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            attachments = _first_value(value, ("attachments", "files"))
            if isinstance(attachments, list):
                for attachment in attachments:
                    if isinstance(attachment, dict):
                        rows.append(attachment)
            for nested in value.values():
                if isinstance(nested, (dict, list)):
                    visit(nested)
        elif isinstance(value, list):
            for nested in value:
                visit(nested)

    visit(payload)
    return rows


def _comment_rows(payload: Any) -> list[dict[str, Any]]:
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


def _find_attachment(payload: Any, filename: str, attachment_id: str | None = None) -> dict[str, Any]:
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


def _attachment_version(attachment: dict[str, Any], filename: str) -> str:
    value = _first_value(attachment, ("version", "display_version", "version_number", "attachment_version"))
    if value in (None, ""):
        raise RuntimeError(f"{filename} 附件缺少产品版本字段")
    match = re.search(r"(?<!\d)(\d+)(?!\d)", str(value))
    if not match or int(match.group(1)) <= 0:
        raise RuntimeError(f"{filename} 附件版本字段无法解析：{value}")
    return f"{filename}-v{int(match.group(1))}"


def _multica_json(*args: str) -> Any:
    proc = subprocess.run(
        [os.environ.get("MULTICA_BIN", "multica"), *args, "--output", "json"],
        capture_output=True, text=True, encoding="utf-8",
    )
    if proc.returncode:
        raise RuntimeError(f"multica {' '.join(args[:3])} 失败：{(proc.stderr or proc.stdout).strip()}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("multica 返回结果不是 JSON") from exc


def _impl_attachment_version(issue: str, attachment_id: str) -> str:
    payload = _multica_json("issue", "comment", "list", issue, "--full")
    return _attachment_version(_find_attachment(payload, "impl.md", attachment_id), "impl.md")


def _published_attachment_version(issue: str, published: Any, filename: str) -> str:
    try:
        return _attachment_version(_find_attachment(published, filename), filename)
    except RuntimeError:
        comment_id = _first_value(published, ("id", "comment_id", "commentId")) if isinstance(published, dict) else None
        if comment_id is None:
            raise
        rows = _comment_rows(_multica_json("issue", "comment", "list", issue, "--full"))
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


def sync_property(issue: str, value: str) -> str:
    multica_args = [os.environ.get("MULTICA_BIN", "multica"), "issue", "property", "set",
                    issue, "--name", PROPERTY, "--value", value, "--output", "json"]
    proc = subprocess.run(multica_args, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode:
        raise RuntimeError(f"{PROPERTY}写入失败：{(proc.stderr or proc.stdout).strip()}")
    proc = subprocess.run(
        [os.environ.get("MULTICA_BIN", "multica"), "issue", "property", "list", issue, "--output", "json"],
        capture_output=True, text=True, encoding="utf-8",
    )
    if proc.returncode:
        raise RuntimeError(f"{PROPERTY}读回失败：{(proc.stderr or proc.stdout).strip()}")
    try:
        rows = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{PROPERTY}读回结果不是 JSON") from exc
    actual = next(
        (row.get("display") or row.get("value") for row in rows
         if isinstance(row, dict) and row.get("name") == PROPERTY),
        None,
    ) if isinstance(rows, list) else None
    if actual != value:
        raise RuntimeError(f"{PROPERTY}读回不一致：期望 {value}，实际为 {actual}")
    return actual


def finish(args: argparse.Namespace, out: Path, result: dict[str, Any], impl_version: str) -> None:
    fields = {
        "计划": args.plan, "计划附件 ID": args.plan_attachment_id,
        "实现": args.impl, "实现附件版本": impl_version,
        "分支": args.branch, "实现 Commit": args.commit,
    }
    metadata = [f"- {key}：{value}" for key, value in fields.items() if value]
    report = None
    if args.blocked is not None:
        result["conclusion"] = f"未完成：{args.blocked.strip()}"
        summary = ["## Issue Security：未开始安全审查", "", *metadata, f"- 结论：{result['conclusion']}"]
    else:
        body = args.body.read_text(encoding="utf-8")
        review = parse_body(body)
        report = out / "security.md"
        totals = [f"- {key}：{value}" for key, value in review.totals().items()]
        header = [
            "# Issue Security", "", f"- Issue：{args.issue}",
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
                "pending": len(review.pending),
                "rejected": review.rejected,
            },
            checks=dict(Counter(review.checks.values())),
            scope_complete=review.complete,
        )
    summary_path = out / "summary.md"
    summary_path.write_text("\n".join(summary) + "\n", encoding="utf-8")
    result["comment"] = publish(args.issue, summary_path, report)
    if args.blocked is not None:
        result["property"] = f"未完成|{impl_version}"
    else:
        security_version = _published_attachment_version(args.issue, result["comment"], "security.md")
        result["security_version"] = security_version
        result["property"] = f"{review.conclusion}|{impl_version}|{security_version}"
    result["property_readback"] = sync_property(args.issue, result["property"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Security 收尾")
    parser.add_argument("issue")
    parser.add_argument("--impl")
    parser.add_argument("--impl-attachment-id")
    parser.add_argument("--plan")
    parser.add_argument("--plan-attachment-id")
    parser.add_argument("--branch")
    parser.add_argument("--commit")
    parser.add_argument("--commits", nargs="+")
    parser.add_argument("--body", type=Path)
    parser.add_argument("--blocked")
    parser.add_argument("--cleanup", type=Path)
    args = parser.parse_args(argv)
    result: dict[str, Any] = {"issue": args.issue, "removed": []}
    code = 0
    try:
        validate_args(args)
        if not (args.impl_attachment_id or "").strip():
            raise ValueError("缺少 --impl-attachment-id")
        impl_version = _impl_attachment_version(args.issue, args.impl_attachment_id)
        parent = args.cleanup or (args.body.parent if args.body else Path("."))
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as directory:
            finish(args, Path(directory), result, impl_version)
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
