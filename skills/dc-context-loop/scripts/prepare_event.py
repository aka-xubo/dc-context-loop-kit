#!/usr/bin/env python3
from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

import spec_reader

BLOCK_RE = re.compile(
    r"<!-- DEEP_CREW_EVENT_START -->\s*```yaml\s*(.*?)\s*```\s*<!-- DEEP_CREW_EVENT_END -->",
    re.DOTALL,
)
DELIVERY_PROOF_BLOCK_RE = re.compile(
    r"<!-- DELIVERY_PROOF_YAML_START -->\s*```yaml\s*(.*?)\s*```\s*<!-- DELIVERY_PROOF_YAML_END -->",
    re.DOTALL,
)
EVENT_ID_RE = re.compile(r"^EVT-[A-Za-z0-9_-]+$")
EVENT_ID_TEXT_RE = re.compile(r"event_id：`(EVT-[A-Za-z0-9_-]+)`")
SUBJECT_ID_RE = re.compile(r"^(SPEC|IMP|ACC)-[A-Za-z0-9_-]+$")
SPEC_NUMERIC_RE = re.compile(r"^SPEC-([0-9]{3})$")
IMP_NUMERIC_RE = re.compile(r"^IMP-([0-9]{3})-([0-9]{2,})$")
ACC_TARGETED_NUMERIC_RE = re.compile(r"^ACC-([0-9]{3})-([0-9]{2})-([0-9]{2,})$")
ACC_FULL_NUMERIC_RE = re.compile(r"^ACC-ALL-([0-9]{2,})$")
REQ_ID_RE = re.compile(r"^REQ-[A-Za-z0-9_-]+$")
ISSUE_NO_RE = re.compile(r"^[A-Z][A-Z0-9]*-[1-9][0-9]*$")
DEP_ID_RE = re.compile(r"^DEP-[A-Za-z0-9_-]+$")
SCN_ID_RE = re.compile(r"^SCN-[A-Za-z0-9_-]+$")
CHK_ID_RE = re.compile(r"^CHK-[A-Za-z0-9_-]+$")
AST_ID_RE = re.compile(r"^AST-[A-Za-z0-9_-]+$")
THEN_ID_RE = re.compile(r"^THEN-[A-Za-z0-9_-]+$")
GIT_COMMIT_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
NODES = {"REQ", "SPEC", "IMPLEMENTATION", "ACCEPTANCE"}
IMPLEMENTATION_KINDS = {"behavior_slice", "engineering_slice", "readiness_slice"}
CHANGE_SURFACE_FIELDS = (
    "production_files", "test_files", "scripts", "new_interfaces", "changed_interfaces",
    "database_changes", "configuration_changes", "dependency_changes", "external_contract_changes",
)
RUN_EXECUTION_TYPES = {"unit", "api", "ui", "e2e", "app_start", "cleanup"}
RUN_PURPOSES = {"feature_verification", "regression", "test_data_management"}
RUN_SCOPES = {"focused", "module", "impacted", "full"}


class EventError(Exception):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise EventError(message)


def nonempty(value: Any, label: str) -> str:
    require(isinstance(value, str) and value.strip(), f"{label} 必须是非空字符串")
    return value.strip()


def validate_numeric_or_legacy_id(value: Any, prefix: str, label: str) -> None:
    require(isinstance(value, str) and value.startswith(prefix + "-"), f"{label} 必须为 {prefix}-*")
    suffix = value[len(prefix) + 1:]
    if suffix.isdigit():
        require(re.fullmatch(r"[0-9]{3}", suffix) is not None, f"{label} 的数字编号必须为三位")


def ensure_keys(value: dict[str, Any], allowed: set[str], label: str) -> None:
    unknown = sorted(set(value) - allowed)
    require(not unknown, f"{label} 存在未定义字段: {', '.join(unknown)}")


def parse_document(path: Path) -> dict[str, Any]:
    require(path.is_file(), f"事件文件不存在: {path}")
    raw = path.read_text(encoding="utf-8")
    match = BLOCK_RE.search(raw)
    data = yaml.safe_load(match.group(1) if match else raw)
    require(isinstance(data, dict), "事件文档必须是对象")
    require(data.get("document_type") == "deep_crew_delivery_event", "document_type 非法")
    event = data.get("event")
    require(isinstance(event, dict), "event 必须是对象")
    return event


def string_list(value: Any, label: str, *, nonempty_items: bool = True) -> list[str]:
    require(isinstance(value, list), f"{label} 必须是数组")
    if nonempty_items:
        for index, item in enumerate(value):
            nonempty(item, f"{label}[{index}]")
    return value


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def validate_requirement(requirement: Any) -> None:
    require(isinstance(requirement, dict), "REQ 缺少完整 requirement")
    common_fields = {"id", "title", "statement", "business_outcomes", "scope", "constraints", "open_questions"}
    canonical_fields = common_fields | {"issue_no", "dependencies"}
    require(set(requirement) in {frozenset(common_fields), frozenset(canonical_fields)}, "requirement 必须使用完整历史结构或统一 REQ 结构，不能混用或缺字段")
    for field in common_fields:
        require(field in requirement, f"requirement 缺少字段: {field}")
    require(isinstance(requirement["id"], str) and REQ_ID_RE.fullmatch(requirement["id"]), "requirement.id 必须为 REQ-*")
    if set(requirement) == canonical_fields:
        require(isinstance(requirement["issue_no"], str) and ISSUE_NO_RE.fullmatch(requirement["issue_no"]), "requirement.issue_no 格式非法")
    nonempty(requirement["title"], "requirement.title")
    nonempty(requirement["statement"], "requirement.statement")
    outcomes = string_list(requirement["business_outcomes"], "requirement.business_outcomes")
    require(outcomes, "requirement.business_outcomes 必须是非空数组")
    scope = requirement["scope"]
    require(isinstance(scope, dict), "requirement.scope 必须是对象")
    string_list(scope.get("included"), "requirement.scope.included")
    string_list(scope.get("excluded"), "requirement.scope.excluded")
    string_list(requirement["constraints"], "requirement.constraints")
    dependencies = requirement.get("dependencies", [])
    require(isinstance(dependencies, list), "requirement.dependencies 必须是数组")
    dependency_ids: set[str] = set()
    for index, dependency in enumerate(dependencies):
        require(isinstance(dependency, dict), f"requirement.dependencies[{index}] 必须是对象")
        ensure_keys(dependency, {"id", "description", "related_requirement_id"}, f"requirement.dependencies[{index}]")
        for field in ("id", "description", "related_requirement_id"):
            require(field in dependency, f"requirement.dependencies[{index}] 缺少字段: {field}")
        dependency_id = dependency["id"]
        require(isinstance(dependency_id, str) and DEP_ID_RE.fullmatch(dependency_id), f"requirement.dependencies[{index}].id 必须为 DEP-*")
        require(dependency_id not in dependency_ids, f"requirement.dependencies ID 重复: {dependency_id}")
        dependency_ids.add(dependency_id)
        nonempty(dependency["description"], f"requirement.dependencies[{index}].description")
        related = dependency["related_requirement_id"]
        require(related is None or (isinstance(related, str) and REQ_ID_RE.fullmatch(related)), f"requirement.dependencies[{index}].related_requirement_id 非法")
    string_list(requirement["open_questions"], "requirement.open_questions")


REQ_BUSINESS_FIELDS = (
    "id", "issue_no", "title", "statement", "business_outcomes", "scope",
    "constraints", "dependencies", "open_questions",
)


def load_requirement_draft(path: Path) -> dict[str, Any]:
    require(path.is_file(), f"REQ 草案文件不存在: {path}")
    raw = path.read_text(encoding="utf-8")
    match = DELIVERY_PROOF_BLOCK_RE.search(raw)
    require(match is not None, f"REQ 草案缺少 Delivery Proof YAML 机器块: {path}")
    document = yaml.safe_load(match.group(1))
    require(isinstance(document, dict) and document.get("document_type") == "requirement", "REQ 草案 document_type 必须为 requirement")
    requirement = document.get("requirement")
    require(isinstance(requirement, dict), "REQ 草案缺少 requirement")
    required = set(REQ_BUSINESS_FIELDS) | {"status", "release_notes", "source_refs", "confirmation"}
    ensure_keys(requirement, required, "REQ 草案 requirement")
    for field in required:
        require(field in requirement, f"REQ 草案 requirement 缺少字段: {field}")
    validate_requirement({field: requirement[field] for field in REQ_BUSINESS_FIELDS})
    require(requirement["status"] in {"DRAFT", "CONFIRMED", "SATISFIED"}, "REQ 草案 requirement.status 非法")
    nonempty(requirement["release_notes"], "REQ 草案 requirement.release_notes")
    require(isinstance(requirement["source_refs"], list), "REQ 草案 requirement.source_refs 必须是数组")
    return requirement


def value_differences(expected: Any, actual: Any, path: str) -> list[str]:
    if type(expected) is not type(actual):
        return [f"{path}: 草案={expected!r}，事件={actual!r}"]
    if isinstance(expected, dict):
        differences: list[str] = []
        for key in sorted(set(expected) | set(actual)):
            child = f"{path}.{key}"
            if key not in expected or key not in actual:
                differences.append(f"{child}: 草案或事件缺少字段")
            else:
                differences.extend(value_differences(expected[key], actual[key], child))
        return differences
    if isinstance(expected, list):
        differences = []
        if len(expected) != len(actual):
            differences.append(f"{path}: 草案长度={len(expected)}，事件长度={len(actual)}")
        for index, (left, right) in enumerate(zip(expected, actual)):
            differences.extend(value_differences(left, right, f"{path}[{index}]"))
        return differences
    return [] if expected == actual else [f"{path}: 草案={expected!r}，事件={actual!r}"]


def validate_req_draft_consistency(event: dict[str, Any], path: Path) -> None:
    draft = load_requirement_draft(path)
    expected = {field: draft[field] for field in REQ_BUSINESS_FIELDS}
    expected["release_notes"] = draft["release_notes"]
    actual = {field: event["requirement"][field] for field in REQ_BUSINESS_FIELDS}
    actual["release_notes"] = event["reason"]
    differences = value_differences(expected, actual, "requirement")
    require(not differences, "REQ 草案与待发布事件业务内容不一致：" + "；".join(differences))


