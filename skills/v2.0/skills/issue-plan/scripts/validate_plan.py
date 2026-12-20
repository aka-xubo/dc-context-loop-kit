#!/usr/bin/env python3
"""校验 Issue Plan 计划文件并生成总结评论。

用法：
  python3 validate_plan.py <plan.v<n>.md> --issue <issue_no> \
    --clarity <1-3> --clarity-basis "<理由>" \
    --complexity <1-3> --complexity-basis "<理由>" \
    --verifiability <1-3> --verifiability-basis "<理由>" \
    --summary-out <summary.md>

校验通过时写出总结评论，并在标准输出打印三项评分的 JSON，退出码为 0。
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

DESCRIPTION_LINE = "> 说明：本计划根据 Issue 上下文、代码库调研和用户确认整理，供实现阶段使用。"

SECTIONS: List[Tuple[str, Optional[List[str]]]] = [
    ("1. 需求定义", ["目标", "用户问题", "目标角色", "预期结果", "业务规则"]),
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
# 与 references/plan-requirements.md 中“阻塞”为“是”的标签一致，由测试保证同步。
BLOCKING_LABELS = [
    "目标", "预期结果", "业务规则", "当前入口", "当前数据流", "包含", "API 与事件", "数据与旧数据",
    "权限与范围", "旧客户端", "关键决策", "失败路径", "用户可观察结果",
]
STATUSES = {"PROPOSED", "UNKNOWN"}
VERIFY_TYPES = {"自动", "人工", "未知"}

MARKER_RE = re.compile(r"^(?P<text>.*?)（状态：(?P<status>[A-Za-z]+)）$")
VERIFY_RE = re.compile(r"^验证：(?P<text>.+)（类型：(?P<type>[^）]+)）$")
PENDING_RE = re.compile(r"^(?P<question>.+)（影响：(?P<labels>[^；]+)；阻塞：(?P<blocking>[^）]+)）$")
LABEL_RE = re.compile(r"^- (?P<label>[^：]+)：(?P<rest>.*)$")
CHILD_RE = re.compile(r"^  - (?P<text>.+)$")
PLAN_NAME_RE = re.compile(r"^plan\.v(?P<version>[1-9]\d*)\.md$")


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


def check_file_table(body: List[str], errors: List[str]) -> None:
    if not any(line.strip() for line in body):
        errors.append("6. 文件与模块影响：需要说明相关文件、模块、影响，或写“无”或“未知：<缺少什么>”")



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
            if not children:
                errors.append(f"7. 验证与验收：“{sub}”的“{text}”下至少需要一行验证")
                continue
            for child in children:
                verify = VERIFY_RE.match(child)
                if not verify or verify.group("type") not in VERIFY_TYPES:
                    errors.append(f"7. 验证与验收：验证行格式必须为“验证：<内容>（类型：自动 / 人工 / 未知）”：{child}")
                    continue
                if verify.group("text").startswith("未知：") and verify.group("type") != "未知":
                    errors.append(f"7. 验证与验收：验证内容为“未知：”时类型必须为 未知：{child}")
                    continue
                types.append((text, verify.group("type")))
        plan.labels[sub] = values
        plan.verifications[sub] = types


def check_markers(plan: Plan, errors: List[str]) -> None:
    for label, values in plan.labels.items():
        for value in values:
            if value.status is not None and value.status not in STATUSES:
                errors.append(f"“{label}”的状态标记只能是 {sorted(STATUSES)}：{value.status}")
            if value.text.startswith("未知：") and value.status != "UNKNOWN":
                errors.append(f"“{label}”的值为“未知：”时状态必须是 UNKNOWN")


def parse_pending(plan: Plan, errors: List[str]) -> set:
    values = plan.labels.get("待确认项", [])
    if len(values) == 1 and values[0].text == "无":
        return set()
    for value in values:
        plan.pending.append(value.text)
    return check_pending_items(plan.pending, errors)


def check_pending_items(items: List[str], errors: List[str]) -> set:
    """检查待确认项的基本格式，返回待确认项影响到的标签。"""
    known = {label for _, labels in SECTIONS if labels for label in labels} | set(SCORED_SUBSECTIONS)
    covered = set()
    for raw in items:
        match = PENDING_RE.match(raw)
        if not match or match.group("blocking") not in ("是", "否"):
            errors.append(f"待确认项格式必须为“<问题>（影响：<标签>；阻塞：<是 或 否>）”：{raw}")
            continue
        for label in match.group("labels").split("、"):
            label = label.strip()
            if label not in known:
                errors.append(f"待确认项影响的标签“{label}”不在骨架中：{raw}")
            covered.add(label)
    return covered


def check_open_blocking(plan: Plan, covered: set, errors: List[str]) -> None:
    for label in BLOCKING_LABELS:
        if any(v.status in STATUSES for v in plan.labels.get(label, [])) and label not in covered:
            errors.append(f"阻塞项“{label}”标为 PROPOSED 或 UNKNOWN，必须出现在待确认项的影响标签中")


def verification_counts(plan: Plan) -> str:
    types = [t for sub in SCORED_SUBSECTIONS for _, t in plan.verifications.get(sub, [])]
    return f"自动 {types.count('自动')} 项，人工 {types.count('人工')} 项，未知 {types.count('未知')} 项"


def table_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def check_version(plan_path: Path, errors: List[str]) -> int:
    match = PLAN_NAME_RE.match(plan_path.name)
    if not match:
        errors.append(f"计划文件名必须为 plan.v<n>.md，n 从 1 开始：{plan_path.name}")
        return 0
    return int(match.group("version"))


def render_summary(plan: Plan, scores: Dict[str, Dict[str, object]], plan_name: str) -> str:
    rows = [
        ("清晰度", scores["clarity"]),
        ("复杂度", scores["complexity"]),
        ("可验证性", scores["verifiability"]),
    ]
    lines = [f"## Issue Plan：{plan_name}", "", "| 指标 | 分数 | 依据 |", "| --- | --- | --- |"]
    lines += [f"| {name} | {score['score']} | {table_cell(str(score['basis']))} |" for name, score in rows]
    lines += ["", "### 待确认项", ""]
    lines += [f"- {item}" for item in plan.pending] or ["- 无"]
    return "\n".join(lines) + "\n"


def validate(
    text: str,
    issue: str,
    clarity: int,
    clarity_basis: str,
    complexity: int,
    complexity_basis: str,
    verifiability: int,
    verifiability_basis: str,
) -> Tuple[List[str], Plan, Dict[str, Dict[str, object]]]:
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

    check_markers(plan, errors)
    check_open_blocking(plan, parse_pending(plan, errors), errors)
    for name, basis in (
        ("--clarity-basis", clarity_basis),
        ("--complexity-basis", complexity_basis),
        ("--verifiability-basis", verifiability_basis),
    ):
        if not basis.strip():
            errors.append(f"{name} 不能为空")
    scores = {
        "clarity": {"score": clarity, "basis": clarity_basis.strip()},
        "complexity": {"score": complexity, "basis": complexity_basis.strip()},
        "verifiability": {"score": verifiability, "basis": f"{verifiability_basis.strip()}；{verification_counts(plan)}"},
    }
    return errors, plan, scores


def report_errors(errors: List[str]) -> int:
    print(f"校验失败，共 {len(errors)} 项：", file=sys.stderr)
    for error in errors:
        print(f"- {error}", file=sys.stderr)
    return 1


def write_result(args: argparse.Namespace, plan: Plan, scores: Dict[str, Dict[str, object]], version: int) -> int:
    plan_name = args.plan.name
    args.summary_out.write_text(render_summary(plan, scores, plan_name), encoding="utf-8")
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
    parser = argparse.ArgumentParser(description="校验 Issue Plan 计划文件并生成总结评论")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--issue", required=True)
    parser.add_argument("--clarity", type=int, choices=[1, 2, 3], required=True)
    parser.add_argument("--clarity-basis", required=True)
    parser.add_argument("--complexity", type=int, choices=[1, 2, 3])
    parser.add_argument("--complexity-basis")
    parser.add_argument("--verifiability", type=int, choices=[1, 2, 3], required=True)
    parser.add_argument("--verifiability-basis", required=True)
    parser.add_argument("--summary-out", type=Path, required=True)
    args = parser.parse_args(argv)

    missing = [name for name, value in (("--complexity", args.complexity),
                                        ("--complexity-basis", args.complexity_basis)) if value is None]
    if missing:
        parser.error(f"缺少 {'、'.join(missing)}")

    try:
        text = args.plan.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    errors, plan, scores = validate(
        text,
        args.issue,
        args.clarity,
        args.clarity_basis,
        args.complexity,
        args.complexity_basis,
        args.verifiability,
        args.verifiability_basis,
    )
    version = check_version(args.plan, errors)
    if errors:
        return report_errors(errors)
    return write_result(args, plan, scores, version)


if __name__ == "__main__":
    sys.exit(main())
