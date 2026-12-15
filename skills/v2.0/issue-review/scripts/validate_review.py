#!/usr/bin/env python3
"""Issue Review 的准入检查。

用法：
  python3 validate_review.py items <impl.v<n>.md> [--plan <plan.v<k>.md>] --issue <issue_no>

items：检查实现文件能否进入审查，输出审查目标和计划中可引用的标签与验收项编号。
计划不可用时只跳过计划方向，不影响准入。

退出码：0 通过；1 校验失败；2 参数或文件错误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

PLAN_NAME_RE = re.compile(r"^plan\.v[1-9]\d*\.md$")
IMPL_NAME_RE = re.compile(r"^impl\.v[1-9]\d*\.md$")
LABEL_RE = re.compile(r"^- (?P<label>[^：]+)：(?P<rest>.*)$")
CHILD_RE = re.compile(r"^  - (?P<text>.+)$")
MARKER_RE = re.compile(r"（状态：[A-Za-z]+）$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
PLACEHOLDER_RE = re.compile(r"^<.*>$")
IMPL_TITLE = "## 实现结果"
IMPL_FIELDS = ["计划", "远端", "分支", "Commit"]
NUMBERED_SUBSECTIONS = ["用户可观察结果", "失败与边界"]


class UsageError(Exception):
    pass


@dataclass
class Item:
    id: str
    subsection: str
    text: str


@dataclass
class PlanInfo:
    name: Optional[str]
    error: Optional[str]
    labels: List[str] = field(default_factory=list)
    items: List[Item] = field(default_factory=list)


def split_sections(lines: List[str]) -> Dict[str, List[str]]:
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    in_fence = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return sections


def load_impl(path: Path, errors: List[str]) -> Dict[str, str]:
    if not path.is_file():
        raise UsageError(f"找不到实现文件：{path}")
    if not IMPL_NAME_RE.match(path.name):
        errors.append(f"实现文件名必须为 impl.v<n>.md：{path.name}")
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != IMPL_TITLE:
        errors.append(f"实现文件第一行必须是“{IMPL_TITLE}”")
    fields: Dict[str, str] = {}
    for line in lines[1:]:
        if line.startswith("### "):
            break
        match = LABEL_RE.match(line)
        if match:
            fields[match.group("label")] = match.group("rest").strip()
    for name in IMPL_FIELDS:
        if name not in fields:
            errors.append(f"实现文件缺少字段：{name}")
        elif not fields[name] or PLACEHOLDER_RE.match(fields[name]):
            errors.append(f"实现文件字段未填写：{name}")
    if "Commit" in fields and fields["Commit"] and not PLACEHOLDER_RE.match(fields["Commit"]):
        if not COMMIT_RE.match(fields["Commit"]):
            errors.append("实现文件 Commit 必须是 7 到 40 位小写十六进制")
    if fields.get("计划") and not PLACEHOLDER_RE.match(fields["计划"]):
        if not PLAN_NAME_RE.match(fields["计划"]):
            errors.append(f"实现文件的计划必须为 plan.v<n>.md：{fields['计划']}")
    return fields


def verification_items(body: List[str]) -> List[Item]:
    current: Optional[str] = None
    items: List[Item] = []
    for line in body:
        if line.startswith("### "):
            current = line[4:].strip()
        elif current in NUMBERED_SUBSECTIONS and line.startswith("- "):
            text = MARKER_RE.sub("", line[2:].strip()).strip()
            items.append(Item(f"V{len(items) + 1}", current, text))
    return items


def load_plan(path: Optional[Path], impl_plan: str, issue: str) -> PlanInfo:
    if path is None:
        return PlanInfo(None, "未提供计划")
    if not path.is_file():
        return PlanInfo(None, f"计划文件不存在：{path.name}")
    if path.name != impl_plan:
        return PlanInfo(None, f"计划 {path.name} 与实现文件的计划 {impl_plan} 不一致")
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) < 3 or lines[2] != f"> Issue：{issue}":
        return PlanInfo(None, "计划与 Issue 不一致")
    sections = split_sections(lines)
    verification = next((body for name, body in sections.items() if name.startswith("7.")), None)
    if verification is None:
        return PlanInfo(None, "计划缺少 7. 验证与验收")
    labels: List[str] = []
    for name, body in sections.items():
        if name.startswith("7."):
            continue
        for line in body:
            match = LABEL_RE.match(line)
            if match and match.group("label") not in labels:
                labels.append(match.group("label"))
    return PlanInfo(path.name, None, labels, verification_items(verification))


def admission_json(impl: Path, fields: Dict[str, str], plan: PlanInfo) -> Dict[str, object]:
    return {
        "impl": impl.name,
        "plan": plan.name,
        "plan_error": plan.error,
        "remote": fields.get("远端"),
        "branch": fields.get("分支"),
        "commit": fields.get("Commit"),
        "labels": plan.labels,
        "items": [item.__dict__ for item in plan.items],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Review 的准入检查")
    sub = parser.add_subparsers(dest="command", required=True)
    items = sub.add_parser("items", help="准入检查并输出审查目标和计划引用")
    items.add_argument("impl", type=Path)
    items.add_argument("--plan", type=Path)
    items.add_argument("--issue", required=True)
    args = parser.parse_args(argv)

    errors: List[str] = []
    try:
        fields = load_impl(args.impl, errors)
        plan = load_plan(args.plan, fields.get("计划", ""), args.issue)
        result: Dict[str, object] = admission_json(args.impl, fields, plan)
    except (UsageError, OSError, UnicodeDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
