"""Report exports: PDF (ReportLab), DOCX (python-docx), Markdown and CSV.

Exports are generated in memory per request and streamed to the authorised
caller; nothing is written to disk or served from a public path. Source links
and citation references ([S1] ...) are preserved in every format.
"""

from __future__ import annotations

import csv
import io
from typing import Any
from xml.sax.saxutils import escape as xml_escape  # nosec B406 - escapes output text, parses nothing

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer

from app.models import Source
from app.urlsafety import is_safe_display_url


def _bib_urls(content: dict[str, Any]) -> dict[str, str]:
    return {
        b["ref"]: b["url"] for b in content.get("bibliography", []) if is_safe_display_url(b.get("url", ""))
    }


def _date_text(b: dict[str, Any]) -> str:
    if not b.get("published_date"):
        return "Publication date unknown"
    basis = (
        "page metadata"
        if b.get("published_date_basis") == "page_metadata"
        else "search provider, unconfirmed"
    )
    return f"Published {b['published_date']} ({basis})"


# ------------------------------------------------------------------ PDF


def _pdf_refs(refs: list[str], urls: dict[str, str]) -> str:
    if not refs:
        return ' <font color="#b45309"><i>(unsupported - no valid citation)</i></font>'
    parts = []
    for ref in refs:
        url = urls.get(ref)
        if url:
            parts.append(
                f'<link href="{xml_escape(url, {chr(34): "&quot;"})}" color="#4338ca">[{ref}]</link>'
            )
        else:
            parts.append(f"[{ref}]")
    return " " + " ".join(parts)


def _pdf_stmt(stmt: dict[str, Any], urls: dict[str, str]) -> str:
    text = xml_escape(stmt.get("statement", ""))
    if stmt.get("kind") == "interpretation":
        text += ' <font color="#64748b"><i>(interpretation)</i></font>'
    text += _pdf_refs(stmt.get("source_refs", []), urls)
    if stmt.get("low_overlap"):
        text += ' <font color="#b45309"><i>(low term overlap with cited text)</i></font>'
    return text


def export_pdf(content: dict[str, Any]) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=str(content.get("title", "Research report"))[:200],
        author="ResearchPilot AI",
    )
    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["BodyText"], fontSize=10, leading=14)
    small = ParagraphStyle(
        "small", parent=body, fontSize=8.5, leading=11, textColor=colors.HexColor("#475569")
    )
    quote = ParagraphStyle(
        "quote", parent=body, leftIndent=10, textColor=colors.HexColor("#334155"), fontSize=9.5
    )
    h1, h2, h3 = styles["Title"], styles["Heading2"], styles["Heading3"]
    urls = _bib_urls(content)
    story: list[Any] = [Paragraph(xml_escape(content.get("title") or "Research report"), h1)]
    story.append(Paragraph(xml_escape(content.get("notice", "")), small))
    story.append(Spacer(1, 6))

    def heading(text: str) -> None:
        story.append(Paragraph(xml_escape(text), h2))

    def bullets(items: list[str]) -> None:
        if items:
            story.append(
                ListFlowable(
                    [ListItem(Paragraph(i, body)) for i in items], bulletType="bullet", leftIndent=12
                )
            )

    heading("Research question")
    story.append(Paragraph(xml_escape(content.get("question", "")), body))
    if content.get("objectives"):
        bullets([xml_escape(o) for o in content["objectives"]])
    if content.get("executive_summary"):
        es = content["executive_summary"]
        heading("Executive summary")
        story.append(Paragraph(xml_escape(es["text"]) + _pdf_refs(es["source_refs"], urls), body))
    heading("Methodology")
    story.append(Paragraph(xml_escape(content.get("methodology", "")), body))
    if content.get("key_findings"):
        heading("Key findings")
        bullets([_pdf_stmt(s, urls) for s in content["key_findings"]])
    if content.get("topics"):
        heading("Topic-by-topic analysis")
        for topic in content["topics"]:
            story.append(Paragraph(xml_escape(topic["name"]), h3))
            if topic.get("objective"):
                story.append(Paragraph(f"<i>Objective:</i> {xml_escape(topic['objective'])}", body))
            if topic.get("analysis"):
                story.append(Paragraph(xml_escape(topic["analysis"]), body))
            for key, label in (
                ("findings", "Findings"),
                ("agreements", "Agreement between sources"),
                ("contradictions", "Contradictions"),
            ):
                if topic.get(key):
                    story.append(Paragraph(f"<b>{label}</b>", body))
                    bullets([_pdf_stmt(s, urls) for s in topic[key]])
            if topic.get("evidence"):
                story.append(Paragraph("<b>Supporting evidence (verbatim excerpts)</b>", body))
                for ev in topic["evidence"]:
                    story.append(
                        Paragraph(
                            f"“{xml_escape(ev['excerpt'])}”" + _pdf_refs([ev["source_ref"]], urls), quote
                        )
                    )
                    story.append(Spacer(1, 3))
    if content.get("trends"):
        heading("Trends")
        bullets([_pdf_stmt(s, urls) for s in content["trends"]])
    if content.get("contradictory_evidence"):
        heading("Contradictory evidence")
        bullets([_pdf_stmt(s, urls) for s in content["contradictory_evidence"]])
    if content.get("recommendations"):
        heading("Recommendations")
        bullets([_pdf_stmt(s, urls) for s in content["recommendations"]])
    if content.get("limitations"):
        heading("Limitations")
        bullets([xml_escape(x) for x in content["limitations"]])
    gaps = (content.get("open_questions") or []) + (content.get("missing_information") or [])
    if gaps:
        heading("Open questions and missing information")
        bullets([xml_escape(x) for x in gaps])
    if content.get("conclusion"):
        c = content["conclusion"]
        heading("Conclusion")
        story.append(Paragraph(xml_escape(c["text"]) + _pdf_refs(c["source_refs"], urls), body))
    heading("Source bibliography")
    for b in content.get("bibliography", []):
        url = b.get("url", "")
        link = (
            f'<link href="{xml_escape(url, {chr(34): "&quot;"})}" color="#4338ca">{xml_escape(url)}</link>'
            if is_safe_display_url(url)
            else xml_escape(url)
        )
        story.append(
            Paragraph(
                f"<b>[{b['ref']}]</b> {xml_escape(b.get('title', ''))}. {xml_escape(b.get('domain', ''))}. "
                f"{_date_text(b)}. Retrieved {xml_escape((b.get('retrieved_at') or '')[:10])}. {link}",
                small,
            )
        )
        story.append(Spacer(1, 2))
    stats = content.get("citation_stats", {})
    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            f"Citation check: {stats.get('cited_statements', 0)} of {stats.get('statements', 0)} statements cite at "
            f"least one valid source; {stats.get('invalid_citations_removed', 0)} invalid citation(s) removed.",
            small,
        )
    )
    doc.build(story)
    return buffer.getvalue()


