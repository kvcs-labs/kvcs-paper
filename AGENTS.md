# kvcs-paper agent guide

## Scope

- This repository is the paper domain profile for KVCS.
- It depends on `kvcs-core` at a pinned revision or registry release.
- It must not modify or import product code from Mixu.
- Workspace rules in `../AGENTS.md` apply.

## Non-negotiables

1. No paper PDFs, full text, extracted fixtures, or user data in Git.
2. Local references live in `/srv/work/programming/kvcs-workspace/references/`.
3. Every committed artifact reduces a source to metadata, spans, and hashes.
4. License and provenance are recorded before a derived artifact is published.
5. arXiv ingestion is a local tool, not a runtime dependency of the kernel.
6. English only for code, comments, docstrings, and documentation.
7. Python docstrings use Google style.

## Engineering rules

- Python 3.14, `uv`, `ruff`, `pytest`, `just`, `markdownlint-cli2`.
- `just check` is the only gate; `uv run --frozen` is mandatory.
- A new dependency requires `THIRD-PARTY.md` in the same change.

## CarryCtx

- `cd` here before `carryctx` or Git.
- Task prefix `KVP`.
- No commit, push, or release without authorization.

## Review checklist

1. Does the change keep paper text out of Git?
2. Is the license and provenance recorded?
3. Is the kernel dependency one-way?
4. Is authority/version behavior explicit rather than inferred from file order?
