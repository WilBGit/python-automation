#!/usr/bin/env python3
"""Find dangling symbolic links without modifying the scanned directory."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


def scan_broken_symlinks(root: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Return dangling links and scan errors beneath root."""
    broken: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []

    def record_error(path: str, error: OSError) -> None:
        errors.append({"path": path, "error": str(error)})

    def on_walk_error(error: OSError) -> None:
        record_error(str(getattr(error, "filename", None) or root), error)

    for directory, directory_names, file_names in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=on_walk_error,
    ):
        for name in [*directory_names, *file_names]:
            path = Path(directory) / name
            try:
                if path.is_symlink() and not path.exists():
                    broken.append({"path": str(path), "target": os.readlink(path)})
            except OSError as error:
                record_error(str(path), error)

    broken.sort(key=lambda item: item["path"])
    errors.sort(key=lambda item: (item["path"], item["error"]))
    return broken, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory tree to scan")
    args = parser.parse_args()

    root = args.root.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"not a directory: {root}")

    broken, errors = scan_broken_symlinks(root)
    result: dict[str, Any] = {
        "root": str(root),
        "broken_symlink_count": len(broken),
        "broken_symlinks": broken,
        "errors": errors,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
