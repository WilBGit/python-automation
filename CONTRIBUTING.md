# Contributing

## Duplicate prevention

Before adding a script, read `catalog.json` and compare the proposed title, slug, purpose, tags, and behavior with every existing entry. A renamed copy of an existing idea is still a duplicate. Prefer a new workflow, input source, output, or operational problem.

Each entry must include a stable id, a unique slug, the relative script path, the creation date, a short purpose, tags, and the exact SHA-256 hash of the script file.

## Safety

Use dry-run behavior by default. Do not include credentials, tokens, private URLs, destructive commands without an explicit opt-in, or hardcoded personal paths.
