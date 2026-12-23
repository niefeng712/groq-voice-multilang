"""Compute the next independent release version using base-10 rollover rules.

Rules:
- Starts at 0.0.1 when no matching tag exists.
- Patch rolls from 9 -> 0 and increments minor (0.0.9 -> 0.1.0).
- Minor rolls from 9 -> 0 and increments major (0.9.9 -> 1.0.0).
- Prefixes keep platforms completely independent (e.g. 'exe-v' vs 'apk-v').
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_version(raw: str, prefix: str = "") -> tuple[int, int, int] | None:
    text = raw.strip()
    if prefix:
        if not text.startswith(prefix):
            return None
        text = text[len(prefix) :]
    match = VERSION_RE.match(text)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def bump_base10(version: tuple[int, int, int]) -> tuple[int, int, int]:
    """Increment (major, minor, patch) with base-10 rollover on patch and minor."""
    major, minor, patch = version
    patch += 1
    if patch >= 10:
        patch = 0
        minor += 1
    if minor >= 10:
        minor = 0
        major += 1
    return major, minor, patch


def format_version(version: tuple[int, int, int]) -> str:
    return f"{version[0]}.{version[1]}.{version[2]}"


def compute_version_code(version: tuple[int, int, int]) -> int:
    """Monotonic Android versionCode matching base-10 rollover (0.0.1->1, 0.1.0->10, 1.0.0->100)."""
    major, minor, patch = version
    return max(1, major * 100 + minor * 10 + patch)


def compute_next_version(tags: Iterable[str], prefix: str, start: str = "0.0.1") -> tuple[str, str]:
    """Return (next_version_str, next_tag_str) from an iterable of existing git tags."""
    parsed: list[tuple[int, int, int]] = []
    for tag in tags:
        ver = parse_version(tag, prefix=prefix)
        if ver is not None:
            parsed.append(ver)

    if not parsed:
        start_ver = parse_version(start)
        if start_ver is None:
            raise ValueError(f"Invalid start version: {start}")
        next_ver = start_ver
    else:
        latest = max(parsed)
        next_ver = bump_base10(latest)

    ver_str = format_version(next_ver)
    return ver_str, f"{prefix}{ver_str}"


def list_git_tags(pattern: str) -> list[str]:
    result = subprocess.run(
        ["git", "tag", "--list", f"{pattern}*"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Compute next independent release version.")
    parser.add_argument("--prefix", required=True, help="Tag prefix, e.g. 'exe-v' or 'apk-v'")
    parser.add_argument("--start", default="0.0.1", help="Initial version if no tags exist")
    parser.add_argument(
        "--explicit-tag",
        default="",
        help="Optional explicit tag (when triggered by tag push).",
    )
    parser.add_argument(
        "--write-python-version",
        default="",
        help="Optional path to write a Python __version__ constant.",
    )
    args = parser.parse_args()

    explicit = args.explicit_tag.strip()
    if explicit:
        parsed = parse_version(explicit, prefix=args.prefix)
        if parsed is None:
            print(f"Error: tag '{explicit}' does not match prefix '{args.prefix}X.Y.Z'", file=sys.stderr)
            return 1
        version = format_version(parsed)
        tag = f"{args.prefix}{version}"
    else:
        tags = list_git_tags(args.prefix)
        version, tag = compute_next_version(tags, prefix=args.prefix, start=args.start)

    parsed_final = parse_version(version) or (0, 0, 1)
    version_code = compute_version_code(parsed_final)

    if args.write_python_version:
        out_path = Path(args.write_python_version)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            f'"""Auto-generated build version metadata."""\n\n__version__ = "{version}"\n__release_tag__ = "{tag}"\n',
            encoding="utf-8",
        )

    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as fh:
            fh.write(f"version={version}\n")
            fh.write(f"tag={tag}\n")
            fh.write(f"version_code={version_code}\n")

    print(f"version={version} tag={tag} version_code={version_code}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
