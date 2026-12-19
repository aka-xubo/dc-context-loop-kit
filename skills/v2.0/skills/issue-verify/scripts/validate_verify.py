#!/usr/bin/env python3
"""Issue Verify 的材料读取、验收记录解析和总结评论生成。

用法：
  python3 validate_verify.py items <plan> <impl> --issue <issue_no>

items 确认计划和实现文件属于当前 Issue，列出计划中的自动验收项，并返回实现的远端、分支和 Commit。
其余函数供 finish.py 使用。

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

PLAN_NAME_RE = re.compile(r"^plan\.v[1-9]\d*\.md$")
IMPL_NAME_RE = re.compile(r"^impl\.v[1-9]\d*\.md$")
LABEL_RE = re.compile(r"^- (?P<label>[^：:]+)[：:](?P<rest>.*)$")
CHILD_RE = re.compile(r"^\s{2,}- (?P<text>.+)$")
VERIFY_RE = re.compile(
    r"验证[：:](?P<text>.+?)(?:（类型[：:](?P<type>自动|人工|未知)）"
    r"|\(类型[：:](?P<ascii_type>自动|人工|未知)\))$"
)
MARKER_RE = re.compile(r"（状态：[^）]+）$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
RESULT_RE = re.compile(r"^(通过|不通过|未执行（.+）)$")
REPORT_TITLE = "## 验收结果"
ITEM_LINE_RE = re.compile(r"^- (?P<id>V[1-9]\d*)[：:](?P<text>.*)$")
FIELD_RE = re.compile(r"^(?P<name>[^：:]+)[：:](?P<value>.*)$")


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

    @property
    def automatic(self) -> List[Item]:
        return [item for item in self.items if item.type == "自动"]

    @property
    def manual(self) -> int:
        return sum(item.type != "自动" for item in self.items)


def parse_labels(lines: List[str]) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    for line in lines:
        match = LABEL_RE.match(line)
        if match:
            fields[match.group("label").strip()] = match.group("rest").strip()
    return fields


def parse_verification(lines: List[str], plan: Plan) -> None:
    """读取业务验收项：开发验证以外的每个验收项按出现顺序占一个编号，
    不论下面有几行验证；任一行验证为自动时，该项为自动项。"""
    current_section = ""
    entries: List[Tuple[str, str, List[Tuple[str, str]]]] = []
    for line in lines:
        if line.startswith("## "):
            current_section = ""
            continue
        if line.startswith("### "):
            current_section = line[4:].strip()
            continue
        if not current_section or "开发验证" in current_section:
            continue
        if line.startswith("- "):
            entries.append((current_section, line[2:].strip(), []))
            continue
        child = CHILD_RE.match(line)
        if not child or not entries:
            continue
        match = VERIFY_RE.search(child.group("text").strip())
        if match:
            item_type = match.group("type") or match.group("ascii_type") or "未知"
            entries[-1][2].append((match.group("text").strip(), item_type))
    number = 0
    for section, text, verifies in entries:
        if not verifies:
            continue
        number += 1
        types = [t for _, t in verifies]
        item_type = "自动" if "自动" in types else "人工" if "人工" in types else "未知"
        plan.items.append(Item(
            id=f"V{number}",
            subsection=section,
            text=MARKER_RE.sub("", text).strip(),
            verify="；".join(v for v, _ in verifies),
            type=item_type,
        ))


def load_plan(path: Path, issue: str, errors: List[str]) -> Plan:
    if not path.is_file():
        raise UsageError(f"找不到计划文件：{path}")
    if not PLAN_NAME_RE.match(path.name):
        errors.append(f"计划文件名必须为 plan.v<n>.md：{path.name}")
    lines = path.read_text(encoding="utf-8").splitlines()
    plan = Plan(name=path.name)
    if lines and lines[0].startswith("# "):
        plan.title = lines[0][2:].strip()
    issue_lines = [line.strip() for line in lines if line.strip().startswith("> Issue")]
    valid_issue_lines = {f"> Issue：{issue}", f"> Issue: {issue}"}
    if issue_lines and issue_lines[0] not in valid_issue_lines:
        errors.append(f"计划与 Issue 不一致：期望 {issue}，实际为 {issue_lines[0]}")
    elif not issue_lines:
        errors.append(f"计划缺少 Issue 标识：{issue}")
    parse_verification(lines, plan)
    return plan


def parse_impl(path: Path, plan: Plan, errors: List[str]) -> Dict[str, str]:
    if not path.is_file():
        raise UsageError(f"找不到实现文件：{path}")
    if not IMPL_NAME_RE.match(path.name):
        errors.append(f"实现文件名必须为 impl.v<n>.md：{path.name}")
    fields = parse_labels(path.read_text(encoding="utf-8").splitlines())
    if fields.get("计划") != plan.name:
        errors.append(f"实现文件需要写本次使用的计划 {plan.name}")
    if not COMMIT_RE.match(fields.get("Commit", "")):
        errors.append("实现文件 Commit 必须是 7 到 40 位小写十六进制")
    return fields


def collect_results(body: List[str], errors: List[str]) -> Dict[str, Dict[str, str]]:
    """读取每个验收项的固定结果行：`- V<k>：<内容>` 下一级的 `结果：<结果>`。"""
    records: Dict[str, Dict[str, str]] = {}
    current: Optional[str] = None
    for line in body:
        item = ITEM_LINE_RE.match(line)
        if item:
            current = item.group("id")
            if current in records:
                errors.append(f"验收项 {current} 出现了多次")
            records[current] = {"text": item.group("text").strip(), "observed": "", "result": ""}
            continue
        child = CHILD_RE.match(line)
        if not child or current is None:
            if line.strip() and not line.startswith((" ", "\t")):
                current = None
            continue
        field_match = FIELD_RE.match(child.group("text").strip())
        if not field_match:
            continue
        name, value = field_match.group("name"), field_match.group("value").strip()
        if name == "结果":
            if records[current]["result"]:
                errors.append(f"验收项 {current} 有多行结果")
            records[current]["result"] = value
        elif name == "实际观察":
            records[current]["observed"] = value
    for item_id, record in records.items():
        if not record["result"]:
            errors.append(f"验收项 {item_id} 缺少结果行“结果：通过 / 不通过 / 未执行（原因）”")
        elif not RESULT_RE.match(record["result"]):
            errors.append(f"验收项 {item_id} 的结果只能是 通过、不通过 或 未执行（原因）：{record['result']}")
    return records


def check_body(plan: Plan, body: str, errors: List[str]) -> Dict[str, Dict[str, str]]:
    """校验验收记录：计划中每个自动项恰好出现一次，不写人工、未知或计划外的项。"""
    lines = body.splitlines()
    if lines and lines[0].startswith("## "):
        errors.append("验收记录不写标题和头部字段，从 ### 小节开始")
    records = collect_results(lines, errors)
    automatic = {item.id for item in plan.automatic}
    known = {item.id for item in plan.items}
    for item in plan.automatic:
        if item.id not in records:
            errors.append(f"自动验收项 {item.id} 没有出现在验收记录中：{item.text}")
    for item_id in records:
        if item_id not in known:
            errors.append(f"验收项 {item_id} 在计划中不存在")
        elif item_id not in automatic:
            errors.append(f"验收项 {item_id} 不是自动项，不写入验收记录")
    return records


def conclusion_of(records: Dict[str, Dict[str, str]]) -> str:
    """有未执行项时为未完成，否则有不通过项时为不通过，否则为全部通过。"""
    not_run = [item_id for item_id, r in records.items() if r["result"].startswith("未执行")]
    if not_run:
        return f"未完成：{'、'.join(not_run)} 未执行"
    if any(r["result"] == "不通过" for r in records.values()):
        return "不通过"
    return "全部通过"


def property_value(conclusion: str) -> str:
    """验收结论字段只存固定值，去掉“未完成：”后的原因。"""
    return conclusion.split("：", 1)[0]


def counts_of(records: Dict[str, Dict[str, str]]) -> Dict[str, object]:
    failures = [{"id": item_id, "text": r["text"], "observed": r["observed"] or "未记录实际观察"}
                for item_id, r in records.items() if r["result"] == "不通过"]
    return {
        "passed": sum(r["result"] == "通过" for r in records.values()),
        "failed": len(failures),
        "not_run": sum(r["result"].startswith("未执行") for r in records.values()),
        "failures": failures,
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
        f"- 版本：{result.get('version') or '未验收'}",
        f"- 结论：{result['conclusion']}",
    ]
    if result.get("blocked_reason"):
        rows.append(f"- 阻塞原因：{result['blocked_reason']}")
    rows.append(f"- 自动验收项：{counts['passed']}/{total} 通过")
    if result.get("manual"):
        rows.append(f"- 人工或未知验收项：{result['manual']} 项，本技能未执行，需要人工验收")
    rows += ["", "### 不通过", ""]
    if counts["failed"] == 0:
        rows.append("- 无")
    else:
        for failure in counts["failures"]:
            rows.append(f"- {failure['id']}：{failure['text']}：{failure['observed']}")
    return "\n".join(rows) + "\n"


def items_json(plan: Plan, impl: Path, impl_fields: Dict[str, str]) -> Dict[str, object]:
    return {
        "plan": plan.name,
        "impl": impl.name,
        "title": plan.title,
        "remote": impl_fields.get("远端"),
        "branch": impl_fields.get("分支"),
        "commit": impl_fields.get("Commit"),
        "conclusion": impl_fields.get("结论"),
        "items": [item.__dict__ for item in plan.automatic],
        "manual": plan.manual,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="读取计划并列出自动验收项")
    sub = parser.add_subparsers(dest="command", required=True)
    items = sub.add_parser("items", help="读取计划并列出自动验收项")
    items.add_argument("plan", type=Path)
    items.add_argument("impl", type=Path)
    items.add_argument("--issue", required=True)
    args = parser.parse_args(argv)

    errors: List[str] = []
    try:
        plan = load_plan(args.plan, args.issue, errors)
        impl_fields = parse_impl(args.impl, plan, errors)
    except (UsageError, OSError, UnicodeDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(json.dumps(items_json(plan, args.impl, impl_fields), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
