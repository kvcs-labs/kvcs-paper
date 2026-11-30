# SPDX-License-Identifier: LicenseRef-Proprietary
"""Constrained LLM extraction for one paper section, grounded in exact quotes.

The script is an evaluation prototype, not a production extractor. It asks an
OpenAI-compatible model for a small set of relation claims, rejects every claim whose
quote is not an exact substring of the section, builds a paper-profile KVCS repository
from the grounded claims, and compares the result with hand-authored gold claims.

The manifest is local-only and may contain short CC-BY excerpts. Never commit it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from kvcs_core import (
    ChatResponse,
    CommitStage,
    GraphOp,
    KvcsRepository,
    LlmChatCallable,
    OpenAiCompatChatClient,
    OpKind,
    parse_strict_json_object,
    project_state,
    run_doctor,
    sha256_hex,
)

from kvcs_paper import PAPER_PROFILE, register

EXTRACTABLE_PREDICATES = (
    "PROPOSES",
    "DEPENDS_ON",
    "PROVES",
    "EVALUATES",
    "IMPROVES",
    "IDENTIFIES_GAP_IN",
    "CONTRADICTS",
)
ALLOWED_TYPES = tuple(sorted(PAPER_PROFILE.ontology.entity_types))


def _normalize_label(value: str) -> str:
    """Normalize a human label for comparison."""
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _slug(value: str) -> str:
    """Build a stable entity ID slug from a label."""
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:64] or "entity"


def _load_manifest(path: Path) -> dict[str, Any]:
    """Load and validate the local paper manifest."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("papers"):
        raise ValueError("manifest requires papers")
    return data


def _paper_by_id(manifest: Mapping[str, Any], paper_id: str) -> Mapping[str, Any]:
    """Return one paper entry or fail closed."""
    for paper in manifest["papers"]:
        if str(paper["paper_id"]) == paper_id:
            return paper
    raise ValueError(f"paper not found in manifest: {paper_id}")


def _known_entities(
    paper: Mapping[str, Any],
) -> tuple[list[dict[str, str]], dict[str, str], dict[str, str]]:
    """Build known-entity display rows, an alias map, and a type map."""
    aliases = paper.get("aliases", {})
    rows: list[dict[str, str]] = []
    alias_map: dict[str, str] = {}
    type_map: dict[str, str] = {}
    for entity in paper.get("entities", []):
        entity_id = str(entity["entity_id"])
        entity_type = str(entity["entity_type"])
        labels = aliases.get(entity_id) or [entity_id.split(":")[-1].replace("-", " ")]
        label = str(labels[0])
        rows.append({"label": label, "entity_id": entity_id, "entity_type": entity_type})
        type_map[entity_id] = entity_type
        for alias in labels:
            alias_map[_normalize_label(str(alias))] = entity_id
    paper_entity = next(
        (
            str(entity["entity_id"])
            for entity in paper.get("entities", [])
            if str(entity.get("entity_type")) == "PAPER"
        ),
        f"paper:{paper['paper_id']}",
    )
    alias_map[_normalize_label(str(paper["title"]))] = paper_entity
    type_map[paper_entity] = "PAPER"
    rows.append(
        {
            "label": str(paper["title"]),
            "entity_id": paper_entity,
            "entity_type": "PAPER",
        }
    )
    return rows, alias_map, type_map


