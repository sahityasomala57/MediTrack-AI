"""Medical knowledge base ingestion, chunking, and FAISS index rebuilding.

Only ingest legally usable public medical sources (e.g., WHO, MedlinePlus,
NHS, FDA) with recorded provenance. Never ingest patient data into this store.
"""

import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pymupdf
from fastapi import HTTPException, UploadFile, status
from pymongo import DESCENDING

from app.config import settings
from app.database import get_collection
from app.schemas.assistant import (
    MedicalDocumentIngestRequest,
    MedicalDocumentResponse,
)
from app.services.embedding_service import embed_passages
from app.services.vector_store_service import rebuild_index

_WHITESPACE_RE = re.compile(r"[ \t]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def clean_medical_text(text: str) -> str:
    """Normalize whitespace while preserving paragraph structure."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _WHITESPACE_RE.sub(" ", normalized)
    normalized = _BLANK_LINES_RE.sub("\n\n", normalized)
    return normalized.strip()


def chunk_text(
    text: str,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[str]:
    """Split cleaned text into overlapping chunks preserving word boundaries."""
    cleaned = clean_medical_text(text)
    if not cleaned:
        return []

    size = chunk_size or settings.RAG_CHUNK_SIZE
    overlap = min(chunk_overlap or settings.RAG_CHUNK_OVERLAP, size // 2)

    chunks: list[str] = []
    start = 0
    length = len(cleaned)
    while start < length:
        end = min(start + size, length)
        if end < length:
            boundary = cleaned.rfind(" ", start, end)
            if boundary > start + size // 2:
                end = boundary
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= length:
            break
        start = max(end - overlap, start + 1)
    return chunks


def extract_text_from_knowledge_bytes(filename: str, content: bytes) -> str:
    """Extract text from a PDF or TXT medical knowledge file."""
    ext = Path(filename).suffix.lower()
    if ext == ".txt":
        try:
            return content.decode("utf-8")
        except UnicodeDecodeError:
            return content.decode("latin-1", errors="ignore")

    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content is not a valid PDF document.",
            )
        try:
            with pymupdf.open(stream=content, filetype="pdf") as pdf_doc:
                pages = [
                    pdf_doc.load_page(i).get_text("text") or ""
                    for i in range(pdf_doc.page_count)
                ]
                return "\n\n".join(pages)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unable to extract text from PDF document.",
            ) from exc

    raise HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail="Only PDF and TXT medical knowledge documents are supported.",
    )


def _serialize_doc(doc: dict[str, Any]) -> MedicalDocumentResponse:
    pub_raw = doc.get("publication_date")
    pub_date = date.fromisoformat(pub_raw) if isinstance(pub_raw, str) else pub_raw
    return MedicalDocumentResponse(
        id=str(doc["_id"]),
        title=doc["title"],
        source_organization=doc["source_organization"],
        source_url=doc.get("source_url"),
        publication_date=pub_date,
        chunk_count=int(doc.get("chunk_count", 0)),
        uploaded_at=doc["uploaded_at"],
    )


async def ingest_structured_document(
    payload: MedicalDocumentIngestRequest,
) -> MedicalDocumentResponse:
    """Store a provenanced medical document, chunk it, and rebuild FAISS index."""
    cleaned = clean_medical_text(payload.content)
    chunks = chunk_text(cleaned)
    if not chunks:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document contains no readable text after cleaning.",
        )

    now = datetime.now(UTC)
    doc_record: dict[str, Any] = {
        "title": payload.title,
        "source_organization": payload.source_organization,
        "source_url": payload.source_url,
        "publication_date": (
            payload.publication_date.isoformat()
            if payload.publication_date is not None
            else None
        ),
        "text": cleaned,
        "chunk_count": len(chunks),
        "uploaded_at": now,
    }
    res = await get_collection("medical_documents").insert_one(doc_record)
    doc_id = str(res.inserted_id)
    doc_record["_id"] = res.inserted_id

    chunk_docs = [
        {
            "document_id": doc_id,
            "chunk_index": idx,
            "text": piece,
            "title": payload.title,
            "source_organization": payload.source_organization,
            "source_url": payload.source_url,
            "vector_id": None,
            "created_at": now,
        }
        for idx, piece in enumerate(chunks)
    ]
    await get_collection("medical_chunks").insert_many(chunk_docs)

    return _serialize_doc(doc_record)


async def ingest_uploaded_knowledge_file(
    upload: UploadFile,
    title: str,
    source_organization: str,
    source_url: str | None = None,
    publication_date: date | None = None,
) -> MedicalDocumentResponse:
    """Ingest a PDF or TXT medical knowledge file with provenance metadata."""
    content = await upload.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    text = extract_text_from_knowledge_bytes(upload.filename or "doc.txt", content)
    payload = MedicalDocumentIngestRequest(
        title=title,
        source_organization=source_organization,
        source_url=source_url,
        publication_date=publication_date,
        content=text,
    )
    return await ingest_structured_document(payload)


async def list_knowledge_documents() -> list[MedicalDocumentResponse]:
    """List ingested medical knowledge documents (newest first)."""
    cursor = get_collection("medical_documents").find().sort(
        "uploaded_at",
        DESCENDING,
    )
    docs = await cursor.to_list(length=None)
    return [_serialize_doc(doc) for doc in docs]


async def rebuild_medical_vector_index() -> int:
    """Embed all chunks in MongoDB and rebuild the persisted FAISS index."""
    chunks_col = get_collection("medical_chunks")
    chunk_docs = await chunks_col.find().to_list(length=None)
    if not chunk_docs:
        return rebuild_index([], embed_passages([]))

    texts = [doc["text"] for doc in chunk_docs]
    chunk_ids = [str(doc["_id"]) for doc in chunk_docs]
    embeddings = embed_passages(texts)
    count = rebuild_index(chunk_ids, embeddings)

    for vector_idx, doc in enumerate(chunk_docs):
        await chunks_col.update_one(
            {"_id": doc["_id"]},
            {"$set": {"vector_id": vector_idx}},
        )
    return count
