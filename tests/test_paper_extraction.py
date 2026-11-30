# SPDX-License-Identifier: LicenseRef-Proprietary
"""Tests for the constrained paper extraction prototype."""

from __future__ import annotations

import json
from pathlib import Path

from kvcs_core import ChatResponse
from research.paper_extraction import run_extraction


class FakeClient:
    """Deterministic chat client returning one grounded and one ungrounded claim."""

    def __call__(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int,
        reasoning_effort: str | None = None,
    ) -> ChatResponse:
        del messages, max_tokens, reasoning_effort
        payload = {
            "claims": [
                {
                    "subject": "Method A",
                    "subject_type": "METHOD",
                    "predicate": "PROPOSES",
                    "object": "Task T",
                    "object_type": "TASK",
                    "quote": "Method A is proposed in this paper.",
                    "confidence": 0.9,
                },
                {
                    "subject": "Method A",
                    "subject_type": "METHOD",
                    "predicate": "DEPENDS_ON",
                    "object": "Ghost",
                    "object_type": "CONCEPT",
                    "quote": "this quote is not in the section",
                    "confidence": 0.5,
                },
            ]
        }
        return ChatResponse(content=json.dumps(payload))


def _manifest() -> dict:
    """Return a one-section synthetic paper with one gold claim."""
    return {
        "papers": [
            {
                "paper_id": "test.001",
                "doc_id": "arxiv:test.001v1",
                "version": "v1",
                "title": "Test Paper",
                "published": "2026-01-01",
                "license": "CC0-1.0",
                "sections": [
                    {
                        "block_id": "s1",
                        "title": "Introduction",
                        "text": "Method A is proposed in this paper. It is unrelated.",
                    }
                ],
                "entities": [
                    {"entity_id": "method:A", "entity_type": "METHOD"},
                    {"entity_id": "task:T", "entity_type": "TASK"},
                ],
                "aliases": {
                    "method:A": ["Method A"],
                    "task:T": ["Task T"],
                },
                "claims": [
                    {
                        "assertion_id": "gold:1",
                        "subject_id": "method:A",
                        "predicate": "PROPOSES",
                        "object_ref": "task:T",
                        "epistemic_status": "OBSERVED",
                    }
                ],
            }
        ]
    }


def test_extraction_grounds_claims_builds_repo_and_scores(tmp_path: Path) -> None:
    """Ungrounded claims are rejected; grounded claims build and audit a repository."""
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(_manifest()), encoding="utf-8")
    db_path = tmp_path / "extraction.sqlite"
    report = run_extraction(
        manifest_path=manifest_path,
        paper_id="test.001",
        db_path=db_path,
        client=FakeClient(),
        section_limit=1,
    )

    assert report["claims_returned"] == 2
    assert report["claims_grounded"] == 1
    assert report["claims_invalid_or_ungrounded"] == 1
    assert report["grounding_rate"] == 0.5
    assert report["gold_claims"] == 1
    assert report["matched_claims"] == 1
    assert report["precision"] == 1.0
    assert report["recall"] == 1.0
    assert report["repo"]["doctor"]["ok"] is True
    assert report["repo"]["assertions"] == 1
    assert len(report["claims"]) == 1
