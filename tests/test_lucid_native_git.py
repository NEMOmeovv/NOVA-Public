from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.services import lucid_sync_service as sync


def git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return result.stdout.decode("utf-8", errors="replace").strip()


class LucidNativeGitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.remote = self.base / "remote.git"
        self.seed = self.base / "seed"
        self.vault = self.base / "vault"
        self.git_dir = self.base / "native-meta"
        self.state_file = self.base / "state.json"

        git("init", "--bare", "--initial-branch=main", str(self.remote))
        git("clone", str(self.remote), str(self.seed))
        git("config", "user.name", "Test", cwd=self.seed)
        git("config", "user.email", "test@example.invalid", cwd=self.seed)
        (self.seed / "existing.md").write_text("base\n", encoding="utf-8")
        git("add", "existing.md", cwd=self.seed)
        git("commit", "-m", "seed", cwd=self.seed)
        git("push", "origin", "main", cwd=self.seed)

        self.vault.mkdir()
        (self.vault / "existing.md").write_text("base\n", encoding="utf-8")

        self.patches = [
            patch.object(sync, "NATIVE_GIT_DIR", self.git_dir),
            patch.object(sync, "NATIVE_GIT_REMOTE", str(self.remote)),
            patch.object(sync, "STATE_FILE", self.state_file),
            patch.object(sync, "_root", return_value=self.vault),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_native_commit_pushes_selected_path(self):
        sync._ensure_native_repo(fetch=True)
        expected_head = git(
            "--git-dir",
            str(self.remote),
            "rev-parse",
            "main",
        )

        head = sync._commit_remote_changes(
            {"new-note.md": b"native git\n"},
            message="native test",
            expected_head=expected_head,
        )

        self.assertNotEqual(head, expected_head)
        content = git(
            "--git-dir",
            str(self.remote),
            "show",
            "main:new-note.md",
        )
        self.assertEqual(content, "native git")

    def test_safe_pull_applies_remote_only_change(self):
        sync._ensure_native_repo(fetch=True)
        initial = sync.compare_lucid()
        self.assertEqual(initial["changed_count"], 0)

        (self.seed / "existing.md").write_text(
            "changed remotely\n",
            encoding="utf-8",
        )
        git("add", "existing.md", cwd=self.seed)
        git("commit", "-m", "remote update", cwd=self.seed)
        git("push", "origin", "main", cwd=self.seed)

        result = sync.safe_pull_remote_changes()

        self.assertTrue(result["ok"])
        self.assertFalse(result["skipped"])
        self.assertEqual(result["pulled"], 1)
        self.assertEqual(
            (self.vault / "existing.md").read_text(encoding="utf-8"),
            "changed remotely\n",
        )


if __name__ == "__main__":
    unittest.main()
