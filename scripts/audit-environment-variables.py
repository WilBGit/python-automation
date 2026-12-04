#!/usr/bin/env python3
"""Check environment variable names against a .env-style template."""
from __future__ import annotations

import argparse
import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

VARIABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def parse_template(path: Path) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return required names, invalid lines, and duplicate names without reading values."""
    required: list[str] = []
    invalid_lines: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    seen: set[str] = set()

    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            invalid_lines.append({"line": line_number, "reason": "missing '='"})
            continue

        name = line.split("=", 1)[0].strip()
        if VARIABLE_NAME.fullmatch(name) is None:
            invalid_lines.append({"line": line_number, "reason": "invalid variable name"})
            continue
        if name in seen:
            duplicates.append({"line": line_number, "name": name})
        else:
            seen.add(name)
            required.append(name)

    return sorted(required), invalid_lines, duplicates


def audit_environment(
    required_names: list[str],
    environment: Mapping[str, str],
    show_unexpected: bool,
) -> dict[str, Any]:
    """Report presence by name only; never include environment values."""
    missing = sorted(name for name in required_names if name not in environment)
    empty = sorted(name for name in required_names if name in environment and environment[name] == "")
    unexpected = sorted(set(environment) - set(required_names)) if show_unexpected else []
    return {
        "required_count": len(required_names),
        "present_count": len(required_names) - len(missing),
        "missing": missing,
        "empty": empty,
        "unexpected": unexpected,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path, help=".env-style template containing NAME= entries")
    parser.add_argument(
        "--show-unexpected",
        action="store_true",
        help="List environment variable names not present in the template; values are never shown",
    )
    args = parser.parse_args()

    template = args.template.expanduser().resolve()
    if not template.is_file():
        parser.error(f"template does not exist: {template}")

    try:
        required, invalid_lines, duplicates = parse_template(template)
    except OSError as error:
        parser.error(f"could not read template: {error}")

    result: dict[str, Any] = {
        "template": str(template),
        **audit_environment(required, os.environ, args.show_unexpected),
        "invalid_template_lines": invalid_lines,
        "duplicate_template_names": duplicates,
    }
    result["ok"] = not any(
        (
            result["missing"],
            result["empty"],
            result["invalid_template_lines"],
            result["duplicate_template_names"],
        )
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
