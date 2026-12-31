#!/usr/bin/env python3
"""Compare UTF-8 CSV record widths with the header. Never print cell values.

Usage: python3 scripts/audit-csv-row-widths.py export.csv
Exit 0: uniform; 1: mismatches; 2: unreadable or invalid input.
"""
import argparse
import csv
import json
from pathlib import Path
import sys


def inspect_csv(path: Path) -> dict:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, None)
        if not header:
            raise ValueError("missing header")
        width = len(header)
        records = mismatches = 0
        examples = []
        while True:
            start = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            records += 1
            if len(row) != width:
                mismatches += 1
                if len(examples) < 20:
                    examples.append({"line": start, "fields": len(row)})
    return {"header_fields": width, "records": records,
            "mismatches": mismatches, "examples": examples}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        report = inspect_csv(args.file)
    except (OSError, ValueError, csv.Error):
        print("Expected a readable UTF-8 CSV with a nonempty header and valid quoting.",
              file=sys.stderr)
        return 2
    print(json.dumps(report))
    return int(report["mismatches"] != 0)


if __name__ == "__main__":
    sys.exit(main())
