"""Deduplication, relevance, citation validation and report exports."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, date, datetime

from app.models import Source
from app.reports.builder import finalize_report, render_markdown
from app.reports.export import csv_safe, export_docx, export_pdf, export_sources_csv
from app.research.sources import categorize, find_title_duplicates, normalized_title, relevance_score
from app.research.text import best_passages, contains_verbatim, term_set


def sources_fixture() -> dict[str, dict[str, object]]:
    return {
        "S1": {
            "source_id": "a",
            "title": "Study on cold climate heat pumps",
            "url": "https://a.example.edu/s",
            "domain": "a.example.edu",
            "text": "heat pumps efficiency cold climates field study",
            "published_date": "2023-01-01",
            "published_date_basis": "provider_reported",
            "retrieved_at": "2026-01-01T00:00:00+00:00",
            "accessibility_status": "accessible",
        },
        "S2": {
            "source_id": "b",
            "title": "Costs",
            "url": "https://b.example.com/c?x=1&y=2",
            "domain": "b.example.com",
            "text": "installation costs vary",
        },
        "S3": {
            "source_id": "c",
            "title": "Removed",
            "url": "https://c.example.com",
            "domain": "c.example.com",
            "text": "x",
            "excluded": True,
        },
        "S4": {
            "source_id": "d",
            "title": "Dup",
            "url": "https://d.example.com",
            "domain": "d.example.com",
            "text": "x",
            "duplicate": True,
        },
    }


RAW = {
    "title": "Report",
    "question": "Q?",
    "generation_mode": "ai",
    "executive_summary": {"text": "Summary.", "source_refs": ["S1", "S2"]},
    "key_findings": [
        {"statement": "Heat pumps keep efficiency in cold climates.", "source_refs": ["S1", "s1"]},
        {"statement": "Invented claim.", "source_refs": ["S77"]},
        {"statement": "Relies on removed source.", "source_refs": ["S3"]},
        {"statement": "Totally unrelated words about bananas and rockets.", "source_refs": ["S2"]},
    ],
    "topics": [
        {
            "name": "T",
            "evidence": [{"source_ref": "S1", "excerpt": "e1"}, {"source_ref": "S3", "excerpt": "e3"}],
            "findings": [],
            "agreements": [],
            "contradictions": [{"statement": "A vs B", "source_refs": ["S1", "S2"]}],
        }
    ],
    "recommendations": [{"statement": "Do X", "source_refs": [], "kind": "interpretation"}],
    "conclusion": {"text": "Done.", "source_refs": ["S4"]},
    "limitations": ["L"],
    "open_questions": ["O"],
}


def test_finalize_report_validates_citations() -> None:
    content = finalize_report(RAW, sources_fixture())
    kf = content["key_findings"]
    assert kf[0]["source_refs"] == ["S1"] and kf[0]["support_level"] == "single_source"
    assert kf[1]["source_refs"] == [] and kf[1]["support_level"] == "no_citation"
    assert kf[2]["support_level"] == "no_citation"  # excluded source does not count
    assert kf[3]["low_overlap"] is True
    assert content["executive_summary"]["support_level"] == "multiple_sources"
    assert content["conclusion"]["support_level"] == "no_citation"  # duplicate source
    assert [b["ref"] for b in content["bibliography"]] == ["S1", "S2"]
    assert [e["source_ref"] for e in content["topics"][0]["evidence"]] == ["S1"]
    assert content["contradictory_evidence"][0]["statement"] == "A vs B"
    assert content["citation_stats"]["invalid_citations_removed"] == 3
    md = render_markdown(content)
    assert "[S1](https://a.example.edu/s)" in md
    assert "*(unsupported - no valid citation)*" in md
    assert "*(interpretation)*" in md
    assert "reported by search provider, unconfirmed" in md


def test_sources_only_notice() -> None:
    content = finalize_report({"generation_mode": "sources_only"}, {})
    assert "no synthesised findings" in content["notice"]


def test_markdown_escapes_untrusted_titles() -> None:
    src = sources_fixture()
    src["S1"]["title"] = "<script>alert(1)</script> [link](javascript:x)"
    md = render_markdown(finalize_report(RAW, src))
    assert "<script>" not in md and "\\[link\\]" in md


def test_pdf_and_docx_exports_preserve_links() -> None:
    content = finalize_report(RAW, sources_fixture())
    pdf = export_pdf(content)
    assert pdf.startswith(b"%PDF") and b"a.example.edu/s" in pdf
    docx = export_docx(content)
    with zipfile.ZipFile(io.BytesIO(docx)) as z:
        rels = z.read("word/_rels/document.xml.rels").decode()
        body = z.read("word/document.xml").decode()
    assert "https://a.example.edu/s" in rels
    assert "[S1]" in body and "Source bibliography" in body


def test_csv_export_neutralises_formulas() -> None:
    assert csv_safe('=HYPERLINK("x")') == '\'=HYPERLINK("x")'
    assert csv_safe("+1") == "'+1" and csv_safe("ok") == "ok"
    s = Source(
        id="a",
        workspace_id="w",
        project_id="p",
        title="=cmd|' /C calc'!A0",
        url="https://x.example.com",
        normalized_url="https://x.example.com",
        domain="x.example.com",
        publisher="",
        excerpt="@SUM(1)",
        page_excerpt="",
        category="other",
        relevance_score=0.5,
        accessibility_status="not_checked",
        notes="",
        is_saved=False,
        excluded_from_report=False,
        published_date=date(2024, 1, 1),
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    data = export_sources_csv([s], {"a": "S1"}).decode("utf-8-sig")
    row = list(csv.reader(io.StringIO(data)))[1]
    assert row[0] == "S1" and row[1].startswith("'=") and row[-1].startswith("'@")


def test_title_duplicates_and_normalisation() -> None:
    assert (
        normalized_title("Big Study Finds Things About Heat - Example News")
        == "big study finds things about heat"
    )
    dupes = find_title_duplicates(
        [
            ("a", "A long identical title about heat pumps", 0.9),
            ("b", "A long identical title about heat pumps | Mirror", 0.5),
            ("c", "Short", 0.4),
            ("d", "Short", 0.3),
        ]
    )
    assert dupes == {"b": "a"}


def test_categorize_and_relevance() -> None:
    assert categorize("energy.gov") == "government"
    assert categorize("mit.edu") == "academic"
    assert categorize("www.ox.ac.uk".removeprefix("www.")) == "academic"
    assert categorize("en.wikipedia.org") == "reference"
    assert categorize("reuters.com") == "news"
    assert categorize("who.int") == "organization"
    assert categorize("someone.medium.com") == "blog"
    assert categorize("acme.com") == "company"
    terms = term_set("heat pump efficiency")
    high = relevance_score(terms, "Heat pump efficiency", "", 0, "academic", ["academic"])
    low = relevance_score(terms, "Unrelated", "", 9, "news", ["academic"])
    assert 0 <= low < high <= 1


def test_verbatim_and_passages() -> None:
    text = "The study measured performance. Efficiency stayed above 2 at minus 15 C. Costs were high."
    assert contains_verbatim(text, "efficiency stayed  above 2 at minus 15 c")
    assert not contains_verbatim(text, "efficiency stayed above 3 at minus 15 C")
    assert not contains_verbatim(text, "short")
    passages = best_passages(text * 2, term_set("efficiency minus"), 1, 200)
    assert passages and "Efficiency" in passages[0]
