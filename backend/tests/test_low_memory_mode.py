"""Regression tests for low-memory Render production mode (512 MB RAM target)."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pymupdf
import pytest
from PIL import Image

from app.config import Settings, settings
from app.services import assistant_service, knowledge_service, ocr_service


def test_production_defaults_disable_heavy_local_ml() -> None:
    prod = Settings(ENVIRONMENT="production")
    assert prod.use_vector_rag is False
    assert prod.should_run_rag_startup_sync is False
    assert prod.is_local_trocr_enabled is False

    # Explicit opt-in still works when needed
    explicit = Settings(
        ENVIRONMENT="production",
        RAG_MODE="vector",
        RAG_STARTUP_SYNC_ENABLED=True,
        OCR_ENABLE_LOCAL_TROCR=True,
    )
    assert explicit.use_vector_rag is True
    assert explicit.should_run_rag_startup_sync is True
    assert explicit.is_local_trocr_enabled is True


def test_production_import_does_not_load_heavy_ml_libraries() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    script = (
        "import os, sys;"
        "os.environ['ENVIRONMENT'] = 'production';"
        "os.environ['RAG_MODE'] = 'lexical';"
        "os.environ['RAG_STARTUP_SYNC_ENABLED'] = 'false';"
        "os.environ['OCR_ENABLE_LOCAL_TROCR'] = 'false';"
        "import app.main;"
        "from fastapi.testclient import TestClient;"
        "client = TestClient(app.main.app);"
        "r = client.get('/health');"
        "assert r.status_code == 200 and r.json()['status'] == 'ok';"
        "heavy = [m for m in ('torch', 'transformers', 'sentence_transformers', 'faiss') if m in sys.modules];"
        "assert not heavy, f'Unexpected heavy imports: {heavy}';"
        "print('OK')"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, f"STDOUT: {result.stdout}\nSTDERR: {result.stderr}"
    assert "OK" in result.stdout


@pytest.mark.asyncio
async def test_lexical_retrieval_ranks_relevant_medical_chunks() -> None:
    chunks = [
        {
            "_id": "660000000000000000000001",
            "document_id": "doc-1",
            "title": "Food Timing Instructions",
            "source_organization": "NHS",
            "source_url": "https://example.org/food",
            "page_number": 1,
            "text": "Take medicines labeled after food with or right after a meal to reduce stomach upset.",
        },
        {
            "_id": "660000000000000000000002",
            "document_id": "doc-2",
            "title": "Storing and Disposing Medicines",
            "source_organization": "MedlinePlus",
            "source_url": "https://example.org/store",
            "page_number": 1,
            "text": "Store tablets in a cool dry place away from heat and moisture.",
        },
    ]
    fake_cursor = MagicMock()
    fake_cursor.to_list = AsyncMock(return_value=chunks)
    fake_col = MagicMock()
    fake_col.find = MagicMock(return_value=fake_cursor)

    with patch.object(assistant_service, "get_collection", return_value=fake_col):
        sources, full_texts = await assistant_service.retrieve_relevant_sources_lexical(
            "Should I take this medicine after food with a meal?"
        )

    assert len(sources) >= 1
    assert sources[0].document_id == "doc-1"
    assert sources[0].title == "Food Timing Instructions"
    assert "stomach upset" in full_texts[sources[0].chunk_id]


def test_digital_pdf_works_and_scanned_image_returns_manual_review_when_trocr_disabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "OCR_ENABLE_LOCAL_TROCR", False)

    # 1. Digital PDF extracts natively with PyMuPDF
    pdf_path = tmp_path / "digital.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Rx: Tab. Amoxicillin 500 mg\nTwice daily for 5 days\nAfter food")
    doc.save(str(pdf_path))
    doc.close()

    pages, combined, err = ocr_service.extract_text_from_document(pdf_path, "application/pdf")
    assert err is None
    assert "Amoxicillin" in combined
    assert pages[0].method == "pdf_text"

    # 2. Image returns manual_review_required without loading TrOCR
    img_path = tmp_path / "scan.png"
    Image.new("RGB", (64, 64), color="white").save(img_path, format="PNG")
    with patch.object(ocr_service, "_run_hybrid_ocr_with_diagnostics") as mock_trocr:
        img_pages, img_text, img_err = ocr_service.extract_text_from_document(img_path, "image/png")

    mock_trocr.assert_not_called()
    assert img_text == ""
    assert img_pages[0].method == "manual_review_required"
    assert img_err is not None and "low-memory" in img_err.lower()


@pytest.mark.asyncio
async def test_seed_default_knowledge_base_skips_vector_rebuild_in_lexical_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RAG_MODE", "lexical")
    fake_docs = MagicMock()
    fake_docs.find_one = AsyncMock(return_value={"_id": "exists"})
    fake_chunks = MagicMock()
    fake_chunks.count_documents = AsyncMock(return_value=4)

    with (
        patch.object(
            knowledge_service,
            "get_collection",
            side_effect=lambda name: fake_docs if name == "medical_documents" else fake_chunks,
        ),
        patch.object(knowledge_service, "rebuild_medical_vector_index", new=AsyncMock()) as mock_rebuild,
        patch.object(knowledge_service, "load_index") as mock_load,
    ):
        result = await knowledge_service.seed_default_knowledge_base()

    mock_rebuild.assert_not_awaited()
    mock_load.assert_not_called()
    assert result["indexed_chunks"] == 4
