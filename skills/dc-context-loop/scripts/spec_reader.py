#!/usr/bin/env python3
"""Render the shared interactive HTML reader for a complete SPEC snapshot."""

from __future__ import annotations

from hashlib import sha256
from html import escape
import json
from typing import Any


def _text(value: Any) -> str:
    return escape(str(value), quote=True).replace("\n", "<br>")


def _plain(value: Any) -> str:
    return escape(str(value), quote=False)


def _status(status: str) -> tuple[str, str]:
    if status == "DRAFT":
        return "DRAFT", "待确认草稿"
    if status == "CONFIRMED":
        return "CONFIRMED", "已确认规格"
    raise ValueError("SPEC HTML 状态必须为 DRAFT 或 CONFIRMED")


def content_digest(specification: dict[str, Any]) -> str:
    """Hash only the effective SPEC content, excluding publication metadata."""
    content = {key: value for key, value in specification.items() if key != "semantic_review"}
    payload = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"sha256:{sha256(payload.encode('utf-8')).hexdigest()}"


def _change_summary(event: dict[str, Any]) -> str:
    specification = event.get("specification", {})
    if "changes" not in specification:
        return "建立完整规格快照"
    changes = specification["changes"]
    parts: list[str] = []
    for label, key in (("新增", "added"), ("修改", "modified"), ("删除", "removed")):
        count = sum(len(changes.get(key, {}).get(kind, [])) for kind in ("scenarios", "checks", "assertions"))
        if count:
            parts.append(f"{label}{count}项")
    base = _plain(specification.get("base_spec_ref", ""))
    return f"相对 {base}：{'、'.join(parts) or '无对象变化'}"


def _evidence_label(value: Any) -> str:
    labels = {
        "command_output": "命令输出",
        "api_exchange": "API 交互",
        "state_observation": "状态观察",
        "screenshot": "截图",
    }
    raw = str(value)
    return f"{labels.get(raw, raw)}（{_plain(raw)}）" if raw in labels else _plain(raw)


def _verification_label(value: Any) -> str:
    labels = {"unit": "单元测试", "api": "API 验证", "ui": "界面验证", "e2e": "端到端验证"}
    raw = str(value)
    return f"{labels.get(raw, raw)}（{_plain(raw)}）" if raw in labels else _plain(raw)


def _render_then_reference(ref: str, then_by_ref: dict[str, tuple[dict[str, Any], dict[str, Any]]]) -> str:
    resolved = then_by_ref.get(ref)
    if not resolved:
        return f'<div class="then-ref missing"><span class="then-ref-label">对应预期结果（{_text(ref)}）</span><p>当前规格未解析到对应 Then。</p></div>'
    scenario, outcome = resolved
    return (
        '<div class="then-ref">'
        f'<span class="then-ref-label">对应预期结果（{_text(outcome["id"])}）</span>'
        f'<p>{_text(outcome["statement"])}</p>'
        f'<span class="then-ref-source">{_text(scenario["id"])} · {_text(scenario["title"])}</span>'
        '</div>'
    )


