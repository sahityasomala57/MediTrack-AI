"""Pydantic schemas for the RAG Medicine Information Assistant and knowledge base."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SourceReference(BaseModel):
    """Citation pointing to a retrieved chunk in the medical knowledge base."""

    document_id: str
    chunk_id: str
    title: str
    source_organization: str
    source_url: str | None = None
    similarity_score: float = Field(..., ge=-1.0, le=1.0)
    excerpt: str


class MedicalDocumentIngestRequest(BaseModel):
    """Structured medical knowledge document with mandatory provenance metadata."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=3, max_length=200)
    source_organization: str = Field(..., min_length=2, max_length=120)
    source_url: str | None = Field(default=None, max_length=500)
    publication_date: date | None = None
    content: str = Field(..., min_length=20, max_length=200_000)

    @field_validator("title", "source_organization", "content")
    @classmethod
    def clean_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class MedicalDocumentResponse(BaseModel):
    """Public metadata for an ingested medical knowledge document."""

    id: str
    title: str
    source_organization: str
    source_url: str | None = None
    publication_date: date | None = None
    chunk_count: int = 0
    uploaded_at: datetime


class ChatRequest(BaseModel):
    """User question sent to the educational medicine information assistant."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=3, max_length=1500)
    conversation_id: str | None = None

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Question must contain at least 3 characters.")
        return cleaned


class ChatMessage(BaseModel):
    """Single message turn stored in a user's conversation history."""

    role: str
    content: str
    sources: list[SourceReference] = Field(default_factory=list)
    insufficient_evidence: bool = False
    created_at: datetime


class ChatResponse(BaseModel):
    """Assistant answer grounded in retrieved medical sources."""

    conversation_id: str
    question: str
    answer: str
    sources: list[SourceReference] = Field(default_factory=list)
    insufficient_evidence: bool = False
    model: str | None = None
    safety_disclaimer: str = (
        "This response provides general educational information only and is not "
        "a substitute for professional medical advice, diagnosis, or treatment. "
        "Consult a qualified doctor or pharmacist for personal medical decisions."
    )


class ConversationSummaryResponse(BaseModel):
    """Summary item for listing a user's assistant conversations."""

    id: str
    owner_user_id: str
    title: str
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(BaseModel):
    """Full conversation history owned by the authenticated user."""

    id: str
    owner_user_id: str
    title: str
    messages: list[ChatMessage]
    created_at: datetime
    updated_at: datetime


class FeedbackRequest(BaseModel):
    """User feedback on an assistant conversation."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    rating: int = Field(..., ge=1, le=5)
    helpful: bool
    comment: str | None = Field(default=None, max_length=1000)


class FeedbackResponse(BaseModel):
    """Stored feedback confirmation."""

    id: str
    owner_user_id: str
    conversation_id: str
    rating: int
    helpful: bool
    comment: str | None = None
    created_at: datetime
