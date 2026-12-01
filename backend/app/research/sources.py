"""Source categorisation, relevance scoring and duplicate detection.

Methodology (documented in README "Source relevance & categories"):

* **Category** is inferred from the domain only (e.g. ``.gov`` -> government,
  ``.edu``/``.ac.<cc>`` and a short list of scholarly hosts -> academic). It is
  a convenience label, not a quality judgement, and users can filter on it.
* **Relevance** = 0.6 x (share of question/objective keywords present in the
  title + snippet) + 0.4 x (1 / (1 + provider rank)) + 0.1 if the category is
  one the user preferred, clipped to [0, 1]. It measures topical match and the
  provider's own ordering - it is NOT a credibility or quality score.
* **Duplicates**: exact duplicates share a normalised URL (tracking parameters,
  ``www.``, fragments and trailing slashes removed). Near duplicates share a
  normalised title of at least 25 characters (typical for syndicated copies);
  the lower-relevance copy is flagged ``duplicate_of`` and excluded from analysis.
"""

from __future__ import annotations

import re

from app.research.text import fold, overlap_ratio

ACADEMIC_HOSTS = (
    "arxiv.org",
    "nature.com",
    "science.org",
    "sciencedirect.com",
    "springer.com",
    "link.springer.com",
    "wiley.com",
    "onlinelibrary.wiley.com",
    "ncbi.nlm.nih.gov",
    "pubmed.ncbi.nlm.nih.gov",
    "jstor.org",
    "ssrn.com",
    "researchgate.net",
    "semanticscholar.org",
    "acm.org",
    "ieee.org",
    "plos.org",
    "frontiersin.org",
    "mdpi.com",
    "biorxiv.org",
    "medrxiv.org",
    "nber.org",
    "scholar.google.com",
    "tandfonline.com",
    "cambridge.org",
    "oup.com",
    "academic.oup.com",
    "thelancet.com",
    "bmj.com",
    "nejm.org",
    "cell.com",
    "pnas.org",
)
NEWS_HOSTS = (
    "reuters.com",
    "apnews.com",
    "bbc.co.uk",
    "bbc.com",
    "nytimes.com",
    "theguardian.com",
    "washingtonpost.com",
    "wsj.com",
    "ft.com",
    "bloomberg.com",
    "economist.com",
    "cnn.com",
    "npr.org",
    "aljazeera.com",
    "cnbc.com",
    "forbes.com",
    "techcrunch.com",
    "theverge.com",
    "wired.com",
    "arstechnica.com",
    "axios.com",
    "politico.com",
    "time.com",
    "fortune.com",
    "businessinsider.com",
    "zdnet.com",
    "venturebeat.com",
)
REFERENCE_HOSTS = (
    "wikipedia.org",
    "britannica.com",
    "wikidata.org",
    "investopedia.com",
    "merriam-webster.com",
)
BLOG_HOSTS = (
    "medium.com",
    "substack.com",
    "wordpress.com",
    "blogspot.com",
    "dev.to",
    "hashnode.dev",
    "ghost.io",
)
ORG_HOSTS = (
    "who.int",
    "un.org",
    "worldbank.org",
    "imf.org",
    "oecd.org",
    "wto.org",
    "europa.eu",
    "iea.org",
    "unesco.org",
    "unicef.org",
)


def _matches(domain: str, hosts: tuple[str, ...]) -> bool:
    return any(domain == h or domain.endswith("." + h) for h in hosts)


def categorize(domain: str, url: str = "") -> str:
    d = domain.lower()
    if (
        re.search(r"(^|\.)gov(\.[a-z]{2})?$", d)
        or d.endswith(".mil")
        or re.search(r"\.gc\.ca$|\.gouv\.fr$", d)
    ):
        return "government"
    if _matches(d, ORG_HOSTS) or d.endswith(".int"):
        return "organization"
    if (
        re.search(r"(^|\.)edu(\.[a-z]{2})?$", d)
        or re.search(r"\.ac\.[a-z]{2}$", d)
        or _matches(d, ACADEMIC_HOSTS)
    ):
        return "academic"
    if _matches(d, REFERENCE_HOSTS):
        return "reference"
    if _matches(d, NEWS_HOSTS):
        return "news"
    if _matches(d, BLOG_HOSTS) or "/blog" in url.lower() or d.startswith("blog."):
        return "blog"
    if d.endswith(".org"):
        return "organization"
    if d.endswith((".com", ".io", ".co", ".ai", ".net")):
        return "company"
    return "other"


def relevance_score(
    query_terms: set[str],
    title: str,
    snippet: str,
    provider_rank: int | None,
    category: str,
    preferred_categories: list[str],
) -> float:
    overlap = overlap_ratio(query_terms, f"{title} {snippet}")
    rank_score = 1.0 / (1 + provider_rank) if provider_rank is not None and provider_rank >= 0 else 0.0
    score = 0.6 * overlap + 0.4 * rank_score
    if preferred_categories and category in preferred_categories:
        score += 0.1
    return round(max(0.0, min(1.0, score)), 3)


def normalized_title(title: str) -> str:
    t = fold(title)
    # Drop common " - Site Name" / " | Site Name" suffixes.
    t = re.split(r"\s[\-|:]\s(?=[^\-|]{2,40}$)", t)[0]  # fold() already mapped en/em dashes to "-"
    t = re.sub(r"[^a-z0-9 ]+", "", t)
    return re.sub(r"\s+", " ", t).strip()


def find_title_duplicates(items: list[tuple[str, str, float]]) -> dict[str, str]:
    """items: (source_id, title, relevance). Returns {duplicate_id: kept_id}."""
    by_title: dict[str, tuple[str, float]] = {}
    duplicates: dict[str, str] = {}
    for source_id, title, relevance in sorted(items, key=lambda x: (-x[2], x[0])):
        key = normalized_title(title)
        if len(key) < 25:
            continue
        if key in by_title:
            duplicates[source_id] = by_title[key][0]
        else:
            by_title[key] = (source_id, relevance)
    return duplicates
