#!/usr/bin/env python3
"""Build the Ayufa Patches JP bundle from the stable Piko main snapshot.

The source snapshot is an upstream copy. Its only localized source file is
Piko's Japanese NewX settings resource. Build preparation removes non-NewX
patch packages and resources from a throwaway tree; NewX patch code and
patch descriptions are not rewritten.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
PIKO_SOURCES = REPO_ROOT / "sources" / "piko"
PIKO_BASE_FILE = PIKO_SOURCES / "UPSTREAM_BASE.md"
CONSTANTS = "patches/src/main/kotlin/app/crimera/patches/newx/utils/Constants.kt"
ENGLISH_STRINGS = "patches/src/main/resources/addresources/values/newx/strings.xml"
JAPANESE_STRINGS = "patches/src/main/resources/addresources/values-ja-rJP/newx/strings.xml"
UPSTREAM_PATCH_LIST = "patches-list.json"

BUNDLE_NAME = "Ayufa Patches JP"
BUNDLE_DESCRIPTION = "X (NewX) の Morphe パッチを収録した日本語化バンドル"
BUNDLE_SOURCE = "https://github.com/Ayufa/ayufa-patches-jp"
BUNDLE_AUTHOR = "Ayufa"
BUNDLE_CONTACT = ""
BUNDLE_WEBSITE = "https://github.com/Ayufa/ayufa-patches-jp"
BUNDLE_LICENSE = "GNU General Public License v3.0"


@dataclass
class CombinedBuild:
    piko_commit: str
    piko_version: str
    declared_x_targets: tuple[str, ...]
    patches_list: Path | None = None


def piko_base_commit() -> str:
    text = PIKO_BASE_FILE.read_text(encoding="utf-8")
    match = re.search(r"(?m)^- commit:\s*([0-9a-f]{40})\s*$", text)
    if not match:
        raise ValueError(f"No base commit recorded in {PIKO_BASE_FILE}")
    return match.group(1)


def parse_piko_version(properties: str) -> str:
    match = re.search(r"(?m)^\s*version\s*=\s*(\S+)\s*$", properties)
    if not match:
        raise ValueError("Could not find Piko version in gradle.properties")
    return match.group(1)


def get_declared_x_targets(constants: str) -> tuple[str, ...]:
    """Read versions declared in COMPATIBILITY_NEW_X, not tested compatibility."""
    start = re.search(r"(?m)^\s*val\s+COMPATIBILITY_NEW_X\s*=", constants)
    if not start:
        raise ValueError("Could not find COMPATIBILITY_NEW_X in Piko Constants.kt")
    remainder = constants[start.end():]
    next_property = re.search(r"(?m)^\s{4}(?:val|const\s+val)\s+\w+", remainder)
    block = remainder[:next_property.start()] if next_property else remainder
    targets = tuple(re.findall(r'AppTarget\(version\s*=\s*"([^"]+)"', block))
    if not targets or len(targets) != len(set(targets)):
        raise ValueError("Could not determine a unique NewX target-version list")
    return targets


def _copy_tree(source: Path, destination: Path) -> None:
    if not source.is_dir():
        raise FileNotFoundError(f"Source tree is missing: {source}")
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns(".git"))
    print(f"Copied upstream source: {source} -> {destination}")


def _remove_tree(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def prepare_build_tree(piko_directory: Path) -> None:
    """Create a NewX-only build tree without editing any NewX source file."""
    _copy_tree(PIKO_SOURCES, piko_directory)

    package_root = piko_directory / "patches/src/main/kotlin/app/crimera/patches"
    for package in ("instagram", "twitter"):
        _remove_tree(package_root / package)
    kotlin_root = piko_directory / "patches/src/main/kotlin"
    for shared_patch_directory in kotlin_root.glob("**/patches/all"):
        _remove_tree(shared_patch_directory)
    test_root = piko_directory / "patches/src/test/kotlin"
    test_package_root = test_root / "app/crimera/patches"
    for package in ("instagram", "twitter"):
        _remove_tree(test_package_root / package)
    for shared_test_directory in test_root.glob("**/patches/all"):
        _remove_tree(shared_test_directory)

    # Keep only resources shared by Piko infrastructure and NewX. This covers
    # Android locales as well as the default and Japanese resource overlays.
    addresources = piko_directory / "patches/src/main/resources/addresources"
    for locale in addresources.glob("values*"):
        if not locale.is_dir():
            continue
        for app_resources in locale.iterdir():
            if app_resources.is_dir() and app_resources.name not in {"newx", "shared"}:
                _remove_tree(app_resources)

    resources_root = piko_directory / "patches/src/main/resources"
    for package in ("instagram", "twitter"):
        _remove_tree(resources_root / package)

    extensions = piko_directory / "extensions"
    for extension in ("all", "instagram", "twitter"):
        _remove_tree(extensions / extension)

    # A source-owned list would be stale and could accidentally describe a
    # different build; only publish the list generated from this build.
    _remove_tree(piko_directory / UPSTREAM_PATCH_LIST)
    print("Prepared temporary tree with NewX patches and shared runtime only")


def report_translation_coverage(piko_directory: Path) -> None:
    import xml.etree.ElementTree as ET

    english_file = piko_directory / ENGLISH_STRINGS
    japanese_file = piko_directory / JAPANESE_STRINGS
    if not english_file.is_file() or not japanese_file.is_file():
        raise FileNotFoundError("NewX English/Japanese settings resources are missing")
    english_root = ET.parse(english_file).getroot()
    japanese_root = ET.parse(japanese_file).getroot()
    english = {
        node.get("name"): "".join(node.itertext())
        for node in english_root
        if node.tag == "string" and node.get("name")
    }
    translatable = {
        node.get("name")
        for node in english_root
        if node.tag == "string" and node.get("name")
        and node.get("translatable", "true").lower() != "false"
    }
    japanese = {
        node.get("name"): "".join(node.itertext())
        for node in japanese_root
        if node.tag == "string" and node.get("name")
    }
    missing = sorted(translatable - set(japanese))
    extra = sorted(set(japanese) - set(english))
    if extra:
        raise ValueError(f"Japanese settings contain unexpected keys: {extra}")
    changed_nontranslatable = sorted(
        key for key in set(japanese) - translatable
        if japanese[key] != english[key]
    )
    if changed_nontranslatable:
        raise ValueError(
            f"Non-translatable settings differ from upstream: {changed_nontranslatable}"
        )
    print(f"Japanese settings coverage: {len(translatable) - len(missing)}/{len(translatable)}")
    if missing:
        print("Untranslated settings (English fallback): " + ", ".join(missing))


def _rewrite_about_block(piko_directory: Path) -> None:
    build_file = piko_directory / "patches" / "build.gradle.kts"
    lines = build_file.read_text(encoding="utf-8").splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if line.strip() == "about {"), None)
    if start is None:
        raise ValueError("No about block in patches/build.gradle.kts")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].rstrip() == "    }"), None)
    if end is None:
        raise ValueError("Unterminated about block in patches/build.gradle.kts")

    values = {
        "name": BUNDLE_NAME,
        "description": BUNDLE_DESCRIPTION,
        "source": BUNDLE_SOURCE,
        "author": BUNDLE_AUTHOR,
        "contact": BUNDLE_CONTACT,
        "website": BUNDLE_WEBSITE,
        "license": BUNDLE_LICENSE,
    }
    for key, value in values.items():
        pattern = re.compile(rf'^(\s*{key}\s*=\s*)"[^"]*"')
        changed = 0
        for index in range(start + 1, end):
            lines[index], count = pattern.subn(rf'\g<1>"{value}"', lines[index], count=1)
            changed += count
        if changed != 1:
            raise ValueError(f"Expected exactly one about.{key}; replaced {changed}")
    build_file.write_text("".join(lines), encoding="utf-8")
    print("Rewrote bundle metadata in the temporary build tree")


def set_project_version(piko_directory: Path, version: str) -> None:
    properties = piko_directory / "gradle.properties"
    lines = properties.read_text(encoding="utf-8").splitlines(keepends=True)
    indexes = [i for i, line in enumerate(lines) if re.match(r"^\s*version\s*=", line)]
    if len(indexes) != 1:
        raise ValueError("Piko gradle.properties must contain exactly one version")
    lines[indexes[0]] = f"version = {version}\n"
    properties.write_text("".join(lines), encoding="utf-8")


def _find_generated_patch_list(
    piko_directory: Path, output_path: Path, started: float
) -> Path | None:
    generated = [
        path for path in piko_directory.rglob(UPSTREAM_PATCH_LIST)
        if ".git" not in path.parts and path.stat().st_mtime >= started
    ]
    if not generated:
        return None
    newest = max(generated, key=lambda path: path.stat().st_mtime)
    destination = output_path.parent / UPSTREAM_PATCH_LIST
    shutil.copy2(newest, destination)
    print(f"Generated patches list: {destination}")
    return destination


def build_combined(bundle_version: str, output: str | None = None) -> CombinedBuild:
    if bundle_version.startswith("v"):
        raise ValueError("bundle_version must not include the leading v")
    if output is None:
        output = f"bins/patches-{bundle_version}.mpp"
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    base_commit = piko_base_commit()
    piko_version = parse_piko_version((PIKO_SOURCES / "gradle.properties").read_text(encoding="utf-8"))
    declared_targets = get_declared_x_targets((PIKO_SOURCES / CONSTANTS).read_text(encoding="utf-8"))

    import tempfile
    with tempfile.TemporaryDirectory(prefix="ayufa-patches-jp-") as temporary_directory:
        piko_directory = Path(temporary_directory) / "piko"
        prepare_build_tree(piko_directory)
        report_translation_coverage(piko_directory)
        _rewrite_about_block(piko_directory)
        set_project_version(piko_directory, bundle_version)

        subprocess.run(
            ["./gradlew", "clean", "buildAndroid"],
            cwd=piko_directory,
            env=os.environ.copy(),
            check=True,
        )
        artifact = piko_directory / "patches/build/libs" / f"patches-{bundle_version}.mpp"
        if not artifact.is_file():
            raise FileNotFoundError(f"Build did not produce {artifact.name}")
        shutil.copy2(artifact, output_path)
        print(f"Built combined bundle: {output_path}")

        patch_list: Path | None = None
        try:
            list_search_after = time.time()
            subprocess.run(
                ["./gradlew", ":patches:generatePatchesList"],
                cwd=piko_directory,
                env=os.environ.copy(),
                check=True,
            )
            patch_list = _find_generated_patch_list(
                piko_directory, output_path, list_search_after
            )
            if patch_list is None:
                print("WARNING: generatePatchesList produced no patches-list.json")
        except subprocess.CalledProcessError as error:
            print(f"WARNING: generatePatchesList failed ({error}); continuing")

    return CombinedBuild(base_commit, piko_version, declared_targets, patch_list)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Bundle version without leading v")
    parser.add_argument("--output", default=None, help="Output .mpp path")
    parser.add_argument("--metadata", default=None, help="Build metadata JSON output path")
    args = parser.parse_args()

    result = build_combined(args.version, args.output)
    output_path = Path(args.output or f"bins/patches-{args.version}.mpp")
    metadata_path = Path(args.metadata) if args.metadata else output_path.parent / "build-metadata.json"
    metadata = {
        "version": args.version,
        "piko_branch": "main",
        "piko_version": result.piko_version,
        "piko_commit": result.piko_commit,
        "piko_source": "sources/piko (upstream copy; Japanese NewX settings resource only)",
        "x_targets_declared_by_upstream": list(result.declared_x_targets),
        "included_patch_scope": "NewX (com.twitter.android)",
        "patches_list_generated": result.patches_list is not None,
    }
    metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
