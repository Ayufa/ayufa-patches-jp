import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_piko_newx_versions as monitor


class CheckPikoNewXVersionsTests(unittest.TestCase):
    def test_extracts_only_targets_inside_newx_compatibility(self):
        source = '''
internal object Constants {
    val COMPATIBILITY_NEW_X =
        Compatibility(targets = listOf(
            AppTarget(version = "12.43.0-prod.01"),
            AppTarget(version = "12.48.1-prod.01", minSdk = 29),
        ))

    const val EXTENSION_PACKAGE = "NewX"
    val COMPATIBILITY_OLD_X = Compatibility(
        targets = listOf(AppTarget(version = "99.0.0-prod.01")),
    )
}
'''
        self.assertEqual(
            monitor.parse_compatibility_versions(source),
            ("12.43.0-prod.01", "12.48.1-prod.01"),
        )

    def test_orders_numeric_version_components(self):
        self.assertGreater(
            monitor.version_key("12.50.0-prod.01"),
            monitor.version_key("12.48.1-prod.01"),
        )
        self.assertEqual(
            monitor.latest_target(["12.43.0-prod.01", "12.50.0-prod.01"]),
            "12.50.0-prod.01",
        )

    def test_report_flags_targets_only_present_on_main_or_dev(self):
        branches = {
            "x-lite": {
                "sha": "a" * 40,
                "date": "2026-11-14T08:53:41Z",
                "versions": ("12.43.0-prod.01",),
            },
            "main": {
                "sha": "b" * 40,
                "date": "2026-12-06T15:00:25Z",
                "versions": ("12.48.1-prod.01",),
            },
            "dev": {
                "sha": "c" * 40,
                "date": "2026-12-13T22:23:05Z",
                "versions": ("12.48.1-prod.01", "12.50.0-prod.01"),
            },
        }
        report = monitor.make_report(
            ("12.43.0-prod.01",),
            "d" * 40,
            branches,
        )
        self.assertIn("Piko `main` advertises targets not present on `x-lite`", report)
        self.assertIn("`12.48.1-prod.01`", report)
        self.assertIn("`12.50.0-prod.01`", report)
        self.assertIn("These are **not** included in this bundle", report)
        self.assertIn("compatibility-list entry alone is not evidence of support", report)

    def test_missing_newx_compatibility_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Could not find COMPATIBILITY_NEW_X"):
            monitor.parse_compatibility_versions("internal object Constants { }\n")


if __name__ == "__main__":
    unittest.main()
