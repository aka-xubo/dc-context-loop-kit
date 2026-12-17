#!/usr/bin/env python3
"""Issue TDD 的计划准入检查、实现文件校验和总结评论生成。

用法：
  python3 validate_report.py items <plan.v<k>.md> --issue <issue_no>
  python3 validate_report.py check <plan.v<k>.md> <impl.v<n>.md> --issue <issue_no> --summary-out <summary.md>

items：检查计划能否进入实现，通过时在标准输出打印验收项编号和开发验证的 JSON。
check：先做同样的准入检查，再按计划校验实现文件；通过时生成总结评论，并打印校验结果的 JSON。

退出码：0 通过；1 校验失败，全部错误写到标准错误；2 参数或文件错误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

PLAN_NAME_RE = re.compile(r"^plan\.v[1-9]\d*\.md$")
IMPL_NAME_RE = re.compile(r"^impl\.v[1-9]\d*\.md$")
MARKER_RE = re.compile(r"（状态：(?P<status>[A-Za-z]+)）$")
LABEL_RE = re.compile(r"^- (?P<label>[^：]+)：(?P<rest>.*)$")
CHILD_RE = re.compile(r"^  - (?P<text>.+)$")
VERIFY_RE = re.compile(r"^验证：(?P<text>.+)（类型：(?P<type>自动|人工|未知)）$")
PENDING_RE = re.compile(r"（影响：[^；]+；阻塞：(?P<blocking>是|否)）$")
COMMAND_RE = re.compile(r"`([^`]+)`")

UNCONFIRMED = {"PROPOSED", "UNKNOWN"}
UNCONFIRMED_ALLOWED = {"现有范式"}
KEY_LABELS = ["目标", "预期结果"]
NUMBERED_SUBSECTIONS = ["用户可观察结果", "失败与边界"]

REPORT_TITLE = "## 实现结果"
REPORT_SECTIONS = ["切片", "Agent-run checks", "修改的已有测试"]
HEADER_FIELDS = ["计划", "远端", "分支", "起点", "Commit", "结论"]
SLICE_HEADER = "| 编号 | 行为 | 关联验收项 | seam | 测试 | 漏测 | 红 | 绿 |"
ITEM_ID_RE = re.compile(r"^V[1-9]\d*$")
REVIEW_LINK_RE = re.compile(r"^review\.v[1-9]\d*\.md:[RDG][1-9]\d*$")
SATISFIED_RE = re.compile(r"^已满足（.+）$")
CHECK_RE = re.compile(r"^- `(?P<command>[^`]+)`：(?P<status>.+)$")
CHECK_STATUS_RE = re.compile(r"^(passed|failed|not run（.+）)$")
CHANGED_TEST_RE = re.compile(r"^- `(?P<test>[^`]+)`：(?P<old>.+) → (?P<new>.+)（依据：(?P<basis>[^）]+)）$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
BRANCH_RE = re.compile(r"^(?!refs/)(?!.*\.\.)[A-Za-z0-9._\-]+(?:/[A-Za-z0-9._\-]+)*$")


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
    confirmed_labels: Set[str] = field(default_factory=set)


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


def label_values(lines: List[str]) -> List[Tuple[str, str]]:
    """返回 (标签, 值) 列表；多值标签的子项归到所属标签下。"""
    values: List[Tuple[str, str]] = []
    current: Optional[str] = None
    for line in lines:
        label = LABEL_RE.match(line)
        if label:
            current = label.group("label")
            if label.group("rest").strip():
                values.append((current, label.group("rest").strip()))
            continue
        child = CHILD_RE.match(line)
        if child and current is not None:
            values.append((current, child.group("text").strip()))
    return values


def status_of(text: str) -> Optional[str]:
    match = MARKER_RE.search(text)
    return match.group("status") if match else None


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
    number = 0
    for sub in ["开发验证"] + NUMBERED_SUBSECTIONS:
        if sub not in entries:
            errors.append(f"计划 7. 验证与验收缺少小节“{sub}”")
            continue
        for text, children in entries[sub]:
            verify = VERIFY_RE.match(children[0]) if len(children) == 1 else None
            if not verify:
                errors.append(f"计划 7. 验证与验收：“{text}”下必须恰好有一行“验证：<内容>（类型：自动 / 人工 / 未知）”")
                continue
            if sub == "开发验证":
                command = COMMAND_RE.search(verify.group("text"))
                plan.dev_checks.append({
                    "text": text,
                    "verify": verify.group("text"),
                    "type": verify.group("type"),
                    "command": command.group(1) if command and verify.group("type") == "自动" else None,
                })
                continue
            number += 1
            plan.items.append(Item(f"V{number}", sub, MARKER_RE.sub("", text).strip(),
                                   verify.group("text"), verify.group("type")))
    if not plan.items:
        errors.append("计划 7. 验证与验收没有可编号的验收项")


def load_plan(path: Path, issue: str, errors: List[str]) -> Plan:
    if not path.is_file():
        raise UsageError(f"找不到计划文件：{path}")
    if not PLAN_NAME_RE.match(path.name):
        errors.append(f"计划文件名必须为 plan.v<n>.md：{path.name}")
    plan = Plan(name=path.name)
    lines = path.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("# ") and lines[0][2:].strip():
        plan.title = lines[0][2:].strip()
    else:
        errors.append("计划第一行必须是标题“# <动作> <对象>”")
    if len(lines) < 3 or lines[2] != f"> Issue：{issue}":
        errors.append(f"计划第三行必须是“> Issue：{issue}”，计划与 Issue 不一致")

    sections = split_sections(lines)
    by_label: Dict[str, List[str]] = {}
    for name, body in sections.items():
        if name.startswith("7."):
            continue
        for label, value in label_values(body):
            by_label.setdefault(label, []).append(value)
            if status_of(value) == "CONFIRMED":
                plan.confirmed_labels.add(label)

    for label in KEY_LABELS:
        statuses = [status_of(v) for v in by_label.get(label, [])]
        if not statuses or any(s != "CONFIRMED" for s in statuses):
            errors.append(f"准入：“{label}”必须为 CONFIRMED")
    for value in by_label.get("待确认项", []):
        match = PENDING_RE.search(value)
        if match and match.group("blocking") == "是":
            errors.append(f"准入：存在阻塞的待确认项：{value}")
    for label, values in by_label.items():
        if label in KEY_LABELS or label in UNCONFIRMED_ALLOWED:
            continue
        for value in values:
            if status_of(value) in UNCONFIRMED:
                errors.append(f"准入：“{label}”未经用户确认，不能实现：{value}")

    verification = next((body for name, body in sections.items() if name.startswith("7.")), None)
    if verification is None:
        errors.append("计划缺少 7. 验证与验收")
    else:
        for line in verification:
            if line.startswith("- ") and status_of(line) in UNCONFIRMED:
                errors.append(f"准入：验收项未经用户确认，不能实现：{line[2:].strip()}")
        parse_verification(verification, plan, errors)
    return plan


def plan_json(plan: Plan) -> Dict[str, object]:
    return {
        "plan": plan.name,
        "title": plan.title,
        "items": [item.__dict__ for item in plan.items],
        "dev_checks": plan.dev_checks,
    }


def table_cells(line: str) -> List[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def split_report(lines: List[str], errors: List[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    if not lines or lines[0] != REPORT_TITLE:
        errors.append(f"实现文件第一行必须是“{REPORT_TITLE}”")
    header: List[str] = []
    sections: Dict[str, List[str]] = {}
    order: List[str] = []
    current: Optional[str] = None
    for line in lines[1:]:
        if line.startswith("### "):
            current = line[4:].strip()
            order.append(current)
            sections[current] = []
        elif not line.strip():
            continue
        elif current is None:
            header.append(line)
        else:
            sections[current].append(line)
    if order != REPORT_SECTIONS:
        errors.append(f"实现文件小节必须依次为 {REPORT_SECTIONS}，实际为 {order}")
    return header, sections


def check_header(header: List[str], plan: Plan, issue: str, errors: List[str]) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    names: List[str] = []
    for line in header:
        match = LABEL_RE.match(line)
        if not match:
            errors.append(f"实现文件头部无法识别的内容：{line}")
            continue
        names.append(match.group("label"))
        fields[match.group("label")] = match.group("rest").strip()
    if names != HEADER_FIELDS:
        errors.append(f"实现文件头部字段必须依次为 {HEADER_FIELDS}，实际为 {names}")
    if fields.get("计划", plan.name) != plan.name:
        errors.append(f"计划必须是本次使用的 {plan.name}，实际为 {fields['计划']}")
    remote = fields.get("远端", "")
    if not remote or "<" in remote:
        errors.append("远端必须写目标仓库的远端地址")
    branch = fields.get("分支")
    if branch is not None and not BRANCH_RE.match(branch):
        errors.append(f"分支必须写当前分支名，实际为 {branch}")
    if fields.get("起点") is not None and not COMMIT_RE.match(fields["起点"]):
        errors.append(f"起点必须是 7 到 40 位小写十六进制，实际为 {fields['起点']}")
    if fields.get("Commit") is not None and not COMMIT_RE.match(fields["Commit"]):
        errors.append(f"Commit 必须是 7 到 40 位小写十六进制，实际为 {fields['Commit']}")
    conclusion = fields.get("结论")
    if conclusion is not None and conclusion != "全部通过" and not re.match(r"^未完成：.+$", conclusion):
        errors.append(f"结论只能是“全部通过”或“未完成：<原因>”，实际为 {conclusion}")
    return fields


def is_none(body: List[str]) -> bool:
    return body == ["- 无"]


def check_slices(body: List[str], plan: Plan, errors: List[str]) -> Tuple[Set[str], int, int]:
    """返回切片关联的 V 编号、切片总数和绿为 passed 的切片数。"""
    seen: Set[str] = set()
    total = passed = 0
    if is_none(body):
        return seen, total, passed
    if len(body) < 3 or body[0] != SLICE_HEADER or not re.match(r"^\|( --- \|){8}$", body[1]):
        errors.append(f"切片必须是表头为“{SLICE_HEADER}”且至少一行的表格，没有切片时写“- 无”")
        return seen, total, passed
    items = {item.id: item for item in plan.items}
    for row in body[2:]:
        cells = table_cells(row)
        if len(cells) != 8:
            errors.append(f"切片行必须有 8 列：{row}")
            continue
        slice_id, _, item_id, _, _, _, red, green = cells
        total += 1
        if any(not cell or "<" in cell for cell in cells[:6]):
            errors.append(f"切片的编号、行为、关联验收项、seam、测试、漏测都要填写：{row}")
        if slice_id != f"S{total}":
            errors.append(f"切片编号必须从 S1 连续递增，第 {total} 个切片应为 S{total}：{slice_id}")
        if item_id == "无" or REVIEW_LINK_RE.match(item_id):
            pass
        elif not ITEM_ID_RE.match(item_id):
            errors.append(f"关联验收项必须是 V<k>、review.v<n>.md:<R|D|G><k> 或“无”：{item_id}")
        elif item_id not in items:
            errors.append(f"关联验收项在计划中不存在：{item_id}")
        else:
            seen.add(item_id)
        if red != "failed" and not SATISFIED_RE.match(red):
            errors.append(f"{slice_id} 的红只能是 failed 或“已满足（原因）”：{red}")
        if green == "passed":
            passed += 1
        elif green != "failed":
            errors.append(f"{slice_id} 的绿只能是 passed 或 failed：{green}")
    return seen, total, passed


def check_checks(body: List[str], plan: Plan, errors: List[str]) -> Tuple[bool, bool]:
    """返回是否存在 failed 或 not run 的检查。"""
    failed = False
    not_run = False
    commands: Set[str] = set()
    if not body:
        errors.append("Agent-run checks 至少需要一项")
    for line in body:
        match = CHECK_RE.match(line)
        if not match:
            errors.append(f"检查格式必须为“- `<command>`：<状态>”：{line}")
            continue
        status = match.group("status").strip()
        if not CHECK_STATUS_RE.match(status):
            errors.append(f"检查状态只能是 passed、failed 或“not run（原因）”：{line}")
        failed = failed or status == "failed"
        not_run = not_run or status.startswith("not run（")
        commands.add(match.group("command"))
    for check in plan.dev_checks:
        if check["command"] and check["command"] not in commands:
            errors.append(f"开发验证的命令没有出现在 Agent-run checks 中：{check['command']}")
    return failed, not_run


def check_changed_tests(body: List[str], plan: Plan, errors: List[str]) -> None:
    if is_none(body):
        return
    if not body:
        errors.append("修改的已有测试没有内容时写“- 无”")
    items = {item.id for item in plan.items}
    for line in body:
        match = CHANGED_TEST_RE.match(line)
        if not match:
            errors.append(f"修改的已有测试的格式必须为“- `<测试位置>`：<原断言> → <新断言>（依据：<V<k> 或计划标签>）”，没有时写“- 无”：{line}")
            continue
        basis = match.group("basis")
        if basis.startswith("V") and basis[1:].isdigit():
            if basis not in items:
                errors.append(f"修改已有测试的依据在计划中不存在：{basis}")
        elif basis not in plan.confirmed_labels:
            errors.append(f"修改已有测试的依据必须是计划中的 V<k>，或有 CONFIRMED 值的标签：{basis}")


def check_report(plan: Plan, report: Path, issue: str, errors: List[str]) -> Dict[str, object]:
    if not report.is_file():
        raise UsageError(f"找不到实现文件：{report}")
    if not IMPL_NAME_RE.match(report.name):
        errors.append(f"实现文件名必须为 impl.v<n>.md：{report.name}")
    header, sections = split_report(report.read_text(encoding="utf-8").splitlines(), errors)
    fields = check_header(header, plan, issue, errors)
    sliced, total, passed = check_slices(sections.get("切片", []), plan, errors)
    check_failed, check_not_run = check_checks(sections.get("Agent-run checks", []), plan, errors)
    green_failed = passed < total
    check_changed_tests(sections.get("修改的已有测试", []), plan, errors)

    if fields.get("结论") == "全部通过" and (green_failed or check_failed or check_not_run):
        errors.append("结论为“全部通过”时，不能有绿为 failed 的切片、failed 的检查或 not run 的检查")
    return {
        "impl": report.name,
        "plan": plan.name,
        "branch": fields.get("分支"),
        "base": fields.get("起点"),
        "commit": fields.get("Commit"),
        "conclusion": fields.get("结论"),
        "slices": {"passed": passed, "total": total},
        "sliced": sorted(sliced, key=lambda s: int(s[1:])),
    }


def render_summary(result: Dict[str, object]) -> str:
    slices = result["slices"]
    lines = [
        f"## Issue TDD：{result['impl']}",
        "",
        f"- 实现：{result['impl']}",
        f"- 计划：{result['plan']}",
        f"- 分支：{result['branch']}",
        f"- 起点：{result['base']}",
        f"- Commit：{result['commit']}",
        f"- 结论：{result['conclusion']}",
        f"- 切片：{slices['passed']}/{slices['total']} 通过",
    ]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue TDD 的计划准入检查、实现文件校验和总结评论生成")
    sub = parser.add_subparsers(dest="command", required=True)
    items = sub.add_parser("items", help="准入检查并列出验收项编号")
    items.add_argument("plan", type=Path)
    items.add_argument("--issue", required=True)
    check = sub.add_parser("check", help="校验实现文件并生成总结评论")
    check.add_argument("plan", type=Path)
    check.add_argument("impl", type=Path)
    check.add_argument("--issue", required=True)
    check.add_argument("--summary-out", type=Path, required=True)
    args = parser.parse_args(argv)

    errors: List[str] = []
    try:
        plan = load_plan(args.plan, args.issue, errors)
        result: Dict[str, object] = plan_json(plan)
        if args.command == "check" and not errors:
            result = check_report(plan, args.impl, args.issue, errors)
            if not errors:
                args.summary_out.write_text(render_summary(result), encoding="utf-8")
                result["summary"] = str(args.summary_out)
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
