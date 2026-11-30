# SPDX-License-Identifier: LicenseRef-Proprietary
"""Paper-level synthesis probe: turn section claims into grounded paper claims.

The probe isolates one question: given an abstract and a set of section-level claims, can a
model produce the paper-level contribution graph that section-local extraction misses?
Every returned claim must quote the abstract verbatim; the script builds a paper-profile
KVCS repository and compares the result with hand-authored paper-level gold claims.

The manifest is local-only and may contain short CC-BY excerpts. Never commit it.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from kvcs_core import (
    ChatResponse,
    LlmChatCallable,
    OpenAiCompatChatClient,
    parse_strict_json_object,
    sha256_hex,
)

from kvcs_paper import register
from research.paper_extraction import (
    ALLOWED_TYPES,
    EXTRACTABLE_PREDICATES,
    _build_repo,
    _known_entities,
    _load_manifest,
    _match,
    _paper_by_id,
    _triple,
)


def _paper_gold_triples(paper: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """Return hand-authored paper-level gold triples."""
    return [
        (str(claim["subject_id"]), str(claim["predicate"]), str(claim["object_ref"]))
        for claim in paper.get("paper_claims", [])
    ]


def _build_prompt(paper: Mapping[str, Any], section_claims: Sequence[Mapping[str, Any]]) -> str:
    """Build a strict paper-level synthesis prompt."""
    known_entities, _, _ = _known_entities(paper)
    known_lines = "\n".join(f"- {row['label']} ({row['entity_type']})" for row in known_entities)
    claim_lines = "\n".join(
        f"- {claim.get('subject_id') or claim.get('subject')} "
        f"--{claim['predicate']}--> {claim.get('object_ref') or claim.get('object')}"
        for claim in section_claims
    )
    predicates = ", ".join(EXTRACTABLE_PREDICATES)
    types = ", ".join(ALLOWED_TYPES)
    return f"""Synthesize a paper-level claim graph from an abstract and section-level claims.

PAPER: {paper["title"]}
KNOWN ENTITIES:
{known_lines}

SECTION-LEVEL CLAIMS:
{claim_lines or "- none"}

Return strict JSON only:
{{
  "claims": [
    {{
      "subject": "short canonical label",
      "subject_type": "one of: {types}",
      "predicate": "one of: {predicates}",
      "object": "short canonical label",
      "object_type": "one of: {types}",
      "quote": "an exact contiguous substring of ABSTRACT",
      "confidence": 0.0
    }}
  ]
}}

Rules:
1. The quote must be copied character-for-character from ABSTRACT. Do not paraphrase.
2. Use KNOWN ENTITIES labels when the abstract refers to them.
3. Return 2 to 5 claims that describe the paper's contribution, method dependencies, or
   evaluation. Do not repeat section-local definitions.
4. Do not use outside knowledge and do not infer facts not stated in ABSTRACT.
5. Prefer PROPOSES for "presents", "introduces", or "defines"; DEPENDS_ON for "builds on",
   "relies on", or "uses"; EVALUATES for measured comparisons; IMPROVES for a stated
   improvement over another system.
6. For PROPOSES, the subject must be the PAPER (use the paper title), and the object must
   be the method or system. Never reverse this direction.
7. For DEPENDS_ON, EVALUATES, and IMPROVES, the subject is the method or system, and the
   object is the dependency, benchmark, or baseline.

