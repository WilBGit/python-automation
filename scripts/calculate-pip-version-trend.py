#!/usr/bin/env python3
"""Calculate pip version trends across a bounded set of Python projects.

Example: python3 scripts/calculate-pip-version-trend.py --directory ./python-projects \
    --max-files 100 --project-Files requirements.txt

Use a local directory with project directories (or file names containing 'requirements.txt').\nEach project's requirements files are read non-recursively, bounded by --max-files and\n--timeout. This script never modifies any files or contacts package indexes.\nIt reports per-project latest pip versions observed and version range coverage in days.
Invalid input exits 2.
"""

import argparse
import json
from pathlib import Path
import re
import shutil

MAX_BYTES = 10 * 1024 * 1024
MAX_FILES = 200

def timestamp(text):
    """Parse ISO timestamp string to datetime."""
    if not text or len(text) > 12:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except Exception:
        return None

def extract_pip_version(text):
    """Extract latest version from pip show command output."""
    VERSION_RE = re.compile(r'Version (\d+(\.\d+)*(?:\+[a-z0-9.]*)?|\S+)')
    match = VERSION_RE.search(text)
    if not match:
        return None
    v_str = match.group(1)
    try:
        parts = v_str.split('.')
        version_parts = []
        for p in parts[:3]:
            try:
                version_parts.append(int(p))
            except ValueError:
                break
        return '.'.join(str(x) for x in version_parts if x) or '0.0'
    except Exception:
        return v_str

def load_requirements_file(path):
    """Extract latest pip versions from requirements files."""
    contents = path.read_text(MAX_BYTES + 1, errors='ignore')
    versions = []
    for section in contents.split('\n\n'):
        lines = section.split('\n')
        if not lines or not lines[0].strip():
            continue
        try:
            version = extract_pip_version(lines[0])
            if version:
                versions.append(version)
        except Exception:
            continue
    return versions

def parse_version(v):
    """Parse version string to comparable tuple."""
    parts = v.split('.')
    return tuple(int(x) or 0 for x in parts[:3])

if __name__ == '__main__':
    import sys
    
    args = argparse.Namespace()
    if len(sys.argv) > 1:
        args.directory = sys.argv[1]
    else:
        args.directory = './python-projects'
    
    max_files = max(int(sys.argv[-1]) if len(sys.argv) > 1 else MAX_FILES, MAX_FILES)
