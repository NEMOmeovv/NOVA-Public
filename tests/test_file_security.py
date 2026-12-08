from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova import file_security


class FileSecurityTests(unittest.TestCase):
    def test_runtime_private_files_become_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = base / "data"
            secrets = base / ".secrets"
            logs = base / "logs"
            lucid = base / "LUCID"

            for directory in (data, secrets, logs, lucid):
                directory.mkdir(mode=0o775)

            db = data / "memory.db"
            db.write_text("private", encoding="utf-8")
            db.chmod(0o644)

            note = lucid / "note.md"
            note.write_text("user-facing", encoding="utf-8")
            note.chmod(0o664)

            old_umask = os.umask(0o022)
            os.umask(old_umask)
            try:
                with patch.object(
                    file_security,
                    "PRIVATE_DIRS",
                    (data, secrets, logs),
                ):
                    result = file_security.apply_runtime_file_security()
                self.assertEqual(result["umask"], "077")
                self.assertEqual(data.stat().st_mode & 0o777, 0o700)
                self.assertEqual(secrets.stat().st_mode & 0o777, 0o700)
                self.assertEqual(logs.stat().st_mode & 0o777, 0o700)
                self.assertEqual(db.stat().st_mode & 0o777, 0o600)

                # LUCID is intentionally outside the runtime hardening scope.
                self.assertEqual(lucid.stat().st_mode & 0o777, 0o775)
                self.assertEqual(note.stat().st_mode & 0o777, 0o664)
            finally:
                os.umask(old_umask)


if __name__ == "__main__":
    unittest.main()
