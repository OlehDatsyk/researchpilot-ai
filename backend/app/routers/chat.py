"""Follow-up research chat grounded in a project's collected evidence."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.ai import AIProviderError, get_ai_provider
from app.ai.prompts import CHAT_RULES, chat_prompt, sanitize_untrusted
from app.ai.schemas import ChatAnswer
from app.config import Settings
from app.db import get_db
from app.deps import WorkspaceContext, get_project_or_404, researcher, settings_dep, viewer
from app.models import Conversation, EvidenceItem, Message, ResearchProject, Source
from app.ratelimit import enforce
from app.research.text import overlap_ratio, term_set
from app.schemas import ConversationCreate, ConversationOut, MessageCreate, MessageOut
from app.urlsafety import is_safe_display_url
from app.usage import check_chat_quota, record_usage

router = APIRouter(prefix="/api/workspaces/{workspace_id}/projects/{project_id}", tags=["chat"])

MAX_EVIDENCE = 24


def _get_conversation(db: Session, project: ResearchProject, conversation_id: str) -> Conversation:
    conv = db.scalar(
        select(Conversation).where(Conversation.id == conversation_id, Conversation.project_id == project.id)
    )
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


def retrieve_evidence(
    db: Session, project: ResearchProject, question: str
) -> tuple[list[dict[str, object]], dict[str, Source]]:
    """Rank this project's evidence/sources by word overlap with the question (no embeddings, no cost)."""
    sources = {
        s.id: s
        for s in db.scalars(
            select(Source).where(
                Source.project_id == project.id,
                Source.duplicate_of_id.is_(None),
                Source.excluded_from_report.is_(False),
            )
        )
    }
    terms = term_set(f"{question} {project.question}")
    candidates: list[tuple[float, str, str, str]] = []  # score, source_id, topic, text
    for ev in db.scalars(select(EvidenceItem).where(EvidenceItem.project_id == project.id)):
        if ev.source_id in sources:
            candidates.append((overlap_ratio(terms, ev.excerpt) + 0.05, ev.source_id, ev.topic, ev.excerpt))
    for s in sources.values():
        text = f"{s.excerpt}\n{s.page_excerpt}".strip()
        if text:
            candidates.append((overlap_ratio(terms, f"{s.title} {text}"), s.id, "", text[:1500]))
    candidates.sort(key=lambda c: (-c[0], c[1]))
    ref_of: dict[str, str] = {}
    by_ref: dict[str, Source] = {}
    items: list[dict[str, object]] = []
    for score, source_id, topic, text in candidates:
        if len(items) >= MAX_EVIDENCE:
            break
        if score <= 0 and items:
            break
        if source_id not in ref_of:
            ref = f"S{len(ref_of) + 1}"
            ref_of[source_id] = ref
            by_ref[ref] = sources[source_id]
        s = sources[source_id]
        items.append(
            {
                "ref": ref_of[source_id],
                "topic": topic,
                "title": sanitize_untrusted(s.title, 300),
                "domain": s.domain,
                "published_date": s.published_date.isoformat() if s.published_date else None,
                "text": sanitize_untrusted(text, 1500),
            }
        )
    return items, by_ref


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    project_id: str, ctx: WorkspaceContext = Depends(viewer), db: Session = Depends(get_db)
) -> list[Conversation]:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    return list(
        db.scalars(
            select(Conversation)
            .where(Conversation.project_id == project.id)
            .order_by(Conversation.created_at.desc())
        )
    )


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(
    project_id: str,
    body: ConversationCreate,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Conversation:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    conv = Conversation(
        workspace_id=ctx.workspace.id,
        project_id=project.id,
        created_by_id=ctx.user.id,
        title=body.title.strip() or f"Questions about {project.title}"[:200],
    )
    db.add(conv)
    db.commit()
    return conv


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    project_id: str,
    conversation_id: str,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    db.delete(_get_conversation(db, project, conversation_id))
    db.commit()
    return Response(status_code=204)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(
    project_id: str,
    conversation_id: str,
    ctx: WorkspaceContext = Depends(viewer),
    db: Session = Depends(get_db),
) -> list[Message]:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    conv = _get_conversation(db, project, conversation_id)
    return list(
        db.scalars(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at))
    )


