# kvcs-paper

**Domain profile for evolving scientific papers, versioned citations, and retractions.**

Core Kernel: [`kvcs`](https://github.com/kvcs-labs/kvcs) · Portal: [kvcs.xuepoo.xyz](https://kvcs.xuepoo.xyz)

<p align="center">
  <img src="https://cdn.xuepoo.xyz/kvcs/01-kvcs-architecture.svg" alt="KVCS architecture with external domain profiles" width="100%">
</p>

`kvcs-paper` layers a scientific ontology (`PAPER`, `CLAIM`, `DATASET`, `METHOD`, `METRIC`, `RESULT`), publication authority policies (`published > accepted > preprint > draft`), versioned citation targets, and compound extraction pipelines strictly on top of [`kvcs`](https://github.com/kvcs-labs/kvcs) without leaking domain concepts into the kernel.

## Layout & Quick Start

```text
src/kvcs_paper/   # paper ontology, authority policy, ingestion adapters
research/         # extraction, synthesis, and citation-closure pipelines
tests/            # synthetic profile and closure tests
tools/            # local metadata and arXiv fetch utilities
```

```sh
uv sync
just check
```

Keep raw paper PDFs and full extracted text in local gitignored workspace storage; only synthetic fixtures, metadata, span coordinates, and hashes belong in Git.

## License

Intended open-source release under **Apache-2.0** (see `0001-scope-and-license.md` in `kvcs-docs`).
