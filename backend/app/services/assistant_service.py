"""RAG-powered educational Medicine Information Assistant (Groq Cloud + FAISS)."""

import logging
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from pymongo import DESCENDING, ReturnDocument

from app.config import settings
from app.database import get_collection
from app.schemas.assistant import (
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    FeedbackRequest,
    FeedbackResponse,
    SourceReference,
)
from app.services.embedding_service import embed_query
from app.services.vector_store_service import search_similar

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are MediTrack AI's educational Medicine Information Assistant.\n"
    "Rules you must ALWAYS follow:\n"
    "1. Answer ONLY using the provided reference context. Do not invent facts, "
    "sources, drug interactions, or contraindications.\n"
    "2. Provide general educational information only. Distinguish clearly between "
    "general information and personal medical advice.\n"
    "3. NEVER prescribe medicines, diagnose conditions, or recommend changing, "
    "starting, or stopping any dosage or medication.\n"
    "4. If the provided context does not contain enough reliable information to "
    "answer the question, state clearly that reliable information was not found "
    "in the available sources.\n"
    "5. Always remind the user to consult a qualified doctor or pharmacist for "
    "personal medical decisions."
)

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "I could not find enough reliable information in the currently indexed "
    "medical knowledge base to answer this question accurately. Please consult "
    "a qualified doctor or pharmacist for guidance."
)


def _parse_object_id(value: str, label: str = "conversation_id") -> ObjectId:
    try:
        return ObjectId(value)
    except InvalidId as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format.",
        ) from exc


async def retrieve_relevant_sources(question: str) -> list[SourceReference]:
    """Embed question with E5 query prefix and fetch matching MongoDB chunks."""
    query_vec = embed_query(question)
    hits = search_similar(query_vec)
    if not hits:
        return []

    chunk_oids: list[ObjectId] = []
    score_by_id: dict[str, float] = {}
    for chunk_id, score in hits:
        try:
            oid = ObjectId(chunk_id)
            chunk_oids.append(oid)
            score_by_id[chunk_id] = score
        except InvalidId:
            continue

    if not chunk_oids:
        return []

    docs = await get_collection("medical_chunks").find(
        {"_id": {"$in": chunk_oids}}
    ).to_list(length=None)
    doc_by_id = {str(doc["_id"]): doc for doc in docs}

    sources: list[SourceReference] = []
    for chunk_id, score in hits:
        doc = doc_by_id.get(chunk_id)
        if doc is None:
            continue
        text = doc["text"]
        excerpt = text[:280].strip() + ("..." if len(text) > 280 else "")
        sources.append(
            SourceReference(
                document_id=doc["document_id"],
                chunk_id=chunk_id,
                title=doc["title"],
                source_organization=doc["source_organization"],
                source_url=doc.get("source_url"),
                similarity_score=score,
                excerpt=excerpt,
            )
        )
    return sources


def _build_context_prompt(question: str, sources: list[SourceReference]) -> str:
    blocks = []
    for idx, src in enumerate(sources, start=1):
        url_line = f"URL: {src.source_url}\n" if src.source_url else ""
        blocks.append(
            f"[Source {idx}] {src.title} ({src.source_organization})\n"
            f"{url_line}"
            f"Excerpt: {src.excerpt}"
        )
    context_text = "\n\n".join(blocks)
    return (
        f"Reference Context:\n{context_text}\n\n"
        f"User Question: {question}\n\n"
        "Answer using ONLY the reference context above. Cite sources like [Source 1]."
    )


async def call_groq_llm(prompt: str) -> str:
    """Call Groq Cloud API with timeout and graceful failure handling."""
    if not settings.GROQ_API_KEY or not settings.GROQ_API_KEY.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI assistant is not configured (missing GROQ_API_KEY).",
        )

    try:
        from groq import APITimeoutError, AsyncGroq, GroqError, RateLimitError
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Groq client library is not installed.",
        ) from exc

    client = AsyncGroq(
        api_key=settings.GROQ_API_KEY,
        timeout=settings.GROQ_TIMEOUT_SECONDS,
    )
    try:
        completion = await client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=700,
        )
        content = completion.choices[0].message.content or ""
        if not content.strip():
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI provider returned an empty response.",
            )
        return content.strip()
    except RateLimitError as exc:
        logger.warning("Groq API rate limit encountered.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="AI service is temporarily rate-limited. Please try again shortly.",
        ) from exc
    except APITimeoutError as exc:
        logger.warning("Groq API request timed out.")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="AI service request timed out. Please try again.",
        ) from exc
    except GroqError as exc:
        logger.warning("Groq API error occurred.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to generate AI response at this time.",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Unexpected AI provider failure.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to generate AI response at this time.",
        ) from exc


