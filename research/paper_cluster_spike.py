# SPDX-License-Identifier: LicenseRef-Proprietary
"""Build and query a local paper-cluster KVCS repository.

The script reads a local manifest (never committed) that contains paper metadata, short
CC-BY excerpts, and claim definitions. It builds a KVCS repository with the paper
profile, applies a mechanical retraction, and reports horizon, TMS, doctor, and
publication-export results.

Usage:
    uv run python research/paper_cluster_spike.py \
        --manifest ../references/paper-cluster/manifest.json \
        --db ../references/paper-cluster/paper-cluster.sqlite \
        --out ../references/paper-cluster/report.json --reset
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from kvcs_core import (
    CommitStage,
    GraphOp,
    JustificationRef,
    JustificationRelation,
    KvcsRepository,
    OpKind,
    PremiseKind,
    citation_closure,
    compute_tms_impact_set,
    export_state,
    project_state,
    run_doctor,
    sha256_hex,
)

from kvcs_paper import PAPER_PROFILE, register


def _load_manifest(path: Path) -> dict[str, Any]:
    """Load and validate the local paper-cluster manifest."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("cluster_id") or not data.get("papers"):
        raise ValueError("manifest requires cluster_id and papers")
    return data


def _build_span(
    *,
    block_text: str,
    doc_id: str,
    block_id: str,
    quote: str,
) -> dict[str, Any]:
    """Locate *quote* inside *block_text* and return a generic source span."""
    start = block_text.find(quote)
    if start < 0:
        raise ValueError(f"quote not found in block {block_id!r}: {quote[:80]!r}")
    return {
        "doc_id": doc_id,
        "block_id": block_id,
        "char_start": start,
        "char_end": start + len(quote),
        "quote_sha256": sha256_hex(quote),
        "quote": quote,
    }


def _mention_id(span: dict[str, Any]) -> str:
    """Derive the profile-specific mention ID for a span."""
    parsed = PAPER_PROFILE.parse_span(span, default_doc_id=span["doc_id"])
    return PAPER_PROFILE.mention_id(parsed, default_doc_id=span["doc_id"])


def _assertion_op(
    claim: dict[str, Any],
    *,
    scope_id: str,
    span: dict[str, Any],
) -> GraphOp:
    """Build an ADD_ASSERTION operation from a manifest claim."""
    premise_refs = tuple(
        JustificationRef(
            premise_kind=PremiseKind(ref["premise_kind"]),
            premise_id=str(ref["premise_id"]),
            relation=JustificationRelation(ref.get("relation", "depends_on")),
        )
        for ref in claim.get("premise_refs", [])
    )
    payload: dict[str, Any] = {
        "assertion_id": str(claim["assertion_id"]),
        "subject_id": str(claim["subject_id"]),
        "predicate": str(claim["predicate"]),
        "object_ref": str(claim["object_ref"]),
        "epistemic_status": str(claim["epistemic_status"]),
    }
    if claim.get("object_version") is not None:
        payload["object_version"] = str(claim["object_version"])
    if claim.get("subject_version") is not None:
        payload["subject_version"] = str(claim["subject_version"])
    for date_field in ("effective_from", "effective_to"):
        if claim.get(date_field) is not None:
            payload[date_field] = str(claim[date_field])
    return GraphOp(
        op_kind=OpKind.ADD_ASSERTION,
        scope_id=scope_id,
        target_id=str(claim["assertion_id"]),
        payload=payload,
        evidence=span,
        premise_refs=premise_refs,
    )


def _document_hash(paper: dict[str, Any]) -> str:
    """Hash the local section texts to pin the registered document content."""
    return sha256_hex("".join(section["text"] for section in paper["sections"]))


