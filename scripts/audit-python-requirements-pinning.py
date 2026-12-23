#!/usr/bin/env python3
"""Audit Python requirement files for exact version pinning."""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import time
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 2_000_000
MAX_LINES = 100_000
DEFAULT_MAX_FILES = 5_000
MAX_FINDINGS = 2_000
REQUIREMENTS_NAME = re.compile(r"^(?:requirements|constraints)(?:[-_.].*)?\.(?:txt|in)$", re.IGNORECASE)
PACKAGE_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)(?:\[[^\]]+\])?(.*)$")


def requirement_issue(raw_line: str) -> dict[str, str] | None:
    """Return a finding for one requirement line, or None when it is pinned."""
    text = raw_line.strip()
    if not text or text.startswith("#") or text.startswith("-"):
        return None
    text = re.split(r"\s+#", text, maxsplit=1)[0].strip()
    text = re.split(r"\s+--hash(?:=|\s+)", text, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    match = PACKAGE_NAME.fullmatch(text)
    if match is None:
        return {"issue": "malformed_requirement", "package": ""}
    package = match.group(1)
    specifier = match.group(2).strip()
    if specifier.startswith("@"):
        return {"issue": "direct_reference_not_exactly_pinned", "package": package}
    if not specifier:
        return {"issue": "unversioned_requirement", "package": package}
    exact = re.fullmatch(r"(?:==|===)\s*([^\s,;]+)(?:\s*;.*)?", specifier)
    if exact is not None and not exact.group(1).endswith(".*"):
        return None
    return {"issue": "non_exact_version_specifier", "package": package}


def candidate_files(root: Path, recursive: bool, max_files: int, deadline: float) -> list[Path]:
    """Find bounded requirements and constraints files without following symlinks."""
    if root.is_symlink() or not root.exists():
        raise ValueError("path must exist and must not be a symbolic link")
    if root.is_file():
        return [root]
    if not root.is_dir():
        raise ValueError("path must be a regular file or directory")

    result: list[Path] = []
    walk_root = root.resolve()
    for current, directories, files in os.walk(walk_root, followlinks=False):
        if time.monotonic() > deadline:
            raise TimeoutError("scan timeout exceeded")
        directories[:] = sorted(
            directory
            for directory in directories
            if not (Path(current) / directory).is_symlink()
        )
        for name in sorted(files):
            path = Path(current) / name
            if path.is_symlink() or not REQUIREMENTS_NAME.fullmatch(name):
                continue
            result.append(path)
            if len(result) >= max_files:
                return result
        if not recursive:
            break
    return result


def scan_file(path: Path, deadline: float) -> tuple[list[dict[str, Any]], int]:
    """Scan one regular, bounded UTF-8 file and return findings and line count."""
    if time.monotonic() > deadline:
        raise TimeoutError("scan timeout exceeded")
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
        raise ValueError("input must be a regular non-symlink file")
    if metadata.st_size > MAX_FILE_BYTES:
        raise ValueError(f"input exceeds {MAX_FILE_BYTES} bytes")
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > MAX_LINES:
        raise ValueError(f"line count exceeds {MAX_LINES}")
    findings: list[dict[str, Any]] = []
    for line_number, line in enumerate(lines, 1):
        if time.monotonic() > deadline:
            raise TimeoutError("scan timeout exceeded")
        issue = requirement_issue(line)
        if issue is not None:
            findings.append({"line": line_number, **issue})
    return findings, len(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="requirements file or directory containing requirements files")
    parser.add_argument("--no-recursive", action="store_true", help="do not recurse when path is a directory")
    parser.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    parser.add_argument("--timeout", type=float, default=30.0, help="maximum scan time in seconds")
    args = parser.parse_args(argv)
    if args.max_files < 1 or args.timeout <= 0:
        parser.error("--max-files must be positive and --timeout must be greater than zero")

    deadline = time.monotonic() + args.timeout
    try:
        files = candidate_files(args.path, not args.no_recursive, args.max_files, deadline)
        findings: list[dict[str, Any]] = []
        files_checked = 0
        total_lines = 0
        scan_errors: list[dict[str, str]] = []
        for path in files:
            try:
                file_findings, line_count = scan_file(path, deadline)
                files_checked += 1
                total_lines += line_count
                display_path = str(path if args.path.is_file() else path.relative_to(args.path.resolve()))
                findings.extend({"file": display_path, **finding} for finding in file_findings)
            except (OSError, UnicodeError, ValueError) as exc:
                scan_errors.append({"file": str(path), "error": str(exc)})
            if len(findings) >= MAX_FINDINGS:
                findings = findings[:MAX_FINDINGS]
                break
        report = {
            "path": str(args.path),
            "files_found": len(files),
            "files_checked": files_checked,
            "line_count": total_lines,
            "finding_count": len(findings),
            "findings_truncated": len(findings) >= MAX_FINDINGS,
            "scan_errors": scan_errors,
            "findings": findings,
            "ok": not findings and not scan_errors,
            "note": "Exact == or === versions are accepted; requirement includes and hash-only options are not expanded.",
        }
    except (OSError, UnicodeError, ValueError, TimeoutError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())