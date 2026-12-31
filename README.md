# Python Automation

Practical Python automation scripts, one useful addition per day.

## Repository rules

* Every script has a focused purpose, safe defaults, documentation, and a usage example.
* `catalog.json` is the duplicate guard. Do not add an idea, title, slug, purpose, file, or content hash already present in the catalog.
* Run `python3 tools/validate_catalog.py` before committing.
* Scripts that change files or system state must default to dry-run behavior.

## Scripts

`deduplicate-downloads.py` finds duplicate files by size and SHA-256 hash. It reports changes by default and only moves duplicates when `--apply` is supplied.

```bash
python3 ./scripts/deduplicate-downloads.py ~/Downloads
python3 ./scripts/deduplicate-downloads.py ~/Downloads --apply
```

`audit-local-git-repositories.py` reports local branch, working-tree, and upstream status without fetching or modifying repositories.

```bash
python3 ./scripts/audit-local-git-repositories.py ./repo-one ./repo-two --timeout 5
```

`find-broken-symbolic-links.py` scans a directory tree for dangling symbolic links and reports their targets without changing files.

```bash
python3 ./scripts/find-broken-symbolic-links.py ./project
```

`summarize-directory-storage.py` reports file counts and byte totals grouped by extension, plus the largest files, without following symlinks or modifying the directory.

```bash
python3 ./scripts/summarize-directory-storage.py ./project --top 20
```

`audit-environment-variables.py` checks the names of required variables against a `.env`-style template without printing any variable values.

```bash
python3 ./scripts/audit-environment-variables.py ./config/.env.example
```

`audit-file-permissions.py` reports files and directories with group or everyone write permission without changing them. It reports available mode bits and does not evaluate Windows ACLs.

```bash
python3 ./scripts/audit-file-permissions.py ./project --top 100
```

`compare-json-configurations.py` compares two JSON documents by structural path, reports added, removed, and changed types, and omits values so configuration secrets are not printed. It returns exit code 1 when differences are found.

```bash
python3 ./scripts/compare-json-configurations.py ./config.previous.json ./config.current.json
```

`audit-zip-archives.py` inspects ZIP metadata for unsafe paths, duplicate entry names, encrypted entries, excessive declared size, and high compression ratios. It never reads or extracts archive contents and returns exit code 1 when findings are present.

```bash
python3 ./scripts/audit-zip-archives.py ./incoming --max-ratio 100
```

`audit-sqlite-database-schema.py` inspects SQLite tables, views, columns, indexes, and optional row counts through a read-only connection. It never emits table values or changes the database.

```bash
python3 ./scripts/audit-sqlite-database-schema.py ./app.sqlite --include-row-counts
```

`audit-markdown-links.py` checks local Markdown targets and heading anchors without making network requests. External links are counted but not fetched.

```bash
python3 ./scripts/audit-markdown-links.py ./docs --max-files 500 --timeout 30
```

`scan-text-secrets.py` scans bounded UTF-8 text files for common secret-like patterns and reports only paths, line numbers, and detector names. It never emits matched values and never modifies files.

```bash
python3 ./scripts/scan-text-secrets.py ./project --max-files 500 --timeout 30
```

`audit-json-duplicate-keys.py` parses bounded JSON files and reports repeated object keys without emitting JSON values or modifying files. It returns exit code 1 when duplicate keys or other scan errors are found.

```bash
python3 ./scripts/audit-json-duplicate-keys.py ./config --max-files 500 --timeout 30
```

`audit-text-file-encoding.py` scans bounded text files for invalid UTF-8, non-UTF-8 encodings, binary-like content, and mixed line endings without emitting file contents or modifying files.

```bash
python3 ./scripts/audit-text-file-encoding.py ./project --max-files 500 --timeout 30
```

`calculate-service-availability.py` merges overlapping outages for one service and counts only downtime inside the reporting window. Use a CSV with header `start,end` and timestamps such as `2026-01-02T03:15:00Z`.

```bash
python3 ./scripts/calculate-service-availability.py incidents.csv --start 2026-01-01T00:00:00Z --end 2026-02-01T00:00:00Z
```

`audit-docker-base-image-pinning.py` finds Dockerfile `FROM` instructions with no tag or the mutable `latest` tag. It reads local files only, treats valid SHA-256 digests as pinned, and reports variable-based image names as unresolved.

```bash
python3 ./scripts/audit-docker-base-image-pinning.py ./project --max-files 200 --timeout 30
```

`audit-ssh-client-config.py` flags risky SSH client options such as disabled host-key checking or agent forwarding. It does not expand `Include` files or calculate host-specific effective settings, so review those cases separately.

```bash
python3 ./scripts/audit-ssh-client-config.py --file ./ssh_config
```

`audit-git-submodule-paths.py` parses a local `.gitmodules` file and reports missing or duplicate settings, unsafe paths, traversal components, and destination collisions. It does not access remotes and never emits submodule URLs.

```bash
python3 ./scripts/audit-git-submodule-paths.py --file ./.gitmodules --timeout 5
```

`find-unresolved-merge-conflicts.py` scans bounded UTF-8 text files for complete or incomplete Git conflict blocks and reports file paths and line numbers without emitting contents or changing files.

```bash
python3 ./scripts/find-unresolved-merge-conflicts.py --root ./project --max-files 5000 --timeout 30
```

`validate-semver-versions.py` checks exact SemVer 2.0.0 strings from arguments or a UTF-8 file. It reports invalid line numbers without echoing version values or modifying input.

```bash
python3 ./scripts/validate-semver-versions.py 1.2.3 2.0.0-rc.1+build.4
python3 ./scripts/validate-semver-versions.py --file=./release-versions.txt
```

`audit-gitignore-coverage.py` checks Git status for common untracked generated artifacts such as `dist`, `build`, `target`, and `node_modules` paths. It does not read file contents, access remotes, or modify the work tree.

```bash
python3 ./scripts/audit-gitignore-coverage.py ./project --timeout 10
```

`audit-python-requirements-pinning.py` reports unversioned, range-based, and direct-reference dependencies in bounded `requirements*.txt` and `constraints*.txt` files. It does not access package indexes or modify files.

```bash
python3 ./scripts/audit-python-requirements-pinning.py ./project --timeout 30
```

`audit-csv-row-widths.py`: Stream a UTF-8 CSV and locate records with too many or too few fields without printing cell contents. Python 3 reads comma-separated UTF-8, including a BOM, escaped quotes and multiline fields. Blank records count as zero fields. The first 20 mismatches include their starting line numbers. Exit codes: 0 for uniform widths, 1 for mismatches and 2 for invalid input.

```bash
python3 ./scripts/audit-csv-row-widths.py export.csv
```

## Catalog

See [`catalog.json`](./catalog.json) for the machine-readable history of scripts, topics, dates, and SHA-256 hashes.

`system-load-with-process-breakdown.py` reads system load averages and per-process working-set memory from OS statistics. It outputs top 10 processes by memory then lists remaining by CPU time as bounded JSON. No process modification occurs.

```bash
python3 ./scripts/system-load-with-process-breakdown.py
```
