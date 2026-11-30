# Paper-cluster research

This directory contains reproducible local experiments for the paper profile.

## `paper_cluster_spike.py`

Builds a KVCS repository from a local manifest of papers, sections, claims, citations,
and one mechanical retraction. It reports:

- document and version counts;
- authority and valid-time document selection;
- version-targeted citation projection;
- document retraction, tombstone, and explicit supersession;
- claim-level effective intervals;
- incoming/outgoing citation closure;
- horizon-bounded projections;
- a TMS impact set for the retracted citation;
- doctor status;
- publication-export quote stripping.

### Local data rule

The manifest may contain short excerpts from CC-BY papers, but it is **local-only** and
must never be committed. The committed script reads it from `references/paper-cluster/`.
The repository stores only hashes, offsets, and structured claims; publication export
strips the quotes.

### Run

```sh
uv run --frozen python research/paper_cluster_spike.py \
  --manifest ../references/paper-cluster/manifest.json \
  --db ../references/paper-cluster/paper-cluster.sqlite \
  --out ../references/paper-cluster/report.json \
  --reset
```

### Current cluster

| arXiv        | Topic                                           | Role                               |
| ------------ | ----------------------------------------------- | ---------------------------------- |
| `2210.02534` | RDF change histories and time-traversal queries | temporal query taxonomy            |
| `2409.04499` | ConVer-G concurrent KG versioning               | snapshot/versioning gap            |
| `2603.18654` | QuaQue condensed algebra and SQL                | query engine and storage trade-off |
| `2606.15246` | Provenance-enhanced statements and DEC          | epistemic worlds and provenance    |

The current run uses 4 papers, 4 documents, 20 entities, 15 assertions, 5 mentions, and
5 scopes across 9 commits. `2210.02534` has three version records and `2409.04499` has two
(v1 preprint and a synthetic v2 published record used only to test authority, valid time,
and supersession). The citation from `2603.18654` targets
`docver:arxiv:2409.04499v1@v1`, so the older version remains addressable after v2 is
selected.

The lifecycle stage explicitly supersedes `2409` v1 with v2 at `2026-01-01`, and retracts
the synthetic `2210` v1 record with a tombstone. The citation assertion has
`effective_from=2026-03-19`, and every paper claim inherits its paper's publication date as
its claim-level effective interval.

Doctor passed with 9 commits and 9 horizons. Horizon 2 exposed only the first two papers;
the retraction impact set contained the derived claim; publication export removed all 21
verbatim quotes. `as_of=2024-01-01` shows 1 document and 3 assertions,
`as_of=2025-06-01` shows 2 documents and 7 assertions, and `as_of=2026-07-01` shows all 4
documents and 15 assertions.

Citation closure: the current-state incoming closure from `2409` v1 is empty because the
citation assertion is mechanically retracted; the pre-correction and
`include_retracted_assertions=True` closures both return `2603` v1. The audit outgoing
closure from `2603` v1 returns `2409` v1.

The synthetic v2 and the retracted v1 are not bibliographic claims. They exist only to
exercise lifecycle, authority, and valid-time code paths.
