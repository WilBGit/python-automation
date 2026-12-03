#!/usr/bin/env python3
"""Summarize directory storage by extension without modifying files."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


def summarize_storage(
    root: Path,
    top: int,
    max_depth: int | None,
    include_hidden: bool,
) -> dict[str, Any]:
    """Return deterministic file counts, byte totals, and largest files."""
    extension_totals: dict[str, dict[str, int]] = {}
    largest: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    file_count = 0
    total_bytes = 0

    def record_error(path: Path, error: OSError) -> None:
        errors.append({"path": str(path), "error": str(error)})

    def on_walk_error(error: OSError) -> None:
        record_error(Path(getattr(error, "filename", None) or root), error)

    for directory, directory_names, file_names in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=on_walk_error,
    ):
        directory_path = Path(directory)
        relative_depth = len(directory_path.relative_to(root).parts)
        directory_names[:] = sorted(
            name
            for name in directory_names
            if (include_hidden or not name.startswith("."))
            and not (directory_path / name).is_symlink()
        )
        if max_depth is not None and relative_depth >= max_depth:
            directory_names[:] = []

        for name in sorted(file_names):
            if not include_hidden and name.startswith("."):
                continue
            path = directory_path / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                size = path.stat().st_size
            except OSError as error:
                record_error(path, error)
                continue

            file_count += 1
            total_bytes += size
            extension = path.suffix.lower() or "[no extension]"
            summary = extension_totals.setdefault(extension, {"file_count": 0, "total_bytes": 0})
            summary["file_count"] += 1
            summary["total_bytes"] += size
            largest.append({"path": str(path), "size_bytes": size})

    extensions = [
        {
            "extension": extension,
            "file_count": summary["file_count"],
            "total_bytes": summary["total_bytes"],
            "share_percent": round(
                summary["total_bytes"] * 100 / total_bytes, 2
            )
            if total_bytes
            else 0.0,
        }
        for extension, summary in extension_totals.items()
    ]
    extensions.sort(key=lambda item: (-item["total_bytes"], -item["file_count"], item["extension"]))
    largest.sort(key=lambda item: (-item["size_bytes"], item["path"]))
    errors.sort(key=lambda item: (item["path"], item["error"]))

    return {
        "root": str(root),
        "include_hidden": include_hidden,
        "max_depth": max_depth,
        "file_count": file_count,
        "total_bytes": total_bytes,
        "extensions": extensions,
        "largest_files": largest[:top],
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory tree to scan")
    parser.add_argument("--top", type=int, default=20, help="Number of largest files to report")
    parser.add_argument(
        "--max-depth",
        type=int,
        default=None,
        help="Maximum directory depth below root; omit for an unlimited scan",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include files and directories whose names start with a dot",
    )
    args = parser.parse_args()
    if args.top < 1:
        parser.error("--top must be at least 1")
    if args.max_depth is not None and args.max_depth < 0:
        parser.error("--max-depth must be zero or greater")

    root = args.root.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"not a directory: {root}")

    result = summarize_storage(root, args.top, args.max_depth, args.include_hidden)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())