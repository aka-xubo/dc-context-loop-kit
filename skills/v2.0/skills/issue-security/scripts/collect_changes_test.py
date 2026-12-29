#!/usr/bin/env python3

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from collect_changes import classify_path, collect_changes


class CollectChangesTest(unittest.TestCase):
    def test_unknown_configuration_is_included(self):
        for path in ("infra/main.tf", "policy/app.rego", "application.properties", "start"):
            included, _ = classify_path(path)
            self.assertTrue(included, path)

    def test_build_artifact_is_excluded(self):
        included, reason = classify_path("dist/app.js")
        self.assertFalse(included)
        self.assertIn("构建", reason)

    def test_commit_list_is_required(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "Commit 列表"):
                collect_changes(Path(directory), commits=[])

    def test_collects_only_current_issue_commits(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "old.txt").write_text("old", encoding="utf-8")
            subprocess.run(["git", "add", "old.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "initial"], cwd=repo, check=True)
            subprocess.run(["git", "mv", "old.txt", "new.txt"], cwd=repo, check=True)
            (repo / "new.txt").write_text("new", encoding="utf-8")
            subprocess.run(["git", "add", "new.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "HTW-1: implementation"], cwd=repo, check=True)
            current_one = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            (repo / "other.txt").write_text("other", encoding="utf-8")
            subprocess.run(["git", "add", "other.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "HTW-2: other issue"], cwd=repo, check=True)
            (repo / "current.txt").write_text("current", encoding="utf-8")
            subprocess.run(["git", "add", "current.txt"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-qm", "HTW-1: follow-up"], cwd=repo, check=True)
            current_two = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
            (repo / "untracked.conf").write_text("x", encoding="utf-8")
            result = collect_changes(repo, commits=[current_one, current_two])
            rows = result["changes"]
            self.assertTrue(any(row["path"] == "new.txt" for row in rows))
            self.assertFalse(any(row["path"] == "untracked.conf" for row in rows))
            self.assertFalse(any(row["path"] == "other.txt" for row in rows))
            self.assertTrue(all(row["source"] == "implementation" for row in rows))


if __name__ == "__main__":
    unittest.main()
