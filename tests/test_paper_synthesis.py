# SPDX-License-Identifier: LicenseRef-Proprietary
"""Synthetic test for the paper-level synthesis probe."""

from __future__ import annotations

import json
from pathlib import Path

from kvcs_core import ChatResponse
from research.paper_synthesis import run_synthesis


def _manifest() -> dict:
    """Return a one-paper synthetic manifest with abstract-level gold claims."""
    return {
        "papers": [
            {
                "paper_id": "x",
                "doc_id": "arxiv:x",
                "version": "v1",
                "title": "Paper X",
                "authors": ["X"],
                "year": 2026,
                "license": "CC0-1.0",
                "authority": "preprint",
                "abstract": "Paper X presents Method X. Method X builds on Theory Y.",
                "sections": [
                    {
                        "block_id": "x:sec",
                        "title": "Introduction",
                        "text": "Method X is introduced in this section.",
                    }
                ],
                "entities": [
                    {"entity_id": "paper:x", "entity_type": "PAPER"},
                    {"entity_id": "method:X", "entity_type": "METHOD"},
                    {"entity_id": "theory:Y", "entity_type": "CONCEPT"},
                ],
                "aliases": {
                    "method:X": ["Method X"],
                    "theory:Y": ["Theory Y"],
                },
                "claims": [
                    {
                        "subject_id": "method:X",
                        "predicate": "DEPENDS_ON",
                        "object_ref": "theory:Y",
                    }
                ],
                "paper_claims": [
                    {
                        "subject_id": "paper:x",
                        "predicate": "PROPOSES",
                        "object_ref": "method:X",
                        "quote": "Paper X presents Method X",
                    },
                    {
                        "subject_id": "method:X",
                        "predicate": "DEPENDS_ON",
                        "object_ref": "theory:Y",
                        "quote": "Method X builds on Theory Y",
                    },
                ],
            }
        ]
    }


def test_paper_synthesis_matches_abstract_level_gold(tmp_path: Path) -> None:
    """A grounded abstract claim matches gold, builds a repo, and passes doctor."""
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")

    def fake_client(messages, *, max_tokens, reasoning_effort=None) -> ChatResponse:
        assert "ABSTRACT" in messages[0]["content"]
        return ChatResponse(
            content=json.dumps(
                {
                    "claims": [
                        {
                            "subject": "Paper X",
                            "subject_type": "PAPER",
                            "predicate": "PROPOSES",
                            "object": "Method X",
                            "object_type": "METHOD",
                            "quote": "Paper X presents Method X",
                            "confidence": 0.9,
                        }
                    ]
                }
            )
        )

    report = run_synthesis(
        manifest_path=manifest_path,
        paper_id="x",
        db_path=tmp_path / "synthesis.sqlite",
        client=fake_client,
    )

    assert report["claims_grounded"] == 1
    assert report["matched_claims"] == 1
    assert report["precision"] == 1.0
    assert report["recall"] == 0.5
    assert report["repo"]["doctor"]["ok"] is True
