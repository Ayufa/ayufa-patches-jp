#!/usr/bin/env python3
"""Safely sync the bundled Piko x-lite source copy from upstream.

The script only fetches crimera/piko over HTTPS. It applies upstream diffs
three-way to sources/piko so non-overlapping local translations and extensions
survive. Any overlapping conflict aborts the run; it never pushes to upstream.
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "sources" / "piko"
BASE_FILE = SOURCE_DIR / "UPSTREAM_BASE.md"
VERIFY_FILE = ROOT / "scripts" / "verify_bundle.py"
BUILD_FILE = ROOT / "build_combined.py"
UPSTREAM_URL = "https://github.com/crimera/piko.git"
UPSTREAM_BRANCH = "x-lite"
PATCH_LIST = "patches-list.json"
ENGLISH_STRINGS = "patches/src/main/resources/addresources/values/newx/strings.xml"
JAPANESE_STRINGS = "patches/src/main/resources/addresources/values-ja-rJP/newx/strings.xml"


def git(*args: str, check: bool = True, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        input=input_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=check,
    )


def is_excluded_upstream_path(path: str) -> bool:
    """Return True for paths intentionally omitted from the bundled copy."""
    path = PurePosixPath(path).as_posix().lstrip("./")
    excluded_prefixes = (
        "patches/src/main/kotlin/app/crimera/patches/instagram/",
        "patches/src/main/kotlin/app/crimera/patches/twitter/",
        "patches/src/main/kotlin/app/revanced/",
        "extensions/instagram/",
        "extensions/twitter/",
        "extensions/all/",
    )
    if path.startswith(excluded_prefixes):
        return True
    if path == "patches/src/main/kotlin/app/morphe/patches/all/misc/updates/DisablePlayStoreUpdates.kt":
        return True
    resource_twitter = "patches/src/main/resources/twitter/"
    if path.startswith(resource_twitter):
        return not path.startswith(resource_twitter + "bringbacktwitter/")
    resource_addresources = "patches/src/main/resources/addresources/"
    if path.startswith(resource_addresources):
        parts = path[len(resource_addresources):].split("/")
        if len(parts) >= 2 and parts[1] in {"instagram", "twitter"}:
            return True
    return False


def parse_base_commit() -> str:
    text = BASE_FILE.read_text(encoding="utf-8")
    match = re.search(r"^- commit:\s*([0-9a-f]{40})\s*$", text, re.M)
    if not match:
        raise ValueError(f"No upstream base commit in {BASE_FILE}")
    return match.group(1)


def parse_patch_list(raw: str) -> list[dict]:
    data = json.loads(raw)
    patches = data.get("patches") if isinstance(data, dict) else data
    if not isinstance(patches, list):
        raise ValueError("Upstream patches-list.json has no patches array")
    return patches


def x_patch_entries(raw: str) -> list[dict]:
    entries = [
        item
        for item in parse_patch_list(raw)
        if isinstance(item, dict)
        and str(item.get("name", "")).startswith("NewX:")
        and any(
            isinstance(package, dict)
            and package.get("packageName") == "com.twitter.android"
            for package in (item.get("compatiblePackages") or [])
        )
    ]
    names = [item["name"] for item in entries]
    if not names or len(names) != len(set(names)):
        raise ValueError("Could not determine a unique NewX patch inventory from upstream")
    return entries


def changed_paths(base: str, head: str) -> list[str]:
    result = git("diff", "--no-renames", "--name-only", base, head)
    return [line for line in result.stdout.splitlines() if line]


def upstream_diff(base: str, head: str, paths: list[str]) -> str:
    pieces: list[str] = []
    for path in paths:
        if is_excluded_upstream_path(path):
            continue
        result = git("diff", "--binary", "--full-index", "--no-renames", base, head, "--", path)
        pieces.append(result.stdout)
    return "".join(pieces)


def literal_assignment(text: str, variable: str) -> tuple[object, re.Match[str]]:
    match = re.search(
        rf"^{re.escape(variable)}\s*=\s*(\[.*?^\])",
        text,
        re.M | re.S,
    )
    if not match:
        raise ValueError(f"Could not find {variable} assignment")
    return ast.literal_eval(match.group(1)), match


def python_list_source(names: list[str], indent: str = "    ") -> str:
    lines = ["["]
    lines.extend(f"{indent}{name!r}," for name in names)
    lines.append("]")
    return "\n".join(lines)


def update_source_inventory(upstream_names: list[str]) -> None:
    """Update expected patch names and preserve the established list order."""
    build_text = BUILD_FILE.read_text(encoding="utf-8")
    old_order, build_match = literal_assignment(build_text, "UPSTREAM_X_LIST_ORDER")
    if not isinstance(old_order, list):
        raise ValueError("UPSTREAM_X_LIST_ORDER is not a list")
    new_order = [name for name in old_order if name in upstream_names]
    new_order.extend(name for name in upstream_names if name not in new_order)
    if new_order != old_order:
        build_text = (
            build_text[:build_match.start(1)]
            + python_list_source(new_order)
            + build_text[build_match.end(1):]
        )
    build_text = build_text.replace(
        "# The order of upstream crimera/piko-newx's published patches-list.json\n# (v3.73.0). The Morphe Gradle plugin emits the generated list sorted\n# by patch name instead; the generated X entries are reordered to\n# match upstream's published list so the released asset reads the\n# same. This is cosmetic only: the patcher sorts by name at runtime\n# regardless of the list order. Keep in sync with EXPECTED_X_ORDER in\n# scripts/verify_bundle.py.",
        "# Preserve the established NewX display order. The sync script keeps\n# surviving entries in this order and appends new upstream x-lite entries\n# in their source-list order. This is cosmetic only: the patcher sorts by\n# name at runtime. Keep in sync with EXPECTED_X_ORDER in verify_bundle.py.",
    )
    BUILD_FILE.write_text(build_text, encoding="utf-8")

    verify_text = VERIFY_FILE.read_text(encoding="utf-8")
    old_expected_order, order_match = literal_assignment(verify_text, "EXPECTED_X_ORDER")
    if not isinstance(old_expected_order, list):
        raise ValueError("EXPECTED_X_ORDER is not a list")
    verify_order = [name for name in old_expected_order if name in upstream_names]
    verify_order.extend(name for name in upstream_names if name not in verify_order)
    if verify_order != old_expected_order:
        verify_text = (
            verify_text[:order_match.start(1)]
            + python_list_source(verify_order)
            + verify_text[order_match.end(1):]
        )

    expected_match = re.search(
        r"^EXPECTED_PATCHES\s*=\s*\{\n\s*\"com\.twitter\.android\"\s*:\s*\{.*?^\s*\},\n\}",
        verify_text,
        re.M | re.S,
    )
    if not expected_match:
        raise ValueError("Could not find com.twitter.android EXPECTED_PATCHES")
    current_expected = ast.literal_eval(expected_match.group(0).split("=", 1)[1].strip())
    if set(current_expected.get("com.twitter.android", set())) != set(upstream_names):
        names_source = "\n".join(f"            {name!r}," for name in sorted(upstream_names))
        expected_replacement = (
            'EXPECTED_PATCHES = {\n'
            '    "com.twitter.android": {\n'
            f"{names_source}\n"
            "    },\n"
            "}"
        )
        verify_text = (
            verify_text[:expected_match.start()]
            + expected_replacement
            + verify_text[expected_match.end():]
        )
    verify_text = verify_text.replace(
        "# The full listed patch inventory of the two source copies\n# (sources/piko @ 340dd02, sources/twitch @ v1.5.0 base). Patch names\n# are upstream's English names and are NEVER translated (the patcher\n# sorts execution by name; see docs/UPSTREAM.md). The X list is kept\n# in the exact order of upstream crimera/piko-newx v3.73.0's\n# published patches-list.json.",
        "# Expected NewX names are refreshed from the upstream x-lite\n# patches-list.json by scripts/sync_piko_upstream.py. Names stay in\n# upstream English because the patcher sorts execution by name.",
    )
    verify_text = verify_text.replace(
        "# Upstream crimera/piko-newx v3.73.0's published patches-list.json\n# order for X (the generated list must keep this order).",
        "# Established NewX display order; the sync script appends new x-lite\n# names in source-list order and keeps this list aligned with build_combined.py.",
    )
    VERIFY_FILE.write_text(verify_text, encoding="utf-8")


def xml_string_map(raw: str) -> dict[str, str]:
    root = ET.fromstring(raw)
    result: dict[str, str] = {}
    for node in root:
        if node.tag == "string" and node.get("name"):
            name = node.get("name", "")
            if name in result:
                raise ValueError(f"Duplicate string resource key: {name}")
            result[name] = "".join(node.itertext())
    return result


def validate_placeholders(english: dict[str, str], japanese: dict[str, str]) -> None:
    """Ensure existing translated keys retain the source format arguments."""
    pattern = re.compile(r"%(?:\d+\$)?[-+#0,(<]*\d*(?:\.\d+)?[sdif]|%%")
    for key in sorted(english.keys() & japanese.keys()):
        source_tokens = Counter(pattern.findall(english[key]))
        translated_tokens = Counter(pattern.findall(japanese[key]))
        if source_tokens != translated_tokens:
            raise ValueError(
                f"Placeholder mismatch for string {key}: "
                f"English={sorted(source_tokens.elements())}, "
                f"Japanese={sorted(translated_tokens.elements())}"
            )


def read_git_file(revision: str, path: str) -> str:
    return git("show", f"{revision}:{path}").stdout


def description_changes(base: str, head: str) -> list[str]:
    old = {item["name"]: item.get("description") for item in x_patch_entries(read_git_file(base, PATCH_LIST))}
    new = {item["name"]: item.get("description") for item in x_patch_entries(read_git_file(head, PATCH_LIST))}
    changed = []
    for name in new:
        if name not in old:
            changed.append(f"new patch: {name}")
        elif old[name] != new[name]:
            changed.append(f"description changed: {name}")
    for name in old:
        if name not in new:
            changed.append(f"patch removed: {name}")
    return changed


def changed_ui_strings(base: str, head: str) -> list[str]:
    try:
        old = xml_string_map(read_git_file(base, ENGLISH_STRINGS))
        new = xml_string_map(read_git_file(head, ENGLISH_STRINGS))
    except subprocess.CalledProcessError:
        return []
    return sorted(name for name in old.keys() & new.keys() if old[name] != new[name])


def localization_coverage() -> tuple[list[str], int, int]:
    english = xml_string_map((SOURCE_DIR / ENGLISH_STRINGS).read_text(encoding="utf-8"))
    japanese_path = SOURCE_DIR / JAPANESE_STRINGS
    japanese = xml_string_map(japanese_path.read_text(encoding="utf-8")) if japanese_path.exists() else {}
    extra = sorted(set(japanese) - set(english))
    if extra:
        raise ValueError(f"Japanese resources contain keys absent upstream: {', '.join(extra)}")
    validate_placeholders(english, japanese)
    missing = sorted(set(english) - set(japanese))
    return missing, len(japanese.keys() & english.keys()), len(english)


def write_summary(markdown: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as stream:
            stream.write(markdown.rstrip() + "\n")


def update_base_record(old_base: str, head: str) -> None:
    text = BASE_FILE.read_text(encoding="utf-8")
    date = git("show", "-s", "--format=%cs", head).stdout.strip()
    text, commit_count = re.subn(r"(?m)^- commit:\s*[0-9a-f]{40}\s*$", f"- commit: {head}", text, count=1)
    text, date_count = re.subn(r"(?m)^- commit-date:.*$", f"- commit-date: {date}", text, count=1)
    if commit_count != 1 or date_count != 1:
        raise ValueError("Could not update commit fields in sources/piko/UPSTREAM_BASE.md")
    note = (
        f"- updated: {date} (automated x-lite sync: {old_base[:7]} → {head[:7]}; "
        "excluded app paths remain omitted)\n"
    )
    insertion = re.search(r"(?m)^- commit-date:.*\n", text)
    if not insertion:
        raise ValueError("Could not locate commit-date line in upstream record")
    text = text[:insertion.end()] + note + text[insertion.end():]
    BASE_FILE.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-url", default=UPSTREAM_URL, help=argparse.SUPPRESS)
    parser.add_argument("--branch", default=UPSTREAM_BRANCH, help=argparse.SUPPRESS)
    args = parser.parse_args()

    status = git("status", "--porcelain").stdout
    if status:
        print("ERROR: working tree must be clean before upstream synchronization:", file=sys.stderr)
        print(status, file=sys.stderr)
        return 2

    old_base = parse_base_commit()
    git("fetch", "--no-tags", "--no-recurse-submodules", args.upstream_url, args.branch)
    head = git("rev-parse", "FETCH_HEAD").stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise ValueError(f"Invalid upstream commit: {head}")
    if old_base == head:
        print(f"Piko x-lite is already current at {head}")
        write_summary(f"## Piko x-lite sync\n\nNo upstream changes; source copy already matches `{head[:7]}`.")
        return 0
    ancestor = git("merge-base", "--is-ancestor", old_base, head, check=False)
    if ancestor.returncode != 0:
        raise RuntimeError(
            f"Recorded base {old_base} is not an ancestor of upstream {head}; "
            "manual reconciliation is required."
        )

    all_paths = changed_paths(old_base, head)
    omitted = [path for path in all_paths if is_excluded_upstream_path(path)]
    included = [path for path in all_paths if not is_excluded_upstream_path(path)]
    translations_to_review = description_changes(old_base, head)
    changed_keys = changed_ui_strings(old_base, head)
    names = [item["name"] for item in x_patch_entries(read_git_file(head, PATCH_LIST))]

    print(f"Upstream: {old_base[:7]} -> {head[:7]}")
    print(f"Included changed paths: {len(included)}; excluded upstream paths: {len(omitted)}")
    if translations_to_review:
        print("New or changed NewX inventory/descriptions require Japanese review:")
        for item in translations_to_review:
            print(f"  - {item}")
    if changed_keys:
        print("NewX settings strings whose English source changed (review Japanese translations):")
        for key in changed_keys:
            print(f"  - {key}")

    patch = upstream_diff(old_base, head, included)
    if patch:
        applied = git(
            "apply", "--3way", f"--directory={SOURCE_DIR.relative_to(ROOT).as_posix()}",
            check=False, input_text=patch,
        )
        if applied.returncode != 0:
            failure = (
                "## Piko x-lite sync stopped\n\n"
                f"Three-way application of `{old_base[:7]}..{head[:7]}` failed. "
                "No upstream base was advanced and no sync PR should be opened.\n\n"
                "### Conflicting or overlapping files\n\n````text\n"
                f"{applied.stdout}{applied.stderr}`````\n\n"
                "Resolve the source/translation or Ayufa extension conflict, then rerun the sync."
            )
            git("reset", "--hard", "HEAD", check=False)
            write_summary(failure)
            print(failure, file=sys.stderr)
            return 1
    else:
        print("No changes in the bundled source scope; only the upstream base record will advance.")

    try:
        update_source_inventory(names)
        update_base_record(old_base, head)
        missing_keys, covered, total = localization_coverage()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError):
        if git("status", "--porcelain").stdout:
            git("reset", "--hard", "HEAD", check=False)
        raise
    if missing_keys:
        print(f"Japanese settings coverage after sync: {covered}/{total}; missing keys fall back to English:")
        for key in missing_keys:
            print(f"  - {key}")
    else:
        print(f"Japanese settings coverage after sync: {covered}/{total}")

    changed_after = git("status", "--short").stdout.strip()
    summary_lines = [
        "## Piko x-lite sync",
        "",
        f"Upstream advanced from `{old_base[:7]}` to `{head[:7]}`.",
        f"Applied {len(included)} changed paths; omitted {len(omitted)} paths from excluded apps.",
        "",
        "### Translation review",
        "",
        f"Japanese settings strings covered: {covered}/{total}.",
    ]
    if missing_keys:
        summary_lines.extend(["", "Missing Japanese setting keys (English fallback):", ""])
        summary_lines.extend(f"- `{key}`" for key in missing_keys)
    if changed_keys:
        summary_lines.extend(["", "English settings values changed; review their Japanese counterparts:", ""])
        summary_lines.extend(f"- `{key}`" for key in changed_keys)
    if translations_to_review:
        summary_lines.extend(["", "New or changed NewX patch descriptions/inventory:", ""])
        summary_lines.extend(f"- {item}" for item in translations_to_review)
    summary_lines.extend([
        "",
        "Review the Japanese wording and Ayufa-specific download extensions before merging. "
        "This workflow opens a review PR; it does not publish a release.",
        "",
        "### Changed files",
        "",
    ])
    summary_lines.extend(f"- `{line}`" for line in changed_after.splitlines())
    write_summary("\n".join(summary_lines))
    print(f"Prepared sync changes for {head}; review translations before merging.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        message = f"Piko x-lite sync failed: {error}"
        write_summary(f"## Piko x-lite sync failed\n\n{message}")
        print(message, file=sys.stderr)
        raise SystemExit(1)
