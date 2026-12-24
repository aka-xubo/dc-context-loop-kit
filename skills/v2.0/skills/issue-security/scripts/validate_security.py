#!/usr/bin/env python3
"""Issue Security 结构化结果校验。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "1.0"
STATUSES = {"reviewed", "not_applicable", "excluded", "unavailable"}
CHECK_STATUSES = {"reviewed", "not_applicable", "unavailable"}
SEVERITIES = {"CRITICAL", "HIGH", "MEDIUM"}
CONFIDENCES = {"HIGH", "MEDIUM"}
CONCLUSION_STATUSES = {
    "high_risk",
    "medium_risk",
    "needs_validation",
    "complete_no_findings",
    "incomplete_scope",
}
FORMAL_FIELDS = (
    "id",
    "severity",
    "confidence",
    "category",
    "title",
    "location",
    "attacker",
    "preconditions",
    "controllable_input",
    "data_flow",
    "existing_controls",
    "evidence",
    "exploit_path",
    "impact",
    "recommendation",
    "introduced_or_amplified",
    "independent_review",
)
VALIDATION_FIELDS = (
    "id",
    "risk_signal",
    "location",
    "missing_evidence",
    "confirmation_steps",
    "potential_impact",
)
REJECTED_FIELDS = ("id", "signal", "location", "reason", "evidence")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _nonempty(value: Any) -> bool:
    if _text(value):
        return True
    if isinstance(value, list):
        return bool(value) and all(_text(item) or isinstance(item, dict) for item in value)
    return False


def _object(value: Any, name: str, errors: list[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        errors.append(f"{name} 必须是对象")
        return {}
    return value


def _list(value: Any, name: str, errors: list[str]) -> list[Any]:
    if not isinstance(value, list):
        errors.append(f"{name} 必须是数组")
        return []
    return value


def _required_text(obj: dict[str, Any], field: str, prefix: str, errors: list[str]) -> None:
    if not _text(obj.get(field)):
        errors.append(f"{prefix}.{field} 不能为空")


def _validate_scope(scope: dict[str, Any], errors: list[str]) -> None:
    for field in ("base", "head"):
        _required_text(scope, field, "scope", errors)
    if not isinstance(scope.get("complete"), bool):
        errors.append("scope.complete 必须是布尔值")
    scope_paths: dict[str, str] = {}
    for field in ("included_files", "excluded_files", "omitted_files"):
        rows = _list(scope.get(field), f"scope.{field}", errors)
        for index, row in enumerate(rows):
            if not _text(row):
                errors.append(f"scope.{field}[{index}] 必须是非空路径")
                continue
            previous = scope_paths.get(row)
            if previous:
                errors.append(f"scope 路径重复或同时出现在多个集合：{row}（{previous}、{field}）")
            else:
                scope_paths[row] = field
    if scope.get("complete") is True and scope.get("omitted_files"):
        errors.append("scope.complete 为 true 时不能列出 scope.omitted_files")


def _validate_coverage(
    coverage: list[Any], scope: dict[str, Any], errors: list[str]
) -> None:
    paths: set[str] = set()
    for index, row in enumerate(coverage):
        item = _object(row, f"coverage[{index}]", errors)
        _required_text(item, "path", f"coverage[{index}]", errors)
        _required_text(item, "status", f"coverage[{index}]", errors)
        _required_text(item, "reason", f"coverage[{index}]", errors)
        if _text(item.get("path")):
            if item["path"] in paths:
                errors.append(f"coverage 路径重复：{item['path']}")
            paths.add(item["path"])
        if item.get("status") not in STATUSES:
            errors.append(f"coverage[{index}].status 必须是 {sorted(STATUSES)}")
    included = set(scope.get("included_files", []))
    excluded = set(scope.get("excluded_files", []))
    omitted = set(scope.get("omitted_files", []))
    expected = included | excluded | omitted
    missing = sorted(expected - paths)
    if missing:
        errors.append(f"coverage 缺少 scope 文件：{', '.join(missing)}")
    extra = sorted(paths - expected)
    if extra:
        errors.append(f"coverage 存在 scope 未列出的路径：{', '.join(extra)}")
    for index, row in enumerate(coverage):
        if not isinstance(row, dict) or not _text(row.get("path")):
            continue
        path = row["path"]
        status = row.get("status")
        if path in excluded and status != "excluded":
            errors.append(f"coverage[{index}] 的排除文件必须使用 excluded：{path}")
        if path in omitted and status != "unavailable":
            errors.append(f"coverage[{index}] 的未覆盖文件必须使用 unavailable：{path}")
        if path in included and status not in {"reviewed", "not_applicable"}:
            errors.append(f"coverage[{index}] 的纳入文件必须使用 reviewed 或 not_applicable：{path}")
    if not scope.get("complete", False) and not scope.get("omitted_files"):
        errors.append("scope.complete 为 false 时必须列出 scope.omitted_files")


def _validate_checks(checks: list[Any], errors: list[str]) -> None:
    if not checks:
        errors.append("checks 不能为空，至少记录一个检查类别")
    categories: set[str] = set()
    for index, row in enumerate(checks):
        item = _object(row, f"checks[{index}]", errors)
        for field in ("category", "status", "evidence", "summary"):
            _required_text(item, field, f"checks[{index}]", errors)
        if item.get("status") not in CHECK_STATUSES:
            errors.append(f"checks[{index}].status 必须是 {sorted(CHECK_STATUSES)}")
        if _text(item.get("category")):
            if item["category"] in categories:
                errors.append(f"checks.category 重复：{item['category']}")
            categories.add(item["category"])


def _validate_formal(rows: list[Any], errors: list[str]) -> set[str]:
    ids: set[str] = set()
    for index, row in enumerate(rows):
        item = _object(row, f"confirmed[{index}]", errors)
        for field in FORMAL_FIELDS:
            if field == "introduced_or_amplified":
                if item.get(field) is not True:
                    errors.append(
                        f"confirmed[{index}].introduced_or_amplified 必须为 true"
                    )
            elif field == "independent_review":
                review = _object(item.get(field), f"confirmed[{index}].independent_review", errors)
                for review_field in ("status", "evidence"):
                    _required_text(
                        review,
                        review_field,
                        f"confirmed[{index}].independent_review",
                        errors,
                    )
            elif not _nonempty(item.get(field)):
                errors.append(f"confirmed[{index}].{field} 不能为空")
        if item.get("severity") not in SEVERITIES:
            errors.append(f"confirmed[{index}].severity 必须是 {sorted(SEVERITIES)}")
        if item.get("confidence") not in CONFIDENCES:
            errors.append(f"confirmed[{index}].confidence 必须是 {sorted(CONFIDENCES)}")
        if _text(item.get("id")):
            ids.add(item["id"])
    return ids


def _validate_rows(
    rows: list[Any], fields: Iterable[str], prefix: str, errors: list[str]
) -> set[str]:
    ids: set[str] = set()
    for index, row in enumerate(rows):
        item = _object(row, f"{prefix}[{index}]", errors)
        for field in fields:
            _required_text(item, field, f"{prefix}[{index}]", errors)
        if _text(item.get("id")):
            ids.add(item["id"])
    return ids


def validate_result(data: Any, issue: str | None = None) -> list[str]:
    errors: list[str] = []
    root = _object(data, "result", errors)
    for field in (
        "schema_version",
        "issue",
        "mode",
        "metadata",
        "scope",
        "threat_model",
        "coverage",
        "checks",
        "confirmed",
        "needs_validation",
        "rejected",
        "conclusion",
    ):
        if field not in root:
            errors.append(f"缺少顶层字段：{field}")
    if root.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version 必须为 {SCHEMA_VERSION}")
    if issue and root.get("issue") != issue:
        errors.append(f"result.issue 必须为 {issue}")
    if root.get("mode") != "diff":
        errors.append("mode 必须为 diff")
    metadata = _object(root.get("metadata"), "metadata", errors)
    for field in ("plan", "impl", "branch", "commit", "commits"):
        if field == "commits":
            rows = _list(metadata.get(field), "metadata.commits", errors)
            if not rows:
                errors.append("metadata.commits 不能为空")
            for index, row in enumerate(rows):
                if not _text(row):
                    errors.append(f"metadata.commits[{index}] 必须是非空 commit")
        else:
            _required_text(metadata, field, "metadata", errors)
    scope = _object(root.get("scope"), "scope", errors)
    _validate_scope(scope, errors)
    threat = _object(root.get("threat_model"), "threat_model", errors)
    for field in ("assets", "actors", "boundaries", "assumptions"):
        rows = _list(threat.get(field), f"threat_model.{field}", errors)
        if not rows:
            errors.append(f"threat_model.{field} 不能为空")
        for index, row in enumerate(rows):
            if not _text(row):
                errors.append(f"threat_model.{field}[{index}] 必须是非空文本")
    coverage = _list(root.get("coverage"), "coverage", errors)
    _validate_coverage(coverage, scope, errors)
    checks = _list(root.get("checks"), "checks", errors)
    _validate_checks(checks, errors)
    confirmed = _list(root.get("confirmed"), "confirmed", errors)
    needs = _list(root.get("needs_validation"), "needs_validation", errors)
    rejected = _list(root.get("rejected"), "rejected", errors)
    all_ids: set[str] = set()
    for ids in (
        _validate_formal(confirmed, errors),
        _validate_rows(needs, VALIDATION_FIELDS, "needs_validation", errors),
        _validate_rows(rejected, REJECTED_FIELDS, "rejected", errors),
    ):
        duplicates = all_ids & ids
        if duplicates:
            errors.append(f"发现编号重复：{', '.join(sorted(duplicates))}")
        all_ids.update(ids)
    conclusion = _object(root.get("conclusion"), "conclusion", errors)
    for field in ("status", "text"):
        _required_text(conclusion, field, "conclusion", errors)
    if conclusion.get("status") not in CONCLUSION_STATUSES:
        errors.append(f"conclusion.status 必须是 {sorted(CONCLUSION_STATUSES)}")
    if any(row.get("severity") == "CRITICAL" or row.get("severity") == "HIGH" for row in confirmed if isinstance(row, dict)):
        if conclusion.get("status") != "high_risk":
            errors.append("存在 CRITICAL/HIGH 正式发现时 conclusion.status 必须为 high_risk")
    elif any(row.get("severity") == "MEDIUM" for row in confirmed if isinstance(row, dict)):
        if conclusion.get("status") != "medium_risk":
            errors.append("存在 MEDIUM 正式发现时 conclusion.status 必须为 medium_risk")
    elif needs:
        if conclusion.get("status") != "needs_validation":
            errors.append("存在 needs_validation 且无正式发现时 conclusion.status 必须为 needs_validation")
    elif scope.get("complete") is True and not any(
        isinstance(row, dict) and row.get("status") == "unavailable" for row in checks
    ):
        if conclusion.get("status") != "complete_no_findings":
            errors.append("完整范围且无正式发现时 conclusion.status 必须为 complete_no_findings")
    elif conclusion.get("status") != "incomplete_scope":
        errors.append("范围不完整或检查不可用且无正式发现时 conclusion.status 必须为 incomplete_scope")
    return errors


def load_and_validate(path: Path, issue: str | None = None) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    errors = validate_result(data, issue)
    if errors:
        raise ValueError("\n".join(errors))
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="校验 Issue Security 结构化结果")
    parser.add_argument("result", type=Path)
    parser.add_argument("--issue")
    args = parser.parse_args()
    try:
        data = load_and_validate(args.result, args.issue)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"校验失败：{exc}")
        return 1
    print(json.dumps({"valid": True, "issue": data["issue"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
