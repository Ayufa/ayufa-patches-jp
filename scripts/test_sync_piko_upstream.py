import ast
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_piko_upstream as sync


class SyncPikoUpstreamTests(unittest.TestCase):
    def test_omitted_app_paths_are_excluded_but_bringback_twitter_is_kept(self):
        excluded = [
            "patches/src/main/kotlin/app/crimera/patches/instagram/Foo.kt",
            "patches/src/main/kotlin/app/crimera/patches/twitter/Foo.kt",
            "patches/src/main/kotlin/app/revanced/Foo.kt",
            "extensions/instagram/src/Foo.java",
            "extensions/twitter/src/Foo.java",
            "extensions/all/src/Foo.java",
            "patches/src/main/resources/twitter/theme/colors.xml",
            "patches/src/main/resources/addresources/values-ja-rJP/instagram/strings.xml",
            "patches/src/main/resources/addresources/values/twitter/strings.xml",
            "patches/src/main/kotlin/app/morphe/patches/all/misc/updates/DisablePlayStoreUpdates.kt",
        ]
        for path in excluded:
            with self.subTest(path=path):
                self.assertTrue(sync.is_excluded_upstream_path(path))

        self.assertFalse(
            sync.is_excluded_upstream_path(
                "patches/src/main/resources/twitter/bringbacktwitter/strings.xml"
            )
        )
        self.assertFalse(
            sync.is_excluded_upstream_path(
                "patches/src/main/resources/addresources/values/newx/strings.xml"
            )
        )

    def test_extracts_only_newx_patches_for_x_package(self):
        source = {
            "patches": [
                {
                    "name": "NewX: Keep English name",
                    "compatiblePackages": [{"packageName": "com.twitter.android"}],
                },
                {
                    "name": "Instagram: Not included",
                    "compatiblePackages": [{"packageName": "com.instagram.android"}],
                },
                {
                    "name": "Legacy X patch",
                    "compatiblePackages": [{"packageName": "com.twitter.android"}],
                },
            ]
        }
        entries = sync.x_patch_entries(json.dumps(source))
        self.assertEqual([entry["name"] for entry in entries], ["NewX: Keep English name"])

    def test_rejects_duplicate_xml_keys(self):
        xml = '<resources><string name="same">one</string><string name="same">two</string></resources>'
        with self.assertRaisesRegex(ValueError, "Duplicate string resource key: same"):
            sync.xml_string_map(xml)

    def test_placeholder_mismatch_is_rejected(self):
        english = {"sample": "Hello %1$s (%2$d) %%"}
        japanese = {"sample": "こんにちは %1$s (%%)"}
        with self.assertRaisesRegex(ValueError, "Placeholder mismatch for string sample"):
            sync.validate_placeholders(english, japanese)

    def test_matching_placeholders_allow_japanese_reordering(self):
        english = {"sample": "%1$s has %2$d items"}
        japanese = {"sample": "%2$d件を%1$sが保持しています"}
        sync.validate_placeholders(english, japanese)

    def test_inventory_update_keeps_existing_order_and_adds_new_patch(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            build_file = Path(temporary_directory) / "build_combined.py"
            verify_file = Path(temporary_directory) / "verify_bundle.py"
            build_file.write_text(sync.BUILD_FILE.read_text(encoding="utf-8"), encoding="utf-8")
            verify_file.write_text(sync.VERIFY_FILE.read_text(encoding="utf-8"), encoding="utf-8")
            old_order, _ = sync.literal_assignment(
                build_file.read_text(encoding="utf-8"), "UPSTREAM_X_LIST_ORDER"
            )
            new_names = old_order[:-1] + ["NewX: Test-only patch"]

            with patch.object(sync, "BUILD_FILE", build_file), patch.object(
                sync, "VERIFY_FILE", verify_file
            ):
                sync.update_source_inventory(new_names)

            build_order, _ = sync.literal_assignment(
                build_file.read_text(encoding="utf-8"), "UPSTREAM_X_LIST_ORDER"
            )
            verify_text = verify_file.read_text(encoding="utf-8")
            verify_order, _ = sync.literal_assignment(verify_text, "EXPECTED_X_ORDER")
            expected_match = re.search(
                r"^EXPECTED_PATCHES\s*=\s*\{\n\s*\"com\.twitter\.android\"\s*:\s*\{.*?^\s*\},\n\}",
                verify_text,
                re.M | re.S,
            )
            expected = ast.literal_eval(expected_match.group(0).split("=", 1)[1].strip())

            self.assertEqual(build_order, new_names)
            self.assertEqual(verify_order, new_names)
            self.assertEqual(set(expected["com.twitter.android"]), set(new_names))


if __name__ == "__main__":
    unittest.main()