@router.post("/conversations/{conversation_id}/messages", response_model=list[MessageOut], status_code=201)
def send_message(
    project_id: str,
    conversation_id: str,
    body: MessageCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(researcher),
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> list[Message]:
    project = get_project_or_404(db, ctx.workspace.id, project_id)
    conv = _get_conversation(db, project, conversation_id)
    ai = get_ai_provider(settings)
    if ai is None:
        raise HTTPException(
            status_code=503,
            detail="Research chat needs an AI provider. Set OPENAI_API_KEY, ANTHROPIC_API_KEY or GEMINI_API_KEY.",
        )
    enforce(f"chat:{ctx.user.id}", 20)
    check_chat_quota(db, settings, ctx.user.id)
    evidence, by_ref = retrieve_evidence(db, project, body.content)
    history = [
        {"role": m.role, "content": m.content}
        for m in db.scalars(
            select(Message)
            .where(Message.conversation_id == conv.id)
            .order_by(Message.created_at.desc())
            .limit(6)
        )
    ][::-1]
    user_msg = Message(
        conversation_id=conv.id, user_id=ctx.user.id, role="user", content=body.content, payload={}
    )
    db.add(user_msg)
    db.flush()
    if not evidence:
        answer_payload = {
            "evidence_sufficient": False,
            "evidence_statements": [],
            "interpretation": "",
            "citations": [],
            "notice": "This project has no collected evidence yet. Run research first.",
        }
        reply = Message(
            conversation_id=conv.id,
            role="assistant",
            payload=answer_payload,
            content="This project has no collected sources yet, so I cannot answer from evidence. "
            "Run the research first, then ask again.",
        )
        db.add(reply)
        db.commit()
        return [user_msg, reply]

    def on_usage(provider: str, model: str, inp: int | None, out: int | None, ok: bool) -> None:
        record_usage(
            db,
            settings,
            workspace_id=ctx.workspace.id,
            user_id=ctx.user.id,
            kind="ai_request",
            provider=provider,
            model=model,
            purpose="chat",
            success=ok,
            input_tokens=inp,
            output_tokens=out,
        )

    try:
        result = ai.generate(
            CHAT_RULES,
            chat_prompt(body.content, project.question, history, evidence),
            ChatAnswer,
            max_tokens=2000,
            on_usage=on_usage,
            purpose="chat",
        )
    except AIProviderError as exc:
        db.commit()  # keep the user message and usage records
        raise HTTPException(status_code=502, detail=f"The AI provider could not answer: {exc}") from exc
    answer = result.parsed
    statements = []
    removed = 0
    cited_refs: list[str] = []
    for stmt in answer.evidence_statements[:12]:
        refs = []
        for ref in stmt.source_refs:
            ref = ref.strip().upper()
            if ref in by_ref:
                refs.append(ref)
                if ref not in cited_refs:
                    cited_refs.append(ref)
            else:
                removed += 1
        statements.append(
            {
                "statement": sanitize_untrusted(stmt.statement, 2000),
                "source_refs": refs,
                "supported": bool(refs),
            }
        )
    citations = [
        {
            "ref": ref,
            "source_id": by_ref[ref].id,
            "title": by_ref[ref].title,
            "url": by_ref[ref].url if is_safe_display_url(by_ref[ref].url) else "",
            "domain": by_ref[ref].domain,
        }
        for ref in cited_refs
    ]
    payload = {
        "evidence_sufficient": answer.evidence_sufficient and bool(cited_refs),
        "evidence_statements": statements,
        "interpretation": sanitize_untrusted(answer.interpretation, 3000),
        "citations": citations,
        "invalid_citations_removed": removed,
        "provider": result.provider,
        "model": result.model,
    }
    reply = Message(
        conversation_id=conv.id,
        role="assistant",
        content=sanitize_untrusted(answer.answer, 6000),
        payload=payload,
    )
    db.add(reply)
    audit.record(
        db,
        "chat.message",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace.id,
        target_type="conversation",
        target_id=conv.id,
        request=request,
    )
    db.commit()
    return [user_msg, reply]
