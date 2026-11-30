# kvcs-paper

Paper domain profile for KVCS.

The kernel lives in `../kvcs`. This repository owns the paper ontology, document and
authority policy, arXiv ingestion, and paper-specific corpus adapters. The dependency
direction is one-way: `kvcs-paper -> kvcs-core`.

## Status

Skeleton. The kernel-level paper profile test lives in
`kvcs/tests/test_paper_profile_e2e.py`. This repository will hold the production profile,
authority rules, and paper-specific normalization.

## Layout

```text
src/kvcs_paper/   # paper ontology, document policy, ingestion adapters
tests/            # profile and ingestion tests
tools/            # local arXiv fetch tooling
```

## Quick start

```sh
direnv allow   # or: nix develop
uv sync
just check
```

`.envrc` selects OpenRouter `deepseek/deepseek-v4.1-flash-1017` with reasoning `none`.
The `:batch` variant is not callable on `/chat/completions`; the client falls back to the
base model when it is configured. Keep `OPENROUTER_API_KEY` in the shell or in a
gitignored `.envrc.local`.

Fetch a paper locally (PEP 723; `uv` supplies `pypdf`):

```sh
uv run tools/arxiv_fetch.py 2210.02534 --out /srv/work/programming/kvcs-workspace/references/papers/2210.02534/fixture.json
```

Do not commit paper PDFs or extracted full text. See
`/srv/work/programming/kvcs-workspace/references/README.md`.

## License

License decision pending. All rights reserved until a decision record changes that status.
