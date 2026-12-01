"""Structured output models requested from the AI providers."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PlanSubtopic(BaseModel):
    name: str
    objective: str = ""


class PlanQuery(BaseModel):
    query: str
    subtopic: str = ""


class ResearchPlan(BaseModel):
    interpretation: str
    subtopics: list[PlanSubtopic] = Field(default_factory=list)
    queries: list[PlanQuery] = Field(default_factory=list)


class EvidenceSelection(BaseModel):
    topic: str
    source_ref: str
    excerpt: str = Field(description="Exact text copied verbatim from the source text")


class EvidenceGrouping(BaseModel):
    items: list[EvidenceSelection] = Field(default_factory=list)


class CitedStatement(BaseModel):
    statement: str
    source_refs: list[str] = Field(default_factory=list)
    kind: Literal["evidence", "interpretation"] = "evidence"


class CitedText(BaseModel):
    text: str = ""
    source_refs: list[str] = Field(default_factory=list)


class TopicAnalysis(BaseModel):
    topic: str
    analysis: str = ""
    findings: list[CitedStatement] = Field(default_factory=list)
    agreements: list[CitedStatement] = Field(default_factory=list)
    contradictions: list[CitedStatement] = Field(default_factory=list)


class EvidenceAnalysis(BaseModel):
    topics: list[TopicAnalysis] = Field(default_factory=list)
    trends: list[CitedStatement] = Field(default_factory=list)


class GapAnalysis(BaseModel):
    open_questions: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class ReportSynthesis(BaseModel):
    executive_summary: CitedText = Field(default_factory=CitedText)
    key_findings: list[CitedStatement] = Field(default_factory=list)
    recommendations: list[CitedStatement] = Field(default_factory=list)
    conclusion: CitedText = Field(default_factory=CitedText)
    limitations: list[str] = Field(default_factory=list)


class ChatAnswer(BaseModel):
    answer: str
    evidence_statements: list[CitedStatement] = Field(default_factory=list)
    interpretation: str = ""
    evidence_sufficient: bool = True
