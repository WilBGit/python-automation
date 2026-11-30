#!/usr/bin/env python3
"""Find duplicate files by size and SHA-256, with a safe move-to-review option."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import defaultdict
from pathlib import Path


def file_hash(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='Directory to scan')
    parser.add_argument('--min-size', type=int, default=1, help='Ignore files smaller than this many bytes')
    parser.add_argument('--apply', action='store_true', help='Move duplicate copies into .duplicates instead of previewing')
    args = parser.parse_args()

    root = args.root.expanduser().resolve()
    if not root.is_dir():
        parser.error(f'not a directory: {root}')

    by_size: dict[int, list[Path]] = defaultdict(list)
    for path in root.rglob('*'):
        if path.is_file() and not path.is_symlink() and '.duplicates' not in path.parts:
            size = path.stat().st_size
            if size >= args.min_size:
                by_size[size].append(path)

    by_hash: dict[str, list[Path]] = defaultdict(list)
    for candidates in by_size.values():
        if len(candidates) < 2:
            continue
        for path in candidates:
            by_hash[file_hash(path)].append(path)

    duplicate_groups = []
    moved = []
    review_dir = root / '.duplicates'
    for digest, paths in sorted(by_hash.items()):
        if len(paths) < 2:
            continue
        ordered = sorted(paths, key=lambda path: (path.stat().st_mtime_ns, str(path)))
        keep = ordered[0]
        duplicates = ordered[1:]
        group = {'sha256': digest, 'keep': str(keep), 'duplicates': [str(path) for path in duplicates]}
        duplicate_groups.append(group)
        if args.apply:
            for path in duplicates:
                destination = review_dir / path.relative_to(root)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(destination))
                moved.append({'source': str(path), 'destination': str(destination)})

    result = {
        'root': str(root),
        'dry_run': not args.apply,
        'duplicate_groups': duplicate_groups,
        'duplicate_file_count': sum(len(group['duplicates']) for group in duplicate_groups),
        'moved': moved,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
