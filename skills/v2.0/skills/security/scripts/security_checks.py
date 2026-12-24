#!/usr/bin/env python3
"""安全报告的最小校验原语，供技能示例和测试复用。"""

from __future__ import annotations

from typing import Mapping

NO_FINDINGS_OUTPUT = "未发现符合阈值的 HIGH 或 MEDIUM 漏洞。"
FORMAL_FINDING_FIELDS = (
    "id",
    "severity",
    "confidence",
    "category",
    "title",
    "location",
    "description",
    "exploit_path",
    "impact",
    "recommendation",
)


def render_no_findings() -> str:
    return NO_FINDINGS_OUTPUT


def validate_formal_finding(finding: Mapping[str, str]) -> list[str]:
    errors: list[str] = []
    for field in FORMAL_FINDING_FIELDS:
        if not str(finding.get(field, "")).strip():
            errors.append(f"missing field: {field}")
    if str(finding.get("severity", "")).upper() not in {"HIGH", "MEDIUM"}:
        errors.append("severity must be HIGH or MEDIUM")
    if str(finding.get("confidence", "")).upper() not in {"HIGH", "MEDIUM"}:
        errors.append("confidence must be HIGH or MEDIUM")
    return errors
