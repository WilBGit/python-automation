#!/usr/bin/env python3
"""Audit .gitmodules paths for missing, unsafe, or colliding destinations."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any

MAX_BYTES = 2_000_000


def parse_config_records(output: bytes) -> dict[str, dict[str, list[str]]]:
    """Group NUL-delimited `git config --list` key/value records by submodule."""
    modules: dict[str, dict[str, list[str]]] = {}
    for record in output.split(b"\0"):
        if not record:
            continue
        key_raw, separator, value_raw = record.partition(b"\n")
        if not separator:
            raise ValueError("Git returned a malformed config record")
        key = key_raw.decode("utf-8", errors="strict").lower()
        if not key.startswith("submodule."):
            continue
        setting = next((name for name in ("path", "url") if key.endswith("." + name)), None)
        if setting is None:
            continue
        name = key[len("submodule.") : -(len(setting) + 1)]
        if not name:
            continue
        value = value_raw.decode("utf-8", errors="strict")
        modules.setdefault(name, {"path": [], "url": []})[setting].append(value)
    return modules


def audit_modules(modules: dict[str, dict[str, list[str]]]) -> dict[str, Any]:
    """Report path problems without returning submodule URLs."""
    rows: list[dict[str, Any]] = []
    path_owners: dict[str, str] = {}
    issue_count = 0
    for name in sorted(modules, key=str.casefold):
        values = modules[name]
        paths = values.get("path", [])
        urls = values.get("url", [])
        issues: list[str] = []
        path = paths[0] if paths else None
        if len(paths) == 0:
            issues.append("missing_path")
        elif len(paths) > 1:
            issues.append("duplicate_path_option")
        if not urls:
            issues.append("missing_url")
        elif len(urls) > 1:
            issues.append("duplicate_url_option")

        if path is not None:
            normalized = path.replace("\\", "/")
            pure = PurePosixPath(normalized)
            components = normalized.split("/")
            if not normalized or pure.is_absolute() or (len(normalized) > 1 and normalized[1] == ":"):
                issues.append("path_not_relative")
            if ".." in components:
                issues.append("path_traversal_component")
            if "\\" in path:
                issues.append("non_portable_separator")
            if normalized in {".", ".."} or any(part == "" for part in components):
                issues.append("path_not_normalized")
            if not pure.is_absolute() and ".." not in components and normalized not in {"", "."}:
                collision_key = "/".join(part for part in components if part not in {"", "."}).casefold()
                previous = path_owners.get(collision_key)
                if previous is not None and previous != name:
                    issues.append("duplicate_path_destination")
                else:
                    path_owners[collision_key] = name

        issues = sorted(set(issues))
        issue_count += len(issues)
        rows.append({"name": name, "path": path, "issue_count": len(issues), "issues": issues})

    return {
        "submodule_count": len(rows),
        "issue_count": issue_count,
        "ok": issue_count == 0,
        "submodules": rows,
        "values_note": "Submodule URLs are parsed for presence only and are never emitted.",
    }


def read_gitmodules(path: Path, timeout: int) -> dict[str, dict[str, list[str]]]:
    """Parse a bounded local Git config file without accessing a remote."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("input must be a regular non-symlink .gitmodules file")
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"input exceeds the {MAX_BYTES}-byte limit")
    try:
        result = subprocess.run(
            ["git", "config", "--null", "--list", "--file", str(path)],
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError as error:
        raise RuntimeError("git executable was not found") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"git config exceeded {timeout} seconds") from error
    if result.returncode != 0:
        raise ValueError("Git could not parse the supplied config file")
    return parse_config_records(result.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, required=True, help="Local .gitmodules file")
    parser.add_argument("--timeout", type=int, default=5, choices=range(1, 31), help="Git config timeout in seconds")
    args = parser.parse_args()
    path = args.file.expanduser()
    try:
        result = {"file": str(path), **audit_modules(read_gitmodules(path, args.timeout))}
    except (OSError, UnicodeError, ValueError, RuntimeError) as error:
        print(json.dumps({"file": str(path), "ok": False, "error": str(error)}, sort_keys=True))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())