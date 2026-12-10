#!/usr/bin/env python3
"""Scan text files for common secret-like patterns without emitting values."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

TEXT_SUFFIXES = {
    ".bash",
    ".cfg",
    ".conf",
    ".css",
    ".env",
    ".go",
    ".html",
    ".ini",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".md",
    ".php",
    ".properties",
    ".ps1",
    ".py",
    ".rb",
    ".rs",
    ".sh",
    ".sql",
    ".tf",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
SPECIAL_TEXT_NAMES = {"Dockerfile", "LICENSE", "Makefile"}
SKIP_DIRECTORIES = {".git", ".hg", ".svn", "__pycache__", ".mypy_cache", ".pytest_cache", ".venv", "node_modules", "vendor", "venv"}

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{10,}\b")),
    (
        "secret_assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?key|password|passwd|secret|token)\b"
            r"\s*[:=]\s*[\"']"
            r"(?!\s*(?:example|sample|changeme|replace|your[_-]?|<|null|none|false|true)\b)"
            r"[^\"']{8,}[\"']"
        ),
    ),
)


def positive_int(value: str) -> int:
    """Parse a positive integer argument."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def is_candidate(path: Path, include_hidden: bool) -> bool:
    """Return whether a discovered path looks like a text file worth scanning."""
    name = path.name
    if name.startswith(".") and not (name == ".env" or name.startswith(".env.")) and not include_hidden:
        return False
    return name in SPECIAL_TEXT_NAMES or name.startswith(".env") or path.suffix.lower() in TEXT_SUFFIXES


def discover_files(
    inputs: list[Path],
    max_files: int,
    include_hidden: bool,
) -> tuple[list[Path], list[dict[str, str]]]:
    """Resolve explicit files and text files below directories without following symlinks."""
    files: dict[str, Path] = {}
    errors: list[dict[str, str]] = []

    def add_file(path: Path, require_candidate: bool) -> None:
        if path.is_symlink() or not path.is_file():
            errors.append({"path": str(path), "error": "not a regular non-symlink file"})
            return
        if require_candidate and not is_candidate(path, include_hidden):
            return
        resolved = path.resolve()
        files[str(resolved)] = resolved

    for supplied in inputs:
        path = supplied.expanduser()
        if not path.exists():
            errors.append({"path": str(path), "error": "path does not exist"})
            continue
        if path.is_file():
            add_file(path, require_candidate=False)
            continue
        if not path.is_dir():
            errors.append({"path": str(path), "error": "path is not a regular file or directory"})
            continue

        for directory, directory_names, file_names in os.walk(path, topdown=True, followlinks=False):
            directory_path = Path(directory)
            directory_names[:] = sorted(
                name
                for name in directory_names
                if name not in SKIP_DIRECTORIES
                and (include_hidden or not name.startswith("."))
                and not (directory_path / name).is_symlink()
            )
            for name in sorted(file_names):
                candidate = directory_path / name
                if candidate.is_symlink() or not is_candidate(candidate, include_hidden):
                    continue
                add_file(candidate, require_candidate=True)
                if len(files) > max_files:
                    errors.append({"path": str(path), "error": f"file count exceeds --max-files ({max_files})"})
                    selected = sorted(files.values(), key=lambda item: str(item))[:max_files]
                    return selected, errors

    return sorted(files.values(), key=lambda item: str(item)), errors


def scan_file(path: Path, max_bytes: int, deadline: float, retain_limit: int) -> dict[str, Any]:
    """Scan one bounded UTF-8 text file and retain only metadata and finding locations."""
    if time.monotonic() > deadline:
        raise TimeoutError("secret scan exceeded the configured timeout")
    try:
        size = path.stat().st_size
        if size > max_bytes:
            return {"path": str(path), "finding_count": 0, "findings": [], "skipped": False, "error": f"file exceeds --max-bytes ({max_bytes})"}
        raw = path.read_bytes()
    except OSError as error:
        return {"path": str(path), "finding_count": 0, "findings": [], "skipped": False, "error": str(error)}

    if time.monotonic() > deadline:
        raise TimeoutError("secret scan exceeded the configured timeout")
    if b"\x00" in raw:
        return {
            "path": str(path),
            "finding_count": 0,
            "findings": [],
            "skipped": True,
            "skip_reason": "binary content detected",
        }
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        return {"path": str(path), "finding_count": 0, "findings": [], "skipped": False, "error": f"not valid UTF-8: {error}"}

    findings: list[dict[str, Any]] = []
    finding_count = 0
    for line_number, line in enumerate(text.splitlines(), start=1):
        if time.monotonic() > deadline:
            raise TimeoutError("secret scan exceeded the configured timeout")
        detectors = [name for name, pattern in PATTERNS if pattern.search(line)]
        if not detectors:
            continue
        finding_count += 1
        if len(findings) < retain_limit:
            findings.append({"line": line_number, "detectors": detectors})

    return {
        "path": str(path),
        "finding_count": finding_count,
        "findings": findings,
        "skipped": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Text files or directories to scan")
    parser.add_argument("--max-files", type=positive_int, default=1000, choices=range(1, 10001), help="Maximum files to inspect")
    parser.add_argument("--max-bytes", type=positive_int, default=2_000_000, help="Maximum bytes read from each file")
    parser.add_argument("--timeout", type=positive_int, default=30, choices=range(1, 301), help="Maximum scan time in seconds")
    parser.add_argument("--max-findings", type=positive_int, default=100, help="Maximum finding records retained")
    parser.add_argument("--include-hidden", action="store_true", help="Include hidden files and directories beyond .env files")
    args = parser.parse_args()

    files, input_errors = discover_files(args.paths, args.max_files, args.include_hidden)
    deadline = time.monotonic() + args.timeout
    reports: list[dict[str, Any]] = []
    retained_findings: list[dict[str, Any]] = []
    finding_count = 0
    skipped_binary_count = 0
    errors: list[dict[str, str]] = []
    timed_out = False

    for path in files:
        if time.monotonic() > deadline:
            timed_out = True
            break
        try:
            report = scan_file(path, args.max_bytes, deadline, args.max_findings)
        except TimeoutError:
            timed_out = True
            break
        reports.append(report)
        finding_count += int(report.get("finding_count", 0))
        if report.get("skipped"):
            skipped_binary_count += 1
        if "error" in report:
            errors.append({"path": str(path), "error": str(report["error"])})
        remaining = args.max_findings - len(retained_findings)
        if remaining > 0:
            retained_findings.extend(
                {"path": str(path), **finding}
                for finding in report.get("findings", [])[:remaining]
            )

    errors.sort(key=lambda item: (item["path"], item["error"]))
    result: dict[str, Any] = {
        "max_files": args.max_files,
        "max_bytes": args.max_bytes,
        "timeout_seconds": args.timeout,
        "max_findings": args.max_findings,
        "file_count": len(reports),
        "finding_count": finding_count,
        "returned_finding_count": len(retained_findings),
        "findings_truncated": finding_count > len(retained_findings),
        "skipped_binary_count": skipped_binary_count,
        "timed_out": timed_out,
        "ok": not input_errors and not errors and not timed_out and finding_count == 0,
        "input_errors": input_errors,
        "errors": errors,
        "findings": retained_findings,
        "reports": reports,
        "values_note": "Secret-like values are never emitted; only file paths, line numbers, and detector names are reported.",
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
