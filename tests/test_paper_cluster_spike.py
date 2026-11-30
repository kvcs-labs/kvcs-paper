# SPDX-License-Identifier: LicenseRef-Proprietary
"""Synthetic end-to-end test for the paper-cluster research script."""

from __future__ import annotations

import json
from pathlib import Path

from research.paper_cluster_spike import run


def _manifest() -> dict:
    """Return a two-paper synthetic manifest with one citation and one retraction."""
    return {
        "cluster_id": "synthetic-cluster",
        "papers": [
            {
                "paper_id": "a",
                "doc_id": "arxiv:a",
                "version": "v2",
                "versions": [
                    {"version": "v1", "authority": "preprint"},
                    {"version": "v2", "authority": "preprint"},
                ],
                "title": "Paper A",
                "authors": ["A"],
                "year": 2026,
                "license": "CC0-1.0",
                "sections": [
                    {
                        "block_id": "a:sec",
                        "title": "Introduction",
                        "text": "Method A is proposed in this paper.",
                    }
                ],
                "entities": [
                    {"entity_id": "paper:a", "entity_type": "PAPER"},
                    {"entity_id": "method:A", "entity_type": "METHOD"},
                ],
                "mentions": [
                    {
                        "block_id": "a:sec",
                        "surface": "Method A",
                        "entity_id": "method:A",
                        "mention_kind": "term",
                    }
                ],
                "claims": [
                    {
                        "assertion_id": "claim:a",
                        "subject_id": "paper:a",
                        "predicate": "PROPOSES",
                        "object_ref": "method:A",
                        "epistemic_status": "OBSERVED",
                        "block_id": "a:sec",
                        "quote": "Method A is proposed in this paper.",
                    }
                ],
            },
            {
                "paper_id": "b",
                "doc_id": "arxiv:b",
                "version": "v1",
                "versions": [{"version": "v1", "authority": "preprint"}],
                "title": "Paper B",
                "authors": ["B"],
                "year": 2026,
                "license": "CC0-1.0",
                "sections": [
                    {
                        "block_id": "b:sec",
                        "title": "Introduction",
                        "text": "Paper B cites Paper A.",
                    }
                ],
                "entities": [
                    {"entity_id": "paper:b", "entity_type": "PAPER"},
                    {"entity_id": "method:B", "entity_type": "METHOD"},
                ],
                "mentions": [],
                "claims": [
                    {
                        "assertion_id": "claim:b",
                        "subject_id": "paper:b",
                        "predicate": "CITES",
                        "object_ref": "paper:a",
                        "epistemic_status": "OBSERVED",
                        "block_id": "b:sec",
                        "quote": "Paper B cites Paper A.",
                    }
                ],
            },
        ],
        "cross_claims": [
            {
                "assertion_id": "claim:b:derived",
                "subject_id": "method:A",
                "predicate": "DEPENDS_ON",
                "object_ref": "arxiv:a",
                "object_version": "v1",
                "epistemic_status": "INFERRED",
                "scope_id": "scope:paper:b",
                "doc_id": "arxiv:b",
                "block_id": "b:sec",
                "quote": "Paper B cites Paper A.",
                "premise_refs": [
                    {
                        "premise_kind": "assertion",
                        "premise_id": "claim:b",
                        "relation": "depends_on",
                    }
                ],
            }
        ],
        "correction": {
            "assertion_id": "claim:b",
            "to_status": "RETRACTED",
            "reason": "synthetic test",
            "doc_id": "arxiv:b",
            "block_id": "b:sec",
            "quote": "Paper B cites Paper A.",
        },
    }


def test_paper_cluster_spike_reports_horizon_tms_and_publication(tmp_path: Path) -> None:
    """The spike builds, audits, retracts, and exports a two-paper cluster."""
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")
    db_path = tmp_path / "cluster.sqlite"
    report = run(manifest_path=manifest_path, db_path=db_path)

    assert report["documents"] == 2
    assert report["document_versions"]["arxiv:a"] == 2
    assert report["document_selection"]["arxiv:a"] == "docver:arxiv:a@v2"
    assert report["versioned_citations"] == 1
    assert report["assertions"] == 3
    assert report["doctor"]["ok"] is True
    assert report["reopened_profile"] == "papers"
    assert report["horizon_2"]["documents"] == ["arxiv:a", "arxiv:b"]
    assert report["horizon_2"]["assertions"] == 2
    assert "claim:b:derived" in report["tms_impact"]["affected_assertions"]
    assert report["publication"]["quotes"] == 0
    assert report["local_export"]["quotes"] > 0
