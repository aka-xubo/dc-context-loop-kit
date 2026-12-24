#!/usr/bin/env python3
from __future__ import annotations

import unittest
from pathlib import Path

from collect_changes import classify_path
from security_checks import FORMAL_FINDING_FIELDS, NO_FINDINGS_OUTPUT, render_no_findings, validate_formal_finding

REPORT_TEMPLATE = Path(__file__).resolve().parents[1] / "security.md"


class SecurityChecksTest(unittest.TestCase):
    def test_change_collection_scope_keeps_security_relevant_files_and_excludes_artifacts(self):
        self.assertTrue(classify_path("src/authz/policy.py")[0])
        self.assertTrue(classify_path("deploy/helm/values.yaml")[0])
        self.assertTrue(classify_path("tests/test_policy.py")[0])
        self.assertFalse(classify_path("build/app.js")[0])
        self.assertFalse(classify_path("logs/security.log")[0])
        self.assertFalse(classify_path("screenshots/result.png")[0])
        self.assertTrue(classify_path(".env.example")[0])
        self.assertTrue(classify_path("Dockerfile.dev")[0])

    def test_no_findings_output_is_fixed(self):
        self.assertEqual(render_no_findings(), NO_FINDINGS_OUTPUT)
        self.assertEqual(render_no_findings(), "未发现符合阈值的 HIGH 或 MEDIUM 漏洞。")
        self.assertIn(NO_FINDINGS_OUTPUT, REPORT_TEMPLATE.read_text(encoding="utf-8"))

    def test_high_confidence_finding_requires_all_structured_fields(self):
        finding = {field: f"value-{field}" for field in FORMAL_FINDING_FIELDS}
        finding.update({"severity": "HIGH", "confidence": "HIGH"})
        self.assertEqual(validate_formal_finding(finding), [])

        del finding["exploit_path"]
        self.assertIn("missing field: exploit_path", validate_formal_finding(finding))

    def test_report_template_lists_formal_finding_fields(self):
        report = REPORT_TEMPLATE.read_text(encoding="utf-8")
        for field in FORMAL_FINDING_FIELDS:
            self.assertIn(f"- {field}", report)

    def test_formal_finding_rejects_low_impact_or_low_confidence_values(self):
        finding = {field: "present" for field in FORMAL_FINDING_FIELDS}
        finding.update({"severity": "LOW", "confidence": "LOW"})
        errors = validate_formal_finding(finding)
        self.assertIn("severity must be HIGH or MEDIUM", errors)
        self.assertIn("confidence must be HIGH or MEDIUM", errors)


if __name__ == "__main__":
    unittest.main()
