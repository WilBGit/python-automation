#!/usr/bin/env python3
"""Report files and directories writable by group or by everyone."""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path
from typing import Any


def inspect_permissions(path: Path, item_type: str) -> dict[str, Any] | None:
    """Return a finding when group or other write permission is present."""
    try:
        mode = path.lstat().st_mode
    except OSError:
        raise

    group_writable = bool(mode & stat.S_IWGRP)
    other_writable = bool(mode & stat.S_IWOTH)
    if not group_writable and not other_writable:
        return None

    return {
        "path": str(path),
        "type": item_type,
        "mode": stat.filemode(mode),
        "group_writable": group_writable,
        "other_writable": other_writable,
    }


def audit_permissions(
    root: Path,
    top: int,
    max_depth: int | None,
    include_hidden: bool,
) -> dict[str, Any]:
    """Scan a directory without following symlinks or modifying entries."""
    findings: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    scanned_entries = 0

    def record_error(path: Path, error: OSError) -> None:
        errors.append({"path": str(path), "error": str(error)})

    def on_walk_error(error: OSError) -> None:
        record_error(Path(getattr(error, "filename", None) or root), error)

    def inspect(path: Path, item_type: str) -> None:
        nonlocal scanned_entries
        try:
            scanned_entries += 1
            finding = inspect_permissions(path, item_type)
        except OSError as error:
            record_error(path, error)
            return
        if finding is not None:
            findings.append(finding)

    inspect(root, "directory")
    for directory, directory_names, file_names in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=on_walk_error,
    ):
        directory_path = Path(directory)
        relative_depth = len(directory_path.relative_to(root).parts)
        visible_directories = sorted(
            name
            for name in directory_names
            if (include_hidden or not name.startswith("."))
            and not (directory_path / name).is_symlink()
        )
        directory_names[:] = visible_directories
        if max_depth is not None and relative_depth >= max_depth:
            directory_names[:] = []

        if relative_depth == 0:
            file_names_to_scan = sorted(
                name for name in file_names if include_hidden or not name.startswith(".")
            )
        else:
            file_names_to_scan = sorted(
                name for name in file_names if include_hidden or not name.startswith(".")
            )

        for name in visible_directories:
            if max_depth is None or relative_depth < max_depth:
                inspect(directory_path / name, "directory")
        for name in file_names_to_scan:
            path = directory_path / name
            if path.is_symlink():
                continue
            inspect(path, "file")

    findings.sort(key=lambda item: item["path"])
    errors.sort(key=lambda item: (item["path"], item["error"]))
    returned_findings = findings[:top]
    return {
        "root": str(root),
        "platform": sys.platform,
        "mode_bits_note": "Group and other write bits are reported from the available file mode; Windows ACLs are not evaluated.",
        "include_hidden": include_hidden,
        "max_depth": max_depth,
        "scanned_entry_count": scanned_entries,
        "finding_count": len(findings),
        "group_writable_count": sum(1 for item in findings if item["group_writable"]),
        "other_writable_count": sum(1 for item in findings if item["other_writable"]),
        "returned_finding_count": len(returned_findings),
        "findings": returned_findings,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory tree to scan")
    parser.add_argument(
        "--top",
        type=int,
        default=100,
        help="Maximum number of findings to return (default: 100)",
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        default=None,
        help="Maximum directory depth below root; omit for an unlimited scan",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include hidden files and directories",
    )
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be at least 1")
    if args.max_depth is not None and args.max_depth < 0:
        parser.error("--max-depth must be zero or greater")

    root = args.root.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"not a directory: {root}")

    result = audit_permissions(root, args.top, args.max_depth, args.include_hidden)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