def _build_prompt(
    paper: Mapping[str, Any],
    section: Mapping[str, Any],
    known_entities: Sequence[Mapping[str, str]],
) -> str:
    """Build a strict JSON extraction prompt for one section."""
    known_lines = "\n".join(f"- {row['label']} ({row['entity_type']})" for row in known_entities)
    predicates = ", ".join(EXTRACTABLE_PREDICATES)
    types = ", ".join(ALLOWED_TYPES)
    return f"""Extract a small, grounded relation graph from one research-paper section.

PAPER: {paper["title"]}
SECTION: {section["title"]}
KNOWN ENTITIES:
{known_lines}

Return strict JSON only, with this shape:
{{
  "claims": [
    {{
      "subject": "short canonical label",
      "subject_type": "one of: {types}",
      "predicate": "one of: {predicates}",
      "object": "short canonical label",
      "object_type": "one of: {types}",
      "quote": "an exact contiguous substring of TEXT",
      "confidence": 0.0
    }}
  ]
}}

Rules:
1. The quote must be copied character-for-character from TEXT. Do not paraphrase it.
2. Use KNOWN ENTITIES labels when the text refers to them.
3. Do not use outside knowledge and do not infer facts not stated in TEXT.
4. Emit at most one claim per sentence.
5. Prefer DEPENDS_ON for "uses", "builds on", "relies on", or "is based on";
   PROPOSES for "presents", "introduces", or "defines";
   EVALUATES for measured comparisons; PROVES for theorems.
6. Do not emit CITES unless a document version is explicitly known.
7. If TEXT describes a method, system, or paper named in KNOWN ENTITIES, use that
   known entity as the subject of dependency or proposal claims. Do not turn a defined
   term into the subject unless it is itself a known entity.
8. A sentence of the form "X is ..." is a definition, not a PROPOSES claim about X.
   Emit it only when it states a relation to another known entity.
9. Direction matters: the subject is the entity that depends on, proposes, evaluates,
   or proves the object. Never reverse a dependency.
10. If no grounded relation is present, return {{"claims": []}}.

TEXT:
\"\"\"{section["text"]}\"\"\"
"""


