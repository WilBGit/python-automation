#!/usr/bin/env python3
"""Audit local Markdown links without making network requests or changing files."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

MARKDOWN_SUFFIXES = {".md", ".markdown"}
INLINE_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(\s*(?:<([^>\n]*)>|([^\s)]+))")
REFERENCE_DEFINITION = re.compile(r"^\s{0,3}\[([^\]\n]+)\]:\s*(?:<([^>\n]*)>|([^\s]+))")
REFERENCE_LINK = re.compile(r"(?<!!)\[[^\]\n]+\]\[([^\]\n]*)\]")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
HTML_ID = re.compile(r"\bid\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


def positive_int(value: str) -> int:
    """Parse a positive integer command-line argument."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def slugify_heading(value: str) -> str:
    """Approximate GitHub's heading anchor normalization."""
    without_tags = re.sub(r"<[^>]*>", "", value)
    without_punctuation = re.sub(r"[^\w\s-]", "", without_tags, flags=re.UNICODE)
    return re.sub(r"\s+", "-", without_punctuation.strip().lower())


def anchors_for_text(text: str) -> set[str]:
    """Return heading and explicit HTML id anchors from Markdown text."""
    anchors: set[str] = set()
    heading_counts: dict[str, int] = {}
    in_fence = False
    fence_marker = ""
    for raw_line in text.splitlines():
        fence_match = FENCE.match(raw_line)
        if fence_match:
            marker = fence_match.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
            continue
        if in_fence:
            continue

        heading_match = HEADING.match(raw_line)
        if heading_match:
            base = slugify_heading(heading_match.group(2))
            if base:
                occurrence = heading_counts.get(base, 0)
                heading_counts[base] = occurrence + 1
                anchors.add(base if occurrence == 0 else f"{base}-{occurrence}")
        anchors.update(HTML_ID.findall(raw_line))
    return anchors


def visible_lines(text: str) -> list[tuple[int, str]]:
    """Return non-fenced Markdown lines with their original line numbers."""
    lines: list[tuple[int, str]] = []
    in_fence = False
    fence_marker = ""
    for number, raw_line in enumerate(text.splitlines(), start=1):
        fence_match = FENCE.match(raw_line)
        if fence_match:
            marker = fence_match.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
            continue
        if not in_fence:
            lines.append((number, raw_line))
    return lines


def parse_links(text: str) -> tuple[list[tuple[int, str, str]], list[dict[str, Any]]]:
    """Return link occurrences and malformed reference findings."""
    definitions: dict[str, str] = {}
    occurrences: list[tuple[int, str, str]] = []
    findings: list[dict[str, Any]] = []

    for line_number, line in visible_lines(text):
        definition = REFERENCE_DEFINITION.match(line)
        if definition:
            label = definition.group(1).strip().lower()
            target = definition.group(2) if definition.group(2) is not None else definition.group(3)
            if target is not None:
                definitions[label] = target

    for line_number, line in visible_lines(text):
        for match in INLINE_LINK.finditer(line):
            target = match.group(1) if match.group(1) is not None else match.group(2)
            if target is not None:
                occurrences.append((line_number, "inline", target))

        for match in REFERENCE_LINK.finditer(line):
            label = match.group(1).strip().lower()
            if label == "":
                label = ""  # The empty label refers to the link text; handled as unresolved below.
            if label not in definitions:
                findings.append(
                    {
                        "line": line_number,
                        "issue": "unresolved_reference",
                        "reference": label,
                    }
                )
                continue
            occurrences.append((line_number, "reference", definitions[label]))

    return occurrences, findings


def is_external_target(target: str) -> bool:
    """Return whether a link target is an external URI rather than a local path."""
    parsed = urlsplit(target)
    return target.startswith("//") or parsed.scheme != ""


def resolve_local_target(source: Path, target: str) -> tuple[Path | None, str | None, str | None]:
    """Resolve a local target into a path and decoded fragment."""
    if "\x00" in target:
        return None, None, "target contains a NUL byte"
    parsed = urlsplit(target)
    path_part = unquote(parsed.path)
    fragment = unquote(parsed.fragment)
    if path_part == "":
        return source, fragment, None
    if path_part.startswith("/"):
        resolved = Path(path_part).resolve()
    else:
        resolved = (source.parent / path_part).resolve()
    return resolved, fragment, None


def normalized_fragment(fragment: str) -> str:
    """Return a fragment form that matches common Markdown heading links."""
    return fragment.strip().lower() if fragment.strip() else ""


def discover_files(inputs: list[Path], max_files: int) -> tuple[list[Path], list[dict[str, str]]]:
    """Resolve Markdown files from explicit paths and directories without following symlinks."""
    files: dict[str, Path] = {}
    errors: list[dict[str, str]] = []

    def add_file(path: Path) -> None:
        if path.is_symlink() or not path.is_file():
            errors.append({"path": str(path), "error": "not a regular non-symlink file"})
            return
        if path.suffix.lower() not in MARKDOWN_SUFFIXES:
            errors.append({"path": str(path), "error": "file is not Markdown (.md or .markdown)"})
            return
        resolved = path.resolve()
        files[str(resolved)] = resolved

    for supplied in inputs:
        path = supplied.expanduser()
        if not path.exists():
            errors.append({"path": str(path), "error": "path does not exist"})
            continue
        if path.is_file():
            add_file(path)
            continue
        if not path.is_dir():
            errors.append({"path": str(path), "error": "path is not a regular file or directory"})
            continue
        for directory, directory_names, file_names in os.walk(path, topdown=True, followlinks=False):
            directory_path = Path(directory)
            directory_names[:] = sorted(
                name for name in directory_names if not (directory_path / name).is_symlink()
            )
            for name in sorted(file_names):
                candidate = directory_path / name
                if candidate.is_symlink() or candidate.suffix.lower() not in MARKDOWN_SUFFIXES:
                    continue
                add_file(candidate)
                if len(files) > max_files:
                    errors.append({"path": str(path), "error": f"file count exceeds --max-files ({max_files})"})
                    return sorted(files.values(), key=lambda item: str(item))[:max_files], errors

    return sorted(files.values(), key=lambda item: str(item)), errors


