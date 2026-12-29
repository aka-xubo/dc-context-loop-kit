#!/usr/bin/env python3
"""Issue Verify 的材料读取、验收记录解析和总结评论生成。

用法：
  python3 validate_verify.py items <plan.md> <impl.md> \
    --plan-attachment-id <附件 ID> --issue <issue_no>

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
from typing import Any, Dict, List, Optional, Tuple

PLAN_NAME_RE = re.compile(r"^plan\.md$")
IMPL_NAME_RE = re.compile(r"^impl\.md$")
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
        errors.append(f"计划文件名必须为 plan.md：{path.name}")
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


def parse_impl(path: Path, plan: Plan, errors: List[str], plan_attachment_id: str = "") -> Dict[str, str]:
    if not path.is_file():
        raise UsageError(f"找不到实现文件：{path}")
    if not IMPL_NAME_RE.match(path.name):
        errors.append(f"实现文件名必须为 impl.md：{path.name}")
    fields = parse_labels(path.read_text(encoding="utf-8").splitlines())
    if fields.get("计划") != plan.name:
        errors.append(f"实现文件需要写本次使用的计划 {plan.name}")
    if not fields.get("计划附件 ID", "").strip():
        errors.append("实现文件缺少计划附件 ID，无法确认验收使用的是 TDD 实际采用的计划")
    if plan_attachment_id and fields.get("计划附件 ID") != plan_attachment_id:
        errors.append("实现文件的计划附件 ID 与命令参数不一致")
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
    """有未执行项时为未完成，否则有不通过项时为不通过，否则为通过。"""
    not_run = [item_id for item_id, r in records.items() if r["result"].startswith("未执行")]
    if not_run:
        return f"未完成：{'、'.join(not_run)} 未执行"
    if any(r["result"] == "不通过" for r in records.values()):
        return "不通过"
    return "通过"


def property_value(conclusion: str) -> str:
    """返回需求验收结论的固定部分。"""
    return conclusion.split("：", 1)[0]


def _first_value(data: Dict[str, Any], keys: Tuple[str, ...]) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return None


def _comment_rows(payload: Any) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if not isinstance(payload, dict):
        return []
    for key in ("comments", "data", "items", "results"):
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
        if isinstance(value, dict):
            rows = _comment_rows(value)
            if rows:
                return rows
    return []


def _attachment_rows(payload: Any) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if isinstance(payload, dict):
        direct = _first_value(payload, ("attachments", "files"))
        if isinstance(direct, list):
            rows.extend(row for row in direct if isinstance(row, dict))
    for comment in _comment_rows(payload):
        comment_created_at = _first_value(comment, ("created_at", "createdAt"))
        attachments = _first_value(comment, ("attachments", "files"))
        if not isinstance(attachments, list):
            continue
        for attachment in attachments:
            if not isinstance(attachment, dict):
                continue
            row = dict(attachment)
            if not _first_value(row, ("created_at", "createdAt")) and comment_created_at:
                row["_comment_created_at"] = comment_created_at
            rows.append(row)
    return rows


def _version_number(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float) and value.is_integer() and value > 0:
        return int(value)
    if isinstance(value, str):
        match = re.search(r"(?<!\d)(\d+)(?!\d)", value)
        if match:
            number = int(match.group(1))
            return number if number > 0 else None
    return None


def resolve_attachment_version(payload: Any, attachment_id: str, filename: str = "impl.md") -> str:
    """从指定附件的服务端版本字段解析产品展示版本。"""
    candidates: List[Dict[str, Any]] = []
    for attachment in _attachment_rows(payload):
        name = _first_value(attachment, ("name", "filename", "file_name", "original_name"))
        if name == filename:
            candidates.append(attachment)

    target = next(
        (
            attachment
            for attachment in candidates
            if str(_first_value(attachment, ("id", "attachment_id", "file_id"))) == str(attachment_id)
        ),
        None,
    )
    if target is None:
        raise RuntimeError(f"评论附件中找不到 {filename}，附件 ID：{attachment_id}")

    direct_version = _first_value(target, ("version", "display_version", "version_number", "attachment_version"))
    number = _version_number(direct_version)
    if number is None:
        if direct_version in (None, ""):
            raise RuntimeError(f"{filename} 附件缺少产品版本字段")
        raise RuntimeError(f"{filename} 附件版本字段无法解析：{direct_version}")
    return f"{filename}-v{number}"


def _find_attachment(payload: Any, filename: str) -> Dict[str, Any]:
    candidates = [
        attachment for attachment in _attachment_rows(payload)
        if _first_value(attachment, ("name", "filename", "file_name", "original_name")) == filename
    ]
    if not candidates:
        raise RuntimeError(f"发布结果中找不到 {filename} 附件")
    return candidates[0]


def _attachment_version(attachment: Dict[str, Any], filename: str) -> str:
    value = _first_value(attachment, ("version", "display_version", "version_number", "attachment_version"))
    number = _version_number(value)
    if number is None:
        if value in (None, ""):
            raise RuntimeError(f"{filename} 附件缺少产品版本字段")
        raise RuntimeError(f"{filename} 附件版本字段无法解析：{value}")
    return f"{filename}-v{number}"


def resolve_published_attachment_version(published: Any, filename: str, comments: Any = None) -> str:
    """读取本次评论返回的报告附件版本，必要时按评论 ID回读同一条评论。"""
    try:
        return _attachment_version(_find_attachment(published, filename), filename)
    except RuntimeError:
        comment_id = _first_value(published, ("id", "comment_id", "commentId")) if isinstance(published, dict) else None
        if comment_id is None or comments is None:
            raise
        rows = _comment_rows(comments)
        matched = next(
            (
                row for row in rows
                if str(_first_value(row, ("id", "comment_id", "commentId"))) == str(comment_id)
            ),
            None,
        )
        if matched is None:
            raise RuntimeError(f"发布评论中找不到 {filename} 附件")
        return _attachment_version(_find_attachment(matched, filename), filename)


def property_value_with_version(conclusion: str, impl_version: str, report_version: Optional[str] = None) -> str:
    """把固定验收结论、实现版本和验收报告版本组成字段值。"""
    value = f"{property_value(conclusion)}|{impl_version}"
    return f"{value}|{report_version}" if report_version else value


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
        *( [f"- 计划附件 ID：{result['plan_attachment_id']}"] if result.get("plan_attachment_id") else [] ),
        f"- 实现：{result['impl']}",
        *( [f"- 实现附件版本：{result['impl_version']}"] if result.get("impl_version") else [] ),
        f"- Commit：{result['commit']}",
        f"- 结论：{result['conclusion']}",
    ]
    if result.get("blocked_reason"):
        rows.append(f"- 阻塞原因：{result['blocked_reason']}")
    rows.append(f"- 自动验收项：{counts['passed']}/{total} 通过")
    if result.get("manual"):
        rows.append(f"- 人工或未知验收项：{result['manual']} 项，本技能未执行，需要人工验收")
    if counts["failed"]:
        rows += ["", "### 不通过项", ""]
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
    items.add_argument("--plan-attachment-id", required=True)
    items.add_argument("--issue", required=True)
    args = parser.parse_args(argv)

    errors: List[str] = []
    try:
        plan = load_plan(args.plan, args.issue, errors)
        impl_fields = parse_impl(args.impl, plan, errors, args.plan_attachment_id)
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
