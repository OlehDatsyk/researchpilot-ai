"""Report finalisation (citation validation) and Markdown rendering.

``finalize_report`` is a pure function: it takes the raw report produced by
the pipeline (statements with the source refs the model *claimed*) and the
current state of the project's sources, and returns the published report:

* refs that do not exist, point to removed sources or to duplicates are dropped;
* each statement gets a ``support_level``:
    - ``multiple_sources``: cited by >= 2 sources from different domains
    - ``single_source``: cited by one source (or several from one domain)
    - ``no_citation``: no valid citation - shown to users as *unsupported*
* ``low_overlap`` flags statements whose key terms barely appear in the cited
  text (a lexical heuristic that catches some mis-citations; it is not proof
  that a claim is true or false).
"""

from __future__ import annotations

import re
from typing import Any

from app.research.text import overlap_ratio, term_set

SUPPORT_LABELS = {
    "multiple_sources": "Cited by multiple sources",
    "single_source": "Cited by one source",
    "no_citation": "Unsupported - no valid citation",
}


def _finalize_statement(
    stmt: dict[str, Any], sources: dict[str, dict[str, Any]], stats: dict[str, int]
) -> dict[str, Any]:
    refs = [str(r).strip().upper() for r in stmt.get("source_refs") or [] if isinstance(r, str)]
    seen: list[str] = []
    for ref in refs:
        if ref in seen:
            continue
        info = sources.get(ref)
        if info is None or info.get("excluded") or info.get("duplicate"):
            stats["invalid_citations_removed"] += 1
            continue
        seen.append(ref)
    statement = str(stmt.get("statement") or stmt.get("text") or "").strip()
    domains = {sources[r]["domain"] for r in seen}
    if not seen:
        level = "no_citation"
    elif len(domains) >= 2:
        level = "multiple_sources"
    else:
        level = "single_source"
    cited_text = " ".join(f"{sources[r].get('title', '')} {sources[r].get('text', '')}" for r in seen)
    terms = term_set(statement)
    overlap = overlap_ratio(terms, cited_text) if seen and terms else None
    stats["statements"] += 1
    if seen:
        stats["cited_statements"] += 1
    else:
        stats["unsupported_statements"] += 1
    return {
        "statement": statement,
        "kind": stmt.get("kind") if stmt.get("kind") in ("evidence", "interpretation") else "evidence",
        "source_refs": seen,
        "support_level": level,
        "low_overlap": bool(overlap is not None and overlap < 0.2),
    }


def _finalize_text(
    block: dict[str, Any] | None, sources: dict[str, dict[str, Any]], stats: dict[str, int]
) -> dict[str, Any] | None:
    if not block or not str(block.get("text") or "").strip():
        return None
    item = _finalize_statement(
        {"statement": block.get("text"), "source_refs": block.get("source_refs")}, sources, stats
    )
    return {
        "text": item["statement"],
        "source_refs": item["source_refs"],
        "support_level": item["support_level"],
    }


