#!/usr/bin/env python3
"""Find Docker FROM images with no tag or the mutable ``latest`` tag.

Scans Dockerfiles read-only. A digest-pinned image is treated as pinned even
when it also has a tag. Variable-based image names are counted as unresolved
and are not guessed. This is a lightweight audit, not a complete Dockerfile
parser; it does not contact a registry or modify files.

Example: python3 scripts/audit-docker-base-image-pinning.py ./project --timeout 30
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

MAX_FILES = 1000
MAX_BYTES = 2_000_000
SKIP_DIRECTORIES = {".git", ".hg", ".svn", "node_modules", "vendor", ".venv", "venv"}
IMAGE_VARIABLE = re.compile(r"\$(?:\{[^}]+\}|[A-Za-z_][A-Za-z0-9_]*)")
SHA256_DIGEST = re.compile(r"^sha256:[0-9a-fA-F]{64}$")


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def is_dockerfile(path: Path) -> bool:
    return path.name.lower() == "dockerfile" or path.name.lower().endswith(".dockerfile")


def discover(inputs: list[Path], max_files: int) -> tuple[list[Path], list[dict[str, str]]]:
    files: dict[str, Path] = {}
    errors: list[dict[str, str]] = []

    def add(path: Path) -> None:
        if path.is_symlink() or not path.is_file():
            errors.append({"path": str(path), "error": "not a regular non-symlink file"})
        elif not is_dockerfile(path):
            errors.append({"path": str(path), "error": "file name is not Dockerfile or *.dockerfile"})
        else:
            resolved = path.resolve()
            files[str(resolved)] = resolved

    for supplied in inputs:
        path = supplied.expanduser()
        if not path.exists():
            errors.append({"path": str(path), "error": "path does not exist"})
        elif path.is_symlink():
            errors.append({"path": str(path), "error": "symbolic links are not followed"})
        elif path.is_file():
            add(path)
        elif path.is_dir():
            for directory, names, filenames in os.walk(path, topdown=True, followlinks=False):
                base = Path(directory)
                names[:] = sorted(
                    name for name in names
                    if name not in SKIP_DIRECTORIES
                    and not name.startswith(".")
                    and not (base / name).is_symlink()
                )
                for filename in sorted(filenames):
                    candidate = base / filename
                    if is_dockerfile(candidate):
                        add(candidate)
                        if len(files) > max_files:
                            errors.append({"path": str(path), "error": f"file count exceeds --max-files ({max_files})"})
                            return sorted(files.values())[:max_files], errors
        else:
            errors.append({"path": str(path), "error": "path is not a regular file or directory"})
    return sorted(files.values(), key=lambda item: str(item)), errors


def logical_lines(text: str):
    pending = ""
    start_line = 0
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not pending and (not stripped or stripped.startswith("#")):
            continue
        if not pending:
            start_line = number
        piece = raw.rstrip()
        if piece.endswith("\\"):
            pending += piece[:-1] + " "
            continue
        pending += piece
        yield start_line, pending.strip()
        pending = ""
    if pending:
        yield start_line, pending.strip()


def from_image(line: str) -> str | None:
    parts = line.split()
    if not parts or parts[0].upper() != "FROM":
        return None
    index = 1
    while index < len(parts) and parts[index].startswith("--"):
        index += 1
    return parts[index] if index < len(parts) else None


def image_issue(image: str) -> str | None:
    if image.lower() == "scratch" or IMAGE_VARIABLE.search(image):
        return None
    if "@" in image:
        digest = image.rsplit("@", 1)[1]
        return None if SHA256_DIGEST.fullmatch(digest) else "invalid_or_unsupported_digest"
    last_component = image.rsplit("/", 1)[-1]
    if ":" not in last_component:
        return "tag_missing"
    tag = last_component.rsplit(":", 1)[1]
    if not tag:
        return "tag_missing"
    if tag.lower() == "latest":
        return "mutable_latest_tag"
    return None


def audit_file(path: Path, deadline: float) -> dict[str, Any]:
    if time.monotonic() > deadline:
        raise TimeoutError("scan exceeded the configured timeout")
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"file exceeds {MAX_BYTES} bytes")
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValueError(f"file exceeds {MAX_BYTES} bytes")
    text = raw.decode("utf-8-sig")
    findings: list[dict[str, Any]] = []
    unresolved = 0
    for line_number, logical in logical_lines(text):
        image = from_image(logical)
        if image is None:
            continue
        if IMAGE_VARIABLE.search(image):
            unresolved += 1
            continue
        issue = image_issue(image)
        if issue:
            findings.append({"path": str(path), "line": line_number, "image": image, "issue": issue})
    return {"path": str(path), "finding_count": len(findings), "unresolved_image_count": unresolved, "findings": findings}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("paths", nargs="+", type=Path, help="Dockerfile paths or directories")
    parser.add_argument("--max-files", type=positive_int, default=200)
    parser.add_argument("--timeout", type=positive_int, default=30)
    parser.add_argument("--max-findings", type=positive_int, default=100)
    args = parser.parse_args()
    if args.max_files > MAX_FILES or args.timeout > 300 or args.max_findings > 1000:
        parser.error("--max-files <= 1000, --timeout <= 300, and --max-findings <= 1000 are required")

    files, input_errors = discover(args.paths, args.max_files)
    deadline = time.monotonic() + args.timeout
    reports: list[dict[str, Any]] = []
    errors = list(input_errors)
    findings: list[dict[str, Any]] = []
    unresolved = 0
    timed_out = False
    for path in files:
        if time.monotonic() > deadline:
            timed_out = True
            break
        try:
            report = audit_file(path, deadline)
            reports.append({key: value for key, value in report.items() if key != "findings"})
            unresolved += report["unresolved_image_count"]
            findings.extend(report["findings"])
        except TimeoutError:
            timed_out = True
            break
        except (OSError, UnicodeError, ValueError) as error:
            errors.append({"path": str(path), "error": str(error)})

    findings.sort(key=lambda item: (item["path"], item["line"], item["image"]))
    finding_count = len(findings)
    payload = {
        "file_count": len(reports),
        "finding_count": finding_count,
        "returned_finding_count": min(finding_count, args.max_findings),
        "findings_truncated": finding_count > args.max_findings,
        "unresolved_image_count": unresolved,
        "timed_out": timed_out,
        "ok": not errors and not timed_out and finding_count == 0,
        "errors": errors,
        "findings": findings[:args.max_findings],
        "reports": reports,
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
