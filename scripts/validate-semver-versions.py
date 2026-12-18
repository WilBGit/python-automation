#!/usr/bin/env python3
"""Validate supplied versions or a bounded file against Semantic Versioning 2.0.0."""
from __future__ import annotations

import argparse
import json
import re
import stat
import sys
from pathlib import Path
from typing import Any

_NUMERIC = r"(?:0|[1-9][0-9]*)"
_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"
_SEMVER = re.compile(
    rf"^{_NUMERIC}\.{_NUMERIC}\.{_NUMERIC}"
    rf"(?:-{_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*)?"
    rf"(?:\+{_BUILD_ID}(?:\.{_BUILD_ID})*)?$",
    re.ASCII,
)
MAX_FILE_BYTES = 1_000_000
MAX_VERSIONS = 10_000


def is_semver(value: str) -> bool:
    """Return whether value is an exact SemVer 2.0.0 version (no leading v)."""
    return _SEMVER.fullmatch(value) is not None


def read_version_file(path: Path) -> list[tuple[int, str]]:
    """Read nonblank, noncomment version lines from a regular non-symlink file."""
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("input must be a regular non-symlink file")
    if metadata.st_size > MAX_FILE_BYTES:
        raise ValueError(f"input exceeds {MAX_FILE_BYTES} bytes")
    text = path.read_text(encoding="utf-8")
    versions = [
        (line_number, line.strip())
        for line_number, line in enumerate(text.splitlines(), 1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if len(versions) > MAX_VERSIONS:
        raise ValueError(f"version count exceeds {MAX_VERSIONS}")
    return versions


def build_report(file_values: list[tuple[int, str]] | None, arguments: list[str]) -> dict[str, Any]:
    """Report validity without echoing input strings, which may contain private data."""
    checks: list[dict[str, Any]] = []
    if file_values is not None:
        checks.extend(
            {"source": "file", "line": line_number, "valid": is_semver(value)}
            for line_number, value in file_values
        )
    checks.extend(
        {"source": "argument", "index": index, "valid": is_semver(value)}
        for index, value in enumerate(arguments, 1)
    )
    invalid = [check for check in checks if not check["valid"]]
    return {"checked_count": len(checks), "invalid_count": len(invalid), "invalid": invalid, "ok": not invalid}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("versions", nargs="*", help="Exact version strings to validate")
    parser.add_argument("--file", type=Path, help="UTF-8 file with one version per line; blank and # comment lines are ignored")
    args = parser.parse_args(argv)
    if bool(args.file) == bool(args.versions):
        parser.error("supply either --file or one or more version arguments")
    try:
        file_values = read_version_file(args.file) if args.file else None
        report = build_report(file_values, args.versions)
    except (OSError, UnicodeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
