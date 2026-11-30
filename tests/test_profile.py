# SPDX-License-Identifier: LicenseRef-Proprietary
"""Smoke test for the paper domain profile."""

from __future__ import annotations

from pathlib import Path

from kvcs_core import GraphOp, KvcsRepository, OpKind, project_state, run_doctor, sha256_hex

from kvcs_paper import PAPER_PROFILE, register


def test_paper_profile_registers_and_commits_a_theorem(tmp_path: Path) -> None:
    """The paper profile registers and drives a minimal theorem commit."""
    register()
    doc_id = "arxiv:2601.99999v1"
    block_id = "p3:thm1"
    text = "Theorem 1. Every finite game has a mixed-strategy equilibrium."
    span = {
        "doc_id": doc_id,
        "block_id": block_id,
        "char_start": 0,
        "char_end": len(text),
        "quote_sha256": sha256_hex(text),
    }
    db_path = tmp_path / "paper.sqlite"
    with KvcsRepository.init(
        db_path,
        work_id="paper-smoke",
        edition_key=doc_id,
        profile=PAPER_PROFILE,
    ) as repo:
        assert repo.stage_ops(
            [
                GraphOp(
                    op_kind=OpKind.REGISTER_DOCUMENT,
                    scope_id="scope:main",
                    target_id=doc_id,
                    payload={"doc_id": doc_id, "version": "v1", "authority": "preprint"},
                ),
                GraphOp(
                    op_kind=OpKind.ADD_ENTITY,
                    scope_id="scope:main",
                    target_id="ent_thm1",
                    payload={"entity_id": "ent_thm1", "entity_type": "THEOREM"},
                ),
                GraphOp(
                    op_kind=OpKind.ADD_ASSERTION,
                    scope_id="scope:main",
                    target_id="ast_thm1",
                    payload={
                        "assertion_id": "ast_thm1",
                        "subject_id": "ent_thm1",
                        "predicate": "PROVES",
                        "object_ref": "equilibrium",
                        "epistemic_status": "OBSERVED",
                    },
                    evidence=span,
                ),
            ]
        ).ok
        repo.commit(message="paper smoke", reveal_ordinal=1)

        state = project_state(repo)
        assert state.documents[doc_id]["authority"] == "preprint"
        assert state.entities["ent_thm1"]["entity_type"] == "THEOREM"
        assert state.assertions["ast_thm1"]["predicate"] == "PROVES"
        assert run_doctor(repo).ok

    with KvcsRepository.open(db_path) as reopened:
        assert reopened.profile.profile_id == "papers"


def test_paper_profile_admits_task_and_proposes() -> None:
    """The paper ontology admits task entities and proposal predicates."""
    assert PAPER_PROFILE.ontology.allows_entity_type("TASK")
    assert PAPER_PROFILE.ontology.allows_entity_type("CONCEPT")
    assert PAPER_PROFILE.ontology.allows_predicate("PROPOSES")
    assert PAPER_PROFILE.ontology.allows_predicate("EVALUATES")


def test_paper_authority_policy_ranks_and_excludes_retracted() -> None:
    """Published beats preprint, and a retracted version is never selected."""
    policy = PAPER_PROFILE.authority_policy
    assert policy.rank("published") > policy.rank("preprint")
    assert policy.rank("retracted") < 0
    selected = policy.select(
        [
            {"version": "v1", "authority": "preprint", "effective_from": "2024-01-01"},
            {"version": "v2", "authority": "published", "effective_from": "2025-01-01"},
            {"version": "v3", "authority": "retracted", "effective_from": "2026-01-01"},
        ]
    )
    assert selected is not None
    assert selected["version"] == "v2"
