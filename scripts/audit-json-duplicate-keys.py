#!/usr/bin/env python3
"""Detect duplicate object keys in JSON files without emitting JSON values."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

JSON_SUFFIXES = {".json"}
SKIP_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".venv",
    "node_modules",
    "vendor",
    "venv",
}


class DuplicateKeyDetector:
    """Collect duplicate key metadata while allowing JSON decoding to continue."""

    def __init__(self) -> None:
        self.duplicate_object_count = 0
        self.duplicate_occurrence_count = 0
        self.duplicate_keys: set[str] = set()

    def hook(self, pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        counts = Counter(key for key, _ in pairs)
        duplicates = {key: count for key, count in counts.items() if count > 1}
        if duplicates:
            self.duplicate_object_count += 1
            self.duplicate_occurrence_count += sum(count - 1 for count in duplicates.values())
            self.duplicate_keys.update(duplicates)
        return dict(pairs)


def positive_int(value: str) -> int:
    """Parse a positive integer argument."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def is_candidate(path: Path, include_hidden: bool) -> bool:
    """Return whether a discovered path has a JSON suffix."""
    if path.name.startswith(".") and not include_hidden:
        return False
    return path.suffix.lower() in JSON_SUFFIXES


def discover_files(
    inputs: list[Path],
    max_files: int,
    include_hidden: bool,
) -> tuple[list[Path], list[dict[str, str]]]:
    """Resolve explicit files and JSON files below directories without following symlinks."""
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
                    errors.append(
                        {
                            "path": str(path),
                            "error": f"file count exceeds --max-files ({max_files})",
                        }
                    )
                    selected = sorted(files.values(), key=lambda item: str(item))[:max_files]
                    return selected, errors

    return sorted(files.values(), key=lambda item: str(item)), errors


def audit_file(path: Path, max_bytes: int, deadline: float) -> dict[str, Any]:
    """Parse one bounded JSON file and retain duplicate-key metadata only."""
    if time.monotonic() > deadline:
        raise TimeoutError("JSON duplicate-key scan exceeded the configured timeout")
    try:
        size = path.stat().st_size
        if size > max_bytes:
            return {
                "path": str(path),
                "valid_json": False,
                "duplicate_object_count": 0,
                "duplicate_occurrence_count": 0,
                "duplicate_keys": [],
                "error": f"file exceeds --max-bytes ({max_bytes})",
            }
        raw = path.read_bytes()
    except OSError as error:
        return {
            "path": str(path),
            "valid_json": False,
            "duplicate_object_count": 0,
            "duplicate_occurrence_count": 0,
            "duplicate_keys": [],
            "error": str(error),
        }

    if time.monotonic() > deadline:
        raise TimeoutError("JSON duplicate-key scan exceeded the configured timeout")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        return {
            "path": str(path),
            "valid_json": False,
            "duplicate_object_count": 0,
            "duplicate_occurrence_count": 0,
            "duplicate_keys": [],
            "error": f"not valid UTF-8: {error}",
        }

    detector = DuplicateKeyDetector()
    try:
        json.loads(text, object_pairs_hook=detector.hook)
    except json.JSONDecodeError as error:
        return {
            "path": str(path),
            "valid_json": False,
            "duplicate_object_count": detector.duplicate_object_count,
            "duplicate_occurrence_count": detector.duplicate_occurrence_count,
            "duplicate_keys": sorted(detector.duplicate_keys),
            "error": f"invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}",
        }

    return {
        "path": str(path),
        "valid_json": True,
        "duplicate_object_count": detector.duplicate_object_count,
        "duplicate_occurrence_count": detector.duplicate_occurrence_count,
        "duplicate_keys": sorted(detector.duplicate_keys),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="JSON files or directories to scan")
    parser.add_argument(
        "--max-files",
        type=positive_int,
        default=1000,
        help="Maximum JSON files to inspect",
    )
    parser.add_argument(
        "--max-bytes",
        type=positive_int,
        default=2_000_000,
        help="Maximum bytes read from each file",
    )
    parser.add_argument(
        "--timeout",
        type=positive_int,
        default=30,
        help="Maximum scan time in seconds",
    )
    parser.add_argument(
        "--max-findings",
        type=positive_int,
        default=100,
        help="Maximum files with duplicate-key findings to retain",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include hidden files and directories when scanning directories",
    )
    args = parser.parse_args()
    if args.max_files > 10_000:
        parser.error("--max-files must be between 1 and 10000")
    if args.max_bytes > 100_000_000:
        parser.error("--max-bytes must be between 1 and 100000000")
    if args.timeout > 300:
        parser.error("--timeout must be between 1 and 300 seconds")

    files, input_errors = discover_files(args.paths, args.max_files, args.include_hidden)
    deadline = time.monotonic() + args.timeout
    reports: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    duplicate_occurrence_count = 0
    duplicate_file_count = 0
    timed_out = False

    for path in files:
        if time.monotonic() > deadline:
            timed_out = True
            break
        try:
            report = audit_file(path, args.max_bytes, deadline)
        except TimeoutError:
            timed_out = True
            break
        reports.append(report)
        duplicate_occurrences = int(report.get("duplicate_occurrence_count", 0))
        duplicate_occurrence_count += duplicate_occurrences
        if duplicate_occurrences > 0:
            duplicate_file_count += 1
            if len(findings) < args.max_findings:
                findings.append(
                    {
                        "path": str(path),
                        "duplicate_object_count": int(report["duplicate_object_count"]),
                        "duplicate_occurrence_count": duplicate_occurrences,
                        "duplicate_keys": list(report["duplicate_keys"]),
                    }
                )
        if "error" in report:
            errors.append({"path": str(path), "error": str(report["error"])})

    errors.sort(key=lambda item: (item["path"], item["error"]))
    result: dict[str, Any] = {
        "max_files": args.max_files,
        "max_bytes": args.max_bytes,
        "timeout_seconds": args.timeout,
        "max_findings": args.max_findings,
        "file_count": len(reports),
        "duplicate_file_count": duplicate_file_count,
        "duplicate_occurrence_count": duplicate_occurrence_count,
        "returned_finding_file_count": len(findings),
        "findings_truncated": duplicate_file_count > len(findings),
        "timed_out": timed_out,
        "ok": not input_errors and not errors and not timed_out and duplicate_occurrence_count == 0,
        "input_errors": input_errors,
        "errors": errors,
        "findings": findings,
        "reports": reports,
        "values_note": "JSON values are never emitted; only file paths, duplicate key names, and counts are reported.",
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