# ------------------------------------------------------------------ DOCX


def _add_hyperlink(paragraph: Any, url: str, text: str) -> None:
    part = paragraph.part
    r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "4338CA")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.append(color)
    rpr.append(underline)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _docx_refs(paragraph: Any, refs: list[str], urls: dict[str, str]) -> None:
    if not refs:
        r = paragraph.add_run(" (unsupported - no valid citation)")
        r.italic = True
        r.font.highlight_color = WD_COLOR_INDEX.YELLOW
        return
    for ref in refs:
        paragraph.add_run(" ")
        if ref in urls:
            _add_hyperlink(paragraph, urls[ref], f"[{ref}]")
        else:
            paragraph.add_run(f"[{ref}]")


def _docx_stmt(doc: Any, stmt: dict[str, Any], urls: dict[str, str]) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.add_run(stmt.get("statement", ""))
    if stmt.get("kind") == "interpretation":
        r = p.add_run(" (interpretation)")
        r.italic = True
        r.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
    _docx_refs(p, stmt.get("source_refs", []), urls)
    if stmt.get("low_overlap"):
        r = p.add_run(" (low term overlap with cited text)")
        r.italic = True


def export_docx(content: dict[str, Any]) -> bytes:
    doc = Document()
    doc.core_properties.title = str(content.get("title", "Research report"))[:200]
    doc.core_properties.author = "ResearchPilot AI"
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    urls = _bib_urls(content)
    doc.add_heading(content.get("title") or "Research report", level=0)
    if content.get("notice"):
        doc.add_paragraph().add_run(content["notice"]).italic = True
    doc.add_heading("Research question", level=1)
    doc.add_paragraph(content.get("question", ""))
    for o in content.get("objectives") or []:
        doc.add_paragraph(o, style="List Bullet")
    if content.get("executive_summary"):
        es = content["executive_summary"]
        doc.add_heading("Executive summary", level=1)
        p = doc.add_paragraph(es["text"])
        _docx_refs(p, es["source_refs"], urls)
    doc.add_heading("Methodology", level=1)
    doc.add_paragraph(content.get("methodology", ""))
    if content.get("key_findings"):
        doc.add_heading("Key findings", level=1)
        for s in content["key_findings"]:
            _docx_stmt(doc, s, urls)
    if content.get("topics"):
        doc.add_heading("Topic-by-topic analysis", level=1)
        for topic in content["topics"]:
            doc.add_heading(topic["name"], level=2)
            if topic.get("objective"):
                p = doc.add_paragraph()
                p.add_run("Objective: ").italic = True
                p.add_run(topic["objective"])
            if topic.get("analysis"):
                doc.add_paragraph(topic["analysis"])
            for key, label in (
                ("findings", "Findings"),
                ("agreements", "Agreement between sources"),
                ("contradictions", "Contradictions"),
            ):
                if topic.get(key):
                    doc.add_paragraph().add_run(label).bold = True
                    for s in topic[key]:
                        _docx_stmt(doc, s, urls)
            if topic.get("evidence"):
                doc.add_paragraph().add_run("Supporting evidence (verbatim excerpts)").bold = True
                for ev in topic["evidence"]:
                    p = doc.add_paragraph(style="Intense Quote")
                    p.add_run(f"“{ev['excerpt']}”")
                    _docx_refs(p, [ev["source_ref"]], urls)
    for key, label in (
        ("trends", "Trends"),
        ("contradictory_evidence", "Contradictory evidence"),
        ("recommendations", "Recommendations"),
    ):
        if content.get(key):
            doc.add_heading(label, level=1)
            for s in content[key]:
                _docx_stmt(doc, s, urls)
    if content.get("limitations"):
        doc.add_heading("Limitations", level=1)
        for x in content["limitations"]:
            doc.add_paragraph(x, style="List Bullet")
    gaps = (content.get("open_questions") or []) + (content.get("missing_information") or [])
    if gaps:
        doc.add_heading("Open questions and missing information", level=1)
        for x in gaps:
            doc.add_paragraph(x, style="List Bullet")
    if content.get("conclusion"):
        c = content["conclusion"]
        doc.add_heading("Conclusion", level=1)
        p = doc.add_paragraph(c["text"])
        _docx_refs(p, c["source_refs"], urls)
    doc.add_heading("Source bibliography", level=1)
    for b in content.get("bibliography", []):
        p = doc.add_paragraph()
        p.add_run(f"[{b['ref']}] ").bold = True
        p.add_run(
            f"{b.get('title', '')}. {b.get('domain', '')}. {_date_text(b)}. "
            f"Retrieved {(b.get('retrieved_at') or '')[:10]}. "
        )
        url = b.get("url", "")
        if is_safe_display_url(url):
            _add_hyperlink(p, url, url)
        else:
            p.add_run(url)
    stats = content.get("citation_stats", {})
    end = doc.add_paragraph()
    end.add_run(
        f"Citation check: {stats.get('cited_statements', 0)} of {stats.get('statements', 0)} statements cite at "
        f"least one valid source; {stats.get('invalid_citations_removed', 0)} invalid citation(s) removed."
    ).italic = True
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