def _paper_ops(paper: dict[str, Any]) -> tuple[list[GraphOp], dict[str, str]]:
    """Build all operations for one paper and return its block-text mapping."""
    doc_id = str(paper["doc_id"])
    paper_id = str(paper["paper_id"])
    scope_id = f"scope:paper:{paper_id}"
    block_texts = {str(section["block_id"]): str(section["text"]) for section in paper["sections"]}
    ops: list[GraphOp] = []

    versions = paper.get("versions") or [
        {"version": paper["version"], "authority": paper.get("authority", "preprint")}
    ]
    for version in versions:
        metadata = {
            "paper_id": paper_id,
            "title": str(paper["title"]),
            "year": int(paper["year"]),
            "license": str(paper["license"]),
        }
        metadata.update(version.get("metadata", {}))
        ops.append(
            GraphOp(
                op_kind=OpKind.REGISTER_DOCUMENT,
                scope_id="scope:main",
                target_id=doc_id,
                payload={
                    "doc_id": doc_id,
                    "version": str(version["version"]),
                    "authority": str(version.get("authority", "preprint")),
                    "effective_from": version.get("effective_from"),
                    "effective_to": version.get("effective_to"),
                    "content_sha256": _document_hash(paper),
                    "metadata": metadata,
                },
            )
        )

    ops.append(
        GraphOp(
            op_kind=OpKind.OPEN_SCOPE,
            scope_id=scope_id,
            target_id=scope_id,
            payload={
                "scope_kind": "section",
                "parent_scope_id": "scope:main",
                "title": str(paper["title"]),
            },
        )
    )

    for entity in paper["entities"]:
        ops.append(
            GraphOp(
                op_kind=OpKind.ADD_ENTITY,
                scope_id=scope_id,
                target_id=str(entity["entity_id"]),
                payload={
                    "entity_id": str(entity["entity_id"]),
                    "entity_type": str(entity["entity_type"]),
                },
            )
        )

    for mention in paper["mentions"]:
        span = _build_span(
            block_text=block_texts[str(mention["block_id"])],
            doc_id=doc_id,
            block_id=str(mention["block_id"]),
            quote=str(mention["surface"]),
        )
        mid = _mention_id(span)
        ops.append(
            GraphOp(
                op_kind=OpKind.ADD_MENTION,
                scope_id=scope_id,
                target_id=mid,
                payload={
                    "mention_id": mid,
                    "source_span": span,
                    "surface": str(mention["surface"]),
                    "mention_kind": str(mention["mention_kind"]),
                    "entity_id": None,
                },
            )
        )
        ops.append(
            GraphOp(
                op_kind=OpKind.BIND_MENTION,
                scope_id=scope_id,
                target_id=mid,
                payload={
                    "mention_id": mid,
                    "entity_id": str(mention["entity_id"]),
                    "binding_status": "active",
                },
            )
        )

    for claim in paper["claims"]:
        claim_with_dates = dict(claim)
        claim_with_dates.setdefault("effective_from", paper.get("published"))
        span = _build_span(
            block_text=block_texts[str(claim["block_id"])],
            doc_id=doc_id,
            block_id=str(claim["block_id"]),
            quote=str(claim["quote"]),
        )
        ops.append(_assertion_op(claim_with_dates, scope_id=scope_id, span=span))
    return ops, block_texts


def _commit(repo: KvcsRepository, ops: list[GraphOp], *, ordinal: int, message: str) -> None:
    """Stage and commit a list of operations, failing loudly on rejection."""
    result = repo.stage_ops(ops)
    if not result.ok:
        raise ValueError(f"staging rejected at ordinal {ordinal}: {result.rejections}")
    repo.commit(
        message=message,
        reveal_ordinal=ordinal,
        stage=CommitStage.HUMAN_CURATE,
        primary_scope_id="scope:main",
    )


def _count_quotes(node: Any) -> int:
    """Count verbatim ``quote`` fields in a nested JSON structure."""
    if isinstance(node, dict):
        return sum(
            (1 if key == "quote" else 0) + _count_quotes(value) for key, value in node.items()
        )
    if isinstance(node, list):
        return sum(_count_quotes(value) for value in node)
    return 0


