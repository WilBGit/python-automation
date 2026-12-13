#!/usr/bin/env python3
"""Calculate observed availability for one service from a local incident CSV.

Example: python3 scripts/calculate-service-availability.py incidents.csv \
    --start 2026-01-01T00:00:00Z --end 2026-02-01T00:00:00Z

Use a UTF-8 CSV (up to 4 MiB) with the header start,end and one interval per
row. Use whole seconds with Z or an explicit UTC offset. Intervals include the
start but exclude the end. All incidents count as full outages; a header alone
means no downtime. This script never modifies the input. Invalid input exits 2.
"""

import argparse
import csv
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path

MAX_BYTES = 4 * 1024 * 1024
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def timestamp(text):
    if not TIMESTAMP.fullmatch(text):
        raise ValueError("expected YYYY-MM-DDTHH:MM:SS with Z or a numeric offset")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid date or time") from exc


def load_intervals(path, start, end):
    if not path.is_file():
        raise ValueError("expected a local CSV file")
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("CSV exceeds 4 MiB")
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(rows, None) != ["start", "end"]:
        raise ValueError("expected CSV header start,end")
    intervals = []
    for row in rows:
        try:
            if len(row) != 2:
                raise ValueError("expected two columns")
            left, right = map(timestamp, row)
            if left >= right:
                raise ValueError("incident end must follow start")
        except ValueError as exc:
            raise ValueError(f"CSV line {rows.line_num}: {exc}") from exc
        left, right = max(left, start), min(right, end)
        if left < right:
            intervals.append((left, right))
    return intervals


def summarize(intervals, start, end):
    outages = []
    for left, right in sorted(intervals):
        if outages and left <= outages[-1][1]:
            # Nested incidents must never shorten an existing outage.
            outages[-1] = (outages[-1][0], max(right, outages[-1][1]))
        else:
            outages.append((left, right))
    lengths = [int((right - left).total_seconds()) for left, right in outages]
    window = int((end - start).total_seconds())
    downtime = sum(lengths)
    return {
        "start_utc": start.isoformat(),
        "end_utc": end.isoformat(),
        "window_seconds": window,
        "incidents_in_window": len(intervals),
        "outage_count": len(outages),
        "longest_outage_seconds": max(lengths, default=0),
        "downtime_seconds": downtime,
        "availability_percent": round(100 * (window - downtime) / window, 9),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("csv_file", type=Path)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    args = parser.parse_args()
    try:
        start, end = timestamp(args.start), timestamp(args.end)
        if start >= end:
            raise ValueError("window end must follow start")
        intervals = load_intervals(args.csv_file, start, end)
    except (OSError, UnicodeError, csv.Error) as exc:
        parser.error(f"unable to read UTF-8 CSV ({type(exc).__name__})")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(summarize(intervals, start, end)))


if __name__ == "__main__":
    main()