# ------------------------------------------------------------------- CSV

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value: Any) -> str:
    """Neutralise spreadsheet formula injection (CWE-1236)."""
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def export_sources_csv(sources: list[Source], ref_by_id: dict[str, str] | None = None) -> bytes:
    ref_by_id = ref_by_id or {}
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_MINIMAL)
    writer.writerow(
        [
            "citation_ref",
            "title",
            "url",
            "domain",
            "publisher",
            "published_date",
            "published_date_basis",
            "retrieved_at",
            "category",
            "relevance_score",
            "accessibility_status",
            "user_rating",
            "is_saved",
            "excluded_from_report",
            "duplicate",
            "notes",
            "excerpt",
        ]
    )
    for s in sources:
        writer.writerow(
            [
                csv_safe(v)
                for v in (
                    ref_by_id.get(s.id, ""),
                    s.title,
                    s.url,
                    s.domain,
                    s.publisher,
                    s.published_date.isoformat() if s.published_date else "",
                    s.published_date_basis or "",
                    s.retrieved_at.isoformat() if s.retrieved_at else "",
                    s.category,
                    f"{s.relevance_score:.3f}",
                    s.accessibility_status,
                    s.user_rating or "",
                    s.is_saved,
                    s.excluded_from_report,
                    bool(s.duplicate_of_id),
                    s.notes,
                    s.excerpt,
                )
            ]
        )
    return ("﻿" + out.getvalue()).encode("utf-8")
