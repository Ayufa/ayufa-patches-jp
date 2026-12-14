#!/usr/bin/env python3
"""Report NewX compatibility targets across Piko's x-lite, main, and dev branches.

This is monitoring only: it never imports code from main/dev or changes the
recorded upstream base. A branch that advertises newer targets still needs a
reviewed code port before this bundle can claim support for them.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILE = (
    ROOT
    / "sources/piko/patches/src/main/kotlin/app/crimera/patches/newx/utils/Constants.kt"
)
BASE_FILE = ROOT / "sources/piko/UPSTREAM_BASE.md"
UPSTREAM_REPO = "https://api.github.com/repos/crimera/piko"
RAW_REPO = "https://raw.githubusercontent.com/crimera/piko"
BRANCHES = ("x-lite", "main", "dev")
CONSTANTS_PATH = (
    "patches/src/main/kotlin/app/crimera/patches/newx/utils/Constants.kt"
)
COMPATIBILITY_ASSIGNMENT = re.compile(r"\bCOMPATIBILITY_NEW_X\s*=")
NEXT_PROPERTY = re.compile(
    r"^\s*(?:(?:private|internal|public)\s+)?(?:const\s+)?val\s+\w+\s*=",
    re.MULTILINE,
)
APP_TARGET_VERSION = re.compile(r'AppTarget\s*\(\s*version\s*=\s*"([^"]+)"')
BASE_COMMIT = re.compile(r"(?m)^- commit:\s*([0-9a-f]{40})\s*$")


def parse_compatibility_versions(source: str) -> tuple[str, ...]:
    """Extract only AppTarget versions in COMPATIBILITY_NEW_X."""
    assignment = COMPATIBILITY_ASSIGNMENT.search(source)
    if not assignment:
        raise ValueError("Could not find COMPATIBILITY_NEW_X in Constants.kt")

    next_property = NEXT_PROPERTY.search(source, assignment.end())
    section_end = next_property.start() if next_property else len(source)
    versions = tuple(APP_TARGET_VERSION.findall(source[assignment.start():section_end]))
    if not versions:
        raise ValueError("COMPATIBILITY_NEW_X contains no AppTarget versions")
    if len(versions) != len(set(versions)):
        raise ValueError("COMPATIBILITY_NEW_X contains duplicate target versions")
    return versions


def version_key(version: str) -> tuple[int, ...]:
    """Return a numeric ordering key for versions such as 12.48.1-prod.01."""
    numbers = re.findall(r"\d+", version)
    if not numbers:
        raise ValueError(f"Could not order version: {version}")
    return tuple(int(number) for number in numbers)


def latest_target(versions: tuple[str, ...] | list[str]) -> str:
    if not versions:
        raise ValueError("No compatibility targets to compare")
    return max(versions, key=version_key)


def recorded_base_commit() -> str:
    match = BASE_COMMIT.search(BASE_FILE.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"Could not find recorded upstream commit in {BASE_FILE}")
    return match.group(1)


def fetch_url(url: str, *, accept: str = "text/plain") -> str:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "ayufa-patches-jp-newx-version-monitor",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def fetch_branch_report(branch: str) -> dict[str, object]:
    branch_data = json.loads(
        fetch_url(
            f"{UPSTREAM_REPO}/branches/{branch}",
            accept="application/vnd.github+json",
        )
    )
    commit = branch_data["commit"]
    sha = commit["sha"]
    metadata = commit["commit"]
    source = fetch_url(f"{RAW_REPO}/{sha}/{CONSTANTS_PATH}")
    return {
        "branch": branch,
        "sha": sha,
        "date": metadata["author"]["date"],
        "subject": metadata["message"].splitlines()[0],
        "versions": parse_compatibility_versions(source),
    }


def make_report(
    local_versions: tuple[str, ...],
    base_commit: str,
    upstream: dict[str, dict[str, object]],
) -> str:
    lines = [
        "## Piko NewX compatibility monitor",
        "",
        f"- Local bundle source: `{latest_target(local_versions)}` (recorded base `{base_commit[:10]}`)",
    ]
    for branch in BRANCHES:
        item = upstream[branch]
        versions = tuple(item["versions"])
        lines.append(
            f"- Piko `{branch}`: `{latest_target(versions)}`; "
            f"HEAD `{str(item['sha'])[:10]}` ({item['date']})"
        )

    x_lite_versions = tuple(upstream["x-lite"]["versions"])
    x_lite_latest_key = version_key(latest_target(x_lite_versions))
    missing_from_local = [
        version for version in x_lite_versions if version not in local_versions
    ]
    if missing_from_local:
        lines.extend(
            [
                "",
                "**x-lite has targets absent from the local source copy:** "
                + ", ".join(f"`{version}`" for version in missing_from_local),
            ]
        )

    branch_alerts: list[str] = []
    for branch in ("main", "dev"):
        versions = tuple(upstream[branch]["versions"])
        ahead = [
            version
            for version in versions
            if version_key(version) > x_lite_latest_key and version not in x_lite_versions
        ]
        if ahead:
            branch_alerts.append(
                f"- Piko `{branch}` advertises targets not present on `x-lite`: "
                + ", ".join(f"`{version}`" for version in ahead)
                + ". These are **not** included in this bundle by this monitor."
            )

    if branch_alerts:
        lines.extend(["", "### Review needed", "", *branch_alerts])
        lines.append(
            "Review the patch implementation and local customizations before porting; "
            "a compatibility-list entry alone is not evidence of support."
        )
    else:
        lines.extend(["", "No newer NewX targets were found on `main` or `dev` than on `x-lite`."])

    lines.extend(
        [
            "",
            "This check only reads upstream version declarations; it does not modify "
            "the source copy or add compatibility targets.",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    local_versions = parse_compatibility_versions(SOURCE_FILE.read_text(encoding="utf-8"))
    upstream = {branch: fetch_branch_report(branch) for branch in BRANCHES}
    report = make_report(local_versions, recorded_base_commit(), upstream)
    print(report)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(report.rstrip() + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
