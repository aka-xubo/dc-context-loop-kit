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

    def test_collect_preserves_rename_and_untracked_status(self):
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
            (repo / "untracked.conf").write_text("x", encoding="utf-8")
            result = collect_changes(repo)
            rows = result["changes"]
            self.assertTrue(any(row["path"] == "new.txt" for row in rows))
            self.assertTrue(any(row["status"] == "untracked" for row in rows))


if __name__ == "__main__":
    unittest.main()
