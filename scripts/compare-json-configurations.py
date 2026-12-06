#!/usr/bin/env python3
"""Compare two JSON documents and report structural differences without values."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


class DuplicateKeyError(ValueError):
    """Raised when a JSON object contains the same key more than once."""


def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build an object while rejecting ambiguous duplicate keys."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_non_standard_number(value: str) -> None:
    """Reject NaN and infinities so comparisons use standard JSON only."""
    raise ValueError(f"non-standard JSON number: {value}")


def read_json(path: Path, max_bytes: int) -> Any:
    """Read one bounded UTF-8 JSON document without changing it."""
    if not path.is_file():
        raise ValueError(f"JSON file does not exist: {path}")
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ValueError(f"could not read {path}: {error}") from error
    if len(raw) > max_bytes:
        raise ValueError(f"JSON file exceeds --max-bytes ({max_bytes}): {path}")
    try:
        text = raw.decode("utf-8")
        return json.loads(
            text,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_non_standard_number,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, DuplicateKeyError, ValueError, RecursionError) as error:
        raise ValueError(f"invalid JSON in {path}: {error}") from error


def json_type(value: Any) -> str:
    """Return a stable JSON type name without returning the value itself."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def child_path(path: str, token: str | int) -> str:
    """Return a JSON Pointer path with escaped object keys."""
    escaped = str(token).replace("~", "~0").replace("/", "~1")
    return f"{path}/{escaped}" if path else f"/{escaped}"


class DifferenceCollector:
    """Count every difference while retaining only a bounded result list."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.difference_count = 0
        self.differences: list[dict[str, Any]] = []
        self.truncated = False

    def add(self, difference: dict[str, Any]) -> None:
        self.difference_count += 1
        if len(self.differences) < self.limit:
            self.differences.append(difference)
        else:
            self.truncated = True


def compare_values(before: Any, after: Any, path: str, collector: DifferenceCollector) -> None:
    """Compare JSON values in deterministic key and array-index order."""
    before_type = json_type(before)
    after_type = json_type(after)
    if before_type != after_type:
        collector.add(
            {
                "path": path or "$",
                "kind": "changed",
                "before_type": before_type,
                "after_type": after_type,
            }
        )
        return

    if isinstance(before, dict) and isinstance(after, dict):
        all_keys = sorted(set(before) | set(after))
        for key in all_keys:
            key_path = child_path(path, key)
            if key not in before:
                collector.add(
                    {
                        "path": key_path,
                        "kind": "added",
                        "before_type": None,
                        "after_type": json_type(after[key]),
                    }
                )
            elif key not in after:
                collector.add(
                    {
                        "path": key_path,
                        "kind": "removed",
                        "before_type": json_type(before[key]),
                        "after_type": None,
                    }
                )
            else:
                compare_values(before[key], after[key], key_path, collector)
        return

    if isinstance(before, list) and isinstance(after, list):
        for index in range(max(len(before), len(after))):
            index_path = child_path(path, index)
            if index >= len(before):
                collector.add(
                    {
                        "path": index_path,
                        "kind": "added",
                        "before_type": None,
                        "after_type": json_type(after[index]),
                    }
                )
            elif index >= len(after):
                collector.add(
                    {
                        "path": index_path,
                        "kind": "removed",
                        "before_type": json_type(before[index]),
                        "after_type": None,
                    }
                )
            else:
                compare_values(before[index], after[index], index_path, collector)
        return

    if before != after:
        collector.add(
            {
                "path": path or "$",
                "kind": "changed",
                "before_type": before_type,
                "after_type": after_type,
            }
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="JSON document representing the earlier configuration")
    parser.add_argument("after", type=Path, help="JSON document representing the later configuration")
    parser.add_argument(
        "--max-differences",
        type=int,
        default=100,
        help="Maximum difference records to retain while counting all differences (default: 100)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=10_000_000,
        help="Maximum size of each JSON document in bytes (default: 10000000)",
    )
    args = parser.parse_args()
    if args.max_differences < 1:
        parser.error("--max-differences must be at least 1")
    if args.max_bytes < 1:
        parser.error("--max-bytes must be at least 1")

    before_path = args.before.expanduser().resolve()
    after_path = args.after.expanduser().resolve()
    try:
        before = read_json(before_path, args.max_bytes)
        after = read_json(after_path, args.max_bytes)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2

    collector = DifferenceCollector(args.max_differences)
    compare_values(before, after, "", collector)
    result = {
        "before": str(before_path),
        "after": str(after_path),
        "max_bytes": args.max_bytes,
        "max_differences": args.max_differences,
        "difference_count": collector.difference_count,
        "returned_difference_count": len(collector.differences),
        "truncated": collector.truncated,
        "identical": collector.difference_count == 0,
        "values": "omitted",
        "differences": collector.differences,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if collector.difference_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
