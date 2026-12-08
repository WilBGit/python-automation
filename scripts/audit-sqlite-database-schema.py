#!/usr/bin/env python3
"""Audit SQLite schema metadata without reading or changing table values."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote


def positive_int(value: str) -> int:
    """Parse a positive integer argument."""
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def quote_identifier(identifier: str) -> str:
    """Quote a SQLite identifier without interpolating executable SQL."""
    return '"' + identifier.replace('"', '""') + '"'


def read_columns(connection: sqlite3.Connection, object_name: str) -> list[dict[str, Any]]:
    """Return public column metadata without default expressions or values."""
    rows = connection.execute(
        f"PRAGMA table_info({quote_identifier(object_name)})"
    ).fetchall()
    return [
        {
            "cid": int(row[0]),
            "name": str(row[1]),
            "type": str(row[2] or ""),
            "not_null": bool(row[3]),
            "primary_key_position": int(row[5]),
        }
        for row in rows
    ]


def read_indexes(connection: sqlite3.Connection, table_name: str) -> list[dict[str, Any]]:
    """Return index names and indexed column names without index expressions."""
    index_rows = connection.execute(
        f"PRAGMA index_list({quote_identifier(table_name)})"
    ).fetchall()
    indexes: list[dict[str, Any]] = []
    for row in index_rows:
        index_name = str(row[1])
        column_rows = connection.execute(
            f"PRAGMA index_info({quote_identifier(index_name)})"
        ).fetchall()
        indexes.append(
            {
                "name": index_name,
                "unique": bool(row[2]),
                "origin": str(row[3]) if len(row) > 3 else None,
                "partial": bool(row[4]) if len(row) > 4 else False,
                "columns": [str(column[2]) for column in column_rows if column[2] is not None],
            }
        )
    indexes.sort(key=lambda item: item["name"])
    return indexes


def audit_database(path: Path, timeout: int, include_row_counts: bool) -> dict[str, Any]:
    """Inspect a SQLite database through a read-only connection."""
    if not path.is_file():
        raise ValueError(f"database does not exist: {path}")

    deadline = time.monotonic() + timeout
    uri = f"file:{quote(str(path), safe='/\\:')}?mode=ro"
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=timeout)

        def stop_on_timeout() -> int:
            return 1 if time.monotonic() > deadline else 0

        connection.set_progress_handler(stop_on_timeout, 1_000)
        connection.execute("PRAGMA query_only = ON")
        object_rows = connection.execute(
            """
            SELECT type, name, tbl_name, rootpage
            FROM sqlite_master
            WHERE name NOT LIKE 'sqlite_%'
            ORDER BY type, name
            """
        ).fetchall()

        objects: list[dict[str, Any]] = []
        table_names: list[str] = []
        for object_type, name, table_name, rootpage in object_rows:
            object_name = str(name)
            row: dict[str, Any] = {
                "type": str(object_type),
                "name": object_name,
                "table_name": str(table_name) if table_name is not None else None,
                "root_page": int(rootpage) if rootpage is not None else None,
            }
            if str(object_type) in {"table", "view"}:
                row["columns"] = read_columns(connection, object_name)
            if str(object_type) == "table":
                table_names.append(object_name)
                row["indexes"] = read_indexes(connection, object_name)
            objects.append(row)

        row_counts: dict[str, int] = {}
        if include_row_counts:
            for table_name in table_names:
                result = connection.execute(
                    f"SELECT COUNT(*) FROM {quote_identifier(table_name)}"
                ).fetchone()
                row_counts[table_name] = int(result[0]) if result is not None else 0

        payload: dict[str, Any] = {
            "database": str(path),
            "timeout_seconds": timeout,
            "read_only": True,
            "include_row_counts": include_row_counts,
            "object_count": len(objects),
            "table_count": len(table_names),
            "objects": objects,
            "values": "table and column values are not emitted",
        }
        if include_row_counts:
            payload["row_counts"] = row_counts
        return payload
    finally:
        if connection is not None:
            connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="SQLite database file to inspect")
    parser.add_argument(
        "--timeout",
        type=positive_int,
        default=10,
        choices=range(1, 301),
        help="Maximum seconds for the read-only inspection (default: 10)",
    )
    parser.add_argument(
        "--include-row-counts",
        action="store_true",
        help="Read table row counts; values are never emitted",
    )
    args = parser.parse_args()
    database = args.database.expanduser().resolve()

    try:
        result = audit_database(database, args.timeout, args.include_row_counts)
    except (OSError, sqlite3.DatabaseError, ValueError) as error:
        print(json.dumps({"database": str(database), "read_only": True, "error": str(error)}, indent=2, sort_keys=True))
        return 2

    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())