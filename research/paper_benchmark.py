# SPDX-License-Identifier: Apache-2.0
"""Run a paired, gold-blind paper synthesis benchmark on frozen local inputs."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from kvcs_core import ChatResponse, LlmChatCallable, OpenAiCompatChatClient, sha256_hex

from research.paper_extraction import EXTRACTABLE_PREDICATES, _extract_claims, _normalize_label
from research.paper_synthesis import _extract_paper_claims

ARMS = ("abstract_only", "abstract_plus_sections")


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected a nonempty string in benchmark manifest")
    return value


def _triple(row: Mapping[str, Any], aliases: Mapping[str, str]) -> tuple[str, str, str]:
    def entity(field: str) -> str:
        label = _normalize_label(_text(row.get(field)))
        if not label:
            raise ValueError("claim label has no comparable characters")
        return aliases.get(label, label)

    predicate = _text(row.get("predicate"))
    if predicate not in EXTRACTABLE_PREDICATES:
        raise ValueError("predicate is outside the benchmark vocabulary")
    return entity("subject"), predicate, entity("object")


def load_fixture(path: Path, expected_sha256: str) -> dict[str, Any]:
    """Verify the complete fixture digest and validate its evidence and labels.

    Args:
        path: Local manifest containing inputs and reference annotations.
        expected_sha256: SHA-256 recorded before inference.

    Returns:
        The validated fixture.
    """
    raw = path.read_bytes()
    if sha256_hex(raw) != expected_sha256:
        raise ValueError("manifest SHA-256 mismatch")
    fixture = json.loads(raw)
    papers = fixture["papers"]
    if not isinstance(papers, list) or not papers:
        raise ValueError("manifest requires at least one paper")
    seen: set[str] = set()
    for paper in papers:
        paper_id = _text(paper.get("paper_id"))
        if paper_id in seen:
            raise ValueError("duplicate paper ID")
        seen.add(paper_id)
        _text(paper.get("title"))
        _text(paper.get("version"))
        abstract = _text(paper.get("abstract"))
        sections = paper["sections"]
        if not isinstance(sections, list) or not sections:
            raise ValueError("paper requires selected sections")
        blocks: dict[str, str] = {}
        for section in sections:
            block_id = _text(section.get("block_id"))
            if block_id in blocks:
                raise ValueError("duplicate section block ID")
            _text(section.get("title"))
            blocks[block_id] = _text(section.get("text"))
        aliases = paper.get("scoring_aliases", {})
        if any(
            _normalize_label(key) != key
            or not key
            or not _normalize_label(value)
            or _normalize_label(value) != value
            for key, value in aliases.items()
        ):
            raise ValueError("scoring aliases must use normalized, nonempty labels")
        for field in ("section_gold", "paper_gold"):
            gold = paper[field]
            if not isinstance(gold, list) or not gold:
                raise ValueError("both gold layers require reference claims")
            keys: set[tuple[str, ...]] = set()
            for claim in gold:
                triple = _triple(claim, aliases)
                block_id = _text(claim.get("block_id")) if field == "section_gold" else ""
                text = blocks.get(block_id, "") if block_id else abstract
                if _text(claim.get("quote")) not in text:
                    raise ValueError("gold quote does not occur in its assigned block")
                key = (block_id, *triple)
                if key in keys:
                    raise ValueError("duplicate normalized gold claim")
                keys.add(key)
    return fixture


def _score(gold: list[tuple[str, ...]], predicted: list[tuple[str, ...]]) -> Counter[str]:
    return Counter(
        gold=len(gold), extracted=len(predicted), matched=len(set(gold) & set(predicted))
    )


def _metrics(counts: Counter[str]) -> dict[str, int | float]:
    matched = counts["matched"]
    return {
        **{
            key: counts[key]
            for key in ("gold", "extracted", "matched", "invalid", "errors", "empty")
        },
        "precision": matched / counts["extracted"] if counts["extracted"] else 0.0,
        "recall": matched / counts["gold"] if counts["gold"] else 0.0,
        "f1": 2 * matched / (counts["gold"] + counts["extracted"])
        if counts["gold"] + counts["extracted"]
        else 0.0,
    }


def _predict(
    rows: Sequence[Mapping[str, Any]], aliases: Mapping[str, str]
) -> list[tuple[str, ...]]:
    predictions = []
    for row in rows:
        try:
            predictions.append(_triple(row, aliases))
        except ValueError:
            # An unscorable label is still a false positive, not an abstention.
            predictions.append(("", "", ""))
    return predictions


def run_benchmark(
    fixture: Mapping[str, Any], client: LlmChatCallable, *, reasoning_effort: str
) -> dict[str, Any]:
    """Score selected sections and paired paper arms without prompting on gold.

    Args:
        fixture: Validated local input and reference annotations.
        client: Chat callable shared across arms.
        reasoning_effort: Reasoning setting shared across calls.

    Returns:
        Per-paper and micro results without excerpts, quotes, or raw errors.
    """
    totals: dict[str, Counter[str]] = {name: Counter() for name in ("section", *ARMS)}
    paired: dict[str, Counter[str]] = {name: Counter() for name in ARMS}
    records = []
    models: set[str] = set()
    attempted = 0
    completed = 0
    tokens = Counter[str]()

    def chat(
        messages: Sequence[Mapping[str, str]],
        *,
        max_tokens: int,
        reasoning_effort: str | None = None,
    ) -> ChatResponse:
        nonlocal attempted, completed
        attempted += 1
        response = client(
            messages, max_tokens=max_tokens, reasoning_effort=reasoning_effort or effort
        )
        completed += 1
        if response.model_id:
            models.add(response.model_id)
        tokens.update(prompt=response.prompt_tokens, completion=response.completion_tokens)
        return response

    effort = reasoning_effort
    for index, paper in enumerate(fixture["papers"]):
        # The model sees source fields only. Aliases are strictly a scoring aid.
        model_paper = {key: paper[key] for key in ("paper_id", "title", "abstract")}
        aliases = paper.get("scoring_aliases", {})
        per_paper: dict[str, Counter[str]] = {}
        context = []
        section_counts: Counter[str] = Counter()
        failed_blocks = []
        for section in paper["sections"]:
            block = {key: section[key] for key in ("block_id", "title", "text")}
            block_id = block["block_id"]
            try:
                claims, invalid, error = _extract_claims(
                    chat, paper=model_paper, section=block, known_entities=[]
                )
            except TypeError, ValueError:
                claims, invalid, error = [], 0, "invalid response fields"
            gold = [
                _triple(gold, aliases)
                for gold in paper["section_gold"]
                if gold["block_id"] == block_id
            ]
            section_counts.update(_score(gold, _predict(claims, aliases)))
            section_counts.update(
                invalid=invalid,
                errors=int(error is not None),
                empty=int(not claims and not invalid and error is None),
            )
            if error is not None:
                failed_blocks.append(block_id)
            context.extend(
                {key: claim[key] for key in ("subject", "predicate", "object")} for claim in claims
            )
        per_paper["section"] = section_counts
        paper_gold = [_triple(row, aliases) for row in paper["paper_gold"]]
        order = ARMS if index % 2 == 0 else ARMS[::-1]
        for arm in order:
            try:
                claims, invalid, error = _extract_paper_claims(
                    chat,
                    paper=model_paper,
                    section_claims=context if arm == "abstract_plus_sections" else [],
                )
            except TypeError, ValueError:
                claims, invalid, error = [], 0, "invalid response fields"
            counts = _score(paper_gold, _predict(claims, aliases))
            counts.update(
                invalid=invalid,
                errors=int(error is not None),
                empty=int(not claims and not invalid and error is None),
            )
            per_paper[arm] = counts
        for name, counts in per_paper.items():
            totals[name].update(counts)
        complete_pair = not any(counts["errors"] for counts in per_paper.values())
        if complete_pair:
            for arm in ARMS:
                paired[arm].update(per_paper[arm])
        records.append(
            {
                "paper_id": paper["paper_id"],
                "version": paper["version"],
                "section_count": len(paper["sections"]),
                "failed_blocks": failed_blocks,
                "complete_pair": complete_pair,
                **{name: _metrics(counts) for name, counts in per_paper.items()},
            }
        )
    return {
        "papers": records,
        "micro": {name: _metrics(counts) for name, counts in totals.items()},
        "complete_pairs": sum(record["complete_pair"] for record in records),
        "paired_micro": {name: _metrics(counts) for name, counts in paired.items()},
        "reasoning_effort": effort,
        "models": sorted(models),
        "chat_calls_attempted": attempted,
        "chat_responses_received": completed,
        "returned_usage_tokens": dict(tokens),
    }


def main(argv: list[str] | None = None) -> int:
    """Validate frozen data or explicitly run model inference."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--reasoning-effort", choices=("none", "low"), default="none")
    parser.add_argument("--run", action="store_true", help="Opt in to live model API requests.")
    args = parser.parse_args(argv)
    fixture = load_fixture(args.manifest, args.sha256)
    papers = fixture["papers"]
    section_count = sum(len(paper["sections"]) for paper in papers)
    if not args.run:
        print(
            json.dumps(
                {
                    "papers": len(papers),
                    "sections": section_count,
                    "planned_chat_calls": section_count + 2 * len(papers),
                }
            )
        )
        return 0
    if args.out is None or args.out.exists():
        parser.error("--run requires a new --out path")
    with args.out.open("x", encoding="utf-8") as output:
        report = run_benchmark(
            fixture,
            OpenAiCompatChatClient(reasoning_effort=args.reasoning_effort),
            reasoning_effort=args.reasoning_effort,
        )
        report["manifest_sha256"] = args.sha256
        json.dump(report, output, indent=2)
        output.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
