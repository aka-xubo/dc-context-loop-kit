#!/usr/bin/env python3
"""校验 Issue Plan 计划文件，计算三项评分并生成总结评论。

用法：
  python3 validate_plan.py <plan.v<n>.md> --requirements <plan-requirements.md> \
    --issue <issue_no> --complexity <1-3> --complexity-basis "<理由>" \
    --summary-out <summary.md>

  修订已有计划时，每处改动加一个 --revision：
    --revision "<改动>（依据：<评论 ID>）" [--revision ...]

  目标或预期结果未确认、不写计划时：
  python3 validate_plan.py --no-plan --issue <issue_no> \
    --pending "<问题>（影响：<标签>；阻塞：<是 或 否>）" [--pending ...] \
    --summary-out <summary.md>

校验通过时写出总结评论，并在标准输出打印三项评分的 JSON，退出码 0。
校验失败时在标准错误输出全部错误，不写总结评论，退出码 1。
参数或文件错误时退出码 2。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REVISION_RE = re.compile(r"^.+（依据：[^）]+）$")
DESCRIPTION_LINE = "> 说明：本计划根据 Issue 上下文、代码库调研和用户确认整理，供实现阶段使用。"

SECTIONS: List[Tuple[str, Optional[List[str]]]] = [
    ("1. 需求定义", ["目标", "用户问题", "目标角色", "预期结果"]),
    ("2. 当前现状", ["当前入口", "当前数据流", "相关模块", "现有范式", "现有验证方式", "当前限制"]),
    ("3. 范围", ["包含", "不包含"]),
    ("4. 约束与兼容性", ["API 与事件", "数据与旧数据", "权限与范围", "平台与依赖", "安全与性能", "旧客户端"]),
    ("5. 推荐方案", ["方案概述", "关键决策", "成功路径", "失败路径", "边界情况", "流程说明"]),
    ("6. 文件与模块影响", None),
    ("7. 验证与验收", None),
    ("8. 风险、回滚与待确认项", ["风险与保护措施", "回滚方式", "待确认项"]),
]
VERIFICATION_SUBSECTIONS = ["开发验证", "用户可观察结果", "失败与边界"]
SCORED_SUBSECTIONS = ["用户可观察结果", "失败与边界"]
FILE_TABLE_HEADER = "| 文件或模块 | 操作 | 责任 |"
FILE_OPERATIONS = {"新增", "修改", "删除"}
CLARITY_KEY_LABELS = ["目标", "预期结果"]
STATUSES = {"CONFIRMED", "PROPOSED", "UNKNOWN"}
UNCONFIRMED = {"PROPOSED", "UNKNOWN"}
VERIFY_TYPES = {"自动", "人工", "未知"}

MARKER_RE = re.compile(r"^(?P<text>.*?)（状态：(?P<status>[A-Za-z]+)）$")
VERIFY_RE = re.compile(r"^验证：(?P<text>.+)（类型：(?P<type>[^）]+)）$")
PENDING_RE = re.compile(r"^(?P<question>.+)（影响：(?P<labels>[^；]+)；阻塞：(?P<blocking>[^）]+)）$")
LABEL_RE = re.compile(r"^- (?P<label>[^：]+)：(?P<rest>.*)$")
CHILD_RE = re.compile(r"^  - (?P<text>.+)$")
PLAN_NAME_RE = re.compile(r"^plan\.v(?P<version>[1-9]\d*)\.md$")


class UsageError(Exception):
    pass


@dataclass
class Requirement:
    label: str
    chapter: str
    blocking: bool
    marker_required: bool


@dataclass
class Value:
    text: str
    status: Optional[str] = None


@dataclass
class Plan:
    title: str = ""
    labels: Dict[str, List[Value]] = field(default_factory=dict)
    verifications: Dict[str, List[Tuple[str, str]]] = field(default_factory=dict)
    pending: List[str] = field(default_factory=list)


def load_requirements(path: Path) -> List[Requirement]:
    header = "| 标签 | 章节 | 获取方式 | 阻塞 | 状态标记 |"
    lines = path.read_text(encoding="utf-8").splitlines()
    try:
        start = lines.index(header)
    except ValueError as exc:
        raise UsageError(f"{path}: 找不到需求清单表头 {header}") from exc
    known = {name: labels for name, labels in SECTIONS}
    requirements = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 5:
            raise UsageError(f"{path}: 需求清单行列数不是 5：{line}")
        label, chapter, _, blocking, marker = cells
        if chapter == "7. 验证与验收":
            valid = label in SCORED_SUBSECTIONS
        else:
            valid = label in (known.get(chapter) or [])
        if not valid:
            raise UsageError(f"{path}: 标签“{label}”不在骨架章节“{chapter}”中")
        requirements.append(Requirement(label, chapter, blocking == "是", marker == "必需"))
    if not requirements:
        raise UsageError(f"{path}: 需求清单为空")
    return requirements


def parse_marker(text: str) -> Value:
    match = MARKER_RE.match(text)
    if not match:
        return Value(text=text.strip())
    return Value(text=match.group("text").strip(), status=match.group("status"))


def split_sections(lines: List[str], errors: List[str]) -> Dict[str, List[str]]:
    sections: Dict[str, List[str]] = {}
    order: List[str] = []
    current: Optional[str] = None
    in_fence = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            current = line[3:].strip()
            order.append(current)
            sections[current] = []
            continue
        if current is not None:
            sections[current].append(line)
    expected = [name for name, _ in SECTIONS]
    if order != expected:
        errors.append(f"章节必须依次为 {expected}，实际为 {order}")
    return sections


def check_fences(name: str, body: List[str], errors: List[str]) -> None:
    fence_lines = [i for i, line in enumerate(body) if line.lstrip().startswith("```")]
    if not fence_lines:
        return
    if name != "5. 推荐方案":
        errors.append(f"{name}：图示只能出现在 5. 推荐方案的“流程说明”中")
        return
    start = next((i for i, line in enumerate(body) if line.startswith("- 流程说明：")), None)
    if start is None or any(i < start for i in fence_lines):
        errors.append("5. 推荐方案：图示只能出现在“流程说明”中")


def parse_labels(name: str, expected: List[str], body: List[str], plan: Plan, errors: List[str]) -> None:
    found: List[str] = []
    current: Optional[str] = None
    in_fence = False
    for line in body:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line.strip():
            continue
        label_match = LABEL_RE.match(line)
        if label_match:
            current = label_match.group("label")
            found.append(current)
            rest = label_match.group("rest").strip()
            plan.labels[current] = [parse_marker(rest)] if rest else []
            continue
        child_match = CHILD_RE.match(line)
        if child_match and current is not None and current not in ("流程说明",):
            plan.labels[current].append(parse_marker(child_match.group("text").strip()))
            continue
        if current == "流程说明" and line.startswith("  "):
            continue
        errors.append(f"{name}：无法识别的内容“{line.strip()}”")
    if found != expected:
        errors.append(f"{name}：标签必须依次为 {expected}，实际为 {found}")
    for label in expected:
        if label in found and not plan.labels.get(label) and label != "流程说明":
            errors.append(f"{name}：“{label}”没有值")


def is_unknown_line(body: List[str]) -> bool:
    content = [line.strip() for line in body if line.strip()]
    return len(content) == 1 and content[0].startswith("未知：")


def check_file_table(body: List[str], errors: List[str]) -> None:
    if is_unknown_line(body):
        return
    content = [line.strip() for line in body if line.strip()]
    if len(content) < 3 or content[0] != FILE_TABLE_HEADER or not re.match(r"^\|(\s*-+\s*\|){3}$", content[1]):
        errors.append(f"6. 文件与模块影响：必须是表头为 {FILE_TABLE_HEADER} 且至少一行的表格，或一行“未知：<缺少什么>”")
        return
    for row in content[2:]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) != 3 or not all(cells):
            errors.append(f"6. 文件与模块影响：表格行必须有三列且不为空：{row}")
        elif cells[1] not in FILE_OPERATIONS:
            errors.append(f"6. 文件与模块影响：操作只能是 新增 / 修改 / 删除：{row}")



def check_verifications(body: List[str], plan: Plan, errors: List[str]) -> None:
    order: List[str] = []
    items: Dict[str, List[Tuple[str, List[str]]]] = {}
    current: Optional[str] = None
    for line in body:
        if not line.strip():
            continue
        if line.startswith("### "):
            current = line[4:].strip()
            order.append(current)
            items[current] = []
        elif current is not None and line.startswith("- "):
            items[current].append((line[2:].strip(), []))
        elif current is not None and items[current] and CHILD_RE.match(line):
            items[current][-1][1].append(CHILD_RE.match(line).group("text").strip())
        else:
            errors.append(f"7. 验证与验收：无法识别的内容“{line.strip()}”")
    if order != VERIFICATION_SUBSECTIONS:
        errors.append(f"7. 验证与验收：小节必须依次为 {VERIFICATION_SUBSECTIONS}，实际为 {order}")
    for sub in VERIFICATION_SUBSECTIONS:
        entries = items.get(sub, [])
        if sub in items and not entries:
            errors.append(f"7. 验证与验收：“{sub}”至少需要一项")
        values: List[Value] = []
        types: List[Tuple[str, str]] = []
        for text, children in entries:
            values.append(parse_marker(text))
            if len(children) != 1:
                errors.append(f"7. 验证与验收：“{sub}”的“{text}”下必须恰好有一行验证")
                continue
            verify = VERIFY_RE.match(children[0])
            if not verify or verify.group("type") not in VERIFY_TYPES:
                errors.append(f"7. 验证与验收：验证行格式必须为“验证：<内容>（类型：自动 / 人工 / 未知）”：{children[0]}")
                continue
            if verify.group("text").startswith("未知：") and verify.group("type") != "未知":
                errors.append(f"7. 验证与验收：验证内容为“未知：”时类型必须为 未知：{children[0]}")
                continue
            types.append((text, verify.group("type")))
        plan.labels[sub] = values
        plan.verifications[sub] = types


def check_markers(requirements: List[Requirement], plan: Plan, errors: List[str]) -> None:
    required = {r.label for r in requirements if r.marker_required or r.blocking}
    unmarked = {r.label for r in requirements} - required
    for label, values in plan.labels.items():
        for value in values:
            if value.status is None:
                if label in required:
                    errors.append(f"“{label}”的值缺少状态标记（状态：<标记>）：{value.text}")
                continue
            if label in unmarked:
                errors.append(f"“{label}”不需要状态标记，直接写值：{value.text}")
                continue
            if value.status not in STATUSES:
                errors.append(f"“{label}”的状态标记只能是 {sorted(STATUSES)}：{value.status}")
            if value.text.startswith("未知：") and value.status != "UNKNOWN":
                errors.append(f"“{label}”的值为“未知：”时状态必须是 UNKNOWN")


def statuses(plan: Plan, label: str) -> List[str]:
    return [v.status for v in plan.labels.get(label, []) if v.status]


def parse_pending(plan: Plan, errors: List[str]) -> Dict[str, bool]:
    values = plan.labels.get("待确认项", [])
    if len(values) == 1 and values[0].text == "无":
        return {}
    for value in values:
        plan.pending.append(value.text if value.status is None else f"{value.text}（状态：{value.status}）")
    return check_pending_items(plan.pending, errors)


def check_pending_items(items: List[str], errors: List[str]) -> Dict[str, bool]:
    """检查待确认项格式，返回每个受影响标签是否被标为阻塞。"""
    covered: Dict[str, bool] = {}
    known = {label for _, labels in SECTIONS if labels for label in labels} | set(SCORED_SUBSECTIONS)
    for raw in items:
        match = PENDING_RE.match(raw)
        if not match or match.group("blocking") not in ("是", "否"):
            errors.append(f"待确认项格式必须为“<问题>（影响：<标签>；阻塞：<是 或 否>）”：{raw}")
            continue
        blocking = match.group("blocking") == "是"
        for label in match.group("labels").split("、"):
            label = label.strip()
            if label not in known:
                errors.append(f"待确认项影响的标签“{label}”不在骨架中：{raw}")
            covered[label] = covered.get(label, False) or blocking
    return covered


def score_clarity(requirements: List[Requirement], plan: Plan) -> Tuple[int, List[str]]:
    open_labels = [r.label for r in requirements if r.blocking and UNCONFIRMED & set(statuses(plan, r.label))]
    if any(label in open_labels for label in CLARITY_KEY_LABELS):
        return 1, open_labels
    return (2 if open_labels else 3), open_labels


def score_verifiability(plan: Plan) -> Tuple[int, str]:
    types = [t for sub in SCORED_SUBSECTIONS for _, t in plan.verifications.get(sub, [])]
    auto, manual, unknown = types.count("自动"), types.count("人工"), types.count("未知")
    basis = f"自动 {auto} 项，人工 {manual} 项，未知 {unknown} 项"
    if not types or unknown or auto == 0:
        return 1, basis
    return (3 if manual == 0 else 2), basis


def value_texts(plan: Plan, label: str) -> List[str]:
    return [v.text for v in plan.labels.get(label, [])]


def complexity_cap(plan: Plan) -> Tuple[int, List[str]]:
    hits: List[Tuple[int, str]] = []
    if "UNKNOWN" in statuses(plan, "当前入口") + statuses(plan, "当前数据流"):
        hits.append((1, "当前入口或当前数据流为 UNKNOWN（上限 1）"))
    if any(text.startswith("不可回滚") for text in value_texts(plan, "回滚方式")):
        hits.append((1, "回滚方式为不可回滚（上限 1）"))
    if any(text != "无" for text in value_texts(plan, "安全与性能") + value_texts(plan, "权限与范围")):
        hits.append((2, "安全与性能或权限与范围不是“无”（上限 2）"))
    if any(text != "无" for text in value_texts(plan, "数据与旧数据")):
        hits.append((2, "数据与旧数据不是“无”（上限 2）"))
    if any(text == "无" for text in value_texts(plan, "现有范式")) or "UNKNOWN" in statuses(plan, "现有范式"):
        hits.append((2, "现有范式为“无”或 UNKNOWN（上限 2）"))
    cap = min([level for level, _ in hits], default=3)
    return cap, [reason for _, reason in hits]


def table_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def check_version(plan_path: Path, errors: List[str]) -> int:
    match = PLAN_NAME_RE.match(plan_path.name)
    if not match:
        errors.append(f"计划文件名必须为 plan.v<n>.md，n 从 1 开始：{plan_path.name}")
        return 0
    return int(match.group("version"))


def check_revisions(revisions: List[str], version: int, errors: List[str]) -> None:
    if revisions and version == 1:
        errors.append("--revision 用于修订已有计划，计划版本至少为 2")
    for item in revisions:
        if not REVISION_RE.match(item):
            errors.append(f"--revision 格式必须为“<改动>（依据：<评论 ID>）”：{item}")


def render_summary(plan: Plan, scores: Dict[str, Dict[str, object]], revisions: List[str], plan_name: Optional[str]) -> str:
    rows = [
        ("清晰度", scores["clarity"]),
        ("复杂度", scores["complexity"]),
        ("可验证性", scores["verifiability"]),
    ]
    lines = [f"## Issue Plan：{plan_name or '未生成计划'}", "", "| 指标 | 分数 | 依据 |", "| --- | --- | --- |"]
    lines += [f"| {name} | {score['score']} | {table_cell(str(score['basis']))} |" for name, score in rows]
    if revisions:
        lines += ["", "### 本次修订", ""]
        lines += [f"- {item}" for item in revisions]
    lines += ["", "### 待确认项", ""]
    lines += [f"- {item}" for item in plan.pending] or ["- 无"]
    return "\n".join(lines) + "\n"


def validate(text: str, requirements: List[Requirement], issue: str, complexity: int, complexity_basis: str) -> Tuple[List[str], Plan, Dict[str, Dict[str, object]]]:
    errors: List[str] = []
    plan = Plan()
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# ") or not lines[0][2:].strip():
        errors.append("第一行必须是计划标题“# <动作> <对象>”")
    else:
        plan.title = lines[0][2:].strip()
    if len(lines) < 4 or lines[2] != f"> Issue：{issue}":
        errors.append(f"第三行必须是“> Issue：{issue}”")
    if len(lines) < 4 or lines[3] != DESCRIPTION_LINE:
        errors.append(f"第四行必须是“{DESCRIPTION_LINE}”")

    sections = split_sections(lines, errors)
    for name, expected in SECTIONS:
        body = sections.get(name)
        if body is None:
            continue
        check_fences(name, body, errors)
        if expected is not None:
            parse_labels(name, expected, body, plan, errors)
        elif name.startswith("6."):
            check_file_table(body, errors)
        else:
            check_verifications(body, plan, errors)

    check_markers(requirements, plan, errors)
    covered = parse_pending(plan, errors)
    for r in requirements:
        if r.blocking and UNCONFIRMED & set(statuses(plan, r.label)) and not covered.get(r.label):
            errors.append(f"阻塞项“{r.label}”为 UNKNOWN 或 PROPOSED，必须出现在待确认项中并标为“阻塞：是”")

    clarity, open_labels = score_clarity(requirements, plan)
    if clarity == 1:
        errors.append("目标或预期结果未确认时不写计划，改用 --no-plan 只生成总结评论")
    verifiability, verify_basis = score_verifiability(plan)
    cap, cap_hits = complexity_cap(plan)
    if not complexity_basis.strip():
        errors.append("--complexity-basis 不能为空")
    if complexity > cap:
        errors.append(f"复杂度 {complexity} 超过上限 {cap}：{'；'.join(cap_hits)}")
    hit_text = f"命中上限规则：{'、'.join(cap_hits)}" if cap_hits else "未命中上限规则"
    scores = {
        "clarity": {"score": clarity, "basis": "、".join(open_labels) if open_labels else "所有阻塞项已确认"},
        "complexity": {"score": complexity, "basis": f"{complexity_basis.strip()}；{hit_text}", "cap": cap},
        "verifiability": {"score": verifiability, "basis": verify_basis},
    }
    return errors, plan, scores


def validate_no_plan(pending: List[str]) -> Tuple[List[str], Plan, Dict[str, Dict[str, object]]]:
    errors: List[str] = []
    plan = Plan(pending=list(pending))
    if not pending:
        errors.append("--no-plan 至少需要一条 --pending")
    covered = check_pending_items(pending, errors)
    open_labels = [label for label in CLARITY_KEY_LABELS if covered.get(label)]
    if not open_labels:
        errors.append(f"--no-plan 至少需要一条影响 {'或'.join(CLARITY_KEY_LABELS)} 且标为“阻塞：是”的待确认项")
    scores = {
        "clarity": {"score": 1, "basis": f"{'、'.join(open_labels)}未确定"},
        "complexity": {"score": 1, "basis": "目标未确定，未设计方案"},
        "verifiability": {"score": 1, "basis": "目标未确定，未设计验证"},
    }
    return errors, plan, scores


def report_errors(errors: List[str]) -> int:
    print(f"校验失败，共 {len(errors)} 项：", file=sys.stderr)
    for error in errors:
        print(f"- {error}", file=sys.stderr)
    return 1


def write_result(args: argparse.Namespace, plan: Plan, scores: Dict[str, Dict[str, object]], version: Optional[int]) -> int:
    plan_name = args.plan.name if args.plan else None
    args.summary_out.write_text(render_summary(plan, scores, args.revision, plan_name), encoding="utf-8")
    result = {
        "issue": args.issue,
        "version": version,
        "clarity": scores["clarity"],
        "complexity": scores["complexity"],
        "verifiability": scores["verifiability"],
        "summary": str(args.summary_out),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="校验 Issue Plan 计划文件，计算评分并生成总结评论")
    parser.add_argument("plan", type=Path, nargs="?")
    parser.add_argument("--no-plan", action="store_true", help="目标或预期结果未确认，只生成总结评论")
    parser.add_argument("--pending", action="append", default=[], help="--no-plan 时的待确认项，可重复")
    parser.add_argument("--revision", action="append", default=[], help="修订已有计划时的改动，可重复")
    parser.add_argument("--requirements", type=Path)
    parser.add_argument("--issue", required=True)
    parser.add_argument("--complexity", type=int, choices=[1, 2, 3])
    parser.add_argument("--complexity-basis")
    parser.add_argument("--summary-out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.no_plan:
        if args.plan or args.requirements or args.complexity or args.complexity_basis is not None or args.revision:
            parser.error("--no-plan 不接受计划文件、--requirements、--complexity、--complexity-basis 和 --revision")
        errors, plan, scores = validate_no_plan(args.pending)
        if errors:
            return report_errors(errors)
        return write_result(args, plan, scores, None)

    missing = [name for name, value in (("计划文件", args.plan), ("--requirements", args.requirements),
                                        ("--complexity", args.complexity),
                                        ("--complexity-basis", args.complexity_basis)) if value is None]
    if missing:
        parser.error(f"缺少 {'、'.join(missing)}")
    if args.pending:
        parser.error("--pending 只用于 --no-plan，计划模式的待确认项写在计划文件中")

    try:
        requirements = load_requirements(args.requirements)
        text = args.plan.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, UsageError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    errors, plan, scores = validate(text, requirements, args.issue, args.complexity, args.complexity_basis)
    version = check_version(args.plan, errors)
    check_revisions(args.revision, version, errors)
    if errors:
        return report_errors(errors)
    return write_result(args, plan, scores, version)


if __name__ == "__main__":
    sys.exit(main())
