#!/usr/bin/env python3
"""收集安全审查候选变更，并标记应纳入或排除的路径。"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Iterable

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "dist",
    "build",
    "coverage",
    ".pytest_cache",
    "__pycache__",
    "tmp",
    "logs",
    "output",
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
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".pdf",
}

RELEVANT_SUFFIXES = {
    ".c",
    ".cc",
    ".cpp",
    ".cs",
    ".go",
    ".java",
    ".js",
    ".jsx",
    ".kt",
    ".mjs",
    ".php",
    ".py",
    ".rb",
    ".rs",
    ".sh",
    ".sql",
    ".swift",
    ".ts",
    ".tsx",
    ".xml",
    ".css",
    ".html",
    ".json",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".env",
    ".yaml",
    ".yml",
    ".lock",
}

RELEVANT_NAMES = {
    "Dockerfile",
    "Makefile",
    "Procfile",
    "Taskfile",
    "requirements.txt",
    "Pipfile",
    "Gemfile",
    "package.json",
    "go.mod",
    "go.sum",
}


def classify_path(path: str) -> tuple[bool, str]:
    """返回路径是否纳入审查，以及可写入报告的原因。"""
    normalized = path.replace("\\", "/").strip("/")
    parts = normalized.split("/") if normalized else []
    if any(part in EXCLUDED_DIRS for part in parts):
        return False, "构建目录、缓存目录或运行产物目录"
    suffix = Path(normalized).suffix.lower()
    if suffix in EXCLUDED_SUFFIXES:
        return False, "二进制、日志、数据库或媒体产物"
    name = parts[-1] if parts else ""
    if name.startswith(".env") or name.startswith("Dockerfile"):
        return True, "源码、配置、脚本、基础设施定义、依赖或测试候选"
    if name in RELEVANT_NAMES or suffix in RELEVANT_SUFFIXES:
        return True, "源码、配置、脚本、基础设施定义、依赖或测试候选"
    return False, "无法确认与源码或配置相关"


def run_git(repo: Path, *args: str) -> list[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def names_from_status(lines: Iterable[str]) -> set[str]:
    paths: set[str] = set()
    for line in lines:
        if line.startswith("?? "):
            paths.add(line[3:].strip())
            continue
        if "\t" in line:
            paths.add(line.split("\t")[-1].strip())
        elif line:
            paths.add(line.split(maxsplit=1)[-1].strip())
    return paths


def collect_paths(repo: Path, base: str | None, head: str) -> set[str]:
    paths: set[str] = set()
    if base:
        paths.update(names_from_status(run_git(repo, "diff", "--name-status", f"{base}...{head}")))
    paths.update(names_from_status(run_git(repo, "diff", "--name-status")))
    paths.update(names_from_status(run_git(repo, "diff", "--cached", "--name-status")))
    paths.update(run_git(repo, "ls-files", "--others", "--exclude-standard"))
    return paths


def collect_changes(repo: Path, base: str | None = None, head: str = "HEAD") -> dict[str, list[dict[str, str]]]:
    included: list[dict[str, str]] = []
    excluded: list[dict[str, str]] = []
    for path in sorted(collect_paths(repo, base, head)):
        is_included, reason = classify_path(path)
        row = {"path": path, "reason": reason}
        (included if is_included else excluded).append(row)
    return {"included": included, "excluded": excluded}


def main() -> int:
    parser = argparse.ArgumentParser(description="收集安全审查候选变更")
    parser.add_argument("repo", type=Path)
    parser.add_argument("--base")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args()
    print(json.dumps(collect_changes(args.repo, args.base, args.head), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
