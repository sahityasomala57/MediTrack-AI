"""Medical knowledge base ingestion, chunking, deduplication, and FAISS rebuild.

Only ingest legally usable public medical sources (e.g., WHO, MedlinePlus,
NHS, FDA) with recorded provenance. Never ingest patient data into this store.
"""

import asyncio
import hashlib
import json
import logging
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pymupdf
from fastapi import HTTPException, UploadFile, status
from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError

from app.config import settings
from app.database import get_collection
from app.schemas.assistant import (
    MedicalDocumentIngestRequest,
    MedicalDocumentResponse,
)
from app.services.embedding_service import embed_passages
from app.services.vector_store_service import has_vectors, load_index, rebuild_index

logger = logging.getLogger(__name__)

_WHITESPACE_RE = re.compile(r"[ \t]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def clean_medical_text(text: str) -> str:
    """Normalize whitespace while preserving paragraph structure."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _WHITESPACE_RE.sub(" ", normalized)
    normalized = _BLANK_LINES_RE.sub("\n\n", normalized)
    return normalized.strip()


def compute_content_hash(cleaned_text: str) -> str:
    """Compute a deterministic SHA-256 hash to prevent duplicate ingestion."""
    canonical = re.sub(r"\s+", " ", cleaned_text.strip().lower())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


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


def extract_pages_from_knowledge_bytes(
    filename: str,
    content: bytes,
) -> list[tuple[int, str]]:
    """Extract (page_number, text) pairs from a PDF or TXT medical knowledge file."""
    ext = Path(filename).suffix.lower()
    if ext == ".txt":
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            text = content.decode("latin-1", errors="ignore")
        cleaned = clean_medical_text(text)
        return [(1, cleaned)] if cleaned else []

    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="File content is not a valid PDF document.",
            )
        try:
            pages: list[tuple[int, str]] = []
            with pymupdf.open(stream=content, filetype="pdf") as pdf_doc:
                for page_idx in range(pdf_doc.page_count):
                    page_text = clean_medical_text(
                        pdf_doc.load_page(page_idx).get_text("text") or ""
                    )
                    if page_text:
                        pages.append((page_idx + 1, page_text))
            return pages
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unable to extract text from PDF document.",
            ) from exc

    raise HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail="Only PDF and TXT medical knowledge documents are supported.",
    )


def extract_text_from_knowledge_bytes(filename: str, content: bytes) -> str:
    """Backward-compatible helper returning combined readable document text."""
    pages = extract_pages_from_knowledge_bytes(filename, content)
    return "\n\n".join(page_text for _, page_text in pages)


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


async def _persist_document_and_chunks(
    *,
    title: str,
    source_organization: str,
    source_url: str | None,
    publication_date: date | None,
    pages: list[tuple[int | None, str]],
) -> MedicalDocumentResponse:
    """Deduplicate by SHA-256 content hash, store document & page-tagged chunks."""
    combined_text = clean_medical_text("\n\n".join(text for _, text in pages))
    if len(combined_text) < 20:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document contains insufficient readable text after cleaning.",
        )

    chunk_entries: list[tuple[int | None, str]] = []
    for page_num, page_text in pages:
        for piece in chunk_text(page_text):
            chunk_entries.append((page_num, piece))

    if not chunk_entries:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document contains no readable text after chunking.",
        )

    content_hash = compute_content_hash(combined_text)
    docs_col = get_collection("medical_documents")

    existing = await docs_col.find_one({"content_hash": content_hash}, {"_id": 1, "title": 1})
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate document detected: '{existing.get('title', 'document')}' is already ingested.",
        )

    now = datetime.now(UTC)
    doc_record: dict[str, Any] = {
        "title": title,
        "source_organization": source_organization,
        "source_url": source_url,
        "publication_date": (
            publication_date.isoformat()
            if publication_date is not None
            else None
        ),
        "content_hash": content_hash,
        "text": combined_text,
        "chunk_count": len(chunk_entries),
        "uploaded_at": now,
    }
    try:
        res = await docs_col.insert_one(doc_record)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This document has already been ingested.",
        ) from exc

    doc_id = str(res.inserted_id)
    doc_record["_id"] = res.inserted_id

    chunk_docs = [
        {
            "document_id": doc_id,
            "chunk_index": idx,
            "page_number": page_num,
            "text": piece,
            "title": title,
            "source_organization": source_organization,
            "source_url": source_url,
            "vector_id": None,
            "created_at": now,
        }
        for idx, (page_num, piece) in enumerate(chunk_entries)
    ]
    await get_collection("medical_chunks").insert_many(chunk_docs)

    return _serialize_doc(doc_record)


async def ingest_structured_document(
    payload: MedicalDocumentIngestRequest,
) -> MedicalDocumentResponse:
    """Store a provenanced structured medical document with deduplication."""
    cleaned = clean_medical_text(payload.content)
    return await _persist_document_and_chunks(
        title=payload.title,
        source_organization=payload.source_organization,
        source_url=payload.source_url,
        publication_date=payload.publication_date,
        pages=[(None, cleaned)],
    )


async def ingest_uploaded_knowledge_file(
    upload: UploadFile,
    title: str,
    source_organization: str,
    source_url: str | None = None,
    publication_date: date | None = None,
) -> MedicalDocumentResponse:
    """Ingest a PDF or TXT medical knowledge file preserving page numbers."""
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    content = await upload.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds maximum size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    pages = extract_pages_from_knowledge_bytes(upload.filename or "doc.txt", content)
    if not pages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No readable text could be extracted from the uploaded file.",
        )

    clean_title = title.strip()
    clean_org = source_organization.strip()
    if len(clean_title) < 3 or len(clean_org) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide a valid document title (min 3 chars) and source organization (min 2 chars).",
        )

    return await _persist_document_and_chunks(
        title=clean_title,
        source_organization=clean_org,
        source_url=source_url.strip() if source_url and source_url.strip() else None,
        publication_date=publication_date,
        pages=[(p, t) for p, t in pages],
    )


async def list_knowledge_documents() -> list[MedicalDocumentResponse]:
    """List ingested medical knowledge documents (newest first)."""
    cursor = get_collection("medical_documents").find().sort(
        "uploaded_at",
        DESCENDING,
    )
    docs = await cursor.to_list(length=None)
    return [_serialize_doc(doc) for doc in docs]


async def rebuild_medical_vector_index() -> int:
    """Embed all chunks in MongoDB and rebuild the persisted FAISS index off the event loop."""
    chunks_col = get_collection("medical_chunks")
    chunk_docs = await chunks_col.find().to_list(length=None)
    if not chunk_docs:
        return await asyncio.to_thread(rebuild_index, [], embed_passages([]))

    texts = [doc["text"] for doc in chunk_docs]
    chunk_ids = [str(doc["_id"]) for doc in chunk_docs]
    embeddings = await asyncio.to_thread(embed_passages, texts)
    count = await asyncio.to_thread(rebuild_index, chunk_ids, embeddings)

    for vector_idx, doc in enumerate(chunk_docs):
        await chunks_col.update_one(
            {"_id": doc["_id"]},
            {"$set": {"vector_id": vector_idx}},
        )
    return count


async def seed_default_knowledge_base() -> dict[str, int]:
    """Idempotently ingest curated public medical references and ensure FAISS index is ready."""
    knowledge_dir = Path(settings.MEDICAL_KNOWLEDGE_DIR)
    if not knowledge_dir.is_absolute() and not knowledge_dir.exists():
        backend_relative = Path(__file__).resolve().parents[2] / settings.MEDICAL_KNOWLEDGE_DIR
        if backend_relative.exists():
            knowledge_dir = backend_relative
    manifest_path = knowledge_dir / "manifest.json"
    docs_col = get_collection("medical_documents")
    chunks_col = get_collection("medical_chunks")

    added_docs = 0
    if manifest_path.exists():
        try:
            entries = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed parsing medical knowledge manifest (%s).", type(exc).__name__)
            entries = []

        for entry in entries if isinstance(entries, list) else []:
            filename = str(entry.get("filename") or "").strip()
            file_path = knowledge_dir / filename
            if not filename or not file_path.is_file():
                continue
            try:
                pages = extract_pages_from_knowledge_bytes(
                    filename,
                    file_path.read_bytes(),
                )
            except Exception as exc:
                logger.warning("Skipping knowledge file %s (%s).", filename, type(exc).__name__)
                continue
            if not pages:
                continue

            combined_text = clean_medical_text("\n\n".join(text for _, text in pages))
            if len(combined_text) < 20:
                continue
            content_hash = compute_content_hash(combined_text)
            if await docs_col.find_one({"content_hash": content_hash}, {"_id": 1}) is not None:
                continue

            pub_date: date | None = None
            raw_pub = entry.get("publication_date")
            if isinstance(raw_pub, str) and raw_pub.strip():
                try:
                    pub_date = date.fromisoformat(raw_pub.strip())
                except ValueError:
                    pub_date = None

            await _persist_document_and_chunks(
                title=str(entry.get("title") or filename).strip(),
                source_organization=str(entry.get("source_organization") or "Public Medical Guidance").strip(),
                source_url=(str(entry["source_url"]).strip() if entry.get("source_url") else None),
                publication_date=pub_date,
                pages=[(p, t) for p, t in pages],
            )
            added_docs += 1

    # In low-memory / lexical mode, never load Sentence Transformers, PyTorch, or FAISS.
    total_chunks = await chunks_col.count_documents({})
    if not settings.use_vector_rag:
        return {"added_docs": added_docs, "indexed_chunks": total_chunks}

    # Ensure in-memory FAISS index is loaded and synced with MongoDB chunks
    loaded_count = load_index()
    if total_chunks > 0 and (added_docs > 0 or not has_vectors() or loaded_count != total_chunks):
        indexed = await rebuild_medical_vector_index()
        return {"added_docs": added_docs, "indexed_chunks": indexed}

    return {"added_docs": added_docs, "indexed_chunks": loaded_count}
