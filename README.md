# Python Automation

Practical Python automation scripts, one useful addition per day.

## Repository rules

* Every script has a focused purpose, safe defaults, documentation, and a usage example.
* `catalog.json` is the duplicate guard. Do not add an idea, title, slug, purpose, file, or content hash already present in the catalog.
* Run `python3 tools/validate_catalog.py` before committing.
* Scripts that change files or system state must default to dry-run behavior.

## Current script

`deduplicate-downloads.py` finds duplicate files by size and SHA-256 hash. It reports changes by default and only moves duplicates when `--apply` is supplied.

```bash
python3 ./scripts/deduplicate-downloads.py ~/Downloads
python3 ./scripts/deduplicate-downloads.py ~/Downloads --apply
```

## Catalog

See [`catalog.json`](./catalog.json) for the machine-readable history of scripts, topics, dates, and SHA-256 hashes.
