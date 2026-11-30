# SPDX-License-Identifier: LicenseRef-Proprietary
"""Build a citation-closure repository from a local OpenAlex graph export.

The graph export is produced outside the repository (OpenAlex API, local-only) and has
the shape::

    {
      "seed": {id, title, year, doi, arxiv, authors},
      "references": [...],
      "citations": [...]
    }

The script registers one document version per work, adds version-targeted ``CITES``
assertions, and runs incoming/outgoing closure and the doctor. Evidence spans point to a
local bibliographic record block, not to paper body text.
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
    KvcsRepository,
    OpKind,
    citation_closure,
    project_state,
    run_doctor,
    sha256_hex,
)

from kvcs_paper import register


def _load_graph(path: Path) -> dict[str, Any]:
    """Load and validate a local OpenAlex graph export."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("seed") or not data.get("references"):
        raise ValueError("graph requires seed and references")
    return data


def _work_id(work: dict[str, Any]) -> str:
    """Return the stable OpenAlex work ID."""
    return str(work["id"])


def _doc_id(work: dict[str, Any]) -> str:
    """Return the KVCS document ID for a work."""
    return f"openalex:{_work_id(work)}"


def _paper_entity(work: dict[str, Any]) -> str:
    """Return the paper entity ID for a work."""
    return f"paper:{_work_id(work)}"


def _bibliography_line(work: dict[str, Any]) -> str:
    """Build the local bibliographic evidence line for a work."""
    title = str(work.get("title") or "")
    year = work.get("year")
    doi = str(work.get("doi") or "")
    suffix = f" ({year})" if year is not None else ""
    return f"{title}{suffix}. {doi}".strip()


def _document_ops(work: dict[str, Any]) -> list[GraphOp]:
    """Build document and entity operations for one work."""
    doc_id = _doc_id(work)
    paper = _paper_entity(work)
    line = _bibliography_line(work)
    return [
        GraphOp(
            op_kind=OpKind.REGISTER_DOCUMENT,
            scope_id="scope:main",
            target_id=doc_id,
            payload={
                "doc_id": doc_id,
                "version": "v1",
                "authority": "preprint",
                "effective_from": f"{work['year']}-01-01" if work.get("year") else None,
                "content_sha256": sha256_hex(line),
                "metadata": {
                    "title": str(work.get("title") or ""),
                    "year": work.get("year"),
                    "doi": str(work.get("doi") or ""),
                    "arxiv": str(work.get("arxiv") or ""),
                },
            },
        ),
        GraphOp(
            op_kind=OpKind.ADD_ENTITY,
            scope_id="scope:main",
            target_id=paper,
            payload={"entity_id": paper, "entity_type": "PAPER"},
        ),
        GraphOp(
            op_kind=OpKind.ADD_ENTITY,
            scope_id="scope:main",
            target_id=doc_id,
            payload={"entity_id": doc_id, "entity_type": "PAPER"},
        ),
    ]


def _citation_op(
    *,
    citing: dict[str, Any],
    cited: dict[str, Any],
) -> GraphOp:
    """Build a version-targeted CITES assertion from *citing* to *cited*."""
    line = _bibliography_line(citing)
    assertion_id = f"cite:{_work_id(citing)}:{_work_id(cited)}"
    payload: dict[str, Any] = {
        "assertion_id": assertion_id,
        "subject_id": _doc_id(citing),
        "subject_version": "v1",
        "predicate": "CITES",
        "object_ref": _doc_id(cited),
        "object_version": "v1",
        "epistemic_status": "OBSERVED",
    }
    if citing.get("year"):
        payload["effective_from"] = f"{citing['year']}-01-01"
    return GraphOp(
        op_kind=OpKind.ADD_ASSERTION,
        scope_id="scope:main",
        target_id=assertion_id,
        payload=payload,
        evidence={
            "doc_id": _doc_id(citing),
            "block_id": f"bib:{_work_id(citing)}",
            "char_start": 0,
            "char_end": len(line),
            "quote_sha256": sha256_hex(line),
            "quote": line,
        },
    )


def _commit(repo: KvcsRepository, ops: list[GraphOp], ordinal: int, message: str) -> None:
    """Stage and commit operations, failing loudly on rejection."""
    result = repo.stage_ops(ops)
    if not result.ok:
        raise ValueError(f"staging rejected: {result.rejections}")
    repo.commit(
        message=message,
        reveal_ordinal=ordinal,
        stage=CommitStage.HUMAN_CURATE,
    )


def run(*, graph_path: Path, db_path: Path) -> dict[str, Any]:
    """Build the citation repository and return a closure report."""
    register()
    graph = _load_graph(graph_path)
    seed = graph["seed"]
    seed_doc = _doc_id(seed)
    all_works = [seed, *graph.get("references", []), *graph.get("citations", [])]
    unique: dict[str, dict[str, Any]] = {_work_id(work): work for work in all_works}
    block_texts = {f"bib:{_work_id(work)}": _bibliography_line(work) for work in unique.values()}
    if db_path.exists():
        db_path.unlink()

    with KvcsRepository.init(
        db_path,
        work_id=f"citation-{_work_id(seed)}",
        edition_key=seed_doc,
        profile=register(),
    ) as repo:
        document_ops: list[GraphOp] = []
        for work in unique.values():
            document_ops.extend(_document_ops(work))
        _commit(repo, document_ops, 1, "register citation-graph documents")

        citation_ops: list[GraphOp] = []
        for reference in graph.get("references", []):
            citation_ops.append(_citation_op(citing=seed, cited=reference))
        for citing in graph.get("citations", []):
            citation_ops.append(_citation_op(citing=citing, cited=seed))
        _commit(repo, citation_ops, 2, "record version-targeted citation edges")

        state = project_state(repo)
        doctor = run_doctor(repo, block_texts=block_texts)
        incoming = citation_closure(
            repo,
            seed=seed_doc,
            direction="incoming",
            max_depth=2,
        )
        outgoing = citation_closure(
            repo,
            seed=seed_doc,
            direction="outgoing",
            max_depth=2,
        )
        as_of_2025 = citation_closure(
            repo,
            seed=seed_doc,
            direction="incoming",
            max_depth=2,
            as_of="2025-12-31",
        )
        return {
            "seed": seed_doc,
            "works": len(unique),
            "documents": len(state.documents),
            "assertions": len(state.assertions),
            "doctor": doctor.to_dict(),
            "incoming": {
                "nodes": len(incoming["nodes"]),
                "edges": len(incoming["edges"]),
                "truncated": incoming["truncated"],
                "titles": [node["doc_id"] for node in incoming["nodes"]],
            },
            "outgoing": {
                "nodes": len(outgoing["nodes"]),
                "edges": len(outgoing["edges"]),
                "truncated": outgoing["truncated"],
                "titles": [node["doc_id"] for node in outgoing["nodes"]],
            },
            "incoming_as_of_2025": {
                "nodes": len(as_of_2025["nodes"]),
                "edges": len(as_of_2025["edges"]),
                "titles": [node["doc_id"] for node in as_of_2025["nodes"]],
            },
        }


def main(argv: list[str] | None = None) -> int:
    """Run the citation-closure spike from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", required=True, type=Path)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run(graph_path=args.graph, db_path=args.db)
    text = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
