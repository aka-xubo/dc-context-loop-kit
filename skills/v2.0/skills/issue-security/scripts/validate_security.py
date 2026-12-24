#!/usr/bin/env python3
"""校验 security-body.md，按发现和覆盖情况计算审查结论。"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

FINDING_FIELDS = {
    "正式发现": (
        "严重性", "置信度", "类别", "位置", "攻击者", "前置条件", "可控输入",
        "数据流", "现有控制", "证据", "利用路径", "影响", "归因", "修复建议", "独立复核",
    ),
    "待验证风险": ("位置", "缺失证据", "确认步骤", "潜在影响"),
    "已驳回候选": ("位置", "理由", "证据"),
}
SECTIONS = ("审查范围", "威胁模型", "覆盖清单", "安全检查", *FINDING_FIELDS, "结论和限制")
FILE_ROW = re.compile(r"- `([^`]+)`[：:]\s*(reviewed|not_applicable|excluded|unavailable)[，,]\s*(\S.*)")
CHECK_ROW = re.compile(r"- (.+?)[：:]\s*(reviewed|not_applicable|unavailable)[，,]\s*(\S.*)（证据：(\S.*)）")


@dataclass
class Review:
    files: dict[str, str]
    checks: dict[str, str]
    confirmed: dict[str, str]
    pending: dict[str, str]
    rejected: int

    @property
    def complete(self) -> bool:
        return "unavailable" not in self.files.values() and "unavailable" not in self.checks.values()

    @property
    def conclusion(self) -> str:
        if any(level in {"CRITICAL", "HIGH"} for level in self.confirmed.values()):
            return "有高风险发现"
        if self.confirmed:
            return "有中风险发现"
        if self.pending:
            return "需要补充证据"
        if not self.complete:
            return "范围不完整"
        return "未发现达到阈值的安全漏洞"

    def totals(self) -> dict[str, str]:
        files = Counter(self.files.values())
        return {
            "结论": self.conclusion,
            "覆盖完整": "是" if self.complete else "否",
            "文件": f"纳入 {files['reviewed'] + files['not_applicable']} · 排除 {files['excluded']} · 未覆盖 {files['unavailable']}",
            "检查类别": " · ".join(f"{key} {count}" for key, count in Counter(self.checks.values()).items()),
            "正式发现": str(len(self.confirmed)),
            "待验证风险": str(len(self.pending)),
            "已驳回候选": str(self.rejected),
        }


def split_sections(lines: list[str], marker: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in lines:
        if line.startswith(marker):
            current = line[len(marker):].strip()
            if current in sections:
                raise ValueError(f"小节重复：{current}")
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return sections


def fields(lines: list[str], name: str, required: tuple[str, ...]) -> dict[str, str]:
    values = {}
    for line in lines:
        match = re.fullmatch(r"- ([^：:]+)[：:]\s*(\S.*)", line)
        if not match:
            raise ValueError(f"{name} 字段格式错误：{line}")
        key, value = match.groups()
        key = key.strip()
        if key in values:
            raise ValueError(f"{name} 字段重复：{key}")
        values[key] = value
    for key in required:
        if key not in values:
            raise ValueError(f"{name} 缺少字段：{key}")
    return values


def statuses(lines: list[str], name: str, pattern: re.Pattern) -> dict[str, str]:
    result = {}
    for line in lines:
        match = pattern.fullmatch(line)
        if not match or not match[1].strip():
            raise ValueError(f"{name} 行格式错误：{line}")
        key = match[1].strip()
        if key in result:
            raise ValueError(f"{name} 重复：{key}")
        result[key] = match[2]
    return result


def parse_body(body: str) -> Review:
    lines = [line.rstrip() for line in body.splitlines() if line.strip()]
    sections = split_sections(lines, "### ")
    for name in SECTIONS:
        if not sections.get(name):
            raise ValueError(f"审查记录缺少小节或内容：### {name}")
    for name in sections:
        if name not in SECTIONS:
            raise ValueError(f"未知小节：### {name}")
    scope_lines = sections["审查范围"]
    scope_subsections = split_sections(scope_lines, "#### ")
    scope_header_lines = []
    for line in scope_lines:
        if line.startswith("#### "):
            break
        scope_header_lines.append(line)
    scope_values = fields(
        scope_header_lines,
        "审查范围",
        ("基线", "头 Commit", "覆盖完整"),
    )
    if scope_values["覆盖完整"] not in {"是", "否"}:
        raise ValueError("审查范围.覆盖完整必须为“是”或“否”")
    scope_statuses = {}
    for heading, expected in (("纳入文件", {"reviewed", "not_applicable"}), ("排除文件", {"excluded"}), ("未覆盖文件", {"unavailable"})):
        if heading not in scope_subsections:
            raise ValueError(f"审查范围缺少“#### {heading}”")
        rows = scope_subsections[heading]
        if rows == ["- 无"]:
            continue
        for line in rows:
            match = FILE_ROW.fullmatch(line)
            if not match or match[2] not in expected:
                raise ValueError(f"审查范围.{heading} 行格式错误：{line}")
            if match[1] in scope_statuses:
                raise ValueError(f"审查范围文件重复：{match[1]}")
            scope_statuses[match[1]] = match[2]
    if scope_values["覆盖完整"] == "是" and "未覆盖文件" in scope_subsections and scope_subsections["未覆盖文件"] != ["- 无"]:
        raise ValueError("覆盖完整为“是”时不能列出未覆盖文件")
    if scope_values["覆盖完整"] == "否" and scope_subsections["未覆盖文件"] == ["- 无"]:
        raise ValueError("覆盖完整为“否”时必须列出未覆盖文件")

    threat_subsections = split_sections(sections["威胁模型"], "#### ")
    for heading in ("资产", "攻击者", "边界和数据流", "假设"):
        if heading not in threat_subsections or threat_subsections[heading] == ["- 无"]:
            raise ValueError(f"威胁模型缺少内容：#### {heading}")
        if any(not line.startswith("- ") for line in threat_subsections[heading]):
            raise ValueError(f"威胁模型.{heading} 必须使用无序列表")
    files = statuses(sections["覆盖清单"], "覆盖清单", FILE_ROW)
    if set(files) != set(scope_statuses):
        raise ValueError("覆盖清单必须逐项对应审查范围中的文件")
    checks = statuses(sections["安全检查"], "安全检查", CHECK_ROW)
    if not checks:
        raise ValueError("安全检查至少记录一个检查类别")
    review = Review(files, checks, {}, {}, 0)
    seen = set()
    for name, required in FINDING_FIELDS.items():
        if sections[name] == ["- 无"]:
            continue
        for title, rows in split_sections(sections[name], "#### ").items():
            match = re.fullmatch(r"(S[1-9]\d*)\s+\S.*", title)
            if not match:
                raise ValueError(f"{name} 标题应为“#### S<编号> <摘要>”：{title}")
            number = match[1]
            if number in seen:
                raise ValueError(f"发现编号重复：{number}")
            seen.add(number)
            values = fields(rows, number, required)
            if name == "正式发现":
                if values["严重性"] not in {"CRITICAL", "HIGH", "MEDIUM"}:
                    raise ValueError(f"{number} 严重性应为 CRITICAL、HIGH 或 MEDIUM")
                if values["置信度"] not in {"HIGH", "MEDIUM"}:
                    raise ValueError(f"{number} 置信度应为 HIGH 或 MEDIUM")
                if not re.fullmatch(r"(新增|放大)[，,]\s*\S.*", values["归因"]):
                    raise ValueError(f"{number} 归因需说明本次新增或放大的依据")
                if not re.fullmatch(r"已确认[，,]\s*\S.*", values["独立复核"]):
                    raise ValueError(f"{number} 独立复核需写明确认依据")
                review.confirmed[number] = values["严重性"]
            elif name == "待验证风险":
                if "严重性" in values:
                    raise ValueError(f"{number} 待验证风险不能分配严重性")
                review.pending[number] = values["缺失证据"]
            else:
                review.rejected += 1
    conclusion = fields(sections["结论和限制"], "结论和限制", ("结论", "说明"))
    if conclusion["结论"] != review.conclusion:
        raise ValueError(f"结论与审查记录不一致：应为“{review.conclusion}”")
    return review


def main() -> int:
    parser = argparse.ArgumentParser(description="校验安全审查记录")
    parser.add_argument("body", type=Path)
    args = parser.parse_args()
    try:
        review = parse_body(args.body.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(review.conclusion)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
