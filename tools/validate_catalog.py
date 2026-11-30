#!/usr/bin/env python3
"""Validate catalog uniqueness, script paths, and SHA-256 hashes."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "catalog.json"
REQUIRED = {"id", "slug", "title", "purpose", "script", "created_at", "tags", "sha256"}


def normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def main() -> int:
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"catalog read failed: {exc}", file=sys.stderr)
        return 1
    entries = data.get("entries")
    if not isinstance(entries, list):
        print("catalog entries must be a list", file=sys.stderr)
        return 1

    seen: dict[str, str] = {}
    errors: list[str] = []
    for index, entry in enumerate(entries):
        missing = REQUIRED - set(entry)
        if missing:
            errors.append(f"entry {index}: missing {sorted(missing)}")
            continue
        for field in ("id", "slug", "script", "sha256"):
            key = f"{field}:{entry[field]}"
            if key in seen:
                errors.append(f"duplicate {field} {entry[field]!r} in entries {seen[key]} and {index}")
            seen[key] = str(index)
        for field in ("title", "purpose"):
            key = f"normalized_{field}:{normalize(entry[field])}"
            if key in seen:
                errors.append(f"duplicate normalized {field} in entries {seen[key]} and {index}: {entry[field]!r}")
            seen[key] = str(index)
        script_path = ROOT / entry["script"]
        if not script_path.is_file():
            errors.append(f"entry {index}: script does not exist: {entry['script']}")
            continue
        digest = hashlib.sha256(script_path.read_bytes()).hexdigest()
        if digest != entry["sha256"]:
            errors.append(f"entry {index}: SHA-256 mismatch for {entry['script']}")

    if errors:
        print("catalog invalid:", file=sys.stderr)
        print("\n".join(f"  {error}" for error in errors), file=sys.stderr)
        return 1
    print(f"catalog valid: {len(entries)} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
