#!/usr/bin/env python3
"""Find obvious generated artifacts that are untracked and not covered by Git ignore rules."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

GENERATED_COMPONENTS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "target",
    "dist",
    "build",
    ".venv",
    "venv",
}
GENERATED_NAMES = {".coverage", ".ds_store", "thumbs.db", "npm-debug.log", "yarn-error.log"}
GENERATED_SUFFIXES = {".pyc", ".pyo", ".class", ".egg-info"}


def generated_rule(relative_path: str) -> str | None:
    """Return the generated-artifact rule that matched a repository path."""
    normalized = relative_path.replace("\\", "/").strip("/")
    components = [component for component in normalized.split("/") if component]
    if not components:
        return None
    for component in components:
        lowered = component.lower()
        if lowered in GENERATED_COMPONENTS:
            return f"generated_component:{lowered}"
    name = components[-1].lower()
    if name in GENERATED_NAMES:
        return f"generated_name:{name}"
    for suffix in GENERATED_SUFFIXES:
        if name.endswith(suffix):
            return f"generated_suffix:{suffix}"
    return None


def run_git(root: Path, arguments: list[str], timeout: float) -> bytes:
    try:
        completed = subprocess.run(
            ["git", "-C", str(root), *arguments],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"git command timed out after {timeout:g} seconds") from exc
    if completed.returncode != 0:
        raise RuntimeError(f"git command failed with exit code {completed.returncode}")
    return completed.stdout


def audit_repository(root: Path, max_files: int, max_findings: int, timeout: float) -> dict[str, Any]:
    """Inspect only Git status metadata; do not read or modify working-tree contents."""
    if not root.is_dir():
        raise ValueError("root must be a directory")
    top_level = os.fsdecode(run_git(root, ["rev-parse", "--show-toplevel"], timeout)).strip()
    if Path(top_level).resolve() != root.resolve():
        raise ValueError("root must be the top-level directory of a Git work tree")

    output = run_git(
        root,
        ["status", "--porcelain=v1", "-z", "--untracked-files=all"],
        timeout,
    )
    records = [record for record in output.split(b"\0") if record]
    if len(records) > max_files:
        raise ValueError(f"Git status returned more than {max_files} records")

    findings: list[dict[str, str]] = []
    detected_count = 0
    for record in records:
        if not record.startswith(b"?? "):
            continue
        relative = os.fsdecode(record[3:])
        rule = generated_rule(relative)
        if rule is None:
            continue
        detected_count += 1
        if len(findings) < max_findings:
            findings.append({"path": relative, "rule": rule})

    return {
        "root": str(root.resolve()),
        "untracked_generated_count": detected_count,
        "returned_count": len(findings),
        "truncated": detected_count > len(findings),
        "findings": findings,
        "ok": detected_count == 0,
        "note": "Only untracked paths are checked. Git ignored paths are absent from status output; tracked generated files are not flagged.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="top-level local Git work tree")
    parser.add_argument("--max-files", type=int, default=10_000)
    parser.add_argument("--max-findings", type=int, default=1_000)
    parser.add_argument("--timeout", type=float, default=10.0, help="per-command timeout in seconds")
    args = parser.parse_args(argv)
    if args.max_files < 1 or args.max_findings < 1 or args.timeout <= 0:
        parser.error("limits and timeout must be positive")
    try:
        report = audit_repository(args.root, args.max_files, args.max_findings, args.timeout)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
