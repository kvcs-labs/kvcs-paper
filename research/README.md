# Paper-cluster research

This directory contains reproducible local experiments for the paper profile.

## `paper_cluster_spike.py`

Builds a KVCS repository from a local manifest of papers, sections, claims, citations,
and one mechanical retraction. It reports:

- document and version counts;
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

The first run used 4 papers, 4 documents, 20 entities, 15 assertions, 5 mentions, and
5 scopes. Doctor passed, horizon 2 exposed only the first two papers, the retraction
impact set contained the derived claim, and publication export removed all 21 verbatim
quotes.
