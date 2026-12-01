#!/usr/bin/env python3
"""Report the local health of one or more Git repositories without changing them."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any


def run_git(path: Path, arguments: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """Run a read-only Git command with a bounded runtime."""
    try:
        return subprocess.run(
            ["git", "-C", str(path), *arguments],
            capture_output=True,
            check=False,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("git executable was not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"git command timed out after {timeout} seconds") from exc


def parse_status_lines(output: str) -> tuple[bool, int]:
    """Return whether a porcelain status is clean and how many entries changed."""
    changed = [line for line in output.splitlines() if line.strip()]
    return not changed, len(changed)


def command_error(result: subprocess.CompletedProcess[str], fallback: str) -> str:
    """Return concise stderr for a failed Git command."""
    message = result.stderr.strip() or result.stdout.strip()
    return message or fallback


def audit_repository(path: Path, timeout: int) -> dict[str, Any]:
    """Collect read-only status information for one path."""
    resolved = path.expanduser().resolve()
    base = {"path": str(resolved)}

    if not resolved.exists():
        return {**base, "status": "not_found", "error": "path does not exist"}
    if not resolved.is_dir():
        return {**base, "status": "not_directory", "error": "path is not a directory"}

    try:
        probe = run_git(resolved, ["rev-parse", "--show-toplevel"], timeout)
        if probe.returncode != 0:
            return {
                **base,
                "status": "not_git_repository",
                "error": command_error(probe, "not a Git repository"),
            }

        repository = probe.stdout.strip()
        branch_result = run_git(resolved, ["symbolic-ref", "--quiet", "--short", "HEAD"], timeout)
        branch = branch_result.stdout.strip() if branch_result.returncode == 0 else None
        head_result = run_git(resolved, ["rev-parse", "--short", "HEAD"], timeout)
        head = head_result.stdout.strip() if head_result.returncode == 0 else None

        status_result = run_git(
            resolved,
            ["status", "--porcelain=v1", "--untracked-files=normal"],
            timeout,
        )
        if status_result.returncode != 0:
            return {
                **base,
                "status": "error",
                "error": command_error(status_result, "could not read Git status"),
            }
        clean, changed_files = parse_status_lines(status_result.stdout)

        upstream_result = run_git(
            resolved,
            ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
            timeout,
        )
        upstream = None
        ahead = None
        behind = None
        if upstream_result.returncode == 0:
            upstream = upstream_result.stdout.strip()
            counts_result = run_git(
                resolved,
                ["rev-list", "--left-right", "--count", "@{upstream}...HEAD"],
                timeout,
            )
            if counts_result.returncode == 0:
                counts = counts_result.stdout.split()
                if len(counts) == 2:
                    behind, ahead = (int(counts[0]), int(counts[1]))

        return {
            **base,
            "status": "ok",
            "repository": repository,
            "branch": branch,
            "head": head,
            "clean": clean,
            "changed_files": changed_files,
            "upstream": upstream,
            "ahead": ahead,
            "behind": behind,
        }
    except RuntimeError as exc:
        return {**base, "status": "error", "error": str(exc)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Local repository directories to inspect")
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        choices=range(1, 121),
        help="Maximum seconds for each Git command (default: 10)",
    )
    args = parser.parse_args()

    reports = [audit_repository(path, args.timeout) for path in args.paths]
    print(json.dumps({"repository_count": len(reports), "repositories": reports}, indent=2, sort_keys=True))
    return 0 if all(report["status"] == "ok" for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
