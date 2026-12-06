# Paper-cluster research

This directory contains reproducible local experiments for the paper profile.

## Paired synthesis benchmark

`paper_benchmark.py` compares the same synthesis prompt under two conditions:
abstract only, and the same abstract plus model-extracted section triples. Both arms
must anchor their paper-level predictions in the abstract. Section scoring matches
normalized triples within the selected block; paper scoring uses the same reference
triples in both arms. Reference labels and scoring aliases never enter prompts.

The local development fixture contains five papers (`2210.02534`, `2409.04499`,
`2603.18654`, `2606.15246`, `2603.17244`), three curated section excerpts each,
15 section reference claims, and 11 paper reference claims. It is neither exhaustive
nor held out. Exact quote matching confirms a source location, not semantic entailment;
unmatched predictions can include legitimate claims absent from the reference labels.
This comparison measures the marginal value of section context for abstract-grounded
synthesis, not the value of KVCS versioning or its performance against RAG.

From the repository root, validate the fixture offline before inference:

```sh
uv run --frozen python -m research.paper_benchmark \
  --manifest "$MANIFEST" --sha256 "$FROZEN_SHA256"
```

Add `--run --out "$REPORT" --reasoning-effort none` to explicitly use the configured
model. Use an output path that does not yet exist. One full run plans 25 logical calls;
transport retries can issue additional requests. Reports separate call errors, rejected
claims, and valid empty responses, and include both all-paper and complete-pair micro
metrics. The local fixture and report belong under `references/`, outside Git.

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

## LLM extraction prototype

`paper_extraction.py` asks an OpenRouter model for relation claims from one paper
section, rejects every claim whose quote is not an exact substring, builds a paper-profile
KVCS repository from the grounded claims, and compares the result with hand-authored gold
claims.

```sh
cd kvcs-paper
export KVCS_LLM_PROVIDER=openrouter
export KVCS_LLM_API_KEY_ENV=OPENROUTER_API_KEY
export KVCS_LLM_MODEL_ID=deepseek/deepseek-v4.1-flash-1017
export KVCS_LLM_MODEL_FALLBACK=deepseek/deepseek-v4.1-flash-1017
export KVCS_LLM_REASONING_EFFORT=low
export KVCS_LLM_WIRE_FORMAT=openrouter

uv run --frozen python research/paper_extraction.py \
  --manifest ../references/paper-cluster/manifest.json \
  --paper-id 2210.02534 \
  --db ../references/paper-cluster/extraction-2210.sqlite \
  --out ../references/paper-cluster/extraction-2210-report.json \
  --section-limit 2
```

### Probe result

Two sections of `2210.02534`, non-batch DeepSeek V4.1 Flash:

| Reasoning | Grounded / returned | Gold matches | Precision | Recall | F1 | Doctor |
|---|---|---|---|---|---|---|
| `none` | 4 / 4 | 1 / 3 | 0.25 | 0.33 | 0.29 | 4 commits, 0 violations |
| `low` | 2 / 2 | 1 / 3 | 0.50 | 0.33 | 0.40 | 4 commits, 0 violations |

All returned claims passed exact quote grounding and doctor. The gap is semantic: the
model extracts section-local definitions, while the gold set includes paper-level
dependency claims that are not stated in the selected section text. `low` improved
precision by returning fewer, more relevant claims; recall stayed limited by missing
paper-level synthesis.

## `paper_synthesis.py`

Synthesizes paper-level claims from an abstract plus section-level claims. Every quote
must be an exact substring of the abstract; the script builds a paper-profile repository
and scores the result against `paper_claims` in the local manifest.

```sh
uv run --frozen python -m research.paper_synthesis \
  --manifest ../references/paper-cluster/manifest.json \
  --paper-id 2210.02534 \
  --db ../references/paper-cluster/synthesis-none.sqlite \
  --out ../references/paper-cluster/synthesis-none.json \
  --reasoning-effort none
```

Current probe: `none` and `low` both return 4/4 grounded claims, match 4/4 paper-level
gold claims, and pass doctor. The section-claim input is hand-authored gold, so this
isolates the synthesis layer, not end-to-end extraction.

## `citation_closure_spike.py`

Builds a citation-only repository from a local OpenAlex export and runs incoming/outgoing
closure. It registers one document version per work and uses version-targeted `CITES`
assertions; evidence points to a local bibliographic record line, not paper body text.

```sh
uv run --frozen python research/citation_closure_spike.py \
  --graph ../references/citation-closure/openalex-graph.json \
  --db ../references/citation-closure/closure.sqlite \
  --out ../references/citation-closure/report.json
```

Current graph: 18 works, 17 citation edges, doctor 0 violations. Incoming depth 2: 6
nodes / 5 edges; outgoing depth 2: 13 nodes / 12 edges; `as_of=2025-12-31` incoming: 2
nodes / 1 edge. The export and database are local-only.

## `paper_pipeline.py`

Compound pipeline: constrained section extraction -> paper-level synthesis -> one
paper-profile repository with both layers. It scores section claims and paper claims
separately.

```sh
uv run --frozen python -m research.paper_pipeline \
  --manifest ../references/paper-cluster/manifest.json \
  --paper-id 2210.02534 \
  --db ../references/paper-cluster/pipeline-none.sqlite \
  --out ../references/paper-cluster/pipeline-none.json \
  --reasoning-effort none
```

Current probe on `2210.02534`: section claims 2 extracted / 3 gold / 1 matched
(precision 0.50, recall 0.33, F1 0.40); paper claims 4 / 4 / 4 (1.00, 1.00, 1.00);
combined repository 6 assertions, 5 commits, 0 doctor violations. `none` and `low` are
identical. Paper synthesis recovers abstract-level claims even when section extraction is
sparse; section-local recall remains the bottleneck.
