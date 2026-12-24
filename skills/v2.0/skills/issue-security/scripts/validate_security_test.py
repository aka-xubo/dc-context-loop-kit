#!/usr/bin/env python3

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from validate_security import validate_result


def valid_result() -> dict:
    return {
        "schema_version": "1.0",
        "issue": "HTW-2152",
        "mode": "diff",
        "metadata": {
            "plan": "plan.v2.md",
            "impl": "impl.v1.md",
            "branch": "issue/HTW-2152",
            "commit": "3f9c2ab",
            "commits": ["3f9c2ab"],
        },
        "scope": {
            "base": "1111111",
            "head": "3f9c2ab",
            "complete": True,
            "included_files": ["src/auth.py"],
            "excluded_files": [],
            "omitted_files": [],
        },
        "threat_model": {
            "assets": ["租户数据"],
            "actors": ["低权限租户用户"],
            "boundaries": ["HTTP -> API -> 数据库"],
            "assumptions": ["认证中间件在入口运行"],
        },
        "coverage": [
            {
                "path": "src/auth.py",
                "status": "reviewed",
                "reason": "检查授权和输入流",
            }
        ],
        "checks": [
            {
                "category": "身份与授权",
                "status": "reviewed",
                "evidence": "src/auth.py:10-40",
                "summary": "检查对象级授权",
            }
        ],
        "confirmed": [],
        "needs_validation": [],
        "rejected": [],
        "conclusion": {
            "status": "complete_no_findings",
            "text": "未发现达到阈值的安全漏洞",
        },
    }


class ValidateSecurityTest(unittest.TestCase):
    def test_valid_result(self):
        self.assertEqual(validate_result(valid_result(), "HTW-2152"), [])

    def test_incomplete_scope_requires_omitted_files_and_conclusion(self):
        data = valid_result()
        data["scope"]["complete"] = False
        data["conclusion"]["status"] = "complete_no_findings"
        errors = validate_result(data, "HTW-2152")
        self.assertTrue(any("omitted_files" in item for item in errors))
        self.assertTrue(any("incomplete_scope" in item for item in errors))

    def test_formal_finding_requires_independent_review(self):
        data = valid_result()
        data["confirmed"] = [
            {
                "id": "S1",
                "severity": "HIGH",
                "confidence": "HIGH",
                "category": "输入与注入",
                "title": "SQL 注入",
                "location": "src/auth.py:20",
                "attacker": "已认证低权限用户",
                "preconditions": "可以提交租户 ID",
                "controllable_input": "request.tenant_id",
                "data_flow": "请求进入 SQL 拼接",
                "existing_controls": "无参数化",
                "evidence": "src/auth.py:20",
                "exploit_path": "提交引号并扩展查询条件",
                "impact": "读取其他租户数据",
                "recommendation": "使用参数化查询",
                "introduced_or_amplified": True,
                "independent_review": {"status": "confirmed", "evidence": "二次复核"},
            }
        ]
        data["conclusion"]["status"] = "high_risk"
        self.assertEqual(validate_result(data, "HTW-2152"), [])

    def test_duplicate_ids_are_rejected(self):
        data = valid_result()
        data["needs_validation"] = [
            {
                "id": "S1",
                "risk_signal": "可疑 URL",
                "location": "src/a.py:1",
                "missing_evidence": "攻击者可控性",
                "confirmation_steps": "确认调用方",
                "potential_impact": "SSRF",
            }
        ]
        data["rejected"] = [
            {
                "id": "S1",
                "signal": "同一信号",
                "location": "src/a.py:1",
                "reason": "历史代码",
                "evidence": "旧提交",
            }
        ]
        self.assertTrue(any("编号重复" in item for item in validate_result(data, "HTW-2152")))

    def test_needs_validation_has_its_own_conclusion(self):
        data = valid_result()
        data["needs_validation"] = [
            {
                "id": "S1",
                "risk_signal": "URL 可能可控",
                "location": "src/a.py:1",
                "missing_evidence": "调用方约束",
                "confirmation_steps": "检查部署配置",
                "potential_impact": "SSRF",
            }
        ]
        data["conclusion"]["status"] = "needs_validation"
        self.assertEqual(validate_result(data, "HTW-2152"), [])

    def test_coverage_must_match_scope_and_status(self):
        data = valid_result()
        data["scope"]["excluded_files"] = ["dist/app.js"]
        data["scope"]["omitted_files"] = ["generated/schema.json"]
        data["scope"]["complete"] = False
        data["coverage"] = [
            data["coverage"][0],
            {"path": "dist/app.js", "status": "reviewed", "reason": "错误状态"},
            {"path": "unlisted.txt", "status": "reviewed", "reason": "不在范围"},
        ]
        errors = validate_result(data, "HTW-2152")
        self.assertTrue(any("coverage 缺少 scope 文件" in item for item in errors))
        self.assertTrue(any("scope 未列出的路径" in item for item in errors))
        self.assertTrue(any("排除文件必须使用 excluded" in item for item in errors))

    def test_duplicate_check_categories_are_rejected(self):
        data = valid_result()
        data["checks"].append(
            {
                "category": "身份与授权",
                "status": "reviewed",
                "evidence": "src/auth.py:41",
                "summary": "重复类别",
            }
        )
        self.assertTrue(any("checks.category 重复" in item for item in validate_result(data, "HTW-2152")))


if __name__ == "__main__":
    unittest.main()