def _extract_claims(
    client: LlmChatCallable,
    *,
    paper: Mapping[str, Any],
    section: Mapping[str, Any],
    known_entities: Sequence[Mapping[str, str]],
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Call the model for one section and validate its JSON envelope."""
    prompt = _build_prompt(paper, section, known_entities)
    try:
        response: ChatResponse = client(
            [{"role": "user", "content": prompt}],
            max_tokens=1800,
            reasoning_effort=None,
        )
        parsed = parse_strict_json_object(response.content)
    except Exception as exc:  # report model/parse failure per section
        return [], 0, str(exc)
    raw_claims = parsed.get("claims")
    if not isinstance(raw_claims, list):
        return [], 0, "response missing claims list"
    claims: list[dict[str, Any]] = []
    invalid = 0
    section_text = str(section["text"])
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
        if quote not in section_text:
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


def _entity_for_label(
    label: str,
    entity_type: str,
    *,
    alias_map: Mapping[str, str],
    type_map: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Resolve a label to a known entity ID or a deterministic local entity ID."""
    entity_id = alias_map.get(_normalize_label(label))
    if entity_id:
        mapped_type = (type_map or {}).get(entity_id, entity_type)
        return entity_id, mapped_type
    return f"ent:{_slug(label)}", entity_type


def _triple(claim: Mapping[str, Any], alias_map: Mapping[str, str]) -> tuple[str, str, str]:
    """Normalize an extracted claim to a comparable subject/predicate/object triple."""
    subject_id, _ = _entity_for_label(
        str(claim["subject"]), str(claim["subject_type"]), alias_map=alias_map
    )
    object_id, _ = _entity_for_label(
        str(claim["object"]), str(claim["object_type"]), alias_map=alias_map
    )
    return subject_id, str(claim["predicate"]), object_id


def _gold_triples(paper: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """Return gold claim triples for one paper."""
    return [
        (str(claim["subject_id"]), str(claim["predicate"]), str(claim["object_ref"]))
        for claim in paper.get("claims", [])
    ]


def _match(gold: Sequence[tuple[str, str, str]], extracted: Sequence[tuple[str, str, str]]) -> int:
    """Count exact triple matches without reusing a gold claim."""
    remaining = list(gold)
    matched = 0
    for triple in extracted:
        if triple in remaining:
            remaining.remove(triple)
            matched += 1
    return matched


def _build_repo(
    *,
    paper: Mapping[str, Any],
    sections: Sequence[Mapping[str, Any]],
    extracted_by_section: Mapping[str, Sequence[Mapping[str, Any]]],
    alias_map: Mapping[str, str],
    type_map: Mapping[str, str],
    db_path: Path,
    content_sections: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a paper-profile repository from grounded claims and audit it."""
    register()
    doc_id = str(paper["doc_id"])
    content_source = content_sections if content_sections is not None else sections
    content_sha = sha256_hex("".join(str(section["text"]) for section in content_source))
    block_texts = {str(section["block_id"]): str(section["text"]) for section in sections}
    seen_entities: set[str] = set()
    with KvcsRepository.init(
        db_path,
        work_id=f"extract-{paper['paper_id']}",
        edition_key=doc_id,
        profile=PAPER_PROFILE,
    ) as repo:
        start_ops: list[GraphOp] = [
            GraphOp(
                op_kind=OpKind.REGISTER_DOCUMENT,
                scope_id="scope:main",
                target_id=doc_id,
                payload={
                    "doc_id": doc_id,
                    "version": str(paper["version"]),
                    "authority": str(paper.get("authority", "preprint")),
                    "effective_from": paper.get("published"),
                    "content_sha256": content_sha,
                    "metadata": {
                        "paper_id": str(paper["paper_id"]),
                        "title": str(paper["title"]),
                        "license": str(paper.get("license", "")),
                    },
                },
            )
        ]
        paper_entity = f"paper:{paper['paper_id']}"
        if paper_entity not in seen_entities:
            start_ops.append(
                GraphOp(
                    op_kind=OpKind.ADD_ENTITY,
                    scope_id="scope:main",
                    target_id=paper_entity,
                    payload={"entity_id": paper_entity, "entity_type": "PAPER"},
                )
            )
            seen_entities.add(paper_entity)
        staged_start = repo.stage_ops(start_ops)
        if not staged_start.ok:
            raise ValueError(f"document registration rejected: {staged_start.rejections}")
        repo.commit(
            message=f"register {paper['paper_id']}",
            reveal_ordinal=1,
            stage=CommitStage.HUMAN_CURATE,
        )

        ordinal = 2
        for section in sections:
            block_id = str(section["block_id"])
            scope_id = f"scope:extract:{paper['paper_id']}:{block_id}"
            ops: list[GraphOp] = [
                GraphOp(
                    op_kind=OpKind.OPEN_SCOPE,
                    scope_id=scope_id,
                    target_id=scope_id,
                    payload={
                        "scope_kind": "section",
                        "parent_scope_id": "scope:main",
                        "title": str(section["title"]),
                    },
                )
            ]
            for claim in extracted_by_section.get(block_id, []):
                subject_id, subject_type = _entity_for_label(
                    str(claim["subject"]),
                    str(claim["subject_type"]),
                    alias_map=alias_map,
                    type_map=type_map,
                )
                object_id, object_type = _entity_for_label(
                    str(claim["object"]),
                    str(claim["object_type"]),
                    alias_map=alias_map,
                    type_map=type_map,
                )
                for entity_id, entity_type in (
                    (subject_id, subject_type),
                    (object_id, object_type),
                ):
                    if entity_id in seen_entities:
                        continue
                    ops.append(
                        GraphOp(
                            op_kind=OpKind.ADD_ENTITY,
                            scope_id=scope_id,
                            target_id=entity_id,
                            payload={"entity_id": entity_id, "entity_type": entity_type},
                        )
                    )
                    seen_entities.add(entity_id)
                quote = str(claim["quote"])
                start = str(section["text"]).find(quote)
                assertion_id = f"ast:{sha256_hex(f'{block_id}:{quote}')[:16]}"
                ops.append(
                    GraphOp(
                        op_kind=OpKind.ADD_ASSERTION,
                        scope_id=scope_id,
                        target_id=assertion_id,
                        payload={
                            "assertion_id": assertion_id,
                            "subject_id": subject_id,
                            "predicate": str(claim["predicate"]),
                            "object_ref": object_id,
                            "epistemic_status": "CLAIMED",
                        },
                        evidence={
                            "doc_id": doc_id,
                            "block_id": block_id,
                            "char_start": start,
                            "char_end": start + len(quote),
                            "quote_sha256": sha256_hex(quote),
                            "quote": quote,
                        },
                    )
                )
            repo.stage_ops(ops)
            repo.commit(
                message=f"extract {block_id}",
                reveal_ordinal=ordinal,
                stage=CommitStage.STAGE2,
                primary_scope_id=scope_id,
            )
            ordinal += 1

        state = project_state(repo)
        doctor = run_doctor(repo, block_texts=block_texts)
        return {
            "documents": len(state.documents),
            "entities": len(state.entities),
            "assertions": len(state.assertions),
            "doctor": doctor.to_dict(),
        }


def run_extraction(
    *,
    manifest_path: Path,
    paper_id: str,
    db_path: Path,
    client: LlmChatCallable | None = None,
    section_limit: int | None = None,
) -> dict[str, Any]:
    """Extract, validate, build, and score one paper.

    Args:
        manifest_path: Local manifest with paper sections and gold claims.
        paper_id: arXiv-style paper ID present in the manifest.
        db_path: Destination SQLite path. The caller is responsible for removing it.
        client: Optional injected chat callable for tests.
        section_limit: Optional cap on the number of sections to process.

    Returns:
        A JSON-serializable extraction report.
    """
    manifest = _load_manifest(manifest_path)
    paper = _paper_by_id(manifest, paper_id)
    sections = list(paper.get("sections", []))
    if section_limit is not None:
        sections = sections[:section_limit]
    known_entities, alias_map, type_map = _known_entities(paper)
    chat = client or OpenAiCompatChatClient()
    extracted_by_section: dict[str, list[dict[str, Any]]] = {}
    section_errors: list[dict[str, str]] = []
    invalid_claims = 0
    for section in sections:
        claims, invalid, error = _extract_claims(
            chat,
            paper=paper,
            section=section,
            known_entities=known_entities,
        )
        invalid_claims += invalid
        if error:
            section_errors.append({"block_id": str(section["block_id"]), "error": error})
        extracted_by_section[str(section["block_id"])] = claims

    grounded = [claim for claims in extracted_by_section.values() for claim in claims]
    extracted_triples = [_triple(claim, alias_map) for claim in grounded]
    gold = _gold_triples(paper)
    matched = _match(gold, extracted_triples)
    precision = matched / len(extracted_triples) if extracted_triples else 0.0
    recall = matched / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    repo_report = _build_repo(
        paper=paper,
        sections=sections,
        extracted_by_section=extracted_by_section,
        alias_map=alias_map,
        type_map=type_map,
        db_path=db_path,
    )
    return {
        "paper_id": paper_id,
        "sections_processed": len(sections),
        "claims_returned": len(grounded) + invalid_claims,
        "claims_grounded": len(grounded),
        "claims_invalid_or_ungrounded": invalid_claims,
        "grounding_rate": len(grounded) / (len(grounded) + invalid_claims)
        if grounded or invalid_claims
        else 0.0,
        "gold_claims": len(gold),
        "matched_claims": matched,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "section_errors": section_errors,
        "repo": repo_report,
        "claims": [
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
    }


def main(argv: list[str] | None = None) -> int:
    """Run the extraction prototype from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--paper-id", required=True, type=str)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--section-limit", type=int, default=None)
    args = parser.parse_args(argv)
    if args.db.exists():
        args.db.unlink()
    report = run_extraction(
        manifest_path=args.manifest,
        paper_id=args.paper_id,
        db_path=args.db,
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