def validate_specification(specification: Any) -> None:
    require(isinstance(specification, dict), "SPEC 缺少完整 specification")
    require("requirement_ref" in specification, "specification 缺少字段: requirement_ref")
    require(isinstance(specification["requirement_ref"], str) and REQ_ID_RE.fullmatch(specification["requirement_ref"]), "specification.requirement_ref 必须为 REQ-*")
    if "changes" in specification:
        validate_specification_delta(specification)
        return
    ensure_keys(specification, {"requirement_ref", "scenarios", "checks", "assertions", "semantic_review", "open_questions"}, "specification")
    for field in ("requirement_ref", "scenarios", "checks", "assertions", "open_questions"):
        require(field in specification, f"specification 缺少字段: {field}")
    require(isinstance(specification["requirement_ref"], str) and REQ_ID_RE.fullmatch(specification["requirement_ref"]), "specification.requirement_ref 必须为 REQ-*")
    scenarios = specification["scenarios"]
    checks = specification["checks"]
    assertions = specification["assertions"]
    require(isinstance(scenarios, list) and scenarios, "specification.scenarios 必须是非空数组")
    require(isinstance(checks, list) and checks, "specification.checks 必须是非空数组")
    require(isinstance(assertions, list) and assertions, "specification.assertions 必须是非空数组")
    string_list(specification["open_questions"], "specification.open_questions")

    scenario_ids = []
    outcome_refs = set()
    for index, scenario in enumerate(scenarios):
        require(isinstance(scenario, dict), f"scenarios[{index}] 必须是对象")
        for field in ("id", "title", "business_result", "given", "when", "then", "delivery_surfaces"):
            require(field in scenario, f"scenarios[{index}] 缺少字段: {field}")
        validate_numeric_or_legacy_id(scenario["id"], "SCN", f"scenarios[{index}].id")
        nonempty(scenario["title"], f"scenarios[{index}].title")
        nonempty(scenario["business_result"], f"scenarios[{index}].business_result")
        string_list(scenario["given"], f"scenarios[{index}].given")
        nonempty(scenario["when"], f"scenarios[{index}].when")
        require(isinstance(scenario["then"], list) and scenario["then"], f"scenarios[{index}].then 必须是非空数组")
        string_list(scenario["delivery_surfaces"], f"scenarios[{index}].delivery_surfaces")
        then_ids = []
        for then_index, outcome in enumerate(scenario["then"]):
            require(isinstance(outcome, dict), f"scenarios[{index}].then[{then_index}] 必须是对象")
            require(isinstance(outcome.get("id"), str) and THEN_ID_RE.fullmatch(outcome["id"]), f"scenarios[{index}].then[{then_index}].id 必须为 THEN-*")
            nonempty(outcome.get("statement"), f"scenarios[{index}].then[{then_index}].statement")
            then_ids.append(outcome["id"])
            outcome_refs.add(f"{scenario['id']}.{outcome['id']}")
        require(len(then_ids) == len(set(then_ids)), f"scenarios[{index}] 的 THEN ID 不能重复")
        scenario_ids.append(scenario["id"])
    require(len(scenario_ids) == len(set(scenario_ids)), "specification.scenarios ID 不能重复")

    check_ids = []
    for index, check in enumerate(checks):
        require(isinstance(check, dict), f"checks[{index}] 必须是对象")
        for field in ("id", "scenario_ids", "verification_type", "responsibility", "required", "blocking"):
            require(field in check, f"checks[{index}] 缺少字段: {field}")
        validate_numeric_or_legacy_id(check["id"], "CHK", f"checks[{index}].id")
        require(isinstance(check["scenario_ids"], list) and check["scenario_ids"], f"checks[{index}].scenario_ids 必须是非空数组")
        require(set(check["scenario_ids"]).issubset(set(scenario_ids)), f"checks[{index}] 引用了当前 SPEC 中不存在的 SCN")
        require(check["verification_type"] in {"unit", "api", "ui", "e2e"}, f"checks[{index}].verification_type 非法")
        nonempty(check["responsibility"], f"checks[{index}].responsibility")
        require(isinstance(check["required"], bool), f"checks[{index}].required 必须是布尔值")
        require(isinstance(check["blocking"], bool), f"checks[{index}].blocking 必须是布尔值")
        check_ids.append(check["id"])
    require(len(check_ids) == len(set(check_ids)), "specification.checks ID 不能重复")

    assertion_ids = []
    for index, assertion in enumerate(assertions):
        require(isinstance(assertion, dict), f"assertions[{index}] 必须是对象")
        for field in ("id", "check_id", "outcome_refs", "assertion_type", "description"):
            require(field in assertion, f"assertions[{index}] 缺少字段: {field}")
        validate_numeric_or_legacy_id(assertion["id"], "AST", f"assertions[{index}].id")
        require(assertion["check_id"] in check_ids, f"assertions[{index}] 引用了当前 SPEC 中不存在的 CHK")
        require(isinstance(assertion["outcome_refs"], list) and assertion["outcome_refs"], f"assertions[{index}].outcome_refs 必须是非空数组")
        require(set(assertion["outcome_refs"]).issubset(outcome_refs), f"assertions[{index}] 引用了当前 SPEC 中不存在的结果")
        require(assertion["assertion_type"] in {"semantic", "predicate"}, f"assertions[{index}].assertion_type 非法")
        nonempty(assertion["description"], f"assertions[{index}].description")
        if assertion["assertion_type"] == "predicate":
            require(isinstance(assertion.get("predicate"), dict), f"assertions[{index}] 为 predicate 时必须定义 predicate")
        else:
            require("predicate" not in assertion, f"assertions[{index}] 为 semantic 时不能定义 predicate")
        assertion_ids.append(assertion["id"])
    require(len(assertion_ids) == len(set(assertion_ids)), "specification.assertions ID 不能重复")
    validate_spec_semantic_review(specification)


def specification_semantic_targets(specification: dict[str, Any]) -> set[str]:
    if "changes" not in specification:
        scenarios = specification.get("scenarios", [])
        assertions = specification.get("assertions", [])
    else:
        changes = specification["changes"]
        scenarios = changes["added"]["scenarios"] + changes["modified"]["scenarios"]
        assertions = changes["added"]["assertions"] + changes["modified"]["assertions"]
    return {
        f"{scenario['id']}.{outcome['id']}"
        for scenario in scenarios
        for outcome in scenario.get("then", [])
    } | {assertion["id"] for assertion in assertions}


def validate_spec_semantic_review(
    specification: dict[str, Any],
    *,
    required: bool = False,
    publish: bool = False,
) -> None:
    review = specification.get("semantic_review")
    if review is None:
        require(not required, "当前待处理 SPEC 必须包含 semantic_review")
        return
    require(isinstance(review, dict), "specification.semantic_review 必须是对象")
    ensure_keys(review, {"status", "items"}, "specification.semantic_review")
    require(review.get("status") in {"NEEDS_CONFIRMATION", "PASSED"}, "specification.semantic_review.status 非法")
    items = review.get("items")
    require(isinstance(items, list), "specification.semantic_review.items 必须是数组")
    expected = specification_semantic_targets(specification)
    if expected:
        require(bool(items), "specification.semantic_review.items 必须覆盖本次 THEN 和 AST")
    target_refs: list[str] = []
    has_new_rule = False
    for index, item in enumerate(items):
        label = f"specification.semantic_review.items[{index}]"
        require(isinstance(item, dict), f"{label} 必须是对象")
        ensure_keys(item, {"target_ref", "source_refs", "change_kind", "rationale"}, label)
        target_ref = nonempty(item.get("target_ref"), f"{label}.target_ref")
        require(
            re.fullmatch(r"(?:SCN-[A-Za-z0-9_-]+\.THEN-[A-Za-z0-9_-]+|AST-[A-Za-z0-9_-]+)", target_ref) is not None,
            f"{label}.target_ref 必须引用 THEN 或 AST",
        )
        source_refs = item.get("source_refs")
        require(isinstance(source_refs, list) and source_refs, f"{label}.source_refs 必须是非空数组")
        for source_index, source_ref in enumerate(source_refs):
            nonempty(source_ref, f"{label}.source_refs[{source_index}]")
        change_kind = item.get("change_kind")
        require(change_kind in {"INHERITED", "CLARIFIED", "NEW_RULE"}, f"{label}.change_kind 非法")
        nonempty(item.get("rationale"), f"{label}.rationale")
        has_new_rule = has_new_rule or change_kind == "NEW_RULE"
        target_refs.append(target_ref)
    require(len(target_refs) == len(set(target_refs)), "specification.semantic_review.target_ref 不能重复")
    require(
        set(target_refs) == expected,
        "specification.semantic_review 必须恰好覆盖本次全部 THEN 和 AST："
        f"缺失 {', '.join(sorted(expected - set(target_refs))) or '无'}；"
        f"多余 {', '.join(sorted(set(target_refs) - expected)) or '无'}",
    )
    if has_new_rule:
        require(review.get("status") == "NEEDS_CONFIRMATION", "包含 NEW_RULE 时 semantic_review.status 必须为 NEEDS_CONFIRMATION")
        require(bool(specification.get("open_questions")), "包含 NEW_RULE 时 specification.open_questions 必须非空")
    if publish:
        require(not has_new_rule, "包含 NEW_RULE 的 SPEC 只能作为待确认草案，不能正式发布")
        require(review.get("status") == "PASSED", "正式发布的 SPEC semantic_review.status 必须为 PASSED")


def validate_delta_scenario(scenario: Any, label: str) -> str:
    require(isinstance(scenario, dict), f"{label} 必须是对象")
    for field in ("id", "title", "business_result", "given", "when", "then", "delivery_surfaces"):
        require(field in scenario, f"{label} 缺少字段: {field}")
    validate_numeric_or_legacy_id(scenario["id"], "SCN", f"{label}.id")
    nonempty(scenario["title"], f"{label}.title")
    nonempty(scenario["business_result"], f"{label}.business_result")
    string_list(scenario["given"], f"{label}.given")
    nonempty(scenario["when"], f"{label}.when")
    require(isinstance(scenario["then"], list) and scenario["then"], f"{label}.then 必须是非空数组")
    string_list(scenario["delivery_surfaces"], f"{label}.delivery_surfaces")
    then_ids = []
    for index, outcome in enumerate(scenario["then"]):
        require(isinstance(outcome, dict), f"{label}.then[{index}] 必须是对象")
        require(isinstance(outcome.get("id"), str) and THEN_ID_RE.fullmatch(outcome["id"]), f"{label}.then[{index}].id 必须为 THEN-*")
        nonempty(outcome.get("statement"), f"{label}.then[{index}].statement")
        then_ids.append(outcome["id"])
    require(len(then_ids) == len(set(then_ids)), f"{label} 的 THEN ID 不能重复")
    return scenario["id"]


def validate_delta_check(check: Any, label: str) -> str:
    require(isinstance(check, dict), f"{label} 必须是对象")
    for field in ("id", "scenario_ids", "verification_type", "responsibility", "required", "blocking"):
        require(field in check, f"{label} 缺少字段: {field}")
    validate_numeric_or_legacy_id(check["id"], "CHK", f"{label}.id")
    require(isinstance(check["scenario_ids"], list) and check["scenario_ids"], f"{label}.scenario_ids 必须是非空数组")
    for scenario_id in check["scenario_ids"]:
        validate_numeric_or_legacy_id(scenario_id, "SCN", f"{label}.scenario_ids 包含非法 SCN ID")
    require(check["verification_type"] in {"unit", "api", "ui", "e2e"}, f"{label}.verification_type 非法")
    nonempty(check["responsibility"], f"{label}.responsibility")
    require(isinstance(check["required"], bool), f"{label}.required 必须是布尔值")
    require(isinstance(check["blocking"], bool), f"{label}.blocking 必须是布尔值")
    return check["id"]


def validate_delta_assertion(assertion: Any, label: str) -> str:
    require(isinstance(assertion, dict), f"{label} 必须是对象")
    for field in ("id", "check_id", "outcome_refs", "assertion_type", "description"):
        require(field in assertion, f"{label} 缺少字段: {field}")
    validate_numeric_or_legacy_id(assertion["id"], "AST", f"{label}.id")
    validate_numeric_or_legacy_id(assertion["check_id"], "CHK", f"{label}.check_id")
    require(isinstance(assertion["outcome_refs"], list) and assertion["outcome_refs"], f"{label}.outcome_refs 必须是非空数组")
    for outcome_ref in assertion["outcome_refs"]:
        require(isinstance(outcome_ref, str) and re.fullmatch(r"SCN-[A-Za-z0-9_-]+\.THEN-[A-Za-z0-9_-]+", outcome_ref), f"{label}.outcome_refs 包含非法结果引用")
    require(assertion["assertion_type"] in {"semantic", "predicate"}, f"{label}.assertion_type 非法")
    nonempty(assertion["description"], f"{label}.description")
    return assertion["id"]