def finalize_report(raw: dict[str, Any], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    stats = {
        "statements": 0,
        "cited_statements": 0,
        "unsupported_statements": 0,
        "invalid_citations_removed": 0,
    }

    def stmts(items: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        return [_finalize_statement(s, sources, stats) for s in items or [] if isinstance(s, dict)]

    topics = []
    supporting: list[dict[str, Any]] = []
    contradictory: list[dict[str, Any]] = []
    for topic in raw.get("topics") or []:
        evidence = [
            e
            for e in topic.get("evidence") or []
            if e.get("source_ref") in sources
            and not sources[e["source_ref"]].get("excluded")
            and not sources[e["source_ref"]].get("duplicate")
        ]
        item = {
            "name": topic.get("name", ""),
            "objective": topic.get("objective", ""),
            "analysis": topic.get("analysis", ""),
            "findings": stmts(topic.get("findings")),
            "agreements": stmts(topic.get("agreements")),
            "contradictions": stmts(topic.get("contradictions")),
            "evidence": evidence,
        }
        topics.append(item)
        supporting.extend({"topic": item["name"], **e} for e in evidence)
        contradictory.extend({"topic": item["name"], **c} for c in item["contradictions"])

    bibliography = []
    for ref, info in sorted(sources.items(), key=lambda kv: int(re.sub(r"\D", "", kv[0]) or 0)):
        if info.get("excluded") or info.get("duplicate"):
            continue
        bibliography.append(
            {
                "ref": ref,
                "source_id": info["source_id"],
                "title": info.get("title", ""),
                "url": info.get("url", ""),
                "domain": info.get("domain", ""),
                "publisher": info.get("publisher", ""),
                "published_date": info.get("published_date"),
                "published_date_basis": info.get("published_date_basis"),
                "retrieved_at": info.get("retrieved_at"),
                "accessibility_status": info.get("accessibility_status"),
                "category": info.get("category"),
            }
        )

    content = {
        "title": raw.get("title", ""),
        "question": raw.get("question", ""),
        "objectives": raw.get("objectives", []),
        "depth": raw.get("depth"),
        "depth_label": raw.get("depth_label"),
        "generated_at": raw.get("generated_at"),
        "generation_mode": raw.get("generation_mode"),
        "ai_provider": raw.get("ai_provider"),
        "ai_model": raw.get("ai_model"),
        "search_provider": raw.get("search_provider"),
        "interpretation": raw.get("interpretation", ""),
        "executive_summary": _finalize_text(raw.get("executive_summary"), sources, stats),
        "methodology": raw.get("methodology", ""),
        "key_findings": stmts(raw.get("key_findings")),
        "topics": topics,
        "trends": stmts(raw.get("trends")),
        "supporting_evidence": supporting,
        "contradictory_evidence": contradictory,
        "recommendations": stmts(raw.get("recommendations")),
        "limitations": [str(x) for x in raw.get("limitations") or []],
        "open_questions": [str(x) for x in raw.get("open_questions") or []],
        "missing_information": [str(x) for x in raw.get("missing_information") or []],
        "conclusion": _finalize_text(raw.get("conclusion"), sources, stats),
        "bibliography": bibliography,
        "citation_stats": stats,
        "notice": (
            "Generated with AI assistance from web sources. Statements marked 'interpretation' are inferences. "
            "Citations show which source the model relied on; they are not independent fact-checks. "
            "Verify important claims against the original sources."
            if raw.get("generation_mode") == "ai"
            else "No AI provider was configured: this report lists collected sources and verbatim excerpts only. "
            "It contains no synthesised findings."
        ),
    }
    return content


# ---------------------------------------------------------------- Markdown


def md_escape(text: str) -> str:
    text = str(text or "")
    text = text.replace("\\", "\\\\")
    for ch in "<>[]*_`#|":
        text = text.replace(ch, "\\" + ch)
    return re.sub(r"\s+", " ", text).strip()


def _refs_md(refs: list[str], urls: dict[str, str]) -> str:
    if not refs:
        return " *(unsupported - no valid citation)*"
    parts = []
    for ref in refs:
        url = urls.get(ref)
        parts.append(f"[{ref}]({url})" if url else f"[{ref}]")
    return " " + " ".join(parts)


def _stmt_md(stmt: dict[str, Any], urls: dict[str, str]) -> str:
    label = " *(interpretation)*" if stmt.get("kind") == "interpretation" else ""
    flag = " *(low term overlap with cited text - check source)*" if stmt.get("low_overlap") else ""
    return f"- {md_escape(stmt['statement'])}{label}{_refs_md(stmt.get('source_refs', []), urls)}{flag}"


def render_markdown(content: dict[str, Any]) -> str:
    urls = {b["ref"]: b["url"] for b in content.get("bibliography", [])}
    lines: list[str] = [f"# {md_escape(content.get('title') or 'Research report')}", ""]
    lines += [f"> {md_escape(content.get('notice', ''))}", ""]
    lines += ["## Research question", "", md_escape(content.get("question", "")), ""]
    if content.get("objectives"):
        lines += ["**Objectives**", ""] + [f"- {md_escape(o)}" for o in content["objectives"]] + [""]
    if content.get("executive_summary"):
        es = content["executive_summary"]
        lines += ["## Executive summary", "", md_escape(es["text"]) + _refs_md(es["source_refs"], urls), ""]
    lines += ["## Methodology", "", md_escape(content.get("methodology", "")), ""]
    if content.get("key_findings"):
        lines += ["## Key findings", ""] + [_stmt_md(s, urls) for s in content["key_findings"]] + [""]
    if content.get("topics"):
        lines += ["## Topic-by-topic analysis", ""]
        for topic in content["topics"]:
            lines += [f"### {md_escape(topic['name'])}", ""]
            if topic.get("objective"):
                lines += [f"*Objective:* {md_escape(topic['objective'])}", ""]
            if topic.get("analysis"):
                lines += [md_escape(topic["analysis"]), ""]
            for key, heading in (
                ("findings", "Findings"),
                ("agreements", "Agreement between sources"),
                ("contradictions", "Contradictions"),
            ):
                if topic.get(key):
                    lines += [f"**{heading}**", ""] + [_stmt_md(s, urls) for s in topic[key]] + [""]
            if topic.get("evidence"):
                lines += ["**Supporting evidence (verbatim excerpts)**", ""]
                for ev in topic["evidence"]:
                    lines.append(f'> "{md_escape(ev["excerpt"])}"{_refs_md([ev["source_ref"]], urls)}')
                    lines.append(">")
                lines.append("")
    if content.get("trends"):
        lines += ["## Trends", ""] + [_stmt_md(s, urls) for s in content["trends"]] + [""]
    if content.get("contradictory_evidence"):
        lines += ["## Contradictory evidence", ""]
        lines += [_stmt_md(s, urls) for s in content["contradictory_evidence"]] + [""]
    if content.get("recommendations"):
        lines += ["## Recommendations", ""] + [_stmt_md(s, urls) for s in content["recommendations"]] + [""]
    if content.get("limitations"):
        lines += ["## Limitations", ""] + [f"- {md_escape(x)}" for x in content["limitations"]] + [""]
    gaps = (content.get("open_questions") or []) + (content.get("missing_information") or [])
    if gaps:
        lines += (
            ["## Open questions and missing information", ""] + [f"- {md_escape(x)}" for x in gaps] + [""]
        )
    if content.get("conclusion"):
        c = content["conclusion"]
        lines += ["## Conclusion", "", md_escape(c["text"]) + _refs_md(c["source_refs"], urls), ""]
    lines += ["## Source bibliography", ""]
    for b in content.get("bibliography", []):
        date_text = "date unknown"
        if b.get("published_date"):
            basis = (
                "from page metadata"
                if b.get("published_date_basis") == "page_metadata"
                else "reported by search provider, unconfirmed"
            )
            date_text = f"published {b['published_date']} ({basis})"
        retrieved = (b.get("retrieved_at") or "")[:10]
        lines.append(
            f"- **[{b['ref']}]** {md_escape(b['title'])}. {md_escape(b['domain'])}. {date_text}. "
            f"Retrieved {retrieved}. Access check: {b.get('accessibility_status', 'not_checked')}. <{b['url']}>"
        )
    stats = content.get("citation_stats", {})
    lines += [
        "",
        "---",
        f"*Citation check: {stats.get('cited_statements', 0)} of {stats.get('statements', 0)} statements cite at least "
        f"one valid source; {stats.get('invalid_citations_removed', 0)} invalid citation(s) were removed.*",
        "",
    ]
    return "\n".join(lines)
