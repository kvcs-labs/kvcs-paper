# SPDX-License-Identifier: LicenseRef-Proprietary
"""Paper domain profile for the KVCS kernel."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from kvcs_core import GenericSplitPolicy, Ontology, Profile, register_profile

PAPER_AUTHORITY_RANKS: Mapping[str, int] = MappingProxyType(
    {
        "draft": 0,
        "preprint": 1,
        "accepted": 2,
        "published": 3,
        "retracted": -1,
    }
)


@dataclass(frozen=True, slots=True)
class PaperAuthorityPolicy:
    """Paper-specific authority ordering with retracted versions excluded."""

    name: str = "paper"

    def rank(self, authority: str | None) -> int:
        """Return the paper authority rank."""
        return PAPER_AUTHORITY_RANKS.get(str(authority or "").strip().lower(), 0)

    def select(self, versions: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
        """Select the highest-authority non-retracted version."""
        admissible = [version for version in versions if self.rank(version.get("authority")) >= 0]
        if not admissible:
            return None
        return max(
            admissible,
            key=lambda version: (
                self.rank(version.get("authority")),
                str(version.get("effective_from") or ""),
                str(version.get("version") or ""),
            ),
        )


PAPER_PROFILE = Profile(
    profile_id="papers",
    profile_version="2",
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
    authority_policy=PaperAuthorityPolicy(),
)


def register() -> Profile:
    """Register the paper profile and return it.

    Returns:
        The registered paper profile.
    """
    register_profile(PAPER_PROFILE)
    return PAPER_PROFILE