def audit_file(
    path: Path,
    max_bytes: int,
    deadline: float,
    text_cache: dict[Path, str],
) -> dict[str, Any]:
    """Audit one Markdown file and return only deterministic metadata and findings."""
    if time.monotonic() > deadline:
        raise TimeoutError("Markdown scan exceeded the configured timeout")
    try:
        size = path.stat().st_size
        if size > max_bytes:
            raise ValueError(f"file exceeds --max-bytes ({max_bytes})")
        text = text_cache.get(path)
        if text is None:
            text = path.read_text(encoding="utf-8")
            text_cache[path] = text
    except (OSError, UnicodeError, ValueError) as error:
        return {"path": str(path), "link_count": 0, "external_link_count": 0, "findings": [], "error": str(error)}

    anchors = anchors_for_text(text)
    occurrences, findings = parse_links(text)
    external_link_count = 0
    local_link_count = 0

    for line_number, kind, raw_target in occurrences:
        target = raw_target.strip()
        if target == "":
            findings.append({"line": line_number, "issue": "empty_target", "kind": kind})
            continue
        if is_external_target(target):
            external_link_count += 1
            continue

        local_link_count += 1
        resolved, fragment, resolution_error = resolve_local_target(path, target)
        if resolution_error is not None or resolved is None:
            findings.append({"line": line_number, "issue": "invalid_target", "target": target, "error": resolution_error})
            continue
        if not resolved.exists():
            findings.append({"line": line_number, "issue": "missing_target", "target": target})
            continue
        fragment = fragment or ""
        if fragment == "":
            continue

        fragment_key = normalized_fragment(fragment)
        if resolved == path:
            target_anchors = anchors
        elif resolved.suffix.lower() in MARKDOWN_SUFFIXES:
            try:
                target_size = resolved.stat().st_size
                if target_size > max_bytes:
                    findings.append({"line": line_number, "issue": "anchor_target_too_large", "target": target})
                    continue
                target_text = text_cache.get(resolved)
                if target_text is None:
                    target_text = resolved.read_text(encoding="utf-8")
                    text_cache[resolved] = target_text
                target_anchors = anchors_for_text(target_text)
            except (OSError, UnicodeError) as error:
                findings.append({"line": line_number, "issue": "anchor_target_unreadable", "target": target, "error": str(error)})
                continue
        else:
            continue

        if fragment not in target_anchors and fragment_key not in target_anchors and slugify_heading(fragment) not in target_anchors:
            findings.append({"line": line_number, "issue": "missing_anchor", "target": target, "anchor": fragment})

    findings.sort(key=lambda item: (item.get("line", 0), item.get("issue", ""), item.get("target", item.get("reference", ""))))
    return {
        "path": str(path),
        "link_count": len(occurrences),
        "local_link_count": local_link_count,
        "external_link_count": external_link_count,
        "finding_count": len(findings),
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Markdown files or directories to scan")
    parser.add_argument("--max-files", type=positive_int, default=1000, help="Maximum Markdown files to inspect")
    parser.add_argument("--max-bytes", type=positive_int, default=1_000_000, help="Maximum bytes read from each Markdown file")
    parser.add_argument("--timeout", type=positive_int, default=30, choices=range(1, 301), help="Maximum scan time in seconds")
    args = parser.parse_args()

    files, input_errors = discover_files(args.paths, args.max_files)
    deadline = time.monotonic() + args.timeout
    reports: list[dict[str, Any]] = []
    text_cache: dict[Path, str] = {}
    timed_out = False
    for path in files:
        if time.monotonic() > deadline:
            timed_out = True
            break
        report = audit_file(path, args.max_bytes, deadline, text_cache)
        reports.append(report)
        if "error" not in report and time.monotonic() > deadline:
            timed_out = True
            break

    finding_count = sum(int(report.get("finding_count", 0)) for report in reports)
    error_count = sum(1 for report in reports if "error" in report)
    result = {
        "max_files": args.max_files,
        "max_bytes": args.max_bytes,
        "timeout_seconds": args.timeout,
        "file_count": len(reports),
        "link_count": sum(int(report.get("link_count", 0)) for report in reports),
        "local_link_count": sum(int(report.get("local_link_count", 0)) for report in reports),
        "external_link_count": sum(int(report.get("external_link_count", 0)) for report in reports),
        "finding_count": finding_count + len(input_errors),
        "timed_out": timed_out,
        "ok": not input_errors and not timed_out and error_count == 0 and finding_count == 0,
        "input_errors": input_errors,
        "reports": reports,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
