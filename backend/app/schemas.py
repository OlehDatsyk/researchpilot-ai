"""API request/response models (Pydantic v2)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

Role = Literal["owner", "admin", "researcher", "viewer"]
Depth = Literal["quick", "standard", "deep"]
Category = Literal["news", "academic", "government", "organization", "company", "reference", "blog", "other"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _strip(value: str) -> str:
    return value.strip()


# ------------------------------------------------------------------ auth


class PasswordMixin(BaseModel):
    @staticmethod
    def check_password(value: str) -> str:
        if len(value) < 10:
            raise ValueError("Password must be at least 10 characters")
        if len(value) > 256:
            raise ValueError("Password is too long")
        if value.isdigit() or value.isalpha():
            raise ValueError("Password must mix letters with numbers or symbols")
        return value


class RegisterRequest(PasswordMixin):
    email: EmailStr
    password: str
    full_name: str = Field(default="", max_length=120)
    workspace_name: str = Field(default="", max_length=120)

    @field_validator("password")
    @classmethod
    def _pw(cls, v: str) -> str:
        return cls.check_password(v)

    @field_validator("full_name", "workspace_name")
    @classmethod
    def _s(cls, v: str) -> str:
        return _strip(v)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(PasswordMixin):
    token: str = Field(min_length=20, max_length=200)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v: str) -> str:
        return cls.check_password(v)


class ChangePasswordRequest(PasswordMixin):
    current_password: str = Field(max_length=256)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def _pw(cls, v: str) -> str:
        return cls.check_password(v)


class UserOut(ORM):
    id: str
    email: str
    full_name: str
    created_at: datetime


class UpdateProfileRequest(BaseModel):
    full_name: str = Field(max_length=120)

    @field_validator("full_name")
    @classmethod
    def _s(cls, v: str) -> str:
        return _strip(v)


class DeleteAccountRequest(BaseModel):
    password: str = Field(max_length=256)


# ------------------------------------------------------------- workspaces


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)

    @field_validator("name")
    @classmethod
    def _s(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        return v


class WorkspaceUpdate(WorkspaceCreate):
    pass


class WorkspaceOut(ORM):
    id: str
    name: str
    description: str
    created_at: datetime
    role: Role | None = None


class MemberOut(BaseModel):
    id: str
    user_id: str
    email: str
    full_name: str
    role: Role
    created_at: datetime


class MemberAdd(BaseModel):
    email: EmailStr
    role: Role = "researcher"


class MemberUpdate(BaseModel):
    role: Role


# --------------------------------------------------------------- projects


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    question: str = Field(min_length=10, max_length=2000)
    objectives: list[str] = Field(default_factory=list, max_length=10)
    depth: Depth = "standard"
    source_categories: list[Category] = Field(default_factory=list, max_length=8)
    instructions: str = Field(default="", max_length=2000)

    @field_validator("title", "question", "instructions")
    @classmethod
    def _s(cls, v: str) -> str:
        return v.strip()

    @field_validator("objectives")
    @classmethod
    def _objectives(cls, v: list[str]) -> list[str]:
        clean = [o.strip()[:300] for o in v if o and o.strip()]
        return clean[:10]

    @field_validator("source_categories")
    @classmethod
    def _cats(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    question: str | None = Field(default=None, min_length=10, max_length=2000)
    objectives: list[str] | None = Field(default=None, max_length=10)
    depth: Depth | None = None
    source_categories: list[Category] | None = Field(default=None, max_length=8)
    instructions: str | None = Field(default=None, max_length=2000)

    @field_validator("objectives")
    @classmethod
    def _objectives(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return [o.strip()[:300] for o in v if o and o.strip()][:10]


class ProjectOut(ORM):
    id: str
    workspace_id: str
    title: str
    question: str
    objectives: list[str]
    depth: Depth
    source_categories: list[str]
    instructions: str
    status: str
    created_at: datetime
    updated_at: datetime
    source_count: int = 0
    report_id: str | None = None
    latest_run: RunSummary | None = None


class TaskOut(ORM):
    id: str
    step_key: str
    step_order: int
    title: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    detail: str
    error: str | None


class RunSummary(ORM):
    id: str
    status: str
    depth: str
    progress: int
    current_step: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_message: str | None


class RunOut(RunSummary):
    project_id: str
    ai_provider: str | None
    ai_model: str | None
    search_provider: str | None
    stats: dict[str, Any]
    limitations: list[str]
    attempt: int
    cancel_requested: bool
    pause_requested: bool
    tasks: list[TaskOut] = Field(default_factory=list)


class SearchQueryOut(ORM):
    id: str
    project_id: str
    query_text: str
    subtopic: str
    provider: str
    status: str
    result_count: int
    error: str | None
    created_at: datetime


# ---------------------------------------------------------------- sources


class SourceOut(ORM):
    id: str
    project_id: str
    title: str
    url: str
    domain: str
    publisher: str
    published_date: date | None
    published_date_basis: str | None
    retrieved_at: datetime
    excerpt: str
    page_excerpt: str
    category: str
    relevance_score: float
    provider_rank: int | None
    accessibility_status: str
    http_status: int | None
    accessibility_checked_at: datetime | None
    user_rating: str | None
    notes: str
    is_saved: bool
    excluded_from_report: bool
    duplicate_of_id: str | None
    created_at: datetime
    project_title: str | None = None
    cited_in_report: bool = False


class SourceUpdate(BaseModel):
    notes: str | None = Field(default=None, max_length=5000)
    is_saved: bool | None = None
    excluded_from_report: bool | None = None
    user_rating: Literal["useful", "unreliable"] | None = None
    clear_rating: bool = False


class SourcePage(BaseModel):
    items: list[SourceOut]
    total: int
    page: int
    page_size: int


class EvidenceOut(ORM):
    id: str
    source_id: str
    topic: str
    excerpt: str
    selection_method: str


class FindingOut(ORM):
    id: str
    topic: str
    finding_type: str
    statement: str
    is_interpretation: bool
    source_ids: list[str]
    support_level: str


# ------------------------------------------------------------ collections


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)

    @field_validator("name")
    @classmethod
    def _s(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required")
        return v


class CollectionOut(ORM):
    id: str
    name: str
    description: str
    created_at: datetime
    source_count: int = 0


class CollectionSourceAdd(BaseModel):
    source_id: str = Field(max_length=36)


# ---------------------------------------------------------------- reports


class ReportOut(ORM):
    id: str
    project_id: str
    run_id: str | None
    title: str
    generation_mode: str
    content: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class ReportSummary(ORM):
    id: str
    project_id: str
    run_id: str | None
    title: str
    generation_mode: str
    created_at: datetime


# ------------------------------------------------------------------- chat


class ConversationCreate(BaseModel):
    title: str = Field(default="", max_length=200)


class ConversationOut(ORM):
    id: str
    project_id: str
    title: str
    created_at: datetime


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)

    @field_validator("content")
    @classmethod
    def _s(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Message is empty")
        return v


class MessageOut(ORM):
    id: str
    role: str
    content: str
    payload: dict[str, Any]
    created_at: datetime


ProjectOut.model_rebuild()
