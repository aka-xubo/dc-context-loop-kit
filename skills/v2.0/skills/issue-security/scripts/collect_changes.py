#!/usr/bin/env python3
"""只收集当前 Issue 实现提交范围内的安全审查变更。"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "dist",
    "build",
    "coverage",
    ".pytest_cache",
    "__pycache__",
    ".next",
    "target",
    "tmp",
    "logs",
}
EXCLUDED_SUFFIXES = {
    ".pyc",
    ".class",
    ".o",
    ".so",
    ".dylib",
    ".exe",
    ".dll",
    ".log",
    ".db",
    ".sqlite",
    ".zip",
    ".tar",
    ".gz",
    ".7z",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".mp4",
    ".mov",
}


def classify_path(path: str) -> tuple[bool, str]:
    normalized = path.replace("\\", "/").strip("/")
    parts = normalized.split("/") if normalized else []
    if any(part in EXCLUDED_DIRS for part in parts):
        return False, "构建目录、缓存目录或运行产物目录"
    if Path(normalized).suffix.lower() in EXCLUDED_SUFFIXES:
        return False, "二进制、媒体、日志或压缩产物"
    return True, "纳入源码、配置、基础设施、依赖、策略、脚本或测试检查"


def run_git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout


def parse_name_status_z(output: str, source: str) -> list[dict[str, str]]:
    tokens = [token for token in output.split("\0") if token]
    rows: list[dict[str, str]] = []
    index = 0
    while index < len(tokens):
        status = tokens[index]
        index += 1
        if status.startswith(("R", "C")) and index + 1 < len(tokens):
            old_path, path = tokens[index], tokens[index + 1]
            index += 2
            rows.append(
                {
                    "source": source,
                    "status": "renamed" if status.startswith("R") else "copied",
                    "old_path": old_path,
                    "path": path,
                }
            )
        elif index < len(tokens):
            rows.append({"source": source, "status": status, "path": tokens[index]})
            index += 1
    return rows


def collect_changes(
    repo: Path,
    commits: list[str],
) -> dict[str, object]:
    if not commits:
        raise ValueError("安全审查必须提供当前 Issue 的实现 Commit 列表 --commits")
    changes: list[dict[str, str]] = []
    for commit in commits:
        changes.extend(
            parse_name_status_z(
                run_git(
                    repo,
                    "diff-tree",
                    "--root",
                    "--no-commit-id",
                    "--name-status",
                    "--find-renames",
                    "-r",
                    "-z",
                    commit,
                ),
                "implementation",
            )
        )

    unique: dict[tuple[str, str, str], dict[str, str]] = {}
    for row in changes:
        key = (row["source"], row.get("old_path", ""), row["path"])
        unique[key] = row
    included: list[dict[str, str]] = []
    excluded: list[dict[str, str]] = []
    for row in sorted(unique.values(), key=lambda item: (item["path"], item["source"])):
        allowed, reason = classify_path(row["path"])
        item = dict(row)
        item["reason"] = reason
        (included if allowed else excluded).append(item)
    return {
        "commits": commits,
        "changes": sorted(unique.values(), key=lambda item: (item["path"], item["source"])),
        "included": included,
        "excluded": excluded,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="收集安全审查变更")
    parser.add_argument("repo", type=Path)
    parser.add_argument("--commits", nargs="+", required=True, help="当前 Issue 的实现 Commit 列表")
    args = parser.parse_args()
    print(json.dumps(
        collect_changes(args.repo, commits=args.commits),
        ensure_ascii=False,
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
