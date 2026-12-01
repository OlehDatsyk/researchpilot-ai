"""Deterministic text utilities (tokenising, lexical overlap, passage selection).

These power the documented, non-AI parts of the pipeline: relevance scoring,
evidence assignment without an AI provider, citation overlap checks and chat
retrieval. They measure *word overlap only* - they do not judge truth or quality.
"""

from __future__ import annotations

import re
import unicodedata

STOPWORDS = frozenset(
    [
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "aren",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "let",
        "me",
        "more",
        "most",
        "my",
        "myself",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
        "what's",
        "how's",
        "vs",
        "versus",
        "via",
        "per",
        "within",
        "without",
        "into",
        "onto",
        "among",
        "across",
        "upon",
        "whether",
        "many",
        "much",
        "may",
        "might",
        "must",
        "shall",
        "use",
        "used",
        "using",
    ]
)

_WORD = re.compile(r"[a-z0-9][a-z0-9\-']*[a-z0-9]|[a-z0-9]")


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_PUNCT = str.maketrans({0x2019: "'", 0x2018: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-"})


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.translate(_PUNCT)
    return normalize_space(text).lower()


def tokens(text: str) -> list[str]:
    return [t for t in _WORD.findall(fold(text)) if t not in STOPWORDS and len(t) > 2]


def term_set(text: str) -> set[str]:
    return set(tokens(text))


def overlap_ratio(query_terms: set[str], text: str) -> float:
    """Share of query terms that appear in ``text`` (0..1)."""
    if not query_terms:
        return 0.0
    found = term_set(text)
    return len(query_terms & found) / len(query_terms)


def contains_verbatim(haystack: str, needle: str) -> bool:
    """Case/whitespace/punctuation-quote insensitive substring check used to verify quotations."""
    n = fold(needle).strip(" .\"'")
    if len(n) < 15:
        return False
    return n in fold(haystack)


def split_sentences(text: str) -> list[str]:
    text = normalize_space(text)
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text)
    return [p.strip() for p in parts if len(p.strip()) > 30]


def best_passages(text: str, query_terms: set[str], max_passages: int = 3, max_chars: int = 600) -> list[str]:
    """Select verbatim passages (consecutive sentences) with the most query-term overlap."""
    sentences = split_sentences(text)
    if not sentences:
        return []
    scored: list[tuple[float, int]] = []
    for i, sentence in enumerate(sentences):
        score = overlap_ratio(query_terms, sentence)
        if score > 0:
            scored.append((score, i))
    scored.sort(key=lambda x: (-x[0], x[1]))
    used: set[int] = set()
    passages: list[str] = []
    for _, idx in scored:
        if idx in used:
            continue
        passage = sentences[idx]
        j = idx + 1
        while j < len(sentences) and len(passage) + len(sentences[j]) + 1 <= max_chars:
            passage = f"{passage} {sentences[j]}"
            used.add(j)
            j += 1
        used.add(idx)
        passages.append(passage[:max_chars])
        if len(passages) >= max_passages:
            break
    return passages


def slugify(text: str, max_len: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return (text[:max_len].strip("-")) or "research"