def run(*, manifest_path: Path, db_path: Path, reset: bool = False) -> dict[str, Any]:
    """Build the cluster repository and return a JSON-serializable report."""
    register()
    manifest = _load_manifest(manifest_path)
    if db_path.exists():
        if not reset:
            raise FileExistsError(f"{db_path} already exists; pass --reset to rebuild")
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(db_path) + suffix)
            if candidate.exists():
                candidate.unlink()

    all_block_texts: dict[str, str] = {}
    with KvcsRepository.init(
        db_path,
        work_id=str(manifest["cluster_id"]),
        edition_key=str(manifest["cluster_id"]),
        profile=PAPER_PROFILE,
    ) as repo:
        for ordinal, paper in enumerate(manifest["papers"], start=1):
            ops, block_texts = _paper_ops(paper)
            all_block_texts.update(block_texts)
            _commit(
                repo,
                ops,
                ordinal=ordinal,
                message=f"register {paper['paper_id']} and its grounded claims",
            )

        cross_ops: list[GraphOp] = []
        for claim in manifest.get("cross_claims", []):
            span = _build_span(
                block_text=all_block_texts[str(claim["block_id"])],
                doc_id=str(claim["doc_id"]),
                block_id=str(claim["block_id"]),
                quote=str(claim["quote"]),
            )
            cross_ops.append(_assertion_op(claim, scope_id=str(claim["scope_id"]), span=span))
        _commit(repo, cross_ops, ordinal=5, message="link cross-paper citations and dependencies")

        correction = manifest["correction"]
        correction_span = _build_span(
            block_text=all_block_texts[str(correction["block_id"])],
            doc_id=str(correction["doc_id"]),
            block_id=str(correction["block_id"]),
            quote=str(correction["quote"]),
        )
        _commit(
            repo,
            [
                GraphOp(
                    op_kind=OpKind.TRANSITION_ASSERTION,
                    scope_id="scope:paper:2603.18654",
                    target_id=str(correction["assertion_id"]),
                    payload={
                        "assertion_id": str(correction["assertion_id"]),
                        "to_status": str(correction["to_status"]),
                        "reason": str(correction["reason"]),
                    },
                    evidence=correction_span,
                )
            ],
            ordinal=6,
            message="apply mechanical retraction for TMS impact test",
        )

        for lifecycle in manifest.get("lifecycle", []):
            lifecycle_op = str(lifecycle["op"])
            if lifecycle_op == "SUPERSEDE_DOCUMENT":
                payload: dict[str, Any] = {
                    "doc_id": str(lifecycle["doc_id"]),
                    "from_version": str(lifecycle["from_version"]),
                    "to_version": str(lifecycle["to_version"]),
                    "reason": str(lifecycle["reason"]),
                }
                if lifecycle.get("effective_from") is not None:
                    payload["effective_from"] = str(lifecycle["effective_from"])
                op_kind = OpKind.SUPERSEDE_DOCUMENT
            elif lifecycle_op == "RETRACT_DOCUMENT":
                payload = {
                    "doc_id": str(lifecycle["doc_id"]),
                    "version": str(lifecycle["version"]),
                    "reason": str(lifecycle["reason"]),
                    "content_removed": bool(lifecycle.get("content_removed", False)),
                }
                op_kind = OpKind.RETRACT_DOCUMENT
            else:
                raise ValueError(f"unknown lifecycle op: {lifecycle_op}")
            _commit(
                repo,
                [
                    GraphOp(
                        op_kind=op_kind,
                        scope_id="scope:main",
                        target_id=str(lifecycle["doc_id"]),
                        payload=payload,
                    )
                ],
                ordinal=int(lifecycle["ordinal"]),
                message=f"apply lifecycle {lifecycle_op} to {lifecycle['doc_id']}",
            )

        full = project_state(repo)
        horizon_2 = project_state(repo, max_reveal_ordinal=2)
        horizon_4 = project_state(repo, max_reveal_ordinal=4)
        as_of_2024 = project_state(repo, as_of="2024-01-01")
        as_of_2025 = project_state(repo, as_of="2025-06-01")
        as_of_2026 = project_state(repo, as_of="2026-07-01")
        closures: dict[str, Any] = {}
        for query in manifest.get("citation_queries", []):
            closure = citation_closure(
                repo,
                seed=str(query["seed"]),
                direction=str(query.get("direction", "incoming")),
                max_depth=int(query.get("max_depth", 2)),
                as_of=query.get("as_of"),
                max_reveal_ordinal=query.get("max_reveal_ordinal"),
                include_retracted=bool(query.get("include_retracted", False)),
                include_retracted_assertions=bool(query.get("include_retracted_assertions", False)),
            )
            closures[str(query["name"])] = {
                "seed": closure["seed"],
                "direction": closure["direction"],
                "nodes": [node["version_key"] for node in closure["nodes"]],
                "edges": len(closure["edges"]),
                "truncated": closure["truncated"],
                "seed_retracted": closure["seed_retracted"],
            }
        impact = compute_tms_impact_set(
            repo,
            premise_kind="assertion",
            premise_id=str(correction["assertion_id"]),
        )
        doctor = run_doctor(repo, block_texts=all_block_texts)
        publication = export_state(repo, publication=True)
        local = export_state(repo, publication=False)
        report = {
            "cluster_id": manifest["cluster_id"],
            "papers": len(manifest["papers"]),
            "documents": len(full.documents),
            "document_versions": {
                doc_id: len(versions) for doc_id, versions in full.document_versions.items()
            },
            "entities": len(full.entities),
            "assertions": len(full.assertions),
            "mentions": len(full.mentions),
            "scopes": len(full.scopes),
            "horizon_2": {
                "documents": sorted(horizon_2.documents),
                "assertions": len(horizon_2.assertions),
            },
            "horizon_4": {
                "documents": sorted(horizon_4.documents),
                "assertions": len(horizon_4.assertions),
            },
            "full_state_hash": full.state_hash(),
            "document_selection": {
                doc_id: record.get("version_key")
                for doc_id, record in sorted(full.documents.items())
            },
            "document_retractions": sorted(full.document_retractions),
            "document_supersessions": len(full.document_supersessions),
            "assertions_with_effective_interval": sum(
                1
                for assertion in full.assertions.values()
                if assertion.get("effective_from") or assertion.get("effective_to")
            ),
            "as_of_2024": {
                "documents": {
                    doc_id: record.get("version_key")
                    for doc_id, record in sorted(as_of_2024.documents.items())
                },
                "assertions": len(as_of_2024.assertions),
                "state_hash": as_of_2024.state_hash(),
            },
            "as_of_2025": {
                "documents": {
                    doc_id: record.get("version_key")
                    for doc_id, record in sorted(as_of_2025.documents.items())
                },
                "assertions": len(as_of_2025.assertions),
                "state_hash": as_of_2025.state_hash(),
            },
            "as_of_2026": {
                "documents": {
                    doc_id: record.get("version_key")
                    for doc_id, record in sorted(as_of_2026.documents.items())
                },
                "assertions": len(as_of_2026.assertions),
                "state_hash": as_of_2026.state_hash(),
            },
            "citation_closures": closures,
            "versioned_citations": sum(
                1
                for assertion in full.assertions.values()
                if assertion.get("object_version_key") or assertion.get("subject_version_key")
            ),
            "tms_impact": {
                "impacted_ops": len(impact["impacted_op_ids"]),
                "affected_assertions": sorted(impact["affected_assertion_ids"]),
                "affected_entities": sorted(impact["affected_entity_ids"]),
                "edges": len(impact["edges"]),
            },
            "doctor": doctor.to_dict(),
            "publication": {
                "quotes": _count_quotes(publication),
                "state_hash": publication["state_hash"],
            },
            "local_export": {"quotes": _count_quotes(local)},
        }

    with KvcsRepository.open(db_path) as reopened:
        report["reopened_profile"] = reopened.profile.profile_id
        report["reopened_profile_version"] = reopened.profile.profile_version
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the paper-cluster spike from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args(argv)
    report = run(manifest_path=args.manifest, db_path=args.db, reset=args.reset)
    text = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
