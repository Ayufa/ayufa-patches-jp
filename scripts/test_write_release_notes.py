import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import write_release_notes


class WriteReleaseNotesTests(unittest.TestCase):
    def test_counts_only_translatable_settings(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            metadata = root / "metadata.json"
            summary = root / "summary.json"
            output = root / "release-notes.md"
            metadata.write_text(json.dumps({
                "version": "2.1.0",
                "x_targets_declared_by_upstream": ["12.48.1-prod.01"],
                "piko_version": "3.12.0",
                "piko_commit": "969c49f4e2b5d5e78e5ff8cf449299c40b620652",
            }), encoding="utf-8")
            summary.write_text(json.dumps({
                "manifest": {"Patcher-Version": "2.8.2"},
                "newx_patch_count": 53,
                "japanese_settings_strings": 569,
                "japanese_settings_translatable": 568,
                "japanese_settings_untranslated": [],
            }), encoding="utf-8")
            arguments = [
                "write_release_notes.py",
                "--metadata", str(metadata),
                "--summary", str(summary),
                "--out", str(output),
            ]
            with patch.object(sys, "argv", arguments):
                write_release_notes.main()

            notes = output.read_text(encoding="utf-8")
            self.assertIn("Piko設定画面の日本語文字列: 568/568件。", notes)
            self.assertNotIn("569/568", notes)


if __name__ == "__main__":
    unittest.main()
