#!/usr/bin/env python3
"""Find unresolved Git conflict blocks in a bounded local directory tree.

Usage: python3 scripts/find-unresolved-merge-conflicts.py --root ./project
Only regular UTF-8 text files are inspected. The scan is read-only and does not
run Git commands, follow symlinks, or emit file contents.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 2_000_000
MAX_FILES = 5_000
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", "coverage", "__pycache__"}
START = re.compile(r"^\s*<{7,}(?: .*)?$")
BASE = re.compile(r"^\s*\|{7,}(?: .*)?$")
SEPARATOR = re.compile(r"^\s*={7,}\s*$")
END = re.compile(r"^\s*>{7,}(?: .*)?$")


def find_conflict_blocks(text: str) -> list[dict[str, Any]]:
    """Return complete or unfinished conflict blocks by line number."""
    blocks: list[dict[str, Any]] = []
    active: dict[str, Any] | None = None
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip("\r\n")
        if START.match(line):
            if active is not None:
                blocks.append({"start_line": active["start_line"], "separator_line": active["separator_line"], "end_line": None, "status": "nested_or_unclosed"})
            active = {"start_line": line_number, "separator_line": None}
            continue
        if active is None:
            continue
        if BASE.match(line):
            continue
        if SEPARATOR.match(line):
            active["separator_line"] = line_number
            continue
        if END.match(line):
            if active["separator_line"] is not None:
                blocks.append({"start_line": active["start_line"], "separator_line": active["separator_line"], "end_line": line_number, "status": "unresolved"})
                active = None
    if active is not None:
        blocks.append({"start_line": active["start_line"], "separator_line": active["separator_line"], "end_line": None, "status": "incomplete"})
    return blocks


def scan_tree(root: Path, max_files: int, timeout: int) -> dict[str, Any]:
    """Scan UTF-8 text files without following symbolic links."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("--root must be an existing non-symlink directory")
    root = root.absolute()
    deadline = time.monotonic() + timeout
    findings: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    scanned = 0
    skipped_binary = 0

    def walk_error(error: OSError) -> None:
        errors.append({"path": str(getattr(error, "filename", "")), "error": error.__class__.__name__})

    for directory, dirnames, filenames in os.walk(root, topdown=True, followlinks=False, onerror=walk_error):
        if time.monotonic() > deadline:
            raise TimeoutError(f"scan exceeded {timeout} seconds")
        current = Path(directory)
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in SKIP_DIRS and not (current / name).is_symlink()
        )
        for filename in sorted(filenames):
            if time.monotonic() > deadline:
                raise TimeoutError(f"scan exceeded {timeout} seconds")
            path = current / filename
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                if path.stat().st_size > MAX_FILE_BYTES:
                    errors.append({"path": path.relative_to(root).as_posix(), "error": "file_exceeds_2_mb"})
                    continue
                data = path.read_bytes()
                if b"\0" in data:
                    skipped_binary += 1
                    continue
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                errors.append({"path": path.relative_to(root).as_posix(), "error": "not_utf8_text"})
                continue
            except OSError as error:
                errors.append({"path": path.relative_to(root).as_posix(), "error": error.__class__.__name__})
                continue
            scanned += 1
            if scanned > max_files:
                raise ValueError(f"file count exceeds --max-files ({max_files})")
            blocks = find_conflict_blocks(text)
            if blocks:
                findings.append({"path": path.relative_to(root).as_posix(), "block_count": len(blocks), "blocks": blocks})

    findings.sort(key=lambda item: item["path"].casefold())
    return {
        "scanned_text_files": scanned,
        "skipped_binary_files": skipped_binary,
        "conflict_block_count": sum(item["block_count"] for item in findings),
        "ok": not findings and not errors,
        "findings": findings,
        "errors": errors,
        "note": "Marker matching is heuristic; review reported files before editing. No file contents are emitted.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Directory tree to inspect")
    parser.add_argument("--max-files", type=int, default=MAX_FILES, help="Maximum UTF-8 text files to scan (1-20000)")
    parser.add_argument("--timeout", type=int, default=30, help="Scan timeout in seconds (1-300)")
    args = parser.parse_args()
    if not 1 <= args.max_files <= 20_000:
        parser.error("--max-files must be between 1 and 20000")
    if not 1 <= args.timeout <= 300:
        parser.error("--timeout must be between 1 and 300")
    try:
        report = scan_tree(args.root.expanduser(), args.max_files, args.timeout)
    except (OSError, ValueError, TimeoutError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, sort_keys=True))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
