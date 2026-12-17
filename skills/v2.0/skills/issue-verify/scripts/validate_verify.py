#!/usr/bin/env python3
"""Issue Verify 的输入检查、验收文件校验和总结评论生成。

用法：
  python3 validate_verify.py items <plan.v<k>.md> <impl.v<n>.md> --issue <issue_no>
  python3 validate_verify.py no-auto-summary <plan.v<k>.md> <impl.v<n>.md> \
      --issue <issue_no> --summary-out <summary.md>
  python3 validate_verify.py check <plan.v<k>.md> <impl.v<n>.md> <verify.v<n>.md> \
      --issue <issue_no> --summary-out <summary.md>

items：检查计划和实现文件，并列出自动验收项。没有自动验收项时返回 fastpath。
no-auto-summary：确认没有自动验收项，生成“无自动验收项”的总结评论。
check：检查输入后，校验验收文件并生成总结评论。

退出码：0 通过；1 校验失败；2 参数或文件错误。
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
VERIFY_NAME_RE = re.compile(r"^verify\.v[1-9]\d*\.md$")
MARKER_RE = re.compile(r"（状态：(?P<status>[A-Za-z]+)）$")
LABEL_RE = re.compile(r"^- (?P<label>[^：]+)：(?P<rest>.*)$")
CHILD_RE = re.compile(r"^  - (?P<text>.+)$")
VERIFY_RE = re.compile(r"^验证：(?P<text>.+)（类型：(?P<type>自动|人工|未知)）$")
PENDING_RE = re.compile(r"（影响：[^；]+；阻塞：(?P<blocking>是|否)）$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
BRANCH_RE = re.compile(r"^(?!refs/)(?!.*\.\.)[A-Za-z0-9._\-]+(?:/[A-Za-z0-9._\-]+)*$")
COMMAND_RE = re.compile(r"`([^`]+)`")
PREP_RE = re.compile(r"^- `(?P<command>[^`]+)`（依据：(?P<basis>.+)）$")
UNCONFIRMED = {"PROPOSED", "UNKNOWN"}
UNCONFIRMED_ALLOWED = {"现有范式"}
KEY_LABELS = ["目标", "预期结果"]
NUMBERED_SUBSECTIONS = ["用户可观察结果", "失败与边界"]

VERIFY_TITLE = "## 验收结果"
VERIFY_SECTIONS = ["环境准备", "未提交改动", "验收项"]
DIRTY_NOTE = "（含未提交改动）"
DIRTY_RE = re.compile(r"^- `[^`]+`$")
VERIFY_HEADER_FIELDS = ["计划", "实现", "Commit", "环境", "版本", "结论"]
VERIFY_TABLE_HEADER = "| 编号 | 验收项 | 预期 | 实际观察 | 命令或请求 | 结果 |"
VERIFY_RESULT_RE = re.compile(r"^(通过|不通过|未执行（.+）)$")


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
    for subsection in ["开发验证"] + NUMBERED_SUBSECTIONS:
        if subsection not in entries:
            errors.append(f"计划 7. 验证与验收缺少小节“{subsection}”")
            continue
        for text, children in entries[subsection]:
            verify = VERIFY_RE.match(children[0]) if len(children) == 1 else None
            if not verify:
                errors.append(
                    f"计划 7. 验证与验收：“{text}”下必须恰好有一行"
                    "“验证：<内容>（类型：自动 / 人工 / 未知）”"
                )
                continue
            if subsection == "开发验证":
                continue
            number += 1
            plan.items.append(
                Item(
                    f"V{number}",
                    subsection,
                    MARKER_RE.sub("", text).strip(),
                    verify.group("text"),
                    verify.group("type"),
                )
            )


def load_plan(path: Path, issue: str, errors: List[str]) -> Plan:
    if not path.is_file():
        raise UsageError(f"找不到计划文件：{path}")
    if not PLAN_NAME_RE.match(path.name):
        errors.append(f"计划文件名必须为 plan.v<n>.md：{path.name}")
    lines = path.read_text(encoding="utf-8").splitlines()
    plan = Plan(name=path.name)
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
        if not statuses or any(status != "CONFIRMED" for status in statuses):
            errors.append(f"输入：“{label}”必须为 CONFIRMED")
    for value in by_label.get("待确认项", []):
        match = PENDING_RE.search(value)
        if match and match.group("blocking") == "是":
            errors.append(f"输入：存在阻塞的待确认项：{value}")
    for label, values in by_label.items():
        if label in KEY_LABELS or label in UNCONFIRMED_ALLOWED:
            continue
        for value in values:
            if status_of(value) in UNCONFIRMED:
                errors.append(f"输入：“{label}”未经用户确认，不能验收：{value}")

    verification = next((body for name, body in sections.items() if name.startswith("7.")), None)
    if verification is None:
        errors.append("计划缺少 7. 验证与验收")
    else:
        for line in verification:
            if line.startswith("- ") and status_of(line) in UNCONFIRMED:
                errors.append(f"输入：验收项未经用户确认，不能验收：{line[2:].strip()}")
        parse_verification(verification, plan, errors)

    return plan


def table_cells(line: str) -> List[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def split_document(lines: List[str], title: str, section_names: List[str],
                   errors: List[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    if not lines or lines[0] != title:
        errors.append(f"文件第一行必须是“{title}”")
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
    if order != section_names:
        errors.append(f"文件小节必须依次为 {section_names}，实际为 {order}")
    return header, sections


def parse_fields(header: List[str], expected: List[str], errors: List[str],
                 description: str) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    names: List[str] = []
    for line in header:
        match = LABEL_RE.match(line)
        if not match:
            errors.append(f"{description}头部无法识别的内容：{line}")
            continue
        names.append(match.group("label"))
        fields[match.group("label")] = match.group("rest").strip()
    if names != expected:
        errors.append(f"{description}头部字段必须依次为 {expected}，实际为 {names}")
    return fields


def check_impl(plan: Plan, impl: Path, issue: str, errors: List[str]) -> Dict[str, str]:
    if not impl.is_file():
        raise UsageError(f"找不到实现文件：{impl}")
    if not IMPL_NAME_RE.match(impl.name):
        errors.append(f"实现文件名必须为 impl.v<n>.md：{impl.name}")
    header, _ = split_document(
        impl.read_text(encoding="utf-8").splitlines(),
        "## 实现结果",
        ["切片", "Agent-run checks", "修改的已有测试"],
        errors,
    )
    fields = parse_fields(
        header, ["计划", "远端", "分支", "起点", "Commit", "结论"], errors, "实现文件"
    )
    if fields.get("计划") != plan.name:
        errors.append(f"实现文件的计划必须是本次使用的 {plan.name}")
    if not fields.get("远端") or "<" in fields.get("远端", ""):
        errors.append("实现文件远端必须写目标仓库地址")
    if not BRANCH_RE.match(fields.get("分支", "")):
        errors.append("实现文件分支必须写分支名")
    if not COMMIT_RE.match(fields.get("起点", "")):
        errors.append("实现文件起点必须是 7 到 40 位小写十六进制")
    if not COMMIT_RE.match(fields.get("Commit", "")):
        errors.append("实现文件 Commit 必须是 7 到 40 位小写十六进制")
    return fields


def check_prep(body: List[str], environment: str, errors: List[str]) -> None:
    if environment == "本地启动":
        if body == ["- 无"] or not body:
            errors.append("本地启动时，环境准备至少需要一条带依据的命令")
            return
        for line in body:
            match = PREP_RE.match(line)
            if not match:
                errors.append(f"环境准备格式必须为“- `<command>`（依据：<文件>）”：{line}")
    elif re.match(r"^https?://", environment):
        if body != ["- 无"]:
            errors.append("访问地址模式的环境准备必须写“- 无”")
    else:
        errors.append("环境必须写“本地启动”或以 http:// 或 https:// 开头的访问地址")


def check_dirty(body: List[str], environment: str, version: str,
                errors: List[str]) -> None:
    clean = body == ["- 无"]
    if environment != "本地启动":
        if not clean:
            errors.append("访问地址模式的未提交改动必须写“- 无”")
        return
    if not body:
        errors.append("未提交改动不能为空，没有改动时写“- 无”")
        return
    if not clean:
        for line in body:
            if not DIRTY_RE.match(line):
                errors.append(f"未提交改动格式必须为“- `<文件路径>`”：{line}")
    if clean and version.endswith(DIRTY_NOTE):
        errors.append(f"没有未提交改动时，版本不能注明“{DIRTY_NOTE}”")
    if not clean and not version.endswith(DIRTY_NOTE):
        errors.append(f"有未提交改动时，版本必须注明“{DIRTY_NOTE}”")


def check_items(plan: Plan, body: List[str], fields: Dict[str, str],
                errors: List[str]) -> Dict[str, object]:
    if len(body) < 3 or body[0] != VERIFY_TABLE_HEADER or body[1] != "| --- | --- | --- | --- | --- | --- |":
        errors.append(
            f"验收项必须是表头为“{VERIFY_TABLE_HEADER}”且至少一行的表格"
        )
        return {"seen": [], "passed": 0, "failed": 0, "not_run": 0}

    automatic = {item.id: item for item in plan.items if item.type == "自动"}
    seen: Set[str] = set()
    passed = failed = not_run = 0
    failures: List[Dict[str, str]] = []
    for row in body[2:]:
        cells = table_cells(row)
        if len(cells) != 6:
            errors.append(f"验收项行必须有 6 列：{row}")
            continue
        item_id, item_text, expected, observed, request, result = cells
        if item_id not in automatic:
            errors.append(f"验收项编号不是计划中的自动项：{item_id}")
        elif item_id in seen:
            errors.append(f"验收项编号重复：{item_id}")
        else:
            seen.add(item_id)
            if item_text != automatic[item_id].text:
                errors.append(f"{item_id} 的验收项必须与计划一致")
        if any(not cell or "<" in cell for cell in cells[1:5]):
            errors.append(f"{item_id} 的验收项、预期、实际观察、命令或请求都要填写")
        if not VERIFY_RESULT_RE.match(result):
            errors.append(f"{item_id} 的结果只能是“通过”“不通过”或“未执行（原因）”：{result}")
        elif result == "通过":
            passed += 1
        elif result == "不通过":
            failed += 1
            failures.append({"id": item_id, "text": item_text, "observed": observed})
        else:
            not_run += 1

    missing = sorted(set(automatic) - seen, key=lambda value: int(value[1:]))
    if missing:
        errors.append(f"自动验收项缺少：{', '.join(missing)}")
    return {
        "seen": sorted(seen, key=lambda value: int(value[1:])),
        "passed": passed,
        "failed": failed,
        "not_run": not_run,
        "failures": failures,
    }


def check_verify(plan: Plan, impl: Path, verify: Path, issue: str,
                 impl_fields: Dict[str, str], errors: List[str]) -> Dict[str, object]:
    if not verify.is_file():
        raise UsageError(f"找不到验收文件：{verify}")
    if not VERIFY_NAME_RE.match(verify.name):
        errors.append(f"验收文件名必须为 verify.v<n>.md：{verify.name}")
    header, sections = split_document(
        verify.read_text(encoding="utf-8").splitlines(),
        VERIFY_TITLE,
        VERIFY_SECTIONS,
        errors,
    )
    fields = parse_fields(header, VERIFY_HEADER_FIELDS, errors, "验收文件")
    if fields.get("计划") != plan.name:
        errors.append(f"验收文件的计划必须是本次使用的 {plan.name}")
    if fields.get("实现") != impl.name:
        errors.append(f"验收文件的实现必须是本次使用的 {impl.name}")
    if fields.get("Commit") != impl_fields.get("Commit"):
        errors.append("验收文件 Commit 必须与实现文件一致")

    environment = fields.get("环境", "")
    version = fields.get("版本", "")
    if re.match(r"^https?://", environment):
        if "部署版本由用户提供，未核对" not in version:
            errors.append("访问地址模式的版本必须注明“部署版本由用户提供，未核对”")
    elif environment == "本地启动":
        commit = impl_fields.get("Commit")
        if version not in (commit, f"{commit}{DIRTY_NOTE}"):
            errors.append(f"本地启动模式的版本必须是实现 Commit，或实现 Commit 加“{DIRTY_NOTE}”")
    check_prep(sections.get("环境准备", []), environment, errors)
    check_dirty(sections.get("未提交改动", []), environment, version, errors)

    counts = check_items(plan, sections.get("验收项", []), fields, errors)
    conclusion = fields.get("结论", "")
    if counts["not_run"]:
        if not re.match(r"^未完成：.+$", conclusion):
            errors.append("存在未执行项时，结论必须为“未完成：<原因>”")
    elif counts["failed"]:
        if conclusion != "不通过":
            errors.append("存在不通过项且没有未执行项时，结论必须为“不通过”")
    elif counts["passed"] == len([item for item in plan.items if item.type == "自动"]):
        if conclusion != "全部通过":
            errors.append("自动验收项全部通过时，结论必须为“全部通过”")
    else:
        errors.append("验收项结果无法对应结论")

    return {
        "verify": verify.name,
        "plan": plan.name,
        "impl": impl.name,
        "commit": fields.get("Commit"),
        "environment": environment,
        "version": version,
        "conclusion": conclusion,
        "items": counts,
    }


def items_json(plan: Plan, impl: Path, impl_fields: Dict[str, str]) -> Dict[str, object]:
    automatic_items = [item.__dict__ for item in plan.items if item.type == "自动"]
    return {
        "plan": plan.name,
        "impl": impl.name,
        "title": plan.title,
        "remote": impl_fields.get("远端"),
        "branch": impl_fields.get("分支"),
        "commit": impl_fields.get("Commit"),
        "items": automatic_items,
        "fastpath": not automatic_items,
        "conclusion": "无自动验收项" if not automatic_items else None,
    }


def render_summary(result: Dict[str, object]) -> str:
    counts = result["items"]
    total = counts["passed"] + counts["failed"] + counts["not_run"]
    rows = [
        f"## Issue Verify：{result['verify']}",
        "",
        f"- 验收：{result['verify']}",
        f"- 计划：{result['plan']}",
        f"- 实现：{result['impl']}",
        f"- Commit：{result['commit']}",
        f"- 环境：{result['environment']}",
        f"- 结论：{result['conclusion']}",
        f"- 验收项：{counts['passed']}/{total} 通过",
        "",
        "### 不通过",
        "",
    ]
    if counts["failed"] == 0:
        rows.append("- 无")
    else:
        for failure in counts["failures"]:
            rows.append(f"- {failure['id']}：{failure['text']}：{failure['observed']}")
    return "\n".join(rows) + "\n"


def render_no_auto_summary(result: Dict[str, object]) -> str:
    return "\n".join(
        [
            "## Issue Verify：无自动验收项",
            "",
            f"- 计划：{result['plan']}",
            f"- 实现：{result['impl']}",
            f"- Commit：{result['commit']}",
            "- 结论：无自动验收项",
            "- 自动验收项：0 项",
            "",
            "本次未执行自动验收。计划中的人工或未知验收项仍需人工处理。",
            "",
        ]
    )


def no_auto_summary(
    plan: Plan,
    impl: Path,
    impl_fields: Dict[str, str],
    summary_out: Path,
    errors: List[str],
) -> Dict[str, object]:
    if any(item.type == "自动" for item in plan.items):
        errors.append("计划存在自动验收项，不能使用 no-auto-summary")
        return {}
    result: Dict[str, object] = {
        "plan": plan.name,
        "impl": impl.name,
        "commit": impl_fields.get("Commit"),
        "fastpath": True,
        "conclusion": "无自动验收项",
        "automatic_items": 0,
        "summary": str(summary_out),
    }
    summary_out.write_text(render_no_auto_summary(result), encoding="utf-8")
    return result


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Verify 的输入检查、验收文件校验和总结评论生成")
    sub = parser.add_subparsers(dest="command", required=True)
    items = sub.add_parser("items", help="检查输入并列出自动验收项")
    items.add_argument("plan", type=Path)
    items.add_argument("impl", type=Path)
    items.add_argument("--issue", required=True)
    no_auto = sub.add_parser("no-auto-summary", help="生成无自动验收项的总结评论")
    no_auto.add_argument("plan", type=Path)
    no_auto.add_argument("impl", type=Path)
    no_auto.add_argument("--issue", required=True)
    no_auto.add_argument("--summary-out", type=Path, required=True)
    check = sub.add_parser("check", help="校验验收文件并生成总结评论")
    check.add_argument("plan", type=Path)
    check.add_argument("impl", type=Path)
    check.add_argument("verify", type=Path)
    check.add_argument("--issue", required=True)
    check.add_argument("--summary-out", type=Path, required=True)
    args = parser.parse_args(argv)

    errors: List[str] = []
    try:
        plan = load_plan(args.plan, args.issue, errors)
        impl_fields: Dict[str, str] = {}
        impl_path = args.impl
        if not errors:
            impl_fields = check_impl(plan, impl_path, args.issue, errors)
        if args.command == "items":
            result: Dict[str, object] = items_json(plan, impl_path, impl_fields)
        elif args.command == "no-auto-summary":
            result = no_auto_summary(
                plan, impl_path, impl_fields, args.summary_out, errors
            )
        else:
            result = {}
            if not errors:
                result = check_verify(plan, impl_path, args.verify, args.issue, impl_fields, errors)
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
