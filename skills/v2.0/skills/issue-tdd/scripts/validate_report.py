#!/usr/bin/env python3
"""Issue TDD 的计划解析，以及 finish.py 使用的实现记录校验和总结评论生成。

用法：
  python3 validate_report.py items <plan.md> --issue <issue_no>

items：解析计划并在标准输出打印计划标题、验收项编号和开发验证的 JSON。

退出码：0 通过；1 校验失败，全部错误写到标准错误；2 参数或文件错误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PLAN_NAME_RE = re.compile(r"^plan\.md$")
MARKER_RE = re.compile(r"（状态：(?P<status>[A-Za-z]+)）$")
LABEL_RE = re.compile(r"^- (?P<label>[^：]+)：(?P<rest>.*)$")
CHILD_RE = re.compile(r"^  - (?P<text>.+)$")
VERIFY_RE = re.compile(r"^验证：(?P<text>.+)（类型：(?P<type>自动|人工|未知)）$")
COMMAND_RE = re.compile(r"`([^`]+)`")

REPORT_TITLE = "## 实现结果"
CONCLUSION_RE = re.compile(r"^(全部通过(：.+)?|未完成：.+)$")
CHECK_RE = re.compile(r"^- `(?P<command>[^`]+)`：(?P<status>.+)$")
CHECK_STATUS_RE = re.compile(r"^(passed|failed|not run（.+）)$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


class UsageError(Exception):
    pass


@dataclass
class Item:
    id: str
    subsection: str
    text: str
    verify: str
    type: str


@dataclass
class Plan:
    name: str
    title: str = ""
    items: List[Item] = field(default_factory=list)
    dev_checks: List[Dict[str, Optional[str]]] = field(default_factory=list)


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


def parse_verification(body: List[str], plan: Plan, errors: List[str]) -> None:
    current: Optional[str] = None
    entries: Dict[str, List[Tuple[str, List[str]]]] = {}
    for line in body:
        if line.startswith("### "):
            current = line[4:].strip()
            entries[current] = []
        elif current is not None and line.startswith("- "):
            entries[current].append((line[2:].strip(), []))
        elif current is not None and entries[current] and CHILD_RE.match(line):
            entries[current][-1][1].append(CHILD_RE.match(line).group("text").strip())
    # 编号规则与 issue-verify 一致：“用户可观察结果”和“失败与边界”中每个验收项按出现顺序占一个编号，
    # 不论下面有几行验证；任一行验证为自动时，该项为自动项。
    number = 0
    for sub, sub_entries in entries.items():
        if sub not in {"开发验证", "用户可观察结果", "失败与边界"}:
            continue
        for text, children in sub_entries:
            verifies = [m for m in (VERIFY_RE.match(child) for child in children) if m]
            if sub == "开发验证":
                for verify in verifies:
                    command = COMMAND_RE.search(verify.group("text"))
                    plan.dev_checks.append({
                        "text": text,
                        "verify": verify.group("text"),
                        "type": verify.group("type"),
                        "command": command.group(1) if command and verify.group("type") == "自动" else None,
                    })
                continue
            number += 1
            types = [verify.group("type") for verify in verifies]
            item_type = "自动" if "自动" in types else "人工" if "人工" in types else "未知"
            plan.items.append(Item(f"V{number}", sub, MARKER_RE.sub("", text).strip(),
                                   "；".join(verify.group("text") for verify in verifies), item_type))


def load_plan(path: Path, issue: str, errors: List[str]) -> Plan:
    if not path.is_file():
        raise UsageError(f"找不到计划文件：{path}")
    if not PLAN_NAME_RE.match(path.name):
        errors.append(f"计划文件名必须为 plan.md：{path.name}")
    plan = Plan(name=path.name)
    lines = path.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("# ") and lines[0][2:].strip():
        plan.title = lines[0][2:].strip()
    else:
        errors.append("计划第一行必须是标题“# <动作> <对象>”")
    if len(lines) < 3 or lines[2] != f"> Issue：{issue}":
        errors.append(f"计划第三行必须是“> Issue：{issue}”，计划与 Issue 不一致")

    sections = split_sections(lines)
    verification = next(
        (body for name, body in sections.items() if "验证" in name or "验收" in name),
        None,
    )
    if verification is not None:
        parse_verification(verification, plan, errors)
    return plan


def plan_json(plan: Plan) -> Dict[str, object]:
    return {
        "plan": plan.name,
        "title": plan.title,
        "items": [item.__dict__ for item in plan.items],
        "dev_checks": plan.dev_checks,
    }


def split_report(lines: List[str], errors: List[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    if not lines or lines[0] != REPORT_TITLE:
        errors.append(f"实现文件第一行必须是“{REPORT_TITLE}”")
    header: List[str] = []
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    for line in lines[1:]:
        if line.startswith("### "):
            current = line[4:].strip()
            sections[current] = []
        elif not line.strip():
            continue
        elif current is None:
            header.append(line)
        else:
            sections[current].append(line)
    return header, sections


def check_checks(body: List[str], errors: List[str]) -> List[str]:
    """校验 Agent-run checks 的记录格式，返回 failed 或 not run 的检查。"""
    if body == ["- 无"]:
        return []
    if not body:
        errors.append("实现文件需要“### Agent-run checks”小节，记录实际运行的检查；没有运行检查时写“- 无”")
        return []
    problems: List[str] = []
    for line in body:
        match = CHECK_RE.match(line)
        status = match.group("status").strip() if match else ""
        if not match or not CHECK_STATUS_RE.match(status):
            errors.append(f"检查记录格式必须为“- `<命令>`：passed / failed / not run（原因）”：{line}")
            continue
        if status != "passed":
            problems.append(f"{match.group('command')}：{status}")
    return problems


def render_summary(result: Dict[str, object]) -> str:
    lines = [
        f"## Issue TDD：{result['impl']}",
        "",
        f"- 实现：{result['impl']}",
        f"- 计划：{result['plan']}",
        *( [f"- 计划附件 ID：{result['plan_attachment_id']}"] if result.get("plan_attachment_id") else [] ),
        f"- 分支：{result['branch']}",
        f"- Commit：{result['commit']}",
        f"- 结论：{result['conclusion']}",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue TDD 的计划解析")
    sub = parser.add_subparsers(dest="command", required=True)
    items = sub.add_parser("items", help="解析并列出验收项编号")
    items.add_argument("plan", type=Path)
    items.add_argument("--issue", required=True)
    args = parser.parse_args(argv)

    errors: List[str] = []
    try:
        plan = load_plan(args.plan, args.issue, errors)
        result: Dict[str, object] = plan_json(plan)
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