def validate_specification_delta(specification: dict[str, Any]) -> None:
    ensure_keys(specification, {"requirement_ref", "base_spec_ref", "changes", "semantic_review", "open_questions"}, "specification")
    for field in ("base_spec_ref", "changes", "open_questions"):
        require(field in specification, f"增量 specification 缺少字段: {field}")
    require(isinstance(specification["base_spec_ref"], str) and re.fullmatch(r"SPEC-[A-Za-z0-9_-]+", specification["base_spec_ref"]), "specification.base_spec_ref 必须为 SPEC-*")
    string_list(specification["open_questions"], "specification.open_questions")
    changes = specification["changes"]
    require(isinstance(changes, dict), "specification.changes 必须是对象")
    ensure_keys(changes, {"added", "modified", "removed"}, "specification.changes")
    for kind in ("added", "modified", "removed"):
        require(kind in changes, f"specification.changes 缺少字段: {kind}")
        require(isinstance(changes[kind], dict), f"specification.changes.{kind} 必须是对象")
        ensure_keys(changes[kind], {"scenarios", "checks", "assertions"}, f"specification.changes.{kind}")
        for object_type in ("scenarios", "checks", "assertions"):
            require(object_type in changes[kind], f"specification.changes.{kind} 缺少字段: {object_type}")
            require(isinstance(changes[kind][object_type], list), f"specification.changes.{kind}.{object_type} 必须是数组")

    validators = {
        "scenarios": validate_delta_scenario,
        "checks": validate_delta_check,
        "assertions": validate_delta_assertion,
    }
    ids_by_kind: dict[str, set[str]] = {"added": set(), "modified": set(), "removed": set()}
    for kind in ("added", "modified"):
        for object_type, validator in validators.items():
            for index, item in enumerate(changes[kind][object_type]):
                label = f"specification.changes.{kind}.{object_type}[{index}]"
                object_id = validator(item, label)
                require(object_id not in ids_by_kind[kind], f"增量 {kind} 中 ID 不能重复: {object_id}")
                ids_by_kind[kind].add(object_id)

    removed_patterns = {"scenarios": SCN_ID_RE, "checks": CHK_ID_RE, "assertions": AST_ID_RE}
    for object_type, pattern in removed_patterns.items():
        for index, object_id in enumerate(changes["removed"][object_type]):
            label = f"specification.changes.removed.{object_type}[{index}]"
            require(isinstance(object_id, str) and pattern.fullmatch(object_id), f"{label} 必须为合法 ID")
            require(object_id not in ids_by_kind["removed"], f"增量 removed 中 ID 不能重复: {object_id}")
            ids_by_kind["removed"].add(object_id)

    for object_type in removed_patterns:
        require(not (set(changes["removed"][object_type]) & ids_by_kind["added"]), f"删除对象不能同时新增: {object_type}")
        require(not (set(changes["removed"][object_type]) & ids_by_kind["modified"]), f"删除对象不能同时修改: {object_type}")

    require(any(ids_by_kind.values()), "增量 specification 至少需要一项变化")
    require(not (ids_by_kind["added"] & ids_by_kind["modified"]), "同一 ID 不能同时新增和修改")
    require(not (ids_by_kind["added"] & ids_by_kind["removed"]), "同一 ID 不能同时新增和删除")
    require(not (ids_by_kind["modified"] & ids_by_kind["removed"]), "同一 ID 不能同时修改和删除")
    validate_spec_semantic_review(specification)