ABSTRACT:
\"\"\"{paper["abstract"]}\"\"\"
"""


def _extract_paper_claims(
    client: LlmChatCallable,
    *,
    paper: Mapping[str, Any],
    section_claims: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Call the model and validate quote grounding against the abstract."""
    prompt = _build_prompt(paper, section_claims)
    try:
        response: ChatResponse = client(
            [{"role": "user", "content": prompt}],
            max_tokens=4000,
            reasoning_effort=None,
        )
        parsed = parse_strict_json_object(response.content)
    except Exception as exc:
        return [], 0, str(exc)
    raw_claims = parsed.get("claims")
    if not isinstance(raw_claims, list):
        return [], 0, "response missing claims list"
    abstract = str(paper["abstract"])
    claims: list[dict[str, Any]] = []
    invalid = 0
    for raw in raw_claims:
        if not isinstance(raw, Mapping):
            invalid += 1
            continue
        subject = str(raw.get("subject") or "").strip()
        obj = str(raw.get("object") or "").strip()
        predicate = str(raw.get("predicate") or "").strip().upper()
        quote = str(raw.get("quote") or "").strip()
        if not subject or not obj or predicate not in EXTRACTABLE_PREDICATES or not quote:
            invalid += 1
            continue
        if quote not in abstract:
            invalid += 1
            continue
        subject_type = str(raw.get("subject_type") or "CONCEPT")
        object_type = str(raw.get("object_type") or "CONCEPT")
        if subject_type not in ALLOWED_TYPES:
            subject_type = "CONCEPT"
        if object_type not in ALLOWED_TYPES:
            object_type = "CONCEPT"
        claims.append(
            {
                "subject": subject,
                "subject_type": subject_type,
                "predicate": predicate,
                "object": obj,
                "object_type": object_type,
                "quote": quote,
                "confidence": float(raw.get("confidence") or 0.0),
            }
        )
    return claims, invalid, None


def run_synthesis(
    *,
    manifest_path: Path,
    paper_id: str,
    db_path: Path,
    client: LlmChatCallable | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """Synthesize, validate, build, and score paper-level claims.

    Args:
        manifest_path: Local manifest with an abstract and paper-level gold claims.
        paper_id: arXiv-style paper ID present in the manifest.
        db_path: Destination SQLite path. The caller is responsible for removing it.
        client: Optional injected chat callable for tests.
        reasoning_effort: Optional OpenRouter reasoning effort override.

    Returns:
        A JSON-serializable synthesis report.
    """
    manifest = _load_manifest(manifest_path)
    paper = _paper_by_id(manifest, paper_id)
    abstract = str(paper.get("abstract") or "").strip()
    if not abstract:
        raise ValueError(f"paper {paper_id!r} has no abstract")
    _, alias_map, type_map = _known_entities(paper)
    section_claims = list(paper.get("claims", []))
    chat = client or OpenAiCompatChatClient(reasoning_effort=reasoning_effort)
    claims, invalid, error = _extract_paper_claims(
        chat,
        paper=paper,
        section_claims=section_claims,
    )
    extracted_triples = [_triple(claim, alias_map) for claim in claims]
    gold = _paper_gold_triples(paper)
    matched = _match(gold, extracted_triples)
    precision = matched / len(extracted_triples) if extracted_triples else 0.0
    recall = matched / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    abstract_block = {
        "block_id": f"p{paper['paper_id']}:abstract",
        "title": "Abstract",
        "text": abstract,
    }
    register()
    repo_report = _build_repo(
        paper=paper,
        sections=[abstract_block],
        extracted_by_section={abstract_block["block_id"]: claims},
        alias_map=alias_map,
        type_map=type_map,
        db_path=db_path,
        content_sections=[*paper.get("sections", []), abstract_block],
    )
    return {
        "paper_id": paper_id,
        "abstract_chars": len(abstract),
        "section_context_claims": len(section_claims),
        "claims_returned": len(claims) + invalid,
        "claims_grounded": len(claims),
        "claims_invalid_or_ungrounded": invalid,
        "grounding_rate": len(claims) / (len(claims) + invalid) if claims or invalid else 0.0,
        "gold_paper_claims": len(gold),
        "matched_claims": matched,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "model_error": error,
        "repo": repo_report,
        "claims": [
            {
                "subject": claim["subject"],
                "predicate": claim["predicate"],
                "object": claim["object"],
                "confidence": claim["confidence"],
                "quote_sha256": sha256_hex(str(claim["quote"])),
            }
            for claim in claims
        ],
    }


def main(argv: list[str] | None = None) -> int:
    """Run the paper-level synthesis probe from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--paper-id", required=True, type=str)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--reasoning-effort", choices=["none", "low"], default=None)
    args = parser.parse_args(argv)
    if args.db.exists():
        args.db.unlink()
    report = run_synthesis(
        manifest_path=args.manifest,
        paper_id=args.paper_id,
        db_path=args.db,
        reasoning_effort=args.reasoning_effort,
    )
    text = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
