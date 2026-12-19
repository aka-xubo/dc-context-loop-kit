#!/usr/bin/env python3
"""Issue Review 的审查记录校验和总结评论生成，供 finish.py 使用。

审查记录包含三个方向小节和 Agent 自定的其他小节，不写标题和头部字段。
脚本校验三个方向小节、每条发现的首行和位置行、编号以及结论与 P0、P1 发现是否一致，
发现下的其余内容不做校验。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

FINDING_RE = re.compile(r"^- (?P<id>(?P<axis>[RDG])[1-9]\d*)（(?P<level>P[0-3])(?:，(?P<type>[^）]+))?）[：:](?P<text>.+)$")
LOCATION_LINE_RE = re.compile(r"^\s{2,}- 位置[：:](?P<value>.+)$")
NOT_REVIEWED_RE = re.compile(r"^- 未审查[：:].+$")
REVIEW_TITLE = "## 审查结果"
CONCLUSIONS = {"有阻塞问题", "无阻塞问题"}
SMELL_TYPE = "代码异味"
SMELL_MAX_LEVEL = "P2"
LEVELS = ["P0", "P1", "P2", "P3"]
BLOCKING_LEVELS = {"P0", "P1"}
AXES = (("R", "计划"), ("D", "缺陷"), ("G", "规范"))


@dataclass
class Finding:
    id: str
    level: str
    location: str
    text: str


def split_sections(lines: Iterable[str]) -> Dict[str, List[str]]:
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    in_fence = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("### "):
            current = line[4:].strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return sections


def parse_axis(axis: str, name: str, body: List[str], errors: List[str]) -> Tuple[List[Finding], Optional[str]]:
    """读取一个方向小节，返回发现列表和“未审查”原因。"""
    content = [line for line in body if line.strip()]
    if not content:
        errors.append(f"“### {name}”没有内容：没有发现写“- 无”，没有审查写“- 未审查：<原因>”")
        return [], None
    if content == ["- 无"]:
        return [], None
    if len(content) == 1 and NOT_REVIEWED_RE.match(content[0]):
        return [], re.split(r"[：:]", content[0][2:], maxsplit=1)[1].strip()
    findings: List[Finding] = []
    current: Optional[Finding] = None
    for line in content:
        if line.startswith("- "):
            match = FINDING_RE.match(line)
            if not match:
                errors.append(f"“### {name}”的发现首行必须为“- {axis}<n>（<P0-P3>[，类型]）：<问题>”：{line}")
                current = None
                continue
            if match.group("axis") != axis:
                errors.append(f"发现 {match.group('id')} 不属于“### {name}”，{name}方向的编号以 {axis} 开头")
            current = Finding(match.group("id"), match.group("level"), "", match.group("text").strip())
            if (match.group("type") or "").strip() == SMELL_TYPE and LEVELS.index(current.level) < LEVELS.index(SMELL_MAX_LEVEL):
                errors.append(f"发现 {current.id} 的类型为代码异味，级别不能高于 {SMELL_MAX_LEVEL}：{current.level}")
            findings.append(current)
            continue
        location = LOCATION_LINE_RE.match(line)
        if location and current is not None and not current.location:
            current.location = location.group("value").strip()
    for finding in findings:
        if not finding.location:
            errors.append(f"发现 {finding.id} 缺少位置行“  - 位置：<代码位置>”")
    return findings, None


def parse_body(body: str, errors: List[str]) -> Tuple[Dict[str, List[Finding]], Dict[str, str]]:
    sections = split_sections(body.splitlines())
    findings: Dict[str, List[Finding]] = {}
    skipped: Dict[str, str] = {}
    for axis, name in AXES:
        if name not in sections:
            errors.append(f"审查记录缺少小节“### {name}”")
            findings[axis] = []
            continue
        findings[axis], reason = parse_axis(axis, name, sections[name], errors)
        if reason:
            skipped[axis] = reason
    seen: Dict[str, int] = {}
    for rows in findings.values():
        for finding in rows:
            seen[finding.id] = seen.get(finding.id, 0) + 1
    for finding_id, count in seen.items():
        if count > 1:
            errors.append(f"发现编号 {finding_id} 重复出现")
    return findings, skipped


def blocking_findings(findings: Dict[str, List[Finding]]) -> List[Finding]:
    return [finding for axis, _ in AXES for finding in findings[axis] if finding.level in BLOCKING_LEVELS]


def conclusion_of(findings: Dict[str, List[Finding]]) -> str:
    return "有阻塞问题" if blocking_findings(findings) else "无阻塞问题"


def most_severe(rows: List[Finding]) -> Optional[Finding]:
    return min(rows, key=lambda row: (LEVELS.index(row.level), row.id)) if rows else None


def render_review(fields: Dict[str, str], body: str) -> str:
    header = [REVIEW_TITLE, ""] + [f"- {name}：{value}" for name, value in fields.items()]
    return "\n".join(header) + "\n\n" + body.strip() + "\n"


def render_summary(review: str, fields: Dict[str, str], findings: Dict[str, List[Finding]],
                   skipped: Dict[str, str]) -> str:
    lines = [f"## Issue Review：{review}", "", f"- 审查：{review}"]
    lines += [f"- {name}：{value}" for name, value in fields.items()]
    for prefix, name in AXES:
        if prefix in skipped:
            lines.append(f"- {name}方向：未审查：{skipped[prefix]}")
            continue
        rows = findings[prefix]
        top = most_severe(rows)
        worst = f"{top.id}（{top.level}）：{top.text}" if top else "无"
        lines.append(f"- {name}方向：{len(rows)} 项，最严重：{worst}")
    lines += ["", "### 阻塞问题", ""]
    blocking = blocking_findings(findings)
    lines += [f"- {f.id}（{f.level}）：{f.location}：{f.text}" for f in blocking] or ["- 无"]
    return "\n".join(lines) + "\n"
