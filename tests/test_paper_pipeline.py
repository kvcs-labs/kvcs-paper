# SPDX-License-Identifier: LicenseRef-Proprietary
"""Synthetic end-to-end test for the compound paper pipeline."""

from __future__ import annotations

import json
from pathlib import Path

from kvcs_core import ChatResponse
from research.paper_pipeline import run_pipeline


def _manifest() -> dict:
    """Return a one-paper manifest with section and paper gold claims."""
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
                        "quote": "Method X is introduced in this section.",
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


def _fake_client(messages, *, max_tokens, reasoning_effort=None) -> ChatResponse:
    prompt = messages[0]["content"]
    if "Extract a small, grounded relation graph" in prompt:
        return ChatResponse(
            content=json.dumps(
                {
                    "claims": [
                        {
                            "subject": "Method X",
                            "subject_type": "METHOD",
                            "predicate": "DEPENDS_ON",
                            "object": "Theory Y",
                            "object_type": "CONCEPT",
                            "quote": "Method X is introduced in this section.",
                            "confidence": 0.9,
                        }
                    ]
                }
            )
        )
    if "Synthesize a paper-level claim graph" in prompt:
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
    raise AssertionError(f"unexpected prompt: {prompt[:80]}")


def test_compound_pipeline_scores_both_layers(tmp_path: Path) -> None:
    """Section extraction feeds synthesis, and both layers are scored."""
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")
    report = run_pipeline(
        manifest_path=manifest_path,
        paper_id="x",
        db_path=tmp_path / "pipeline.sqlite",
        client=_fake_client,
    )

    assert report["section"]["precision"] == 1.0
    assert report["section"]["recall"] == 1.0
    assert report["paper"]["precision"] == 1.0
    assert report["paper"]["recall"] == 0.5
    assert report["section_errors"] == []
    assert report["paper_error"] is None
    assert report["repo"]["doctor"]["ok"] is True