async def ask_assistant(
    owner_user_id: str,
    payload: ChatRequest,
) -> ChatResponse:
    """Run RAG pipeline, enforce safety fallback, and persist conversation."""
    sources = await retrieve_relevant_sources(payload.question)

    if not sources:
        answer = INSUFFICIENT_EVIDENCE_MESSAGE
        insufficient = True
        used_model: str | None = None
    else:
        prompt = _build_context_prompt(payload.question, sources)
        answer = await call_groq_llm(prompt)
        insufficient = False
        used_model = settings.GROQ_MODEL

    now = datetime.now(UTC)
    user_msg = ChatMessage(
        role="user",
        content=payload.question,
        sources=[],
        insufficient_evidence=False,
        created_at=now,
    ).model_dump()
    assistant_msg = ChatMessage(
        role="assistant",
        content=answer,
        sources=sources,
        insufficient_evidence=insufficient,
        created_at=now,
    ).model_dump()

    history_col = get_collection("chat_history")

    if payload.conversation_id:
        conv_oid = _parse_object_id(payload.conversation_id)
        updated = await history_col.find_one_and_update(
            {"_id": conv_oid, "owner_user_id": owner_user_id},
            {
                "$push": {"messages": {"$each": [user_msg, assistant_msg]}},
                "$set": {"updated_at": now},
            },
            return_document=ReturnDocument.AFTER,
        )
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        conversation_id = str(updated["_id"])
    else:
        title = payload.question[:80].strip()
        conv_doc: dict[str, Any] = {
            "owner_user_id": owner_user_id,
            "title": title,
            "messages": [user_msg, assistant_msg],
            "created_at": now,
            "updated_at": now,
        }
        ins = await history_col.insert_one(conv_doc)
        conversation_id = str(ins.inserted_id)

    return ChatResponse(
        conversation_id=conversation_id,
        question=payload.question,
        answer=answer,
        sources=sources,
        insufficient_evidence=insufficient,
        model=used_model,
    )


async def list_conversations(
    owner_user_id: str,
) -> list[ConversationSummaryResponse]:
    """List conversations belonging to the authenticated user (newest first)."""
    cursor = get_collection("chat_history").find(
        {"owner_user_id": owner_user_id},
    ).sort("updated_at", DESCENDING)
    docs = await cursor.to_list(length=None)
    return [
        ConversationSummaryResponse(
            id=str(doc["_id"]),
            owner_user_id=doc["owner_user_id"],
            title=doc["title"],
            message_count=len(doc.get("messages", [])),
            created_at=doc["created_at"],
            updated_at=doc["updated_at"],
        )
        for doc in docs
    ]


async def get_conversation(
    owner_user_id: str,
    conversation_id: str,
) -> ConversationDetailResponse:
    """Retrieve a single conversation owned by the authenticated user."""
    conv_oid = _parse_object_id(conversation_id)
    doc = await get_collection("chat_history").find_one(
        {"_id": conv_oid, "owner_user_id": owner_user_id},
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return ConversationDetailResponse(
        id=str(doc["_id"]),
        owner_user_id=doc["owner_user_id"],
        title=doc["title"],
        messages=[ChatMessage(**m) for m in doc.get("messages", [])],
        created_at=doc["created_at"],
        updated_at=doc["updated_at"],
    )


async def delete_conversation(
    owner_user_id: str,
    conversation_id: str,
) -> None:
    """Delete a conversation owned by the authenticated user."""
    conv_oid = _parse_object_id(conversation_id)
    result = await get_collection("chat_history").delete_one(
        {"_id": conv_oid, "owner_user_id": owner_user_id},
    )
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )


async def submit_feedback(
    owner_user_id: str,
    payload: FeedbackRequest,
) -> FeedbackResponse:
    """Store user feedback for a conversation owned by the authenticated user."""
    conv_oid = _parse_object_id(payload.conversation_id)
    exists = await get_collection("chat_history").find_one(
        {"_id": conv_oid, "owner_user_id": owner_user_id},
        {"_id": 1},
    )
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )

    now = datetime.now(UTC)
    doc: dict[str, Any] = {
        "owner_user_id": owner_user_id,
        "conversation_id": payload.conversation_id,
        "rating": payload.rating,
        "helpful": payload.helpful,
        "comment": payload.comment.strip() if payload.comment else None,
        "created_at": now,
    }
    res = await get_collection("assistant_feedback").insert_one(doc)
    return FeedbackResponse(
        id=str(res.inserted_id),
        owner_user_id=owner_user_id,
        conversation_id=payload.conversation_id,
        rating=payload.rating,
        helpful=payload.helpful,
        comment=doc["comment"],
        created_at=now,
    )
