"""Research depth profiles. These limits are enforced by the pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class DepthProfile:
    key: str
    label: str
    max_subtopics: int
    max_queries: int
    results_per_query: int
    pages_to_check: int
    max_sources: int
    evidence_per_topic: int
    description: str
    limitations: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


DEPTH_PROFILES: dict[str, DepthProfile] = {
    "quick": DepthProfile(
        key="quick",
        label="Quick overview",
        max_subtopics=3,
        max_queries=3,
        results_per_query=5,
        pages_to_check=0,
        max_sources=15,
        evidence_per_topic=3,
        description="Up to 3 searches and 15 sources. Uses search-result snippets only.",
        limitations=(
            "Pages are not opened, so accessibility and publication dates are not checked. "
            "Suitable for orientation, not for decisions."
        ),
    ),
    "standard": DepthProfile(
        key="standard",
        label="Standard research",
        max_subtopics=5,
        max_queries=6,
        results_per_query=8,
        pages_to_check=8,
        max_sources=40,
        evidence_per_topic=5,
        description="Up to 6 searches and 40 sources. Opens the 8 most relevant pages to check access and dates.",
        limitations="Only publicly accessible pages are read; paywalled content is not analysed.",
    ),
    "deep": DepthProfile(
        key="deep",
        label="Deep research",
        max_subtopics=7,
        max_queries=10,
        results_per_query=10,
        pages_to_check=20,
        max_sources=80,
        evidence_per_topic=8,
        description="Up to 10 searches and 80 sources. Opens the 20 most relevant pages for excerpts.",
        limitations=(
            "Takes longer and uses more search and AI quota. Still limited to public pages "
            "returned by the configured search provider."
        ),
    ),
}


def get_profile(depth: str) -> DepthProfile:
    return DEPTH_PROFILES.get(depth, DEPTH_PROFILES["standard"])