def _render_check(
    check: dict[str, Any],
    assertions: list[dict[str, Any]],
    then_by_ref: dict[str, tuple[dict[str, Any], dict[str, Any]]],
) -> str:
    evidence = as_dict(check.get("evidence_requirements")).get("required_artifact_types", [])
    evidence_text = "、".join(_evidence_label(item) for item in evidence) or "未指定"
    badge_class = "blocking" if check.get("blocking") else "nonblocking"
    badge_text = "失败阻断" if check.get("blocking") else "失败不阻断"
    failure_text = "阻断总体结论" if check.get("blocking") else "不阻断总体结论，仍需记录"
    assertion_html: list[str] = []
    for assertion in assertions:
        refs = assertion.get("outcome_refs", [])
        assertion_html.append(
            '<div class="assertion">'
            f'<div class="assertion-head"><span class="id-chip">{_text(assertion["id"])}</span></div>'
            f'<p>{_text(assertion["description"])}</p>'
            + "".join(_render_then_reference(ref, then_by_ref) for ref in refs)
            + '</div>'
        )
    return (
        f'<div class="check" id="{_text(check["id"])}">'
        '<div class="check-head">'
        f'<p class="check-title"><span class="id-chip">{_text(check["id"])}</span> 检查项</p>'
        f'<span class="check-badge {badge_class}">{badge_text}</span>'
        '</div>'
        '<div class="check-meta">'
        f'<span>验证方式 <b>{_verification_label(check["verification_type"])}</b></span>'
        f'<span>{"必须执行" if check.get("required") else "非必需"}</span>'
        f'<span>证据 <b>{evidence_text}</b></span>'
        '</div>'
        f'<p class="failure">失败后果：{failure_text}。</p>'
        f'<p class="responsibility"><span>验证责任：</span>{_text(check["responsibility"])}</p>'
        f'<div class="assertions">{"".join(assertion_html) or "<p class=empty-inline>未声明验收断言</p>"}</div>'
        '</div>'
    )


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def render(event: dict[str, Any], specification: dict[str, Any], status: str = "CONFIRMED") -> str:
    """Return a self-contained HTML reader for the effective complete SPEC."""
    status_code, status_label = _status(status)
    digest = content_digest(specification)
    scenarios = list(specification.get("scenarios", []))
    checks = list(specification.get("checks", []))
    assertions = list(specification.get("assertions", []))
    check_by_scenario: dict[str, list[dict[str, Any]]] = {item["id"]: [] for item in scenarios}
    assertions_by_check: dict[str, list[dict[str, Any]]] = {item["id"]: [] for item in checks}
    then_by_ref = {
        f'{scenario["id"]}.{outcome["id"]}': (scenario, outcome)
        for scenario in scenarios
        for outcome in scenario.get("then", [])
    }
    for check in checks:
        for scenario_id in check.get("scenario_ids", []):
            check_by_scenario.setdefault(scenario_id, []).append(check)
    for assertion in assertions:
        assertions_by_check.setdefault(assertion["check_id"], []).append(assertion)

    required_count = sum(1 for item in checks if item.get("required"))
    blocking_count = sum(1 for item in checks if item.get("required") and item.get("blocking"))
    nonblocking_count = sum(1 for item in checks if item.get("required") and not item.get("blocking"))
    open_questions = specification.get("open_questions", [])
    semantic_review = as_dict(event.get("specification", {}).get("semantic_review"))
    semantic_items = semantic_review.get("items", [])
    semantic_status = semantic_review.get("status", "历史规格未记录")
    new_rule_count = sum(1 for item in semantic_items if as_dict(item).get("change_kind") == "NEW_RULE")
    confirmation = "待负责人确认" if status_code == "DRAFT" else "已确认，依据当前事件"
    rendered_checks: set[str] = set()
    scenario_html: list[str] = []
    rail_html: list[str] = []
    for index, scenario in enumerate(scenarios):
        scenario_id = scenario["id"]
        scenario_checks = check_by_scenario.get(scenario_id, [])
        outcome_html = "".join(
            f'<div class="outcome" id="{_text(scenario_id)}-{_text(outcome["id"])}">'
            f'<span class="outcome-id">{_text(outcome["id"])}</span><p>{_text(outcome["statement"])}</p></div>'
            for outcome in scenario.get("then", [])
        ) or '<p class="empty-inline">未声明预期结果</p>'
        checks_for_scenario: list[str] = []
        for check in scenario_checks:
            if check["id"] in rendered_checks:
                checks_for_scenario.append(
                    f'<div class="check-reuse"><span class="id-chip">{_text(check["id"])}</span> 已在其他场景展示，当前场景复用该检查。</div>'
                )
            else:
                rendered_checks.add(check["id"])
                checks_for_scenario.append(_render_check(check, assertions_by_check.get(check["id"], []), then_by_ref))
        check_html = "".join(checks_for_scenario) or '<p class="empty-inline">未声明检查项</p>'
        active = " active" if index == 0 else ""
        rail_html.append(
            f'<a href="#{_text(scenario_id)}" class="{"current" if index == 0 else ""}">{_text(scenario_id)}<span>{_text(scenario["title"])}</span></a>'
        )
        scenario_html.append(
            f'<article class="scenario{active}" id="{_text(scenario_id)}">'
            '<div class="scenario-head">'
            f'<div><div class="scenario-kicker">{_text(scenario_id)} · 场景</div><h3>{_text(scenario["title"])}</h3><p class="scenario-goal">{_text(scenario["business_result"])}</p></div>'
            '</div>'
            f'<div class="scenario-tabs"><button class="scenario-tab active" data-panel="path">场景说明<small>{len(scenario.get("then", []))} 条预期结果</small></button><button class="scenario-tab" data-panel="checks">如何验收<small>{len(scenario_checks)} 项检查 · {sum(len(assertions_by_check.get(check["id"], [])) for check in scenario_checks)} 条断言</small></button></div>'
            '<div class="scenario-body">'
            '<div class="scenario-panel path-panel">'
            '<div class="label">前置条件（Given）</div>'
            f'<ul class="given">{"".join(f"<li>{_text(value)}</li>" for value in (scenario.get("given") or ["无"]))}</ul>'
            '<div class="label">执行操作（When）</div>'
            f'<p class="when">{_text(scenario["when"])}</p>'
            '<div class="label">预期结果（Then）</div>'
            f'<div class="outcomes-scroll">{outcome_html}</div>'
            '<div class="label delivery-label">交付面</div>'
            f'<div class="surfaces">{"".join(f"<span class=surface>{_text(value)}</span>" for value in (scenario.get("delivery_surfaces") or ["无"]))}</div>'
            '</div>'
            '<div class="scenario-panel check-panel hidden">'
            '<div class="label">检查项（CHK）</div>'
            f'<div class="checks-scroll">{check_html}</div>'
            '</div>'
            '</div>'
            '</article>'
        )

    questions_html = "".join(f"<li>{_text(value)}</li>" for value in open_questions)
    questions_block = (
        f'<div class="questions"><span>当前需要确认</span><ul>{questions_html}</ul></div>'
        if open_questions
        else f'<div class="questions"><span>当前需要确认</span><p>{confirmation}</p></div>'
    )
    requirement_ref = specification.get("requirement_ref", "")
    title = "增量验收规格" if "changes" in event.get("specification", {}) else "当前验收规格"
    reader_title = f'{event.get("subject_id", "SPEC")} · {title}'
    return f'''<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="spec-content-digest" content="{_text(digest)}">
  <title>{_text(reader_title)}</title>
  <style>
    :root {{ --ink:#263746; --muted:#718091; --line:#dce3ea; --blue:#1769aa; --blue-soft:#eaf3fc; --soft:#f3f6f9; --red:#a5403a; --red-soft:#fbeceb; --amber:#8a5b16; --amber-soft:#fff5dc; }}
    * {{ box-sizing:border-box; }} body {{ margin:0; color:var(--ink); background:#fff; font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB",Arial,sans-serif; }}
    .topbar {{ position:sticky; top:0; z-index:5; display:flex; align-items:center; justify-content:space-between; gap:18px; min-height:58px; padding:12px 24px; border-bottom:1px solid var(--line); background:rgba(255,255,255,.96); backdrop-filter:blur(10px); }}
    .crumb strong {{ display:block; font-size:15px; }} .crumb span {{ color:var(--muted); font-size:12px; }} .status {{ padding:4px 8px; border:1px solid #b9cde8; border-radius:4px; color:var(--blue); background:var(--blue-soft); font-size:11px; font-weight:700; white-space:nowrap; }}
    .layout {{ display:grid; grid-template-columns:220px minmax(0,1fr); min-height:calc(100vh - 58px); }} .rail {{ position:sticky; top:58px; align-self:start; height:calc(100vh - 58px); overflow:auto; padding:24px 15px 30px; border-right:1px solid var(--line); background:#fbfcfd; }} .rail-label,.label {{ color:var(--muted); font-size:11px; font-weight:700; letter-spacing:.08em; }} .rail-label {{ padding:0 9px 9px; }} .rail a {{ display:block; margin:2px 0; padding:8px 9px; border-left:2px solid transparent; color:#425263; text-decoration:none; font-size:13px; line-height:1.35; }} .rail a:hover,.rail a.current {{ border-left-color:var(--blue); color:var(--blue); background:var(--blue-soft); }} .rail a span {{ display:block; color:var(--muted); font-size:11px; }}
    .content {{ min-width:0; padding:29px 42px 60px; }} .summary {{ max-width:980px; padding:19px 20px; border:1px solid var(--line); border-radius:8px; background:#fbfcfd; }} .summary h1 {{ margin:0 0 5px; font-size:22px; line-height:1.3; }} .summary p {{ margin:4px 0; color:#526274; }} .summary-meta {{ display:flex; flex-wrap:wrap; gap:7px 18px; margin-top:13px; color:#526274; font-size:12px; }} .summary-meta b {{ color:var(--ink); }} .summary ul {{ margin:11px 0 0; padding-left:19px; }} .summary ul ul {{ margin-top:3px; }} .questions {{ display:flex; align-items:flex-start; gap:12px; margin-top:13px; padding-top:11px; border-top:1px solid var(--line); color:#526274; font-size:12px; }} .questions>span {{ flex:none; color:var(--muted); font-weight:700; }} .questions p,.questions ul {{ margin:0; padding-left:18px; }}
    .section-title {{ display:flex; align-items:baseline; justify-content:space-between; gap:12px; max-width:980px; margin:34px 0 13px; border-bottom:1px solid var(--line); }} .section-title h2 {{ margin:0 0 9px; font-size:20px; }} .section-title span {{ color:var(--muted); font-size:12px; }} .scenario {{ display:none; max-width:980px; padding:22px 0 28px; border-bottom:1px solid var(--line); scroll-margin-top:78px; }} .scenario.active {{ display:block; }} .scenario-head h3 {{ margin:3px 0; font-size:21px; line-height:1.3; }} .scenario-kicker {{ color:var(--blue); font:700 12px ui-monospace,SFMono-Regular,Menlo,monospace; }} .scenario-goal {{ margin:0; color:#526274; font-size:14px; }}
    .scenario-tabs {{ display:flex; gap:5px; margin-top:21px; border-bottom:1px solid var(--line); }} .scenario-tab {{ border:0; border-bottom:2px solid transparent; padding:8px 11px; color:var(--muted); background:transparent; font-size:13px; cursor:pointer; }} .scenario-tab:hover,.scenario-tab.active {{ border-bottom-color:var(--blue); color:var(--blue); }} .scenario-tab small {{ margin-left:4px; color:var(--muted); font-size:11px; }} .scenario-body {{ display:grid; grid-template-columns:minmax(0,1fr) 310px; gap:27px; margin-top:20px; }} .scenario-panel.hidden {{ display:none; }}
    .outcomes-scroll,.checks-scroll {{ max-height:560px; overflow-y:auto; padding-right:9px; scrollbar-gutter:stable; }} .outcomes-scroll::-webkit-scrollbar,.checks-scroll::-webkit-scrollbar {{ width:7px; }} .outcomes-scroll::-webkit-scrollbar-thumb,.checks-scroll::-webkit-scrollbar-thumb {{ border-radius:8px; background:#c5d0dc; }} .outcomes-scroll::-webkit-scrollbar-track,.checks-scroll::-webkit-scrollbar-track {{ background:#f3f6f9; }} .given {{ margin:0 0 19px; padding-left:19px; color:#334454; }} .when {{ margin:0 0 19px; }} .outcome {{ display:grid; grid-template-columns:102px minmax(0,1fr); gap:10px; padding:10px 0; border-top:1px solid #e7ecf1; scroll-margin-top:88px; }} .outcome:first-child {{ border-top:0; }} .outcome-id {{ color:var(--muted); font:12px ui-monospace,SFMono-Regular,Menlo,monospace; }} .outcome p {{ margin:0; }} .delivery-label {{ margin-top:18px; }} .surfaces {{ display:flex; flex-wrap:wrap; gap:6px; margin-top:7px; }} .surface {{ padding:3px 7px; border-radius:4px; color:#526274; background:var(--soft); font-size:11px; }}
    .check-panel {{ padding-left:16px; border-left:1px solid var(--line); }} .check {{ margin-bottom:13px; padding:13px; border:1px solid var(--line); border-radius:8px; background:#fff; }} .check:last-child {{ margin-bottom:0; }} .check-head {{ display:flex; align-items:flex-start; justify-content:space-between; gap:8px; }} .check-title {{ margin:0; font-size:13px; font-weight:700; line-height:1.4; }} .id-chip {{ display:inline-flex; align-items:center; border:1px solid #b9cde8; border-radius:999px; padding:2px 7px; color:var(--blue); background:var(--blue-soft); font:12px ui-monospace,SFMono-Regular,Menlo,monospace; }} .check-badge {{ flex:none; padding:3px 6px; border-radius:4px; font-size:10px; font-weight:700; }} .check-badge.blocking {{ color:var(--red); background:var(--red-soft); }} .check-badge.nonblocking {{ color:var(--amber); background:var(--amber-soft); }} .check-meta {{ display:flex; flex-wrap:wrap; gap:6px 10px; margin-top:10px; color:var(--muted); font-size:11px; }} .check-meta b {{ color:#3f5060; font-weight:600; }} .failure {{ margin:10px 0 0; padding-top:9px; border-top:1px solid #edf0f3; color:#5c3c39; font-size:12px; }} .responsibility {{ margin:9px 0 0; color:#526274; font-size:12px; }} .responsibility span {{ color:var(--muted); font-weight:700; }} .assertions {{ margin-top:11px; }} .assertion {{ padding:8px 0 0; border-top:1px dashed #dfe5eb; }} .assertion:first-child {{ border-top:0; }} .assertion p {{ margin:5px 0; font-size:12px; }} .assertion-head .id-chip {{ font-size:10px; }} .then-ref {{ margin-top:8px; padding:8px 10px; border-left:2px solid #b9cde8; background:#f7faff; }} .then-ref.missing {{ border-left-color:#d28a86; background:#fff8f7; }} .then-ref-label {{ color:var(--blue); font:11px ui-monospace,SFMono-Regular,Menlo,monospace; }} .then-ref p {{ margin:3px 0 0; color:#526274; font-size:11px; line-height:1.5; }} .then-ref-source {{ display:block; margin-top:3px; color:var(--muted); font-size:10px; }} .check-reuse {{ margin-bottom:13px; padding:11px; border:1px dashed var(--line); color:var(--muted); font-size:12px; }} .empty-inline {{ color:var(--muted); font-size:12px; }} .footer-note {{ max-width:980px; padding-top:30px; color:var(--muted); font-size:12px; }}
    @media (max-width:900px) {{ .layout {{ display:block; }} .rail {{ position:sticky; top:58px; z-index:4; display:flex; gap:4px; height:auto; overflow:auto; padding:8px 10px; border-right:0; border-bottom:1px solid var(--line); }} .rail-label {{ display:none; }} .rail a {{ flex:none; min-width:112px; margin:0; padding:7px 8px; border-left:0; border-bottom:2px solid transparent; }} .rail a:hover,.rail a.current {{ border-left:0; border-bottom-color:var(--blue); }} .content {{ padding:22px 18px 45px; }} .scenario-body {{ display:block; }} .check-panel {{ padding-left:0; border-left:0; }} }}
  </style>
</head>
<body>
  <header class="topbar"><div class="crumb"><strong>{_text(reader_title)}</strong><span>{_text(requirement_ref)} · {status_code}</span></div><span class="status">{_text(status_label)}</span></header>
  <div class="layout">
    <nav class="rail" aria-label="场景导航"><div class="rail-label">按场景阅读</div>{"".join(rail_html)}</nav>
    <main class="content">
      <section class="summary">
        <h1>{_text(reader_title)}</h1>
        <p>按场景集中展示业务结果、前置条件、执行操作、预期结果和验证安排，读者无需在 SCN、CHK、AST 之间来回查找。</p>
        <div class="summary-meta"><span>关联需求 <b>{_text(requirement_ref)}</b></span><span>规格状态 <b>{status_code}</b></span><span>语义审查 <b>{_text(semantic_status)}</b></span><span>审查目标 <b>{len(semantic_items)} 项</b></span><span>新增规则 <b>{new_rule_count} 项</b></span><span>内容摘要 <b>{_text(digest)}</b></span><span>本次调整 <b>{_change_summary(event)}</b></span></div>
        <ul><li><strong>覆盖范围</strong><ul><li>{len(scenarios)} 个场景（SCN）</li><li>{len(checks)} 个检查项（CHK）<ul><li>{blocking_count} 项失败阻断</li><li>{nonblocking_count} 项必需但不阻断</li></ul></li><li>{len(assertions)} 条验收断言（AST）</li></ul></li></ul>
        {questions_block}
      </section>
      <div class="section-title"><h2>按场景验收</h2><span>{len(scenarios)} 个场景 · {sum(len(item.get("then", [])) for item in scenarios)} 条预期结果</span></div>
      {"".join(scenario_html)}
      <p class="footer-note">本地草稿与 Issue 阅读器使用同一份结构化 SPEC 数据和同一套渲染逻辑；机器 YAML 作为独立附件保存，HTML 只负责提供人类可读的交互视图。</p>
    </main>
  </div>
  <script>
    const scenarios = [...document.querySelectorAll('.scenario')];
    const railLinks = [...document.querySelectorAll('.rail a')];
    function scrollToAnchor(target) {{ const topbar = document.querySelector('.topbar'); const offset = topbar.offsetHeight + 16; const top = target.getBoundingClientRect().top + window.scrollY - offset; window.scrollTo({{ top: Math.max(0, top), behavior: 'smooth' }}); }}
    function activatePanel(scenario, panel) {{ const showPath = panel !== 'checks'; scenario.querySelector('.path-panel').classList.toggle('hidden', !showPath); scenario.querySelector('.check-panel').classList.toggle('hidden', showPath); scenario.querySelectorAll('.scenario-tab').forEach(tab => tab.classList.toggle('active', tab.dataset.panel === (showPath ? 'path' : 'checks'))); }}
    function activateScenario(id, shouldScroll = true) {{ const target = document.getElementById(id); if (!target) return null; scenarios.forEach(scenario => scenario.classList.toggle('active', scenario === target)); railLinks.forEach(link => link.classList.toggle('current', link.getAttribute('href') === '#' + id)); if (shouldScroll) scrollToAnchor(target); return target; }}
    railLinks.forEach(link => link.addEventListener('click', event => {{ event.preventDefault(); const target = activateScenario(link.getAttribute('href').slice(1)); if (target) history.replaceState(null, '', '#' + target.id); }}));
    scenarios.forEach(scenario => scenario.querySelectorAll('.scenario-tab').forEach(tab => tab.addEventListener('click', () => activatePanel(scenario, tab.dataset.panel))));
    const initial = location.hash.slice(1); if (initial && document.getElementById(initial)) activateScenario(initial, false);
  </script>
</body>
</html>
'''
