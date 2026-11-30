# SPDX-License-Identifier: LicenseRef-Proprietary
"""Synthetic test for the OpenAlex citation-closure spike."""

from __future__ import annotations

import json
from pathlib import Path

from research.citation_closure_spike import run


def _graph() -> dict:
    """Return a three-work citation graph."""
    return {
        "seed": {
            "id": "W1",
            "title": "Seed Paper",
            "year": 2024,
            "doi": "10.1000/seed",
            "arxiv": "",
            "authors": ["A"],
        },
        "references": [
            {
                "id": "W2",
                "title": "Reference Paper",
                "year": 2018,
                "doi": "10.1000/ref",
                "arxiv": "",
                "authors": ["B"],
            }
        ],
        "citations": [
            {
                "id": "W3",
                "title": "Citing Paper",
                "year": 2026,
                "doi": "10.1000/cite",
                "arxiv": "",
                "authors": ["C"],
            }
        ],
    }


def test_citation_closure_spike_builds_and_traverses(tmp_path: Path) -> None:
    """The spike registers documents, versioned citations, and closure directions."""
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(json.dumps(_graph()), encoding="utf-8")
    report = run(graph_path=graph_path, db_path=tmp_path / "closure.sqlite")

    assert report["works"] == 3
    assert report["documents"] == 3
    assert report["assertions"] == 2
    assert report["doctor"]["ok"] is True
    assert report["incoming"]["nodes"] == 2
    assert report["incoming"]["edges"] == 1
    assert report["outgoing"]["nodes"] == 2
    assert report["outgoing"]["edges"] == 1
    assert report["incoming_as_of_2025"]["nodes"] == 1