def merge_specification(base: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    """Apply a validated SPEC delta to a complete base snapshot."""
    require("changes" not in base, "基础 SPEC 必须是完整快照")
    require("changes" in delta, "待合并 SPEC 必须是增量")
    require(base["requirement_ref"] == delta["requirement_ref"], "基础 SPEC 与增量 SPEC 的 requirement_ref 不一致")
    result = {
        "requirement_ref": base["requirement_ref"],
        "scenarios": copy.deepcopy(base["scenarios"]),
        "checks": copy.deepcopy(base["checks"]),
        "assertions": copy.deepcopy(base["assertions"]),
        "open_questions": copy.deepcopy(delta.get("open_questions", [])),
    }
    changes = delta["changes"]
    for object_type in ("scenarios", "checks", "assertions"):
        items = {item["id"]: item for item in result[object_type]}
        for object_id in changes["removed"][object_type]:
            items.pop(object_id, None)
        for item in changes["modified"][object_type]:
            items[item["id"]] = copy.deepcopy(item)
        for item in changes["added"][object_type]:
            items[item["id"]] = copy.deepcopy(item)
        result[object_type] = list(items.values())
    validate_specification(result)
    return result


def validate(event: dict[str, Any]) -> dict[str, Any]:
    event_id = nonempty(event.get("event_id"), "event.event_id")
    require(EVENT_ID_RE.fullmatch(event_id) is not None, "event_id 格式必须为 EVT-*")
    nonempty(event.get("created_at"), "event.created_at")
    nonempty(event.get("author"), "event.author")
    node = nonempty(event.get("node"), "event.node")
    require(node in NODES, f"node 非法: {node}")
    nonempty(event.get("reason"), "event.reason")
    common_fields = {"event_id", "created_at", "author", "node", "reason", "references"}
    node_fields = {
        "REQ": common_fields | {"requirement"},
        "SPEC": common_fields | {"subject_id", "specification"},
        "IMPLEMENTATION": common_fields | {"subject_id", "implementation", "impact"},
        "ACCEPTANCE": common_fields | {"subject_id", "acceptance", "impact"},
    }
    ensure_keys(event, node_fields[node], "event")
    subject_id = event.get("subject_id")
    if node == "REQ":
        validate_requirement(event.get("requirement"))
        subject_id = None
    elif node == "SPEC":
        subject_id = nonempty(subject_id, "event.subject_id")
        require(SUBJECT_ID_RE.fullmatch(subject_id) is not None, "subject_id 格式非法")
        require(subject_id.startswith("SPEC-"), f"{node} 节点不能使用 subject_id: {subject_id}")
        validate_specification(event.get("specification"))
    else:
        subject_id = nonempty(subject_id, "event.subject_id")
        require(SUBJECT_ID_RE.fullmatch(subject_id) is not None, "subject_id 格式非法")
        require(subject_id.startswith("IMP-") if node == "IMPLEMENTATION" else subject_id.startswith("ACC-"), f"{node} 节点不能使用 subject_id: {subject_id}")
    if node == "IMPLEMENTATION":
        implementation = event.get("implementation")
        require(isinstance(implementation, dict), "IMPLEMENTATION 缺少完成交付对象")
        require(implementation.get("status") == "READY", "IMPLEMENTATION status 必须为 READY")
        for field in ("requirement_ref", "spec_refs", "summary", "completed_items", "change_surface", "development_checks", "known_limits", "repository", "git_commit"):
            require(field in implementation, f"IMPLEMENTATION 缺少字段: {field}")
        require(isinstance(implementation["requirement_ref"], str) and implementation["requirement_ref"].startswith("REQ-"), "implementation.requirement_ref 必须为 REQ-*")
        nonempty(implementation["summary"], "implementation.summary")
        require(isinstance(implementation["completed_items"], list) and implementation["completed_items"], "implementation.completed_items 必须是非空数组")
        require(isinstance(implementation["spec_refs"], list), "implementation.spec_refs 必须是数组")
        for value in implementation["spec_refs"]:
            require(isinstance(value, str) and value.split("-", 1)[0] in {"SCN", "CHK", "AST"}, f"implementation.spec_refs 非法: {value}")
        require(isinstance(implementation["development_checks"], list) and implementation["development_checks"], "implementation.development_checks 必须是非空数组")
        require(isinstance(implementation["known_limits"], list), "implementation.known_limits 必须是数组")
        for value in implementation["known_limits"]:
            nonempty(value, "implementation.known_limits[]")
        validate_repository(implementation["repository"], "implementation.repository")
        require(isinstance(implementation["git_commit"], str) and GIT_COMMIT_RE.fullmatch(implementation["git_commit"]), "implementation.git_commit 必须是完整 Git commit")
        if IMP_NUMERIC_RE.fullmatch(subject_id):
            require(isinstance(implementation.get("spec_ref"), str) and re.fullmatch(r"SPEC-[0-9]{3}", implementation["spec_ref"]), "新格式 IMPLEMENTATION 必须提供三位数字 spec_ref")
            require(implementation["spec_ref"] == f"SPEC-{subject_id.split('-')[1]}", "IMPLEMENTATION 编号大编号必须与 spec_ref 一致")
        review = implementation.get("completion_review")
        require(isinstance(review, dict), "IMPLEMENTATION 缺少 completion_review")
        if isinstance(review, dict):
            require(review.get("status") == "PASSED", "completion_review.status 必须为 PASSED")
            require(review.get("performed_after_self_test") is True, "completion_review.performed_after_self_test 必须为 true")
            for key in ("preflight", "program", "semantic"):
                require(isinstance(review.get(key), dict), f"completion_review.{key} 必须是对象")
            preflight = review.get("preflight", {})
            require(preflight.get("status") == "PASSED", "completion_review.preflight.status 必须为 PASSED")
            require(isinstance(preflight.get("report"), str) and preflight["report"].strip(), "completion_review.preflight.report 必须非空")
            program = review.get("program", {})
            require(program.get("status") == "PASSED", "completion_review.program.status 必须为 PASSED")
            require(isinstance(program.get("command"), str) and program["command"].strip(), "completion_review.program.command 必须非空")
            require(isinstance(program.get("report"), str) and program["report"].strip(), "completion_review.program.report 必须非空")
            require(program.get("findings") == [], "completion_review.program.findings 必须为空")
            semantic = review.get("semantic", {})
            implementation_assertions = {value for value in implementation.get("spec_refs", []) if isinstance(value, str) and value.startswith("AST-")}
            validate_implementation_semantic_review(semantic, implementation_assertions)
        slice_ids = []
        for index, item in enumerate(implementation["completed_items"]):
            require(isinstance(item, dict), f"implementation.completed_items[{index}] 必须是对象")
            for field in ("id", "title", "kind", "objective", "check_refs", "assertion_refs"):
                require(field in item, f"completed_items[{index}] 缺少字段: {field}")
            require(isinstance(item["id"], str) and re.fullmatch(r"SLICE-[A-Za-z0-9_-]+", item["id"]), f"completed_items[{index}].id 必须为 SLICE-*")
            nonempty(item["title"], f"completed_items[{index}].title")
            nonempty(item["objective"], f"completed_items[{index}].objective")
            require(item["kind"] in IMPLEMENTATION_KINDS, f"completed_items[{index}].kind 非法")
            require(isinstance(item["check_refs"], list), f"completed_items[{index}].check_refs 必须是数组")
            require(isinstance(item["assertion_refs"], list), f"completed_items[{index}].assertion_refs 必须是数组")
            slice_ids.append(item["id"])
        require(len(slice_ids) == len(set(slice_ids)), "implementation.completed_items ID 不能重复")
        surface = implementation["change_surface"]
        require(isinstance(surface, dict), "implementation.change_surface 必须是对象")
        for field in CHANGE_SURFACE_FIELDS:
            require(isinstance(surface.get(field), list), f"implementation.change_surface.{field} 必须是数组")
            for value in surface[field]:
                nonempty(value, f"implementation.change_surface.{field}[]")
        for index, check in enumerate(implementation["development_checks"]):
            require(isinstance(check, dict), f"development_checks[{index}] 必须是对象")
            require(isinstance(check.get("command"), str) and check["command"].strip(), f"development_checks[{index}].command 必须非空")
            require(check.get("status") in {"PASSED", "SKIPPED"}, f"development_checks[{index}].status 非法")
            nonempty(check.get("summary"), f"development_checks[{index}].summary")
    if node == "ACCEPTANCE":
        require(subject_id and subject_id.split("-", 1)[0] == "ACC", "ACCEPTANCE 必须使用 ACC-* subject_id")
        acceptance = event.get("acceptance")
        require(isinstance(acceptance, dict), "ACCEPTANCE 缺少完整 acceptance 结论对象")
        require(acceptance.get("status") in {"SATISFIED", "NOT_SATISFIED", "BLOCKED", "INCOMPLETE"}, "acceptance.status 非法")
        for field in ("requirement_ref", "spec_refs", "implementation_refs", "mode", "scope_refs", "req_completion_impact", "repository", "git_commit", "runs", "artifacts", "assertion_results", "reason"):
            require(field in acceptance, f"ACCEPTANCE 缺少字段: {field}")
        nonempty(acceptance["reason"], "acceptance.reason")
        validate_repository(acceptance["repository"], "acceptance.repository")
        require(isinstance(acceptance["git_commit"], str) and GIT_COMMIT_RE.fullmatch(acceptance["git_commit"]), "acceptance.git_commit 必须是完整 Git commit")
        require(isinstance(acceptance["spec_refs"], list), "acceptance.spec_refs 必须是数组")
        require(isinstance(acceptance["implementation_refs"], list), "acceptance.implementation_refs 必须是数组")
        for value in acceptance["spec_refs"]:
            require(isinstance(value, str) and re.fullmatch(r"(SCN|CHK|AST)-[A-Za-z0-9_-]+", value), f"acceptance.spec_refs 非法: {value}")
        for value in acceptance["implementation_refs"]:
            require(isinstance(value, str) and re.fullmatch(r"IMP-[A-Za-z0-9_-]+", value), f"acceptance.implementation_refs 非法: {value}")
        targeted_match = ACC_TARGETED_NUMERIC_RE.fullmatch(subject_id)
        full_match = ACC_FULL_NUMERIC_RE.fullmatch(subject_id)
        if targeted_match:
            require(acceptance["mode"] == "targeted", "targeted 新格式 ACC 必须使用 targeted 模式")
            require(len(acceptance["implementation_refs"]) == 1, "targeted 新格式 ACC 必须且只能引用一个 IMP")
            expected_imp = f"IMP-{targeted_match.group(1)}-{targeted_match.group(2)}"
            require(acceptance["implementation_refs"][0] == expected_imp, "targeted ACC 编号必须与 implementation_refs 一致")
        elif full_match:
            require(acceptance["mode"] == "full", "ACC-ALL 新格式必须使用 full 模式")
        require(acceptance["mode"] in {"targeted", "full"}, "acceptance.mode 必须为 targeted 或 full")
        scope_refs = acceptance["scope_refs"]
        require(isinstance(scope_refs, dict), "acceptance.scope_refs 必须是对象")
        ensure_keys(scope_refs, {"scenarios", "checks", "assertions"}, "acceptance.scope_refs")
        for key, pattern in (("scenarios", SCN_ID_RE), ("checks", CHK_ID_RE), ("assertions", AST_ID_RE)):
            require(isinstance(scope_refs.get(key), list) and scope_refs[key], f"acceptance.scope_refs.{key} 必须是非空数组")
            for value in scope_refs[key]:
                require(isinstance(value, str) and pattern.fullmatch(value), f"acceptance.scope_refs.{key} 包含非法 ID: {value}")
            require(len(scope_refs[key]) == len(set(scope_refs[key])), f"acceptance.scope_refs.{key} 不能重复")
        require(acceptance["req_completion_impact"] in {"NONE", "ELIGIBLE"}, "acceptance.req_completion_impact 必须为 NONE 或 ELIGIBLE")
        if acceptance["mode"] == "targeted":
            require(len(acceptance["implementation_refs"]) == 1, "targeted 验收必须且只能引用一个 IMP")
            require(acceptance["req_completion_impact"] == "NONE", "targeted 验收的 req_completion_impact 必须为 NONE")
        elif acceptance["status"] == "SATISFIED":
            require(acceptance["req_completion_impact"] == "ELIGIBLE", "full 验收 SATISFIED 时 req_completion_impact 必须为 ELIGIBLE")
        else:
            require(acceptance["req_completion_impact"] == "NONE", "未通过的 full 验收 req_completion_impact 必须为 NONE")
        require(isinstance(acceptance["runs"], list), "acceptance.runs 必须是数组")
        require(isinstance(acceptance["artifacts"], list), "acceptance.artifacts 必须是数组")
        require(isinstance(acceptance["assertion_results"], list), "acceptance.assertion_results 必须是数组")
        traceability = acceptance.get("traceability", [])
        require(isinstance(traceability, list), "acceptance.traceability 必须是数组")
        scoped_scenarios = set(scope_refs["scenarios"])
        scoped_checks = set(scope_refs["checks"])
        scoped_assertions = set(scope_refs["assertions"])
        seen_traceability: set[str] = set()
        traced_checks: set[str] = set()
        traced_assertions: set[str] = set()
        for index, item in enumerate(traceability):
            require(isinstance(item, dict), f"acceptance.traceability[{index}] 必须是对象")
            require(set(item) == {"scenario_id", "check_ids", "assertion_ids"}, f"acceptance.traceability[{index}] 字段不完整")
            scenario_id = item.get("scenario_id")
            require(isinstance(scenario_id, str) and SCN_ID_RE.fullmatch(scenario_id), f"acceptance.traceability[{index}].scenario_id 非法")
            require(scenario_id in scoped_scenarios, f"acceptance.traceability[{index}] 引用了范围外 SCN: {scenario_id}")
            require(scenario_id not in seen_traceability, f"acceptance.traceability 重复 SCN: {scenario_id}")
            seen_traceability.add(scenario_id)
            for key, allowed, pattern in (("check_ids", scoped_checks, CHK_ID_RE), ("assertion_ids", scoped_assertions, AST_ID_RE)):
                values = item.get(key)
                require(isinstance(values, list), f"acceptance.traceability[{index}].{key} 必须是数组")
                require(len(values) == len(set(values)), f"acceptance.traceability[{index}].{key} 不能重复")
                for value in values:
                    require(isinstance(value, str) and pattern.fullmatch(value), f"acceptance.traceability[{index}].{key} 包含非法 ID: {value}")
                    require(value in allowed, f"acceptance.traceability[{index}].{key} 引用了范围外 ID: {value}")
            traced_checks.update(item["check_ids"])
            traced_assertions.update(item["assertion_ids"])
        run_ids = [run.get("id") for run in acceptance["runs"] if isinstance(run, dict)]
        artifact_ids = [artifact.get("id") for artifact in acceptance["artifacts"] if isinstance(artifact, dict)]
        require(len(run_ids) == len(acceptance["runs"]) and len(set(run_ids)) == len(run_ids), "acceptance.runs ID 缺失或重复")
        require(len(artifact_ids) == len(acceptance["artifacts"]) and len(set(artifact_ids)) == len(artifact_ids), "acceptance.artifacts ID 缺失或重复")
        covered_run_checks: set[str] = set()
        covered_run_assertions: set[str] = set()
        run_statuses: list[str] = []
        for index, run in enumerate(acceptance["runs"]):
            require(isinstance(run, dict), f"acceptance.runs[{index}] 必须是对象")
            ensure_keys(run, {"id", "execution_type", "purpose", "scope", "check_refs", "assertion_refs", "status"}, f"acceptance.runs[{index}]")
            require(isinstance(run.get("id"), str) and re.fullmatch(r"RUN-[A-Za-z0-9_-]+", run["id"]), f"acceptance.runs[{index}].id 非法")
            require(run.get("execution_type") in RUN_EXECUTION_TYPES, f"acceptance.runs[{index}].execution_type 非法")
            require(run.get("purpose") in RUN_PURPOSES, f"acceptance.runs[{index}].purpose 非法")
            require(run.get("scope") in RUN_SCOPES, f"acceptance.runs[{index}].scope 非法")
            require(run.get("status") in {"PASSED", "FAILED", "BLOCKED"}, f"acceptance.runs[{index}].status 非法")
            for key, allowed, pattern in (("check_refs", scoped_checks, CHK_ID_RE), ("assertion_refs", scoped_assertions, AST_ID_RE)):
                refs = run.get(key)
                require(isinstance(refs, list) and refs, f"acceptance.runs[{index}].{key} 必须是非空数组")
                require(len(refs) == len(set(refs)), f"acceptance.runs[{index}].{key} 不能重复")
                for value in refs:
                    require(isinstance(value, str) and pattern.fullmatch(value), f"acceptance.runs[{index}].{key} 包含非法 ID: {value}")
                    require(value in allowed, f"acceptance.runs[{index}].{key} 引用了范围外 ID: {value}")
            covered_run_checks.update(run["check_refs"])
            covered_run_assertions.update(run["assertion_refs"])
            run_statuses.append(run["status"])
        for index, artifact in enumerate(acceptance["artifacts"]):
            require(isinstance(artifact.get("id"), str) and re.fullmatch(r"ART-[A-Za-z0-9_-]+", artifact["id"]), f"acceptance.artifacts[{index}].id 非法")
            require(artifact.get("type") in {"command_output", "api_exchange", "state_observation", "screenshot"}, f"acceptance.artifacts[{index}].type 非法")
            nonempty(artifact.get("location"), f"acceptance.artifacts[{index}].location")
        assertion_statuses = []
        result_assertions: list[str] = []
        referenced_artifacts: set[str] = set()
        for index, result in enumerate(acceptance["assertion_results"]):
            require(isinstance(result, dict), "acceptance.assertion_results 项必须是对象")
            for field in ("assertion_id", "expected", "observed", "status", "artifact_refs"):
                require(field in result, f"断言结果缺少字段: {field}")
            assertion_id = result["assertion_id"]
            require(isinstance(assertion_id, str) and AST_ID_RE.fullmatch(assertion_id), f"acceptance.assertion_results[{index}].assertion_id 非法")
            require(assertion_id in scoped_assertions, f"断言结果引用了范围外 AST: {assertion_id}")
            nonempty(result["expected"], f"断言结果 {assertion_id}.expected")
            nonempty(result["observed"], f"断言结果 {assertion_id}.observed")
            require(result["status"] in {"PASSED", "FAILED", "BLOCKED"}, f"断言结果状态非法: {result['status']}")
            require(isinstance(result["artifact_refs"], list), "断言结果 artifact_refs 必须是数组")
            if "evidence_locator" in result:
                require(isinstance(result["evidence_locator"], str) and result["evidence_locator"].strip(), f"断言结果 {result.get('assertion_id')} 的 evidence_locator 必须为非空字符串")
                require(re.fullmatch(r"(?:line|output|request|response|observed):[1-9][0-9]*|screenshot", result["evidence_locator"]) is not None, f"断言结果 {assertion_id} 的 evidence_locator 格式非法")
            if result["status"] == "PASSED":
                require(result["artifact_refs"], f"PASSED 断言结果 {assertion_id} 必须引用 ART")
                require("evidence_locator" in result, f"PASSED 断言结果 {assertion_id} 必须提供 evidence_locator")
            require(set(result["artifact_refs"]).issubset(set(artifact_ids)), f"断言结果引用了不存在的 ART: {result['assertion_id']}")
            result_assertions.append(assertion_id)
            referenced_artifacts.update(result["artifact_refs"])
            assertion_statuses.append(result["status"])
        require(len(result_assertions) == len(set(result_assertions)), "acceptance.assertion_results 不能重复 AST")
        if acceptance["status"] == "SATISFIED":
            orphan_artifacts = sorted(set(artifact_ids) - referenced_artifacts)
            require(not orphan_artifacts, f"acceptance.artifacts 存在孤立 ART: {', '.join(orphan_artifacts)}")
            require(assertion_statuses and all(status == "PASSED" for status in assertion_statuses), "SATISFIED 要求所有断言均为 PASSED")
            require(all(status == "PASSED" for status in run_statuses), "SATISFIED 要求所有 RUN 均为 PASSED")
            require(set(result_assertions) == scoped_assertions, "SATISFIED 的断言结果必须完整覆盖验收范围")
            require(covered_run_checks == scoped_checks and covered_run_assertions == scoped_assertions, "SATISFIED 的 RUN 必须完整覆盖验收范围")
            require(traceability, "SATISFIED 必须提供 traceability")
            require(seen_traceability == scoped_scenarios, "SATISFIED 的 traceability 必须完整覆盖 scope scenarios")
            require(traced_checks == scoped_checks and traced_assertions == scoped_assertions, "SATISFIED 的 traceability 必须完整覆盖 scope checks/assertions")
        if acceptance["status"] == "NOT_SATISFIED":
            require("FAILED" in assertion_statuses, "NOT_SATISFIED 至少需要一个 FAILED 断言")
        if acceptance["status"] == "BLOCKED":
            require("BLOCKED" in assertion_statuses, "BLOCKED 至少需要一个 BLOCKED 断言")
    if node in {"IMPLEMENTATION", "ACCEPTANCE"}:
        impact = event.get("impact")
        require(isinstance(impact, dict), "event.impact 必须是对象")
        for key in ("affected_ids", "next_actions"):
            require(isinstance(impact.get(key), list), f"impact.{key} 必须是数组")
        for index, action in enumerate(impact["next_actions"]):
            require(isinstance(action, dict), f"next_actions[{index}] 必须是对象")
            nonempty(action.get("action"), f"next_actions[{index}].action")
            nonempty(action.get("owner"), f"next_actions[{index}].owner")
    return {"event_id": event_id, "node": node, "subject_id": subject_id}


def validate_implementation_semantic_review(semantic: Any, expected_assertions: set[str]) -> None:
    require(isinstance(semantic, dict), "completion_review.semantic 必须是对象")
    ensure_keys(semantic, {"status", "assertion_reviews", "findings"}, "completion_review.semantic")
    reviews = semantic.get("assertion_reviews")
    require(isinstance(reviews, list) and reviews, "completion_review.semantic.assertion_reviews 必须为非空数组")
    assertion_ids: list[str] = []
    matches: list[str] = []
    unresolved: list[Any] = []
    for index, review in enumerate(reviews):
        label = f"completion_review.semantic.assertion_reviews[{index}]"
        require(isinstance(review, dict), f"{label} 必须是对象")
        ensure_keys(
            review,
            {"assertion_id", "expected_semantics", "implementation_refs", "test_refs", "test_observation", "semantic_match", "unresolved_questions"},
            label,
        )
        assertion_id = nonempty(review.get("assertion_id"), f"{label}.assertion_id")
        require(AST_ID_RE.fullmatch(assertion_id) is not None, f"{label}.assertion_id 必须为 AST-*")
        nonempty(review.get("expected_semantics"), f"{label}.expected_semantics")
        for field in ("implementation_refs", "test_refs"):
            refs = review.get(field)
            require(isinstance(refs, list) and refs, f"{label}.{field} 必须是非空数组")
            for ref_index, ref in enumerate(refs):
                nonempty(ref, f"{label}.{field}[{ref_index}]")
        nonempty(review.get("test_observation"), f"{label}.test_observation")
        semantic_match = review.get("semantic_match")
        require(semantic_match in {"MATCH", "MISMATCH", "UNCERTAIN"}, f"{label}.semantic_match 非法")
        questions = review.get("unresolved_questions")
        require(isinstance(questions, list), f"{label}.unresolved_questions 必须是数组")
        for question_index, question in enumerate(questions):
            nonempty(question, f"{label}.unresolved_questions[{question_index}]")
        assertion_ids.append(assertion_id)
        matches.append(semantic_match)
        unresolved.extend(questions)
    require(len(assertion_ids) == len(set(assertion_ids)), "completion_review.semantic.assertion_id 不能重复")
    require(
        set(assertion_ids) == expected_assertions,
        "completion_review.semantic.assertion_reviews 必须恰好覆盖 implementation.spec_refs 中的全部 AST",
    )
    require(all(value == "MATCH" for value in matches), "completion_review.semantic.semantic_match 必须全部为 MATCH")
    require(not unresolved, "completion_review.semantic.unresolved_questions 必须全部为空")
    require(semantic.get("status") == "PASSED", "completion_review.semantic.status 必须为 PASSED")
    require(semantic.get("findings") == [], "completion_review.semantic.findings 必须为空")


def _event_from_comment(item: dict[str, Any]) -> dict[str, Any] | None:
    match = BLOCK_RE.search(str(item.get("content", "")))
    if not match:
        return None
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    event = data.get("event") if isinstance(data, dict) else None
    return event if isinstance(event, dict) else None


def collect_numbered_ids(event: dict[str, Any]) -> list[str]:
    found: list[str] = []
    subject_id = event.get("subject_id")
    if isinstance(subject_id, str):
        found.append(subject_id)
    specification = event.get("specification")
    if isinstance(specification, dict):
        for key, prefix in (("scenarios", "SCN-"), ("checks", "CHK-"), ("assertions", "AST-")):
            for item in specification.get(key, []):
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    found.append(item["id"])
    acceptance = event.get("acceptance")
    if isinstance(acceptance, dict):
        for key, prefix in (("runs", "RUN-"), ("artifacts", "ART-")):
            for item in acceptance.get(key, []):
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    found.append(item["id"])
    return found


def validate_history_numbering(event: dict[str, Any], comments: list[dict[str, Any]]) -> None:
    """Validate new numeric IDs against the current Issue history.

    Legacy semantic IDs remain readable. New numeric IDs must be unique and
    greater than the latest numeric ID in the same scope.
    """
    history_events = [parsed for item in comments if (parsed := _event_from_comment(item))]
    history_ids = [value for parsed in history_events for value in collect_numbered_ids(parsed)]
    current_ids = collect_numbered_ids(event)
    require(len(current_ids) == len(set(current_ids)), "同一事件内编号不能重复")
    for value in current_ids:
        if value in history_ids:
            raise EventError(f"subject/对象 ID 已存在于 Issue 历史: {value}")

    def numeric_key(value: str) -> tuple[str, int, int | None, int | None] | None:
        if match := SPEC_NUMERIC_RE.fullmatch(value):
            return ("SPEC", int(match.group(1)), None, None)
        if match := IMP_NUMERIC_RE.fullmatch(value):
            return ("IMP", int(match.group(1)), int(match.group(2)), None)
        if match := ACC_TARGETED_NUMERIC_RE.fullmatch(value):
            return ("ACC", int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if match := ACC_FULL_NUMERIC_RE.fullmatch(value):
            return ("ACC-ALL", int(match.group(1)), None, None)
        for prefix, pattern in (("SCN", r"^SCN-([0-9]{3})$"), ("CHK", r"^CHK-([0-9]{3})$"), ("AST", r"^AST-([0-9]{3})$"), ("RUN", r"^RUN-([0-9]{3})$"), ("ART", r"^ART-([0-9]{3})$")):
            match = re.fullmatch(pattern, value)
            if match:
                return (prefix, int(match.group(1)), None, None)
        return None

    history_numeric = [(value, numeric_key(value)) for value in history_ids]
    for value in current_ids:
        key = numeric_key(value)
        if key is None:
            continue
        kind, first, second, third = key
        prior = []
        for _, other in history_numeric:
            if other is None or other[0] != kind:
                continue
            if kind == "IMP" and other[1] != first:
                continue
            if kind == "ACC" and other[1:3] != (first, second):
                continue
            prior.append(other)
        if kind in {"SPEC", "SCN", "CHK", "AST", "RUN", "ART", "ACC-ALL"}:
            require(not prior or first > max(item[1] for item in prior), f"{value} 未按历史序列递增")
        elif kind == "IMP":
            require(not prior or second > max(item[2] or 0 for item in prior), f"{value} 未按同一 SPEC 的实现轮次递增")
        elif kind == "ACC":
            require(not prior or third > max(item[3] or 0 for item in prior), f"{value} 未按同一 IMPLEMENTATION 的验收尝试递增")


def validate_repository(value: Any, label: str) -> None:
    require(isinstance(value, dict), f"{label} 必须是对象")
    ensure_keys(value, {"worktree_root", "git_toplevel"}, label)
    nonempty(value.get("worktree_root"), f"{label}.worktree_root")
    nonempty(value.get("git_toplevel"), f"{label}.git_toplevel")


def verify_git_binding(event: dict[str, Any]) -> None:
    if event["node"] == "IMPLEMENTATION":
        result = event["implementation"]
    elif event["node"] == "ACCEPTANCE":
        result = event["acceptance"]
    else:
        return
    repository = result["repository"]
    worktree = repository["worktree_root"]

    def git(*args: str) -> str:
        completed = subprocess.run(
            ["git", "-C", worktree, *args],
            check=False,
            capture_output=True,
            text=True,
        )
        require(completed.returncode == 0, f"Git 校验失败（{worktree}）：{completed.stderr.strip() or completed.stdout.strip()}")
        return completed.stdout.strip()

    top_level = git("rev-parse", "--show-toplevel")
    expected_top_level = str(Path(repository["git_toplevel"]).resolve())
    actual_top_level = str(Path(top_level).resolve())
    require(actual_top_level == expected_top_level, f"repository.git_toplevel 与 Git 实际根目录不一致: {top_level}")
    commit = result["git_commit"]
    require(len(commit) == 40, "Git 绑定校验要求 40 位完整 commit")
    git("cat-file", "-e", f"{commit}^{{commit}}")
    head = git("rev-parse", "HEAD")
    require(head == commit, f"事件 git_commit 与当前 HEAD 不一致: HEAD={head}")
    status = subprocess.run(
        ["git", "-C", worktree, "status", "--porcelain", "--untracked-files=no"],
        check=False,
        capture_output=True,
        text=True,
    )
    require(status.returncode == 0, f"无法读取 Git 工作区状态: {status.stderr.strip()}")
    require(not status.stdout.strip(), "目标 Git 仓库存在未提交的 tracked 修改")


def load_comments(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    require(path.is_file(), f"评论 JSON 不存在: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("comments", data.get("data", [])) if isinstance(data, dict) else data
    require(isinstance(items, list), "评论 JSON 必须是数组或包含 comments/data 数组")
    return [item for item in items if isinstance(item, dict)]


def existing_event_ids(comments: list[dict[str, Any]]) -> set[str]:
    found: set[str] = set()
    for item in comments:
        match = BLOCK_RE.search(str(item.get("content", "")))
        if match:
            try:
                data = yaml.safe_load(match.group(1))
                event = data.get("event", {}) if isinstance(data, dict) else {}
                if isinstance(event, dict) and isinstance(event.get("event_id"), str):
                    found.add(event["event_id"])
                    continue
            except yaml.YAMLError:
                pass
        text_match = EVENT_ID_TEXT_RE.search(str(item.get("content", "")))
        if text_match:
            found.add(text_match.group(1))
    return found


def display(value: Any) -> str:
    if value is None:
        return "无"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def list_text(value: Any) -> str:
    if value is None:
        return "未填写"
    if isinstance(value, list):
        return "\n".join(f"- {display(item)}" for item in value) if value else "- 无"
    return display(value)


def render_change_surface(value: Any, heading: str) -> str:
    if not isinstance(value, dict):
        return f"### {heading}\n\n{display(value)}"
    sections = []
    for field in CHANGE_SURFACE_FIELDS:
        items = value.get(field, [])
        sections.append(f"#### {field}\n\n{list_text(items)}")
    return f"### {heading}\n\n" + "\n\n".join(sections)


def load_implementation_spec(path: Path) -> tuple[str, dict[str, Any]]:
    event = parse_document(path.resolve())
    validate(event)
    require(event["node"] == "SPEC", "--spec-file 必须是 SPEC 事件")
    specification = event["specification"]
    require("changes" not in specification, "当前有效 SPEC 必须是完整规格快照，不能直接使用未合并的增量事件")
    return event["subject_id"], specification


def implementation_relations(event: dict[str, Any], spec_subject_id: str, specification: dict[str, Any]) -> tuple[list[dict[str, str]], dict[str, int]]:
    implementation = event["implementation"]
    require(
        specification["requirement_ref"] == implementation["requirement_ref"],
        "当前 SPEC 的 requirement_ref 与 IMPLEMENTATION 不一致",
    )
    if implementation.get("spec_ref") is not None:
        require(implementation["spec_ref"] == spec_subject_id, "IMPLEMENTATION 的 spec_ref 与 --spec-file 不一致")

    scenarios = {item["id"]: item for item in specification["scenarios"]}
    checks = {item["id"]: item for item in specification["checks"]}
    assertions = {item["id"]: item for item in specification["assertions"]}
    valid_refs = set(scenarios) | set(checks) | set(assertions)
    declared_refs = set(implementation["spec_refs"])
    unknown_refs = sorted(declared_refs - valid_refs)
    require(not unknown_refs, f"IMPLEMENTATION spec_refs 引用了当前 SPEC 中不存在的对象: {', '.join(unknown_refs)}")

    rows: list[dict[str, str]] = []
    actual_refs: set[str] = set()
    covered_scenarios: set[str] = set()
    covered_checks: set[str] = set()
    covered_assertions: set[str] = set()
    for item in implementation["completed_items"]:
        item_check_refs = set(item["check_refs"])
        item_assertion_refs = item["assertion_refs"]
        missing_checks = sorted(item_check_refs - set(checks))
        require(not missing_checks, f"实现切片 {item['id']} 引用了当前 SPEC 中不存在的 CHK: {', '.join(missing_checks)}")
        missing_assertions = sorted(set(item_assertion_refs) - set(assertions))
        require(not missing_assertions, f"实现切片 {item['id']} 引用了当前 SPEC 中不存在的 AST: {', '.join(missing_assertions)}")
        if item["kind"] == "behavior_slice":
            require(item_assertion_refs, f"行为切片 {item['id']} 没有 assertion_refs，无法生成验收关系")
        assertion_check_refs = {assertions[assertion_id]["check_id"] for assertion_id in item_assertion_refs}
        require(
            assertion_check_refs == item_check_refs,
            f"实现切片 {item['id']} 的 check_refs 与 assertion_refs 所属 CHK 不一致",
        )
        for assertion_id in item_assertion_refs:
            assertion = assertions[assertion_id]
            check = checks[assertion["check_id"]]
            scenario_ids: list[str] = []
            for outcome_ref in assertion["outcome_refs"]:
                scenario_id = outcome_ref.split(".", 1)[0]
                require(scenario_id in scenarios, f"AST {assertion_id} 引用了当前 SPEC 中不存在的 SCN: {outcome_ref}")
                require(scenario_id in check["scenario_ids"], f"AST {assertion_id} 的结果引用不属于 CHK {check['id']} 的场景: {outcome_ref}")
                if scenario_id not in scenario_ids:
                    scenario_ids.append(scenario_id)
            covered_scenarios.update(scenario_ids)
            covered_checks.add(check["id"])
            covered_assertions.add(assertion_id)
            actual_refs.update(scenario_ids)
            actual_refs.add(check["id"])
            actual_refs.add(assertion_id)
            scenario_text = "；".join(f"{scenarios[scenario_id]['title']}（`{scenario_id}`）" for scenario_id in scenario_ids)
            rows.append({
                "scenario": scenario_text,
                "slice": f"{item['title']}（`{item['id']}`）：{item['objective']}",
                "check": f"{check['responsibility']}（`{check['id']}`）",
                "assertion": f"{assertion['description']}（`{assertion_id}`）",
            })
    missing_declared = sorted(actual_refs - declared_refs)
    extra_declared = sorted(declared_refs - actual_refs)
    require(
        not missing_declared and not extra_declared,
        "IMPLEMENTATION spec_refs 与实现切片实际覆盖不一致："
        f"缺失 {', '.join(missing_declared) or '无'}；多余 {', '.join(extra_declared) or '无'}",
    )
    return rows, {
        "scenarios": len(covered_scenarios),
        "slices": len(implementation["completed_items"]),
        "checks": len(covered_checks),
        "assertions": len(covered_assertions),
    }


def render_implementation(event: dict[str, Any], spec_subject_id: str, specification: dict[str, Any]) -> str:
    implementation = event["implementation"]
    impact = event["impact"]
    relations, coverage = implementation_relations(event, spec_subject_id, specification)

    def relation_cell(value: str) -> str:
        return value.replace("|", "\\|").replace("\n", " ")

    relation_rows = "\n".join(
        f"| {relation_cell(row['scenario'])} | {relation_cell(row['slice'])} | "
        f"{relation_cell(row['check'])} | {relation_cell(row['assertion'])} |"
        for row in relations
    )
    checks = "\n".join(
        f"| `{check['command']}` | {check['status']} | {check.get('summary', '无')} |"
        for check in implementation["development_checks"]
    )
    review = implementation["completion_review"]
    semantic = review["semantic"]
    reviewed = ", ".join(item["assertion_id"] for item in semantic["assertion_reviews"])
    actions = "\n".join(f"- {item['action']}：{item['owner']}" for item in impact["next_actions"]) or "- 待分析"
    return f"""[DP:IMPLEMENTATION] {event['subject_id']} 实现完成

## 交付摘要

{implementation['summary']}

## 覆盖摘要

- 状态：{implementation['status']}
- 需求：{implementation['requirement_ref']}
- 直接 SPEC：{implementation.get('spec_ref', '未声明（历史格式）')}
- 验收场景：{coverage['scenarios']} 个
- 实现切片：{coverage['slices']} 个
- 验收检查：{coverage['checks']} 个
- 原子断言：{coverage['assertions']} 个
- 实现工作树：{implementation['repository']['worktree_root']}
- Git 根目录：{implementation['repository']['git_toplevel']}
- Git commit：{implementation['git_commit']}

## 验收关系

| 验收场景 | 实现切片 | 验收检查 | 原子断言 |
|---|---|---|---|
{relation_rows}

{render_change_surface(implementation['change_surface'], '实际变更面')}

## 开发检查

| 命令 | 结果 | 摘要 |
|---|---|---|
{checks}

## 完成前复核

- 复核时机：自测之后、固定 commit 和发布 READY 之前
- 自测前覆盖预检：{review['preflight']['status']}（报告：{review['preflight']['report']}）
- 程序化完成复核：{review['program']['status']}（命令：`{review['program']['command']}`；报告：{review['program']['report']}）
- Agent 语义完成复核：{review['semantic']['status']}（已复核 AST：{reviewed}）

## 已知限制

{list_text(implementation['known_limits'])}

## 影响范围

- 受影响对象：{', '.join(impact['affected_ids']) if impact['affected_ids'] else '无'}

## 下一步

{actions}

{render_machine_block(event)}"""


def render_acceptance(event: dict[str, Any]) -> str:
    acceptance = event["acceptance"]
    mode_label = "单次验收" if acceptance["mode"] == "targeted" else "全量验收"
    target = ", ".join(acceptance["implementation_refs"]) if acceptance["mode"] == "targeted" else "当前有效 SPEC"
    assertion_results = {str(item.get("assertion_id")): item for item in acceptance["assertion_results"]}
    traceability = acceptance.get("traceability", [])
    rows = "\n".join(
        f"| [`{item['assertion_id']}`](#ast-{item['assertion_id'].lower()}) | {display(item['expected'])} | {display(item['observed'])} | {item['status']} | {', '.join(item.get('artifact_refs', [])) or '无'} | {display(item.get('evidence_locator', '未提供'))} |"
        for item in acceptance["assertion_results"]
    ) or "| - | - | - | - | - | - |"
    runs = "\n".join(
        f"- `{run['id']}`：执行类型 `{run['execution_type']}`；测试目的 `{run['purpose']}`；覆盖范围 `{run['scope']}`；结果 `{run['status']}`（CHK：{', '.join(run.get('check_refs', [])) or '无'}；AST：{', '.join(run.get('assertion_refs', [])) or '无'}）"
        for run in acceptance["runs"]
    ) or "- 无"
    artifacts = "\n".join(
        f"- `{artifact['id']}`：{artifact['type']}，{artifact['location']}"
        for artifact in acceptance["artifacts"]
    ) or "- 无"
    navigation = []
    drilldown = []
    for item in traceability:
        scenario_id = item["scenario_id"]
        check_ids = item.get("check_ids", [])
        assertion_ids = item.get("assertion_ids", [])
        navigation.append(
            f"- [`{scenario_id}`](#{scenario_id.lower()}) → "
            + ", ".join(f"[`{value}`](#{value.lower()})" for value in check_ids)
            + " → "
            + ", ".join(f"[`{value}`](#{value.lower()})" for value in assertion_ids)
        )
        drilldown.append(
            f"### {scenario_id}\n\n"
            f"- CHK：{', '.join(f'[`{value}`](#{value.lower()})' for value in check_ids) or '无'}\n"
            f"- AST：{', '.join(f'[`{value}`](#{value.lower()})' for value in assertion_ids) or '无'}"
        )
        for check_id in check_ids:
            drilldown.append(
                f"#### {check_id}\n\n"
                f"- 覆盖 AST：{', '.join(f'[`{value}`](#{value.lower()})' for value in assertion_ids) or '无'}"
            )
        for assertion_id in assertion_ids:
            result = assertion_results.get(assertion_id, {})
            drilldown.append(
                f"##### {assertion_id}\n\n"
                f"- 预期：{display(result.get('expected', '未提供'))}\n"
                f"- 实际观察：{display(result.get('observed', '未提供'))}\n"
                f"- 结果：{display(result.get('status', '未提供'))}\n"
                f"- 证据：{', '.join(result.get('artifact_refs', [])) or '无'}\n"
                f"- 定位：{display(result.get('evidence_locator', '未提供'))}"
            )
    navigation_text = "\n".join(navigation) or "- 未提供结构化分层关系"
    drilldown_text = "\n\n".join(drilldown) or "暂无分层详情"
    passed = sum(1 for item in acceptance["assertion_results"] if item.get("status") == "PASSED")
    total = len(acceptance["assertion_results"])
    locator_count = sum(1 for item in acceptance["assertion_results"] if item.get("evidence_locator"))
    return f"""[DP:ACCEPTANCE] {event['subject_id']} · {mode_label} · {target} 验收结论

## 最终结论

- 结论：**{acceptance['status']}**
- 裁决原因：{acceptance['reason']}
- 证据健康：{passed}/{total} 条断言 PASSED；{locator_count}/{total} 条断言包含 evidence_locator

## 验收导航

{navigation_text}

## 场景 → CHK → AST 分层定位

{drilldown_text}

## 验收基线

- 需求：{acceptance['requirement_ref']}
- 规格：{', '.join(acceptance['spec_refs']) or '无'}
- 实现：{', '.join(acceptance['implementation_refs']) or '无'}
- 实现工作树：{acceptance['repository']['worktree_root']}
- Git 根目录：{acceptance['repository']['git_toplevel']}
- Git commit：{acceptance['git_commit'] or '无'}

## 验收范围

- 模式：`{acceptance['mode']}`（{mode_label}）
- 目标：{target}
- 场景：{', '.join(acceptance['scope_refs']['scenarios'])}
- 检查：{', '.join(acceptance['scope_refs']['checks'])}
- 断言：{', '.join(acceptance['scope_refs']['assertions'])}
- REQ 完成资格：{'可影响整个 REQ' if acceptance['req_completion_impact'] == 'ELIGIBLE' else '仅影响本次验收切片'}

## 本地执行

{runs}

## 证据

{artifacts}

## 逐断言结果

| 断言 | 预期 | 实际观察 | 结果 | 证据 | 定位 |
|---|---|---|---|---|---|
{rows}

## 下一步

{'; '.join(item['action'] + '：' + item['owner'] for item in event['impact']['next_actions']) or '等待总协调器根据结论路由下一步'}

{render_machine_block(event)}"""


def _render_spec_legacy(event: dict[str, Any], effective_specification: dict[str, Any] | None = None) -> str:
    """Render SPEC comments with compact indexes and vertically readable semantics."""
    specification = event["specification"]
    semantic_specification = effective_specification or specification
    if "changes" in semantic_specification:
        semantic_specification = {"scenarios": [], "checks": [], "assertions": []}

    def markdown_cell(value: Any) -> str:
        return display(value).replace("|", "\\|").replace("\n", " ")

    def scenario_index(items: list[dict[str, Any]]) -> str:
        if not items:
            return "无"
        rows = ["| SCN | 标题 | 业务结果 | 交付面 |", "|---|---|---|---|"]
        for item in items:
            rows.append(
                f"| `{item['id']}` | {markdown_cell(item['title'])} | {markdown_cell(item['business_result'])} | "
                f"{markdown_cell(', '.join(item.get('delivery_surfaces', [])) or '无')} |"
            )
        return "\n".join(rows)

    def scenario_details(items: list[dict[str, Any]], heading: str) -> str:
        if not items:
            return f"### {heading}\n\n无"
        sections = [f"### {heading}"]
        for item in items:
            sections.extend([
                "",
                f"#### `{item['id']}` · {markdown_cell(item['title'])}",
                "",
                f"- 业务结果：{markdown_cell(item['business_result'])}",
                "- Given：",
                *(f"  - {markdown_cell(value)}" for value in (item.get("given") or ["无"])),
                f"- When：{markdown_cell(item['when'])}",
                "- Then：",
                *(f"  - `{outcome['id']}`：{markdown_cell(outcome['statement'])}" for outcome in (item.get("then") or [])),
                f"- 交付面：{markdown_cell(', '.join(item.get('delivery_surfaces', [])) or '无')}",
            ])
        return "\n".join(sections)

    def check_details(items: list[dict[str, Any]], scenarios: list[dict[str, Any]], heading: str) -> str:
        if not items:
            return f"### {heading}\n\n无"
        scenario_by_id = {item["id"]: item for item in scenarios}
        sections = [f"### {heading}"]
        for item in items:
            sections.extend([
                "",
                f"#### `{item['id']}` · {markdown_cell(item['responsibility'])}",
                "",
                f"- 类型：`{item['verification_type']}`",
                f"- 必需：{'是' if item['required'] else '否'}",
                f"- 阻断：{'是' if item['blocking'] else '否'}",
                f"- 证据类型：{markdown_cell(', '.join(as_dict(item.get('evidence_requirements')).get('required_artifact_types', [])) or '未指定')}",
                f"- 外部验证：{markdown_cell(display(item.get('external_verification')) if item.get('external_verification') else '无')}",
                "- 覆盖场景：",
            ])
            for scenario_id in item.get("scenario_ids", []):
                scenario = scenario_by_id.get(scenario_id)
                if scenario:
                    sections.append(f"  - `{scenario_id}` · {markdown_cell(scenario['title'])}：{markdown_cell(scenario['business_result'])}")
                else:
                    sections.append(f"  - `{scenario_id}` · 未解析")
        return "\n".join(sections)

    def assertion_details(items: list[dict[str, Any]], checks: list[dict[str, Any]], scenarios: list[dict[str, Any]], heading: str) -> str:
        if not items:
            return f"### {heading}\n\n无"
        check_by_id = {item["id"]: item for item in checks}
        then_by_ref = {
            f"{scenario['id']}.{outcome['id']}": (scenario, outcome)
            for scenario in scenarios
            for outcome in scenario.get("then", [])
        }
        sections = [f"### {heading}"]
        for item in items:
            check = check_by_id.get(item["check_id"])
            sections.extend([
                "",
                f"#### `{item['id']}` · {markdown_cell(item['description'])}",
                "",
                f"- 类型：`{item['assertion_type']}`",
                *( [f"- 判定公式：`{markdown_cell(display(item['predicate']))}`"] if item.get('assertion_type') == 'predicate' and item.get('predicate') else [] ),
                f"- 所属 CHK：`{item['check_id']}` · {markdown_cell(check['responsibility']) if check else '未解析'}",
                "- 结果引用：",
            ])
            for outcome_ref in item.get("outcome_refs", []):
                resolved = then_by_ref.get(outcome_ref)
                if resolved:
                    scenario, outcome = resolved
                    sections.append(f"  - `{outcome_ref}` · {markdown_cell(scenario['title'])}：{markdown_cell(outcome['statement'])}")
                else:
                    sections.append(f"  - `{outcome_ref}` · 未解析（当前展示数据未包含对应 Then）")
        return "\n".join(sections)

    if "changes" in specification:
        changes = specification["changes"]
        def ids_or_none(items: list[Any]) -> str:
            return "、".join(item if isinstance(item, str) else item.get("id", "") for item in items) or "无"

        added = changes["added"]
        modified = changes["modified"]
        removed = changes["removed"]
        return f"""[DP:SPEC] {event['subject_id']} 验收规格增量

## 关联需求

{specification['requirement_ref']}

## 基础 SPEC

{specification['base_spec_ref']}

## 发布说明

{event['reason']}

## 新增

{scenario_details(added['scenarios'], '新增场景')}

        {check_details(added['checks'], semantic_specification['scenarios'], '新增检查责任')}

        {assertion_details(added['assertions'], semantic_specification['checks'], semantic_specification['scenarios'], '新增原子断言')}

## 修改

{scenario_details(modified['scenarios'], '修改场景')}

        {check_details(modified['checks'], semantic_specification['scenarios'], '修改检查责任')}

        {assertion_details(modified['assertions'], semantic_specification['checks'], semantic_specification['scenarios'], '修改原子断言')}

## 删除

- 场景：{ids_or_none(removed['scenarios'])}
- 检查：{ids_or_none(removed['checks'])}
- 断言：{ids_or_none(removed['assertions'])}

## 未决事项

{list_text(specification['open_questions'])}

{render_machine_block(event)}"""
    return f"""[DP:SPEC] {event['subject_id']} 当前验收规格

## 关联需求

{specification['requirement_ref']}

## 发布说明

{event['reason']}

## 验收场景

### 场景索引

{scenario_index(specification['scenarios'])}

{scenario_details(specification['scenarios'], '场景详情')}

## 检查责任

{check_details(specification['checks'], specification['scenarios'], '检查责任详情')}

## 原子断言

{assertion_details(specification['assertions'], specification['checks'], specification['scenarios'], '原子断言详情')}

## 未决事项

{list_text(specification['open_questions'])}

{render_machine_block(event)}"""


def render_spec(event: dict[str, Any], effective_specification: dict[str, Any] | None = None) -> str:
    """Render a compact Markdown comment for a validated SPEC event."""
    specification = event["specification"]
    semantic = effective_specification or specification
    require("changes" not in semantic, "增量 SPEC 渲染必须提供完整有效快照")
    counts = (
        len(semantic["scenarios"]),
        len(semantic["checks"]),
        len(semantic["assertions"]),
    )
    if "changes" in specification:
        changes = specification["changes"]

        def change_line(label: str, key: str) -> str:
            items = changes[key]
            return (
                f"- {label}：{len(items['scenarios'])} 个场景、"
                f"{len(items['checks'])} 项检查、{len(items['assertions'])} 条断言"
            )

        title = "验收规格增量"
        snapshot_summary = "\n".join((
            f"- 基础 SPEC：`{specification['base_spec_ref']}`",
            change_line("新增", "added"),
            change_line("修改", "modified"),
            change_line("删除", "removed"),
            f"- 合并后规模：{counts[0]} 个场景、{counts[1]} 项检查、{counts[2]} 条断言",
        ))
    else:
        title = "当前验收规格"
        snapshot_summary = (
            f"- 完整快照：{counts[0]} 个场景、"
            f"{counts[1]} 项检查、{counts[2]} 条断言"
        )
    questions = list_text(specification["open_questions"])
    return f"""[DP:SPEC] {event['subject_id']} {title}

## 发布摘要

- 关联需求：`{specification['requirement_ref']}`
- 规格状态：`CONFIRMED`
- 发布说明：{event['reason']}
{snapshot_summary}

## 附件

- HTML 阅读器：`{reader_attachment_filename(event)}`，用于阅读合并后的完整验收规格。
- YAML 事件：`{event_attachment_filename(event)}`，用于解析本次结构化交付事实。

## 未决事项

{questions}

{render_machine_block(event)}"""

    # The detailed renderer below is retained as a compatibility reference;
    # formal comments return from the compact summary path above.
    scenarios = semantic["scenarios"]
    checks = semantic["checks"]
    assertions = semantic["assertions"]

    def markdown(value: Any) -> str:
        return display(value).replace("|", "\\|").replace("\n", " ")

    check_by_scenario: dict[str, list[dict[str, Any]]] = {item["id"]: [] for item in scenarios}
    assertions_by_check: dict[str, list[dict[str, Any]]] = {item["id"]: [] for item in checks}
    then_by_ref = {
        f"{scenario['id']}.{outcome['id']}": outcome
        for scenario in scenarios
        for outcome in scenario.get("then", [])
    }
    for check in checks:
        for scenario_id in check.get("scenario_ids", []):
            check_by_scenario.setdefault(scenario_id, []).append(check)
    for assertion in assertions:
        assertions_by_check.setdefault(assertion["check_id"], []).append(assertion)

    status = "DRAFT" if "DRAFT" in str(event.get("event_id", "")) else "CONFIRMED"
    required_count = sum(1 for item in checks if item.get("required"))
    blocking_count = sum(1 for item in checks if item.get("required") and item.get("blocking"))
    nonblocking_count = sum(1 for item in checks if item.get("required") and not item.get("blocking"))
    if "changes" in specification:
        changes = specification["changes"]
        parts = []
        for label, key in (("新增", "added"), ("修改", "modified"), ("删除", "removed")):
            count = sum(len(changes[key][kind]) for kind in ("scenarios", "checks", "assertions"))
            if count:
                parts.append(f"{label}{count}项")
        change_summary = "、".join(parts) or "无对象变化"
        base_summary = f"相对 `{specification['base_spec_ref']}`：{change_summary}"
        base_line = f"- 基础 SPEC：`{specification['base_spec_ref']}`\n"
    else:
        base_summary = "建立完整规格快照"
        base_line = ""

    index = ["| 编号 | 场景 | 简短目标 |", "|---|---|---|"]
    index.extend(
        f"| `{item['id']}` | {markdown(item['title'])} | 详见该场景的完整验收路径 |"
        for item in scenarios
    )

    rendered_checks: set[str] = set()
    rendered_assertions: set[str] = set()
    sections: list[str] = []
    for scenario in scenarios:
        if sections:
            sections.append("")
        sections.extend([
            f"### {markdown(scenario['title'])}（`{scenario['id']}`）",
            "",
            f"**目标**：{markdown(scenario['business_result'])}",
            "",
            "**前置条件**",
            *(f"- {markdown(value)}" for value in (scenario.get("given") or ["无"])),
            "",
            f"**执行操作**：{markdown(scenario['when'])}",
            "",
            "**预期结果**",
            *(f"- `{outcome['id']}`：{markdown(outcome['statement'])}" for outcome in scenario.get("then", [])),
            f"- 交付面：{markdown(', '.join(scenario.get('delivery_surfaces', [])) or '无')}",
            "",
            "**验证安排**",
        ])
        scenario_checks = check_by_scenario.get(scenario["id"], [])
        if not scenario_checks:
            sections.append("- 未声明检查项")
        for check in scenario_checks:
            check_id = check["id"]
            if check_id in rendered_checks:
                sections.append(f"- 复用检查：`{check_id}`")
                continue
            rendered_checks.add(check_id)
            consequence = "失败阻断" if check.get("blocking") else "失败不阻断总体结论"
            evidence = ", ".join(as_dict(check.get("evidence_requirements")).get("required_artifact_types", [])) or "未指定"
            sections.append(
                f"- `{check_id}`：验证方式 `{check['verification_type']}`｜"
                f"{'必须执行' if check.get('required') else '可选'}｜{consequence}"
            )
            sections.append(f"  - 责任：{markdown(check['responsibility'])}")
            sections.append(f"  - 证据：{markdown(evidence)}")
            for assertion in assertions_by_check.get(check_id, []):
                assertion_id = assertion["id"]
                if assertion_id in rendered_assertions:
                    sections.append(f"  - 复用断言：`{assertion_id}`")
                    continue
                rendered_assertions.add(assertion_id)
                sections.extend([
                    f"  - **验收断言 `{assertion_id}`**：{markdown(assertion['description'])}",
                    f"    - 所属检查：`{check_id}`",
                    "    - 对应场景结果：",
                ])
                for outcome_ref in assertion.get("outcome_refs", []):
                    sections.append(f"      - `{outcome_ref}`：{markdown(then_by_ref[outcome_ref]['statement']) if outcome_ref in then_by_ref else '未解析'}")

    questions = list_text(specification.get("open_questions", [])) if specification.get("open_questions") else f"- {'待确认' if status == 'DRAFT' else '已确认，依据本事件'}"
    title = "验收规格增量" if "changes" in specification else "当前验收规格"
    return f"""[DP:SPEC] {event['subject_id']} {title}

## 评审摘要

- 关联需求：`{specification['requirement_ref']}`
- 需求目标：让负责人无需手工查找编号或跨章节比对，直接理解场景、验证责任和原子断言之间的关系。
- 规格状态：`{status}`
- 本次调整：{base_summary}
{base_line}- 覆盖规模：{len(scenarios)} 个场景、{len(checks)} 项检查、{len(assertions)} 条断言
- 检查属性：{required_count} 项必需，其中 {blocking_count} 项失败阻断、{nonblocking_count} 项必需但不阻断
- 当前需要确认：{'待确认' if status == 'DRAFT' else '已确认，依据本事件'}

## 场景索引

{chr(10).join(index)}

## 按场景验收

{chr(10).join(sections)}

## 未决事项

{questions}

{render_reader_block(event)}

{render_machine_block(event)}"""


def event_attachment_filename(event: dict[str, Any]) -> str:
    subject_id = event.get("subject_id") or event["requirement"]["id"]
    return f"{subject_id}-事件.yaml"


def reader_attachment_filename(event: dict[str, Any]) -> str:
    """Return the stable filename for the human-readable SPEC reader."""
    return f"{event['subject_id']}-阅读器.html"


def render_reader_block(event: dict[str, Any]) -> str:
    return f"""## HTML 阅读器附件

- 文件：`{reader_attachment_filename(event)}`
- 用途：本地草稿和 Issue 阅读结果使用同一份交互式场景阅读视图。"""


def render_machine_block(event: dict[str, Any]) -> str:
    filename = event_attachment_filename(event)
    return f"""## 机器事件附件

- event_id：`{event['event_id']}`
- YAML 附件：`{filename}`
- 解析方式：从 Issue comment 附件下载并解析该 YAML；评论正文不内嵌机器 YAML。"""


def ensure_output_not_legacy_drafts(output_dir: Path) -> None:
    """事件评论和附件不得写入长期 drafts 目录。"""
    resolved = output_dir.expanduser().resolve()
    parts = resolved.parts
    marker = (".local", "dc-loop", "drafts")
    for index in range(len(parts) - len(marker) + 1):
        if parts[index:index + len(marker)] == marker:
            raise EventError("事件输出目录不得位于 .local/dc-loop/drafts；请使用本次 operation workspace")


def render_req(event: dict[str, Any]) -> str:
    requirement = event["requirement"]
    dependencies = [
        f"`{item['id']}` {item['description']}（关联 REQ：{item['related_requirement_id'] or '无'}）"
        for item in requirement["dependencies"]
    ]
    return f"""[DP:REQ] {requirement['id']} 当前需求

## 需求目标

{requirement['title']}

## 需求陈述

{requirement['statement']}

## Issue No

`{requirement['issue_no']}`

## 业务结果

{list_text(requirement['business_outcomes'])}

## 范围

### 范围内

{list_text(requirement['scope']['included'])}

### 范围外

{list_text(requirement['scope']['excluded'])}

## 约束

{list_text(requirement['constraints'])}

## 依赖

{list_text(dependencies)}

## 未决事项

{list_text(requirement['open_questions'])}

## 发布说明

{event['reason']}

{render_machine_block(event)}"""


def render(event: dict[str, Any], specification: tuple[str, dict[str, Any]] | dict[str, Any] | None = None) -> str:
    if event["node"] == "REQ":
        return render_req(event)
    if event["node"] == "SPEC":
        effective_specification = specification[1] if isinstance(specification, tuple) else specification
        return render_spec(event, effective_specification)
    if event["node"] == "IMPLEMENTATION":
        require(specification is not None, "生成 IMPLEMENTATION 评论必须提供当前有效 SPEC")
        return render_implementation(event, *specification)
    if event["node"] == "ACCEPTANCE":
        return render_acceptance(event)
    raise EventError(f"无法渲染节点: {event['node']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="校验并准备 Deep Crew 交付事件评论")
    parser.add_argument("--event-file", required=True, type=Path)
    parser.add_argument("--issue", required=True)
    parser.add_argument("--comments-json", type=Path)
    parser.add_argument("--requirement-file", type=Path, help="REQ 发布时用于一致性校验的已确认需求草案")
    parser.add_argument("--base-spec-file", type=Path, help="增量 SPEC 渲染使用的当前基础完整 SPEC 事件")
    parser.add_argument("--spec-file", type=Path, help="IMPLEMENTATION 评论渲染使用的当前有效完整 SPEC 事件")
    parser.add_argument("--verify-git", action="store_true", help="验证事件仓库路径、commit、HEAD 和 tracked 工作区状态")
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        event = parse_document(args.event_file.resolve())
        info = validate(event)
        if info["node"] == "REQ" and "issue_no" in event["requirement"]:
            require(args.requirement_file is not None, "REQ 事件发布前必须提供 --requirement-file 校验已确认草案")
            validate_req_draft_consistency(event, args.requirement_file.resolve())
        elif info["node"] == "REQ":
            require(args.requirement_file is None, "历史 REQ 结构不能使用当前草案一致性入口；请先迁移为统一 REQ 结构")
        else:
            require(args.requirement_file is None, "--requirement-file 只用于 REQ 事件")
        effective_specification = None
        if info["node"] == "SPEC":
            validate_spec_semantic_review(event["specification"], required=True, publish=True)
            is_delta = "changes" in event["specification"]
            if is_delta:
                require(args.base_spec_file is not None, "增量 SPEC 发布前必须提供 --base-spec-file 合并基础快照")
                base_event = parse_document(args.base_spec_file.resolve())
                base_info = validate(base_event)
                require(base_info["node"] == "SPEC", "--base-spec-file 必须指向 SPEC 事件")
                require(base_event.get("subject_id") == event["specification"]["base_spec_ref"], "基础 SPEC 的 subject_id 与 base_spec_ref 不一致")
                effective_specification = merge_specification(base_event["specification"], event["specification"])
            else:
                require(args.base_spec_file is None, "--base-spec-file 只用于增量 SPEC 事件")
        if args.verify_git:
            verify_git_binding(event)
        comments = load_comments(args.comments_json)
        duplicate = info["event_id"] in existing_event_ids(comments)
        if not duplicate:
            validate_history_numbering(event, comments)
        specification = None
        if info["node"] == "IMPLEMENTATION":
            require(args.spec_file is not None, "生成 IMPLEMENTATION 评论必须提供 --spec-file")
            specification = load_implementation_spec(args.spec_file)
        else:
            require(args.spec_file is None, "--spec-file 只用于 IMPLEMENTATION 事件")
        ensure_output_not_legacy_drafts(args.output_dir)
        output = args.output_dir / f"{info['event_id']}.md"
        attachment = args.output_dir / event_attachment_filename(event)
        reader_output = args.output_dir / reader_attachment_filename(event) if info["node"] == "SPEC" else None
        machine = yaml.safe_dump({"document_type": "deep_crew_delivery_event", "event": event}, allow_unicode=True, sort_keys=False)
        rendered = render(event, ("SPEC", effective_specification) if effective_specification is not None else specification)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        attachment.write_text(machine, encoding="utf-8")
        output.write_text(rendered, encoding="utf-8")
        if reader_output is not None:
            reader_specification = effective_specification or event["specification"]
            reader_output.write_text(
                spec_reader.render(event, reader_specification, status="CONFIRMED"),
                encoding="utf-8",
            )
        result = {"issue": args.issue, "event_id": info["event_id"], "duplicate": duplicate, "comment_file": str(output.resolve()), "attachment_file": str(attachment.resolve())}
        if reader_output is not None:
            result["reader_file"] = str(reader_output.resolve())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (EventError, OSError, ValueError, json.JSONDecodeError, yaml.YAMLError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
