# SPDX-License-Identifier: LicenseRef-Proprietary
"""Paper domain profile for the KVCS kernel."""

from __future__ import annotations

from kvcs_core import GenericSplitPolicy, Ontology, Profile, register_profile

PAPER_PROFILE = Profile(
    profile_id="papers",
    profile_version="1",
    ontology=Ontology(
        entity_types=frozenset(
            {
                "PAPER",
                "THEOREM",
                "LEMMA",
                "PROOF",
                "DEFINITION",
                "METHOD",
                "METRIC",
                "DATASET",
                "CITATION",
                "AUTHOR",
                "VENUE",
                "CONCEPT",
                "TASK",
                "CLAIM",
            }
        ),
        scope_kinds=frozenset({"main", "section", "appendix", "ref"}),
        mention_kinds=frozenset({"term", "citation", "symbol", "author"}),
        predicates=frozenset(
            {
                "PROVES",
                "ASSUMES",
                "DEPENDS_ON",
                "CITES",
                "IMPROVES",
                "CONTRADICTS",
                "IDENTIFIES_GAP_IN",
                "PROPOSES",
                "IMPLEMENTS",
                "EVALUATES",
                "EXTENDS",
                "USES",
                "SUPERSEDES",
                "RETRACTS",
            }
        ),
        default_entity_type="PAPER",
        default_evidence_kind="paper",
    ),
    split_policy=GenericSplitPolicy(),
)


def register() -> Profile:
    """Register the paper profile and return it.

    Returns:
        The registered paper profile.
    """
    register_profile(PAPER_PROFILE)
    return PAPER_PROFILE
