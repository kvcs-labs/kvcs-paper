# SPDX-License-Identifier: Apache-2.0
"""Test gold isolation, paired scoring, and frozen evidence validation."""

import json
from pathlib import Path

import pytest
from kvcs_core import ChatResponse, sha256_hex
from research.paper_benchmark import load_fixture, main, run_benchmark


def _fixture() -> dict:
    abstract = "Paper X presents Method X."
    evidence = "Method X uses Library Y."
    return {
        "papers": [
            {
                "paper_id": "x",
                "version": "v1",
                "title": "Paper X",
                "abstract": abstract,
                "sections": [
                    {"block_id": "first", "title": "First", "text": evidence},
                    {"block_id": "second", "title": "Second", "text": evidence},
                ],
                "entities": [{"entity_id": "secret", "entity_type": "METHOD"}],
                "aliases": {"secret": ["GOLD-CATALOG-MARKER"]},
                "scoring_aliases": {"method mark": "method x"},
                "section_gold": [
                    {
                        "block_id": "first",
                        "subject": "Method X",
                        "predicate": "DEPENDS_ON",
                        "object": "Library Y",
                        "quote": evidence,
                    }
                ],
                "paper_gold": [
                    {
                        "subject": "Paper X",
                        "predicate": "PROPOSES",
                        "object": "Method X",
                        "quote": abstract,
                    }
                ],
            }
        ]
    }


def test_paired_benchmark_scores_by_block_and_does_not_prompt_with_gold() -> None:
    """A right triple in the wrong block is not a section match."""
    prompts = []

    def chat(messages, *, max_tokens, reasoning_effort=None):
        prompt = messages[0]["content"]
        prompts.append(prompt)
        assert reasoning_effort == "none"
        assert "GOLD-CATALOG-MARKER" not in prompt and "method mark" not in prompt
        claims = []
        if "SECTION: Second" in prompt:
            claims = [
                {
                    "subject": "Method X",
                    "predicate": "DEPENDS_ON",
                    "object": "Library Y",
                    "quote": "Method X uses Library Y.",
                }
            ]
        if "Method X --DEPENDS_ON--> Library Y" in prompt:
            claims = [
                {
                    "subject": "Paper X",
                    "predicate": "PROPOSES",
                    "object": "Method Mark",
                    "quote": "Paper X presents Method X.",
                }
            ]
        return ChatResponse(content=json.dumps({"claims": claims}), model_id="fake")

    report = run_benchmark(_fixture(), chat, reasoning_effort="none")
    assert len(prompts) == 4
    assert report["complete_pairs"] == 1
    assert report["micro"]["section"]["matched"] == 0
    assert report["micro"]["section"]["empty"] == 1
    assert report["paired_micro"]["abstract_only"]["matched"] == 0
    assert report["paired_micro"]["abstract_plus_sections"]["matched"] == 1
    assert "Library Y" not in json.dumps(report)


def test_transport_failure_is_not_empty_and_excludes_pair() -> None:
    """Failed calls do not silently turn into abstentions or complete pairs."""

    def chat(messages, *, max_tokens, reasoning_effort=None):
        if "SECTION: First" in messages[0]["content"]:
            raise RuntimeError("not-for-report")
        return ChatResponse(content='{"claims":[]}')

    report = run_benchmark(_fixture(), chat, reasoning_effort="low")
    assert report["complete_pairs"] == 0
    assert report["papers"][0]["failed_blocks"] == ["first"]
    assert report["micro"]["section"]["errors"] == 1
    assert report["micro"]["section"]["empty"] == 1
    assert "not-for-report" not in json.dumps(report)


def test_fixture_hash_and_evidence_are_checked(tmp_path: Path, capsys) -> None:
    """Validation-only mode uses a pinned manifest and never needs a client."""
    path = tmp_path / "fixture.json"
    fixture = _fixture()
    path.write_text(json.dumps(fixture), encoding="utf-8")
    digest = sha256_hex(path.read_bytes())
    assert main(["--manifest", str(path), "--sha256", digest]) == 0
    assert json.loads(capsys.readouterr().out)["planned_chat_calls"] == 4
    fixture["papers"][0]["section_gold"][0]["block_id"] = "not-selected"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        load_fixture(path, digest)
    with pytest.raises(ValueError, match="assigned block"):
        load_fixture(path, sha256_hex(path.read_bytes()))
