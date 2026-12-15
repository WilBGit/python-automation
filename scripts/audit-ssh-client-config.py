#!/usr/bin/env python3
"""Flag risky SSH client options without modifying or expanding config files."""
from __future__ import annotations

import argparse
import json
import shlex
from pathlib import Path
from typing import Any

MAX_CONFIG_BYTES = 2_000_000

RISKY_OPTIONS = {
    "forwardagent": ("yes", "high"),
    "permitlocalcommand": ("yes", "high"),
    "forwardx11": ("yes", "review"),
    "stricthostkeychecking": ("no", "high"),
}
UNSAFE_KNOWN_HOSTS = {"none", "/dev/null", "nul"}


def split_directive(line: str) -> tuple[str, list[str]] | None:
    """Parse one SSH config directive, accepting whitespace or equals syntax."""
    try:
        fields = shlex.split(line, comments=True, posix=True)
    except ValueError:
        raise
    if not fields:
        return None
    first = fields[0]
    if "=" in first:
        key, value = first.split("=", 1)
        fields = [key, value, *fields[1:]]
    elif first.endswith("=") and len(fields) > 1:
        fields = [first[:-1], fields[1], *fields[2:]]
    if len(fields) < 2 or not fields[0]:
        return (fields[0].lower(), [])
    return fields[0].lower(), fields[1:]


def audit_config(text: str) -> dict[str, Any]:
    """Find risky options, and report unsupported include or parse cases."""
    findings: list[dict[str, Any]] = []
    malformed_lines: list[int] = []
    include_count = 0
    directive_count = 0

    for line_number, raw in enumerate(text.splitlines(), start=1):
        try:
            parsed = split_directive(raw)
        except ValueError:
            malformed_lines.append(line_number)
            continue
        if parsed is None:
            continue
        key, values = parsed
        directive_count += 1
        if key == "include":
            include_count += 1
            continue
        if not values:
            continue

        value_set = {value.lower() for value in values}
        if key in RISKY_OPTIONS:
            risky_value, severity = RISKY_OPTIONS[key]
            if risky_value in value_set:
                findings.append({"line": line_number, "directive": key, "severity": severity})
        elif key == "userknownhostsfile" and value_set.intersection(UNSAFE_KNOWN_HOSTS):
            findings.append({
                "line": line_number,
                "directive": key,
                "severity": "high",
            })

    complete = not malformed_lines and include_count == 0
    findings.sort(key=lambda item: (item["line"], item["directive"]))
    return {
        "directive_count": directive_count,
        "finding_count": len(findings),
        "include_directive_count": include_count,
        "malformed_line_count": len(malformed_lines),
        "complete": complete,
        "ok": complete and not findings,
        "findings": findings,
        "malformed_lines": malformed_lines,
        "note": "Heuristic scan of this file only; Include files are not expanded and host-specific effective values are not calculated.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", required=True, type=Path, help="Local SSH client config file")
    parser.add_argument("--max-bytes", type=int, default=MAX_CONFIG_BYTES, help="Maximum config size (default: 2000000)")
    args = parser.parse_args()
    if not 1 <= args.max_bytes <= 20_000_000:
        parser.error("--max-bytes must be between 1 and 20000000")

    config_path = args.file.expanduser()
    if config_path.is_symlink() or not config_path.is_file():
        parser.error("--file must be a regular, non-symlink file")
    try:
        if config_path.stat().st_size > args.max_bytes:
            parser.error("input exceeds --max-bytes")
        text = config_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        parser.error(f"cannot read SSH config: {error}")

    report = {"file": str(config_path), **audit_config(text)}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
