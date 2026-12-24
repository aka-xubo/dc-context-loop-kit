#!/usr/bin/env python3
"""Issue Security 收尾：校验结果，生成版本化报告并发布。"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from validate_security import load_and_validate  # noqa: E402

PLAN_RE = re.compile(r"^plan\.v[1-9]\d*\.md$")
IMPL_RE = re.compile(r"^impl\.v[1-9]\d*\.md$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


def multica(*args: str) -> Any:
    proc = subprocess.run(
        [os.environ.get("MULTICA_BIN", "multica"), *args, "--output", "json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode:
        detail = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(f"multica {' '.join(args[:2])} 失败：{detail}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout.strip()


def validate_args(args: argparse.Namespace) -> list[str]:
    errors: list[str] = []
    if not PLAN_RE.fullmatch(args.plan):
        errors.append(f"计划文件名必须为 plan.v<n>.md：{args.plan}")
    if not IMPL_RE.fullmatch(args.impl):
        errors.append(f"实现文件名必须为 impl.v<n>.md：{args.impl}")
    if not args.branch.strip():
        errors.append("分支不能为空")
    if not COMMIT_RE.fullmatch(args.commit):
        errors.append(f"实现 Commit 必须是 7 到 40 位小写十六进制：{args.commit}")
    if args.blocked is not None:
        if not args.blocked.strip():
            errors.append("--blocked 的原因不能为空")
        return errors
    if args.version is None or args.version < 1:
        errors.append("正常发布需要正整数 --version")
    if args.result is None:
        errors.append("正常发布需要 --result")
    if not args.commits:
        errors.append("正常发布需要至少一个 --commits")
    for sha in args.commits:
        if not COMMIT_RE.fullmatch(sha):
            errors.append(f"审查的 commit 必须是 7 到 40 位小写十六进制：{sha}")
    return errors


def _md(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(_md(item) for item in value)
    if isinstance(value, dict):
        return "; ".join(f"{key}={_md(item)}" for key, item in value.items())
    return str(value)


def render_report(data: dict[str, Any], version: int) -> str:
    metadata = data["metadata"]
    scope = data["scope"]
    conclusion = data["conclusion"]
    lines = [
        "# Issue Security",
        "",
        "## 审查元数据",
        "",
        f"- Issue：{data['issue']}",
        f"- 报告版本：security.v{version}.md",
        f"- 计划：{metadata['plan']}",
        f"- 实现：{metadata['impl']}",
        f"- 分支：{metadata['branch']}",
        f"- 实现 Commit：{metadata['commit']}",
        f"- 审查 Commit：{_md(metadata['commits'])}",
        "",
        "## 审查范围",
        "",
        f"- 基线：{scope['base']}",
        f"- 头 Commit：{scope['head']}",
        f"- 覆盖完整：{'是' if scope['complete'] else '否'}",
        f"- 纳入文件：{len(scope['included_files'])}",
        f"- 排除文件：{len(scope['excluded_files'])}",
        f"- 未覆盖文件：{len(scope['omitted_files'])}",
        "",
        "## 威胁模型",
        "",
    ]
    threat = data["threat_model"]
    for field, title in (
        ("assets", "资产"),
        ("actors", "攻击者"),
        ("boundaries", "边界和数据流"),
        ("assumptions", "假设"),
    ):
        lines.append(f"### {title}")
        lines.extend(f"- {_md(item)}" for item in threat[field])
        lines.append("")
    lines.extend(["## 覆盖清单", ""])
    for row in data["coverage"]:
        lines.append(f"- `{row['path']}`：{row['status']}，{row['reason']}")
    lines.extend(["", "## 安全检查", ""])
    for row in data["checks"]:
        lines.append(f"- {row['category']}：{row['status']}，{row['summary']}（证据：{row['evidence']}）")
    lines.extend(["", "## 正式发现", ""])
    if not data["confirmed"]:
        lines.append("- 无")
    for finding in data["confirmed"]:
        lines.extend(
            [
                f"### {finding['id']} {finding['title']}",
                "",
                f"- 严重性：{finding['severity']}",
                f"- 置信度：{finding['confidence']}",
                f"- 类别：{finding['category']}",
                f"- 位置：{finding['location']}",
                f"- 攻击者：{finding['attacker']}",
                f"- 前置条件：{finding['preconditions']}",
                f"- 可控输入：{finding['controllable_input']}",
                f"- 数据流：{finding['data_flow']}",
                f"- 现有控制：{finding['existing_controls']}",
                f"- 证据：{finding['evidence']}",
                f"- 利用路径：{finding['exploit_path']}",
                f"- 影响：{finding['impact']}",
                f"- 新增或放大：{finding['introduced_or_amplified']}",
                f"- 修复建议：{finding['recommendation']}",
                f"- 独立复核：{finding['independent_review']['status']}，{finding['independent_review']['evidence']}",
                "",
            ]
        )
    lines.extend(["## 待验证风险", ""])
    if not data["needs_validation"]:
        lines.append("- 无")
    for row in data["needs_validation"]:
        lines.extend(
            [
                f"- {row['id']}：{row['risk_signal']}",
                f"  - 位置：{row['location']}",
                f"  - 缺失证据：{row['missing_evidence']}",
                f"  - 确认步骤：{row['confirmation_steps']}",
                f"  - 潜在影响：{row['potential_impact']}",
            ]
        )
    lines.extend(["", "## 已驳回候选", ""])
    if not data["rejected"]:
        lines.append("- 无")
    for row in data["rejected"]:
        lines.append(f"- {row['id']}：{row['signal']}。理由：{row['reason']}。证据：{row['evidence']}（位置：{row['location']}）")
    lines.extend(
        [
            "",
            "## 结论和限制",
            "",
            f"- 结论：{conclusion['status']}",
            f"- 说明：{conclusion['text']}",
            "- 本报告只覆盖列出的 Issue diff 和必要邻接代码，不表示整个仓库不存在历史安全问题。",
            "",
        ]
    )
    return "\n".join(lines)


def render_summary(
    data: dict[str, Any], report_name: str, result_name: str, comment: Any
) -> str:
    conclusion = data["conclusion"]
    scope = data["scope"]
    return "\n".join(
        [
            f"## Issue Security：{report_name}",
            "",
            f"- 安全报告：{report_name}",
            f"- 结构化结果：{result_name}",
            f"- 结论：{conclusion['status']}",
            f"- 正式发现：{len(data['confirmed'])}",
            f"- 待验证风险：{len(data['needs_validation'])}",
            f"- 已驳回候选：{len(data['rejected'])}",
            f"- 覆盖完整：{'是' if scope['complete'] else '否'}",
            f"- 覆盖说明：{conclusion['text']}",
            "",
        ]
    )


def publish(issue: str, summary: Path, attachments: list[Path]) -> Any:
    args = ["issue", "comment", "add", issue, "--content-file", str(summary)]
    for attachment in attachments:
        args.extend(["--attachment", str(attachment)])
    return multica(*args)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Issue Security 收尾")
    parser.add_argument("issue")
    parser.add_argument("--impl", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--commits", nargs="*", default=[])
    parser.add_argument("--version", type=int)
    parser.add_argument("--result", type=Path)
    parser.add_argument("--blocked")
    parser.add_argument("--cleanup", type=Path)
    args = parser.parse_args(argv)

    errors = validate_args(args)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    generated: list[Path] = []
    result: dict[str, Any] = {"issue": args.issue}
    exit_code = 0
    try:
        out_dir = args.cleanup or (args.result.parent if args.result else Path("."))
        out_dir.mkdir(parents=True, exist_ok=True)
        summary_path = out_dir / "summary.md"
        generated.append(summary_path)
        fields = {
            "plan": args.plan,
            "impl": args.impl,
            "branch": args.branch,
            "commit": args.commit,
            "commits": args.commits,
        }
        if args.blocked is not None:
            summary_path.write_text(
                "\n".join(
                    [
                        "## Issue Security：未开始安全审查",
                        "",
                        f"- 计划：{args.plan}",
                        f"- 实现：{args.impl}",
                        f"- 分支：{args.branch}",
                        f"- Commit：{args.commit}",
                        f"- 结论：未完成：{args.blocked.strip()}",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            result["conclusion"] = f"未完成：{args.blocked.strip()}"
            result["comment"] = publish(args.issue, summary_path, [])
        else:
            data = load_and_validate(args.result, args.issue)
            data["metadata"].update(fields)
            report_name = f"security.v{args.version}.md"
            result_name = f"security-result.v{args.version}.json"
            report_path = out_dir / report_name
            result_path = out_dir / result_name
            report_path.write_text(render_report(data, args.version), encoding="utf-8")
            result_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            generated.extend([report_path, result_path, args.result])
            summary_path.write_text(
                render_summary(data, report_name, result_name, None),
                encoding="utf-8",
            )
            result.update(
                {
                    "report": report_name,
                    "result_file": result_name,
                    "conclusion": data["conclusion"]["status"],
                    "counts": {
                        "confirmed": len(data["confirmed"]),
                        "needs_validation": len(data["needs_validation"]),
                        "rejected": len(data["rejected"]),
                    },
                    "scope_complete": data["scope"]["complete"],
                }
            )
            result["comment"] = publish(args.issue, summary_path, [report_path, result_path])
    except ValueError as exc:
        result["error"] = str(exc)
        exit_code = 1
    except (OSError, UnicodeDecodeError, RuntimeError) as exc:
        result["error"] = str(exc)
        exit_code = 3
    finally:
        removed: list[str] = []
        for path in generated:
            if path.exists() and path.is_file():
                path.unlink()
                removed.append(str(path))
        if args.cleanup and args.cleanup.exists():
            shutil.rmtree(args.cleanup)
            removed.append(str(args.cleanup))
        result["removed"] = removed
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
