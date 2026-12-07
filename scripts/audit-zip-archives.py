#!/usr/bin/env python3
"""Audit ZIP archive metadata for unsafe paths and extraction risks."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


def positive_int(value: str) -> int:
    """Parse a strictly positive integer argument."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def non_negative_int(value: str) -> int:
    """Parse a non-negative integer argument."""
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed


def positive_float(value: str) -> float:
    """Parse a finite, strictly positive floating-point argument."""
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a finite number greater than zero")
    return parsed


def discover_archives(inputs: list[Path]) -> tuple[list[Path], list[dict[str, str]]]:
    """Resolve explicit files and ZIP files beneath supplied directories."""
    archives: dict[str, Path] = {}
    errors: list[dict[str, str]] = []

    for supplied in inputs:
        path = supplied.expanduser()
        if not path.exists():
            errors.append({"path": str(path), "error": "path does not exist"})
            continue
        resolved = path.resolve()
        if resolved.is_file():
            archives[str(resolved)] = resolved
            continue
        if not resolved.is_dir():
            errors.append({"path": str(resolved), "error": "path is not a regular file or directory"})
            continue

        for directory, directory_names, file_names in os.walk(
            resolved,
            topdown=True,
            followlinks=False,
        ):
            directory_path = Path(directory)
            directory_names[:] = sorted(
                name
                for name in directory_names
                if not (directory_path / name).is_symlink()
            )
            for name in sorted(file_names):
                candidate = directory_path / name
                if candidate.is_symlink() or candidate.suffix.lower() != ".zip":
                    continue
                archive_path = candidate.resolve()
                archives[str(archive_path)] = archive_path

    errors.sort(key=lambda item: (item["path"], item["error"]))
    return sorted(archives.values(), key=lambda path: str(path)), errors


def path_issues(name: str) -> list[str]:
    """Return traversal or absolute-path findings for one ZIP entry name."""
    normalized = name.replace("\\", "/")
    issues: list[str] = []
    if normalized.startswith("/") or normalized.startswith("//") or DRIVE_PREFIX.match(normalized):
        issues.append("absolute_path")
    if any(part == ".." for part in PurePosixPath(normalized).parts):
        issues.append("path_traversal")
    if "\x00" in name:
        issues.append("nul_byte")
    return issues


def audit_archive(
    path: Path,
    max_entries: int,
    max_uncompressed_bytes: int,
    max_ratio: float,
) -> dict[str, Any]:
    """Inspect ZIP central-directory metadata without extracting or reading entries."""
    try:
        with zipfile.ZipFile(path, "r") as archive:
            infos = archive.infolist()
            total_uncompressed_bytes = sum(max(0, info.file_size) for info in infos)
            findings: list[dict[str, Any]] = []
            if len(infos) > max_entries:
                findings.append(
                    {
                        "issue": "entry_limit_exceeded",
                        "entry_count": len(infos),
                        "max_entries": max_entries,
                    }
                )
            if total_uncompressed_bytes > max_uncompressed_bytes:
                findings.append(
                    {
                        "issue": "uncompressed_size_limit_exceeded",
                        "total_uncompressed_bytes": total_uncompressed_bytes,
                        "max_uncompressed_bytes": max_uncompressed_bytes,
                    }
                )

            seen_names: set[str] = set()
            encrypted_entry_count = 0
            inspected_infos = infos[:max_entries]
            for info in inspected_infos:
                entry_name = info.filename
                normalized_name = entry_name.replace("\\", "/")
                if normalized_name in seen_names:
                    findings.append(
                        {
                            "entry": entry_name,
                            "issue": "duplicate_entry_name",
                        }
                    )
                seen_names.add(normalized_name)

                for issue in path_issues(entry_name):
                    findings.append({"entry": entry_name, "issue": issue})

                if info.flag_bits & 0x1:
                    encrypted_entry_count += 1
                    findings.append({"entry": entry_name, "issue": "encrypted_entry"})

                if entry_name.endswith("/") or info.file_size == 0:
                    continue
                if info.compress_size == 0:
                    ratio = float("inf")
                else:
                    ratio = info.file_size / info.compress_size
                if ratio > max_ratio:
                    findings.append(
                        {
                            "entry": entry_name,
                            "issue": "high_compression_ratio",
                            "compression_ratio": "infinite" if ratio == float("inf") else round(ratio, 2),
                            "max_ratio": max_ratio,
                        }
                    )

            return {
                "path": str(path),
                "valid": True,
                "entry_count": len(infos),
                "inspected_entry_count": len(inspected_infos),
                "total_uncompressed_bytes": total_uncompressed_bytes,
                "encrypted_entry_count": encrypted_entry_count,
                "finding_count": len(findings),
                "findings": findings,
            }
    except (OSError, NotImplementedError, RuntimeError, zipfile.BadZipFile) as error:
        return {
            "path": str(path),
            "valid": False,
            "entry_count": 0,
            "inspected_entry_count": 0,
            "total_uncompressed_bytes": 0,
            "encrypted_entry_count": 0,
            "finding_count": 0,
            "findings": [],
            "error": str(error),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="ZIP files or directories containing ZIP files")
    parser.add_argument(
        "--max-entries",
        type=positive_int,
        default=10000,
        help="Maximum entries inspected per archive (default: 10000)",
    )
    parser.add_argument(
        "--max-uncompressed-bytes",
        type=non_negative_int,
        default=1_000_000_000,
        help="Maximum declared uncompressed size before reporting a finding (default: 1000000000)",
    )
    parser.add_argument(
        "--max-ratio",
        type=positive_float,
        default=100.0,
        help="Maximum declared file-size to compressed-size ratio (default: 100)",
    )
    args = parser.parse_args()

    archives, input_errors = discover_archives(args.paths)
    reports = [
        audit_archive(
            path,
            args.max_entries,
            args.max_uncompressed_bytes,
            args.max_ratio,
        )
        for path in archives
    ]
    finding_count = sum(report["finding_count"] for report in reports)
    valid = all(report["valid"] for report in reports)
    result = {
        "max_entries": args.max_entries,
        "max_uncompressed_bytes": args.max_uncompressed_bytes,
        "max_ratio": args.max_ratio,
        "archive_count": len(reports),
        "finding_count": finding_count,
        "ok": not input_errors and valid and finding_count == 0,
        "input_errors": input_errors,
        "archives": reports,
        "values": "archive contents are not read or extracted",
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
