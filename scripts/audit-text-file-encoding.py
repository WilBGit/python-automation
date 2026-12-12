#!/usr/bin/env python3
"""Audit text-file encodings and line endings without emitting file contents."""
from __future__ import annotations

import argparse
import codecs
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

TEXT_SUFFIXES = {
    ".bash",
    ".cfg",
    ".conf",
    ".css",
    ".csv",
    ".env",
    ".go",
    ".graphql",
    ".h",
    ".hpp",
    ".htm",
    ".html",
    ".ini",
    ".java",
    ".js",
    ".json",
    ".jsonl",
    ".jsx",
    ".log",
    ".markdown",
    ".md",
    ".php",
    ".properties",
    ".ps1",
    ".psm1",
    ".py",
    ".rb",
    ".rs",
    ".rst",
    ".sh",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
SPECIAL_TEXT_NAMES = {"Dockerfile", "LICENSE", "Makefile"}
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


def positive_int(value: str) -> int:
    """Parse a positive integer argument."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def is_candidate(path: Path, include_hidden: bool) -> bool:
    """Return whether a discovered path looks like a text file worth auditing."""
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
                    errors.append(
                        {
                            "path": str(path),
                            "error": f"file count exceeds --max-files ({max_files})",
                        }
                    )
                    selected = sorted(files.values(), key=lambda item: str(item))[:max_files]
                    return selected, errors

    return sorted(files.values(), key=lambda item: str(item)), errors


def decode_text(raw: bytes) -> tuple[str, str]:
    """Decode supported text encodings and return text plus a descriptive name."""
    if raw.startswith(codecs.BOM_UTF32_LE) or raw.startswith(codecs.BOM_UTF32_BE):
        return raw.decode("utf-32"), "utf-32-bom"
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        return raw.decode("utf-16"), "utf-16-bom"
    if raw.startswith(codecs.BOM_UTF8):
        return raw.decode("utf-8-sig"), "utf-8-bom"
    return raw.decode("utf-8"), "utf-8"


def line_ending_counts(text: str) -> dict[str, int]:
    """Count CRLF, LF-only, and CR-only line endings."""
    without_crlf = text.replace("\r\n", "")
    return {
        "crlf": text.count("\r\n"),
        "lf": without_crlf.count("\n"),
        "cr": without_crlf.count("\r"),
    }


def analyze_bytes(raw: bytes) -> dict[str, Any]:
    """Return encoding and line-ending metadata without returning text content."""
    issues: list[str] = []
    try:
        text, encoding = decode_text(raw)
    except UnicodeDecodeError as error:
        binary_like = b"\x00" in raw
        issues.append("invalid_utf8" if not raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)) else "invalid_text_encoding")
        if binary_like:
            issues.append("binary_like")
        return {
            "byte_count": len(raw),
            "encoding": "invalid",
            "valid_text": False,
            "binary_like": binary_like,
            "line_count": 0,
            "line_ending_counts": {"crlf": 0, "lf": 0, "cr": 0},
            "mixed_line_endings": False,
            "has_final_line_ending": False,
            "issues": issues,
            "decode_error_offset": error.start,
        }

    counts = line_ending_counts(text)
    active_types = [name for name, count in counts.items() if count > 0]
    mixed = len(active_types) > 1
    binary_like = encoding in {"utf-8", "utf-8-bom"} and b"\x00" in raw
    if encoding not in {"utf-8", "utf-8-bom"}:
        issues.append("non_utf8_encoding")
    if binary_like:
        issues.append("binary_like")
    if mixed:
        issues.append("mixed_line_endings")

    return {
        "byte_count": len(raw),
        "encoding": encoding,
        "valid_text": True,
        "binary_like": binary_like,
        "line_count": len(text.splitlines()),
        "line_ending_counts": counts,
        "mixed_line_endings": mixed,
        "has_final_line_ending": text.endswith(("\r", "\n")),
        "issues": issues,
    }


def audit_file(path: Path, max_bytes: int, deadline: float) -> dict[str, Any]:
    """Read one bounded file and return metadata and issue codes only."""
    if time.monotonic() > deadline:
        raise TimeoutError("text encoding scan exceeded the configured timeout")
    try:
        size = path.stat().st_size
        if size > max_bytes:
            return {
                "path": str(path),
                "byte_count": size,
                "issues": [],
                "issue_count": 0,
                "error": f"file exceeds --max-bytes ({max_bytes})",
            }
        raw = path.read_bytes()
    except OSError as error:
        return {"path": str(path), "issues": [], "issue_count": 0, "error": str(error)}

    if time.monotonic() > deadline:
        raise TimeoutError("text encoding scan exceeded the configured timeout")
    report = analyze_bytes(raw)
    report["path"] = str(path)
    report["issue_count"] = len(report["issues"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Text files or directories to scan")
    parser.add_argument("--max-files", type=positive_int, default=1000, help="Maximum files to inspect")
    parser.add_argument("--max-bytes", type=positive_int, default=2_000_000, help="Maximum bytes read from each file")
    parser.add_argument("--timeout", type=positive_int, default=30, help="Maximum scan time in seconds")
    parser.add_argument("--max-findings", type=positive_int, default=100, help="Maximum finding records retained")
    parser.add_argument("--include-hidden", action="store_true", help="Include hidden files and directories")
    args = parser.parse_args()
    if args.max_files > 10_000:
        parser.error("--max-files must be between 1 and 10000")
    if args.max_bytes > 100_000_000:
        parser.error("--max-bytes must be between 1 and 100000000")
    if args.timeout > 300:
        parser.error("--timeout must be between 1 and 300 seconds")
    if args.max_findings > 1_000:
        parser.error("--max-findings must be between 1 and 1000")

    files, input_errors = discover_files(args.paths, args.max_files, args.include_hidden)
    deadline = time.monotonic() + args.timeout
    reports: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    finding_count = 0
    finding_file_count = 0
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
        issue_count = int(report.get("issue_count", 0))
        finding_count += issue_count
        if issue_count > 0:
            finding_file_count += 1
            if len(findings) < args.max_findings:
                findings.append(
                    {
                        "path": str(path),
                        "issues": list(report.get("issues", [])),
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
        "finding_file_count": finding_file_count,
        "finding_count": finding_count,
        "returned_finding_file_count": len(findings),
        "findings_truncated": finding_file_count > len(findings),
        "timed_out": timed_out,
        "ok": not input_errors and not errors and not timed_out and finding_count == 0,
        "input_errors": input_errors,
        "errors": errors,
        "findings": findings,
        "reports": reports,
        "values_note": "File contents are never emitted; only paths, encoding metadata, line-ending counts, and issue codes are reported.",
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
