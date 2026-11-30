# SPDX-License-Identifier: LicenseRef-Proprietary
"""Compound paper pipeline: section extraction -> paper-level synthesis -> audit.

This is the first end-to-end probe that does not feed hand-authored section claims into
synthesis. It runs constrained section extraction, passes the grounded section claims to
the paper-level synthesis prompt, builds one paper-profile repository containing both
layers, and scores each stage separately.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from kvcs_core import LlmChatCallable, OpenAiCompatChatClient, sha256_hex

from kvcs_paper import register
from research.paper_extraction import (
    _build_repo,
    _extract_claims,
    _known_entities,
    _load_manifest,
    _match,
    _paper_by_id,
    _triple,
)
from research.paper_synthesis import _extract_paper_claims, _paper_gold_triples


def _score(
    gold: Sequence[tuple[str, str, str]],
    extracted: Sequence[tuple[str, str, str]],
) -> dict[str, Any]:
    """Compute exact-match precision, recall, and F1."""
    matched = _match(gold, extracted)
    precision = matched / len(extracted) if extracted else 0.0
    recall = matched / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "gold": len(gold),
        "extracted": len(extracted),
        "matched": matched,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def run_pipeline(
    *,
    manifest_path: Path,
    paper_id: str,
    db_path: Path,
    client: LlmChatCallable | None = None,
    reasoning_effort: str | None = None,
    section_limit: int | None = None,
) -> dict[str, Any]:
    """Run section extraction, paper synthesis, and combined audit.

    Args:
        manifest_path: Local manifest with sections, abstract, and both gold layers.
        paper_id: arXiv-style paper ID present in the manifest.
        db_path: Destination SQLite path. The caller is responsible for removing it.
        client: Optional injected chat callable for tests.
        reasoning_effort: Optional OpenRouter reasoning effort override.
        section_limit: Optional cap on the number of sections to process.

    Returns:
        A JSON-serializable report with section and paper-level scores.
    """
    manifest = _load_manifest(manifest_path)
    paper = _paper_by_id(manifest, paper_id)
    sections = list(paper.get("sections", []))
    if section_limit is not None:
        sections = sections[:section_limit]
    abstract = str(paper.get("abstract") or "").strip()
    if not abstract:
        raise ValueError(f"paper {paper_id!r} has no abstract")
    known_entities, alias_map, type_map = _known_entities(paper)
    chat = client or OpenAiCompatChatClient(reasoning_effort=reasoning_effort)

    extracted_by_section: dict[str, list[dict[str, Any]]] = {}
    section_errors: list[dict[str, str]] = []
    section_invalid = 0
    for section in sections:
        claims, invalid, error = _extract_claims(
            chat,
            paper=paper,
            section=section,
            known_entities=known_entities,
        )
        section_invalid += invalid
        if error:
            section_errors.append({"block_id": str(section["block_id"]), "error": error})
        extracted_by_section[str(section["block_id"])] = claims

    section_grounded = [claim for claims in extracted_by_section.values() for claim in claims]
    section_triples = [_triple(claim, alias_map) for claim in section_grounded]
    section_gold = [
        (str(claim["subject_id"]), str(claim["predicate"]), str(claim["object_ref"]))
        for claim in paper.get("claims", [])
    ]
    section_score = _score(section_gold, section_triples)
    section_score["invalid_or_ungrounded"] = section_invalid

    section_context = [
        {
            "subject_id": claim["subject"],
            "predicate": claim["predicate"],
            "object_ref": claim["object"],
        }
        for claim in section_grounded
    ]
    paper_claims, paper_invalid, paper_error = _extract_paper_claims(
        chat,
        paper=paper,
        section_claims=section_context,
    )
    paper_triples = [_triple(claim, alias_map) for claim in paper_claims]
    paper_score = _score(_paper_gold_triples(paper), paper_triples)
    paper_score["invalid_or_ungrounded"] = paper_invalid

    abstract_block = {
        "block_id": f"p{paper['paper_id']}:abstract",
        "title": "Abstract",
        "text": abstract,
    }
    combined_sections = [*sections, abstract_block]
    combined_by_section = {
        **extracted_by_section,
        abstract_block["block_id"]: paper_claims,
    }
    register()
    repo_report = _build_repo(
        paper=paper,
        sections=combined_sections,
        extracted_by_section=combined_by_section,
        alias_map=alias_map,
        type_map=type_map,
        db_path=db_path,
        content_sections=combined_sections,
    )
    return {
        "paper_id": paper_id,
        "sections_processed": len(sections),
        "section": section_score,
        "paper": paper_score,
        "section_errors": section_errors,
        "paper_error": paper_error,
        "repo": repo_report,
        "section_claims": [
            {
                "section": block_id,
                "subject": claim["subject"],
                "predicate": claim["predicate"],
                "object": claim["object"],
                "confidence": claim["confidence"],
                "quote_sha256": sha256_hex(str(claim["quote"])),
            }
            for block_id, claims in extracted_by_section.items()
            for claim in claims
        ],
        "paper_claims": [
            {
                "subject": claim["subject"],
                "predicate": claim["predicate"],
                "object": claim["object"],
                "confidence": claim["confidence"],
                "quote_sha256": sha256_hex(str(claim["quote"])),
            }
            for claim in paper_claims
        ],
    }


def main(argv: list[str] | None = None) -> int:
    """Run the compound paper pipeline from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--paper-id", required=True, type=str)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--reasoning-effort", choices=["none", "low"], default=None)
    parser.add_argument("--section-limit", type=int, default=None)
    args = parser.parse_args(argv)
    if args.db.exists():
        args.db.unlink()
    report = run_pipeline(
        manifest_path=args.manifest,
        paper_id=args.paper_id,
        db_path=args.db,
        reasoning_effort=args.reasoning_effort,
        section_limit=args.section_limit,
    )
    text = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
