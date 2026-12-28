"""Regression tests for OCR food-instruction parsing, tokenizer error handling,
manual-review enforcement, explicit SciPy declaration, and reminder safety.
"""

from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.database import (
    _manager,
    close_mongodb_connection,
    connect_to_mongodb,
    get_collection,
)
from app.main import app
from app.schemas.prescription import FieldReviewStatus
from app.services.ocr_service import (
    _load_trocr_bundle,
    parse_prescription_text,
)
from tests.supabase_test_helpers import (
    create_supabase_user_and_headers,
    mock_supabase_jwt_env,
)

TEST_DATABASE_NAME = "meditrack_ai_test"


@pytest_asyncio.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient connected to the isolated test DB."""
    original_db_name = settings.DATABASE_NAME
    original_upload_dir = settings.UPLOAD_DIR
    original_groq_enabled = settings.OCR_GROQ_STRUCTURING_ENABLED

    settings.DATABASE_NAME = TEST_DATABASE_NAME
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
    settings.OCR_GROQ_STRUCTURING_ENABLED = False

    await close_mongodb_connection()
    connected = await connect_to_mongodb()
    assert connected, "MongoDB must be reachable to run OCR review safety tests."

    for name in ("users", "family_profiles", "medicines", "prescriptions", "reminders"):
        await get_collection(name).delete_many({})

    transport = ASGITransport(app=app)
    try:
        with mock_supabase_jwt_env():
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                yield ac
    finally:
        if _manager.client is not None:
            await _manager.client.drop_database(TEST_DATABASE_NAME)
        await close_mongodb_connection()
        settings.DATABASE_NAME = original_db_name
        settings.UPLOAD_DIR = original_upload_dir
        settings.OCR_GROQ_STRUCTURING_ENABLED = original_groq_enabled


def _make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def test_requirements_declares_scipy_explicitly() -> None:
    req_path = Path(__file__).resolve().parent.parent / "requirements.txt"
    lines = [
        line.strip().lower()
        for line in req_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert any(line.startswith("scipy>=") for line in lines)


def test_single_line_medicines_with_food_instructions_are_not_dropped() -> None:
    text = (
        "Date: 2026-12-21\n"
        "Dr. Rajesh Kumar\n"
        "1. Tab Metformin 500 mg twice daily after food for 4 months\n"
        "2. Tab Pantoprazole 40 mg once daily before food for 4 weeks\n"
        "3. Tab Ibuprofen 400 mg 1-0-1 with food for 4 days\n"
        "4. Tab Paracetamol 500 mg 1-1-1 for 3 days\n"
    )
    ext = parse_prescription_text(text, overall_confidence=0.65, from_uncalibrated_ocr=True)

    assert ext.requires_manual_review is True
    assert len(ext.medicines) == 4
    assert [m.medicine_name.value for m in ext.medicines] == [
        "Metformin",
        "Pantoprazole",
        "Ibuprofen",
        "Paracetamol",
    ]
    assert ext.medicines[0].strength.value == "500 mg"
    assert ext.medicines[0].frequency.value == "Twice daily"
    assert ext.medicines[0].duration.value == "4 months"
    assert ext.medicines[0].food_instructions.value == "after food"
    assert ext.medicines[1].food_instructions.value == "before food"
    assert ext.medicines[2].food_instructions.value == "with food"
    assert ext.medicines[3].food_instructions.value is None

    for med in ext.medicines:
        assert med.needs_review is True
        assert med.medicine_name.review_status == FieldReviewStatus.NEEDS_REVIEW
        assert med.strength.review_status == FieldReviewStatus.NEEDS_REVIEW


def test_load_trocr_bundle_wraps_sentencepiece_value_error() -> None:
    _load_trocr_bundle.cache_clear()
    try:
        with patch(
            "transformers.TrOCRProcessor.from_pretrained",
            side_effect=ValueError(
                "You need to have sentencepiece or tiktoken installed to convert a slow tokenizer."
            ),
        ):
            with pytest.raises(RuntimeError, match="sentencepiece"):
                _load_trocr_bundle("microsoft/trocr-small-printed")
    finally:
        _load_trocr_bundle.cache_clear()


@pytest.mark.asyncio
async def test_unconfirmed_ocr_never_creates_active_reminders_and_confirm_deduplicates(
    client: AsyncClient,
) -> None:
    _, headers = await create_supabase_user_and_headers(
        client, "Safety Tester", "ocr.safety@example.com"
    )
    pdf_bytes = _make_pdf(
        "Date: 2026-12-21\n"
        "Dr. Meera Nair\n"
        "1. Tab Metformin 500 mg twice daily after food for 4 days\n"
        "2. Tab Pantoprazole 40 mg once daily before food for 4 days\n"
    )

    # Upload parses text but must NEVER mark verified or create medicines/reminders
    upload_res = await client.post(
        "/prescriptions/upload",
        files={"file": ("rx.pdf", pdf_bytes, "application/pdf")},
        headers=headers,
    )
    assert upload_res.status_code == 201
    rx = upload_res.json()
    rx_id = rx["id"]
    assert rx["verification_status"] == "needs_review"
    assert rx["original_extraction"]["requires_manual_review"] is True
    assert len(rx["original_extraction"]["medicines"]) == 2
    assert await get_collection("reminders").count_documents({}) == 0
    assert await get_collection("medicines").count_documents({}) == 0

    # Reminder proposals must be blocked before confirmation
    prop_res = await client.get(
        f"/prescriptions/{rx_id}/reminder-proposals",
        headers=headers,
    )
    assert prop_res.status_code == 400

    # Confirm without review must be rejected
    bad_confirm = await client.post(
        f"/prescriptions/{rx_id}/confirm",
        json={
            "add_to_medicines": True,
            "acknowledged_safety_disclaimer": True,
            "auto_create_reminders": True,
        },
        headers=headers,
    )
    assert bad_confirm.status_code == 400
    assert await get_collection("reminders").count_documents({}) == 0

    # Review allows correcting name, strength, frequency, duration, and food instructions
    review_res = await client.put(
        f"/prescriptions/{rx_id}/review",
        json={
            "prescription_date": "2026-12-21",
            "prescribing_doctor": "Dr. Meera Nair",
            "medicines": [
                {
                    "name": "Metformin",
                    "strength": "500 mg",
                    "frequency": "Twice daily",
                    "duration": "4 days",
                    "food_instructions": "After food",
                    "dosage_instructions": "Take after food",
                },
                {
                    "name": "Pantoprazole",
                    "strength": "40 mg",
                    "frequency": "Once daily",
                    "duration": "4 days",
                    "food_instructions": "Before food",
                    "dosage_instructions": "Take before food",
                },
            ],
        },
        headers=headers,
    )
    assert review_res.status_code == 200
    # Reviewing alone must NOT create reminders or medicines yet
    assert await get_collection("reminders").count_documents({}) == 0
    assert await get_collection("medicines").count_documents({}) == 0

    # Confirming without safety disclaimer acknowledgement must be rejected
    no_ack = await client.post(
        f"/prescriptions/{rx_id}/confirm",
        json={
            "add_to_medicines": True,
            "acknowledged_safety_disclaimer": False,
            "auto_create_reminders": True,
        },
        headers=headers,
    )
    assert no_ack.status_code == 400
    assert await get_collection("reminders").count_documents({}) == 0

    # Explicit confirmation creates medicines and reminders once
    confirm_payload = {
        "add_to_medicines": True,
        "acknowledged_safety_disclaimer": True,
        "auto_create_reminders": True,
        "timezone": "UTC",
    }
    confirm_res = await client.post(
        f"/prescriptions/{rx_id}/confirm",
        json=confirm_payload,
        headers=headers,
    )
    assert confirm_res.status_code == 200
    confirmed = confirm_res.json()
    assert confirmed["verification_status"] == "confirmed"
    med_count = await get_collection("medicines").count_documents({})
    rem_count = await get_collection("reminders").count_documents({})
    assert med_count == 2
    assert rem_count >= 2

    # Reconfirming must not duplicate medicines or reminders
    reconfirm_res = await client.post(
        f"/prescriptions/{rx_id}/confirm",
        json=confirm_payload,
        headers=headers,
    )
    assert reconfirm_res.status_code == 200
    assert await get_collection("medicines").count_documents({}) == med_count
    assert await get_collection("reminders").count_documents({}) == rem_count
