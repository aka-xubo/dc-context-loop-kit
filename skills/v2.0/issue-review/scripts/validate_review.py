#!/usr/bin/env python3
"""Issue Review 的准入检查、审查文件校验和总结评论生成。

用法：
  python3 validate_review.py items <impl.v<n>.md> [--plan <plan.v<k>.md>] --issue <issue_no>
  python3 validate_review.py check <impl.v<n>.md> <review.v<n>.md> [--plan <plan.v<k>.md>] \
      --issue <issue_no> --summary-out <summary.md>

items：检查实现文件能否进入审查，输出审查目标和计划中可引用的标签与验收项编号。
计划不可用时只跳过计划方向，不影响准入。
check：先做同样的准入检查，再校验审查文件并生成总结评论。

退出码：0 通过；1 校验失败；2 参数或文件错误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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

REVIEW_NAME_RE = re.compile(r"^review\.v[1-9]\d*\.md$")
REVIEW_TITLE = "## 审查结果"
REVIEW_HEADER_FIELDS = ["计划", "实现", "分支", "Commit", "基准", "结论"]
REVIEW_SECTIONS = ["规范来源", "计划", "缺陷", "规范"]
PLAN_HEADER = "| 编号 | 级别 | 类型 | 位置 | 计划依据 | 问题 | 修复建议 |"
DEFECT_HEADER = "| 编号 | 级别 | 位置 | 触发场景 | 影响 | 修复建议 |"
STANDARD_HEADER = "| 编号 | 级别 | 类型 | 位置 | 依据 | 问题 | 修复建议 |"
BASELINE_RE = re.compile(
    r"^(?P<remote>[^/\s]+)/(?P<ref>\S+)（[0-9a-f]{7,40}；来源：(项目仓库资源|远端默认分支)）$"
)
NO_PLAN_RE = re.compile(r"^无计划可对照：.+$")
SOURCE_RE = re.compile(r"^- `(?P<path>[^`]+)`$")
NO_SOURCE = "- 无（使用代码异味基线）"
LEVELS = ["P0", "P1", "P2", "P3"]
BLOCKING_LEVELS = {"P0", "P1"}
SMELL = "代码异味"
SEPARATOR_CELL_RE = re.compile(r"^:?-+:?$")


@dataclass
class Axis:
    """一个审查方向的表格规则。text_column 是总结评论中引用的列。"""

    prefix: str
    section: str
    name: str
    header: str
    types: Optional[List[str]]
    text_column: str


AXES = [
    Axis("R", "计划", "计划", PLAN_HEADER, ["漏实现", "错实现", "超出范围"], "问题"),
    Axis("D", "缺陷", "缺陷", DEFECT_HEADER, None, "触发场景"),
    Axis("G", "规范", "规范", STANDARD_HEADER, ["违反规范", SMELL], "问题"),
]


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
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        return PlanInfo(None, "计划文件无法读取：不是 UTF-8 编码")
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


def table_cells(line: str) -> List[str]:
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def split_review(lines: List[str], errors: List[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    if not lines or lines[0] != REVIEW_TITLE:
        errors.append(f"审查文件第一行必须是“{REVIEW_TITLE}”")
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
    if order != REVIEW_SECTIONS:
        errors.append(f"文件小节必须依次为 {REVIEW_SECTIONS}，实际为 {order}")
    return header, sections


def parse_header(header: List[str], errors: List[str]) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    names: List[str] = []
    for line in header:
        match = LABEL_RE.match(line)
        if not match:
            errors.append(f"审查文件头部无法识别的内容：{line}")
            continue
        names.append(match.group("label"))
        fields[match.group("label")] = match.group("rest").strip()
    if names != REVIEW_HEADER_FIELDS:
        errors.append(f"审查文件头部字段必须依次为 {REVIEW_HEADER_FIELDS}，实际为 {names}")
    return fields


def check_sources(body: List[str], errors: List[str]) -> None:
    if body == [NO_SOURCE]:
        return
    if not body or any(not SOURCE_RE.match(line) for line in body):
        errors.append(f"规范来源每行必须是“- `<规范文件路径>`”，没有规范文件时写“{NO_SOURCE}”")
        return
    for line in body:
        path = SOURCE_RE.match(line).group("path")
        if PLACEHOLDER_RE.match(path):
            errors.append(f"规范来源未填写：{path}")


def check_table(axis: Axis, body: List[str], plan: PlanInfo,
                errors: List[str]) -> List[Dict[str, str]]:
    if body == ["- 无"]:
        return []
    columns = table_cells(axis.header)
    if len(body) < 2:
        errors.append(f"{axis.section}小节必须写“- 无”，或是表头为“{axis.header}”且至少一行的表格")
        return []
    header = table_cells(body[0])
    if header != columns:
        actual = "、".join(header) if header else "空"
        errors.append(f"{axis.section}小节表头必须为 {'、'.join(columns)}，实际为 {actual}")
        return []
    separator = table_cells(body[1])
    if len(separator) != len(columns):
        errors.append(
            f"{axis.section}小节表头下一行必须是 {len(columns)} 列的分隔行，实际为 {len(separator)} 列"
        )
        return []
    if any(not SEPARATOR_CELL_RE.fullmatch(cell) for cell in separator):
        errors.append(f"{axis.section}小节表头下一行必须是 {len(columns)} 列的分隔行")
        return []
    refs = set(plan.labels) | {item.id for item in plan.items}
    rows: List[Dict[str, str]] = []
    for index, line in enumerate(body[2:], start=1):
        cells = table_cells(line)
        if len(cells) != len(columns):
            errors.append(f"{axis.section}小节的行必须有 {len(columns)} 列：{line}")
            continue
        row = dict(zip(columns, cells))
        finding = row["编号"]
        if finding != f"{axis.prefix}{index}":
            errors.append(f"{axis.name}编号必须从 {axis.prefix}1 连续递增：{finding}")
        for column, value in row.items():
            if not value or PLACEHOLDER_RE.match(value):
                errors.append(f"{finding} 的“{column}”未填写")
        if row["级别"] not in LEVELS:
            errors.append(f"{finding} 的级别只能是 P0、P1、P2、P3：{row['级别']}")
        if axis.types is not None and row["类型"] not in axis.types:
            errors.append(f"{axis.section}小节类型只能是 {'、'.join(axis.types)}：{finding} 为 {row['类型']}")
        if axis.prefix == "G" and row["类型"] == SMELL and row["级别"] in BLOCKING_LEVELS:
            errors.append(f"代码异味的级别不能高于 P2：{finding}")
        if axis.prefix == "R":
            label = row["计划依据"].split("：", 1)[0]
            if "：" not in row["计划依据"] or label not in refs:
                errors.append(f"计划依据引用的标签在计划中不存在：{label}")
        rows.append(row)
    return rows


def check_review(impl: Path, review: Path, impl_fields: Dict[str, str], plan: PlanInfo,
                 errors: List[str]) -> Dict[str, object]:
    if not review.is_file():
        raise UsageError(f"找不到审查文件：{review}")
    if not REVIEW_NAME_RE.match(review.name):
        errors.append(f"审查文件名必须为 review.v<n>.md：{review.name}")
    header, sections = split_review(review.read_text(encoding="utf-8").splitlines(), errors)
    fields = parse_header(header, errors)

    plan_field = fields.get("计划", "")
    if plan.name is not None:
        if plan_field != plan.name:
            errors.append(f"审查文件的计划必须是本次使用的 {plan.name}")
    elif not NO_PLAN_RE.match(plan_field):
        errors.append("计划不可用时，审查文件的计划必须写“无计划可对照：<原因>”")
    if fields.get("实现") != impl.name:
        errors.append(f"审查文件的实现必须是 {impl.name}")
    if fields.get("分支") != impl_fields.get("分支"):
        errors.append("审查文件的分支必须与实现文件一致")
    if fields.get("Commit") != impl_fields.get("Commit"):
        errors.append("审查文件的 Commit 必须与实现文件一致")
    baseline = BASELINE_RE.match(fields.get("基准", ""))
    if not baseline:
        errors.append("基准格式必须为“<remote>/<base-ref>（<merge-base sha>；来源：项目仓库资源 / 远端默认分支）”")
    elif any(PLACEHOLDER_RE.match(part) for part in (baseline.group("remote"), baseline.group("ref"))):
        errors.append(f"基准未填写：{baseline.group('remote')}/{baseline.group('ref')}")

    check_sources(sections.get("规范来源", []), errors)
    findings: Dict[str, List[Dict[str, str]]] = {}
    for axis in AXES:
        body = sections.get(axis.section, [])
        if axis.prefix == "R" and plan.name is None:
            if len(body) != 1 or not NO_PLAN_RE.match(body[0][2:] if body[0].startswith("- ") else ""):
                errors.append("没有计划时，计划小节只能是“- 无计划可对照：<原因>”")
            findings["R"] = []
            continue
        findings[axis.prefix] = check_table(axis, body, plan, errors)

    blocking = [row for axis in AXES for row in findings[axis.prefix] if row["级别"] in BLOCKING_LEVELS]
    conclusion = fields.get("结论", "")
    if blocking and conclusion != "有阻塞问题":
        errors.append("存在 P0 或 P1 时，结论必须为“有阻塞问题”")
    if not blocking and conclusion != "无阻塞问题":
        errors.append("不存在 P0 或 P1 时，结论必须为“无阻塞问题”")

    return {
        "review": review.name,
        "plan": plan_field,
        "impl": impl.name,
        "branch": fields.get("分支"),
        "commit": fields.get("Commit"),
        "conclusion": conclusion,
        "counts": {prefix: len(rows) for prefix, rows in findings.items()},
        "blocking": [row["编号"] for row in blocking],
        "findings": findings,
    }


def most_severe(rows: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    if not rows:
        return None
    return min(rows, key=lambda row: (LEVELS.index(row["级别"]), int(row["编号"][1:])))


def render_summary(result: Dict[str, object]) -> str:
    findings = result["findings"]
    lines = [
        f"## Issue Review：{result['review']}",
        "",
        f"- 审查：{result['review']}",
        f"- 计划：{result['plan']}",
        f"- 实现：{result['impl']}",
        f"- 分支：{result['branch']}",
        f"- Commit：{result['commit']}",
        f"- 结论：{result['conclusion']}",
    ]
    for axis in AXES:
        rows = findings[axis.prefix]
        if axis.prefix == "R" and NO_PLAN_RE.match(str(result["plan"])):
            lines.append(f"- {axis.name}方向：未审查（{result['plan']}）")
            continue
        top = most_severe(rows)
        worst = f"{top['编号']}（{top['级别']}）：{top[axis.text_column]}" if top else "无"
        lines.append(f"- {axis.name}方向：{len(rows)} 项，最严重：{worst}")
    lines += ["", "### 阻塞问题", ""]
    blocking = [
        f"- {row['编号']}（{row['级别']}）：{row['位置']}：{row[axis.text_column]}"
        for axis in AXES
        for row in findings[axis.prefix]
        if row["级别"] in BLOCKING_LEVELS
    ]
    lines += blocking or ["- 无"]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Review 的准入检查、审查文件校验和总结评论生成")
    sub = parser.add_subparsers(dest="command", required=True)
    items = sub.add_parser("items", help="准入检查并输出审查目标和计划引用")
    items.add_argument("impl", type=Path)
    items.add_argument("--plan", type=Path)
    items.add_argument("--issue", required=True)
    check = sub.add_parser("check", help="校验审查文件并生成总结评论")
    check.add_argument("impl", type=Path)
    check.add_argument("review", type=Path)
    check.add_argument("--plan", type=Path)
    check.add_argument("--issue", required=True)
    check.add_argument("--summary-out", type=Path, required=True)
    args = parser.parse_args(argv)

    errors: List[str] = []
    try:
        fields = load_impl(args.impl, errors)
        plan = load_plan(args.plan, fields.get("计划", ""), args.issue)
        if args.command == "items":
            result: Dict[str, object] = admission_json(args.impl, fields, plan)
        else:
            result = {}
            if not errors:
                result = check_review(args.impl, args.review, fields, plan, errors)
            if not errors:
                args.summary_out.write_text(render_summary(result), encoding="utf-8")
                result.pop("findings")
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
