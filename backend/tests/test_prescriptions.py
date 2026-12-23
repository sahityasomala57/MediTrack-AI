"""Async API tests for Prescription Intelligence (upload, OCR, review, confirm)."""

import io
from collections.abc import AsyncIterator
from pathlib import Path

import pymupdf
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw

from app.config import settings
from app.database import (
    _manager,
    close_mongodb_connection,
    connect_to_mongodb,
    get_collection,
)
from app.main import app

TEST_DATABASE_NAME = "meditrack_ai_test"


@pytest_asyncio.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient using an isolated test DB and temporary upload dir."""
    original_db_name = settings.DATABASE_NAME
    original_secret = settings.SECRET_KEY
    original_upload_dir = settings.UPLOAD_DIR
    original_max_mb = settings.MAX_UPLOAD_SIZE_MB

    settings.DATABASE_NAME = TEST_DATABASE_NAME
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
    settings.MAX_UPLOAD_SIZE_MB = 1
    if not settings.SECRET_KEY:
        settings.SECRET_KEY = "test-only-ephemeral-secret-key-do-not-use-in-prod"

    await close_mongodb_connection()
    connected = await connect_to_mongodb()
    assert connected, "Local MongoDB must be running to execute prescription tests."

    await get_collection("users").delete_many({})
    await get_collection("family_profiles").delete_many({})
    await get_collection("medicines").delete_many({})
    await get_collection("prescriptions").delete_many({})

    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        if _manager.client is not None:
            await _manager.client.drop_database(TEST_DATABASE_NAME)
        await close_mongodb_connection()
        settings.DATABASE_NAME = original_db_name
        settings.SECRET_KEY = original_secret
        settings.UPLOAD_DIR = original_upload_dir
        settings.MAX_UPLOAD_SIZE_MB = original_max_mb


async def _register_and_login(
    client: AsyncClient,
    full_name: str,
    email: str,
    password: str = "StrongPassword!123",
) -> tuple[dict[str, str], dict[str, str]]:
    reg_resp = await client.post(
        "/auth/register",
        json={
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    assert reg_resp.status_code == 201
    login_resp = await client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return reg_resp.json(), {"Authorization": f"Bearer {token}"}


def _make_synthetic_pdf(pages: list[str]) -> bytes:
    """Create a synthetic in-memory PDF with one or more text pages."""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def _make_synthetic_png(text: str = "Synthetic Test Prescription") -> bytes:
    """Create a synthetic in-memory PNG image."""
    img = Image.new("RGB", (600, 200), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((20, 80), text, fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_unauthenticated_prescription_requests_rejected(
    client: AsyncClient,
) -> None:
    fake_id = "507f1f77bcf86cd799439011"
    pdf_bytes = _make_synthetic_pdf(["Sample text"])
    assert (
        await client.post(
            "/prescriptions/upload",
            files={"file": ("rx.pdf", pdf_bytes, "application/pdf")},
        )
    ).status_code == 401
    assert (await client.get("/prescriptions")).status_code == 401
    assert (await client.get(f"/prescriptions/{fake_id}")).status_code == 401
    assert (await client.get(f"/prescriptions/{fake_id}/document")).status_code == 401
    assert (await client.post(f"/prescriptions/{fake_id}/process")).status_code == 401
    assert (
        await client.put(
            f"/prescriptions/{fake_id}/review",
            json={"medicines": [{"name": "Test"}]},
        )
    ).status_code == 401
    assert (
        await client.post(
            f"/prescriptions/{fake_id}/confirm",
            json={"add_to_medicines": False},
        )
    ).status_code == 401
    assert (await client.delete(f"/prescriptions/{fake_id}")).status_code == 401


@pytest.mark.asyncio
async def test_valid_multipage_pdf_upload_extraction_review_and_confirm(
    client: AsyncClient,
) -> None:
    user, headers = await _register_and_login(
        client,
        full_name="Patient One",
        email="rx_one@example.com",
    )

    pdf_bytes = _make_synthetic_pdf(
        [
            "Date: 2026-12-01\nDr. Synthetic Tester\nRx: SampleMed 500 mg oral twice daily for 7 days",
            "Page 2 notes: Follow up with pharmacist to confirm instructions.",
        ]
    )

    upload_resp = await client.post(
        "/prescriptions/upload",
        headers=headers,
        files={"file": ("../unsafe_path/rx.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 201
    rx = upload_resp.json()
    rx_id = rx["id"]
    assert rx["owner_user_id"] == user["id"]
    assert rx["original_filename"] == "rx.pdf"
    assert rx["page_count"] == 2
    assert rx["processing_status"] == "needs_review"
    assert rx["verification_status"] == "needs_review"
    assert "SampleMed" in rx["ocr_text"]
    assert "Page 2" in rx["ocr_text"]
    assert "storage_filename" not in rx
    assert "storage_path" not in rx

    # Structured extraction preserved fields and source_text
    orig = rx["original_extraction"]
    assert orig["requires_manual_review"] is True
    assert orig["prescribing_doctor"]["value"] == "Dr. Synthetic Tester"
    assert len(orig["medicines"]) == 1
    assert orig["medicines"][0]["medicine_name"]["value"] == "SampleMed"
    assert orig["medicines"][0]["strength"]["value"] == "500 mg"
    assert orig["medicines"][0]["frequency"]["value"].lower() == "twice daily"
    assert orig["medicines"][0]["duration"]["value"].lower() == "for 7 days"

    # Must NOT have automatically added medicine before user confirmation
    meds_before = await client.get("/medicines", headers=headers)
    assert meds_before.status_code == 200
    assert meds_before.json() == []

    # Confirmation before review must fail (400)
    early_confirm = await client.post(
        f"/prescriptions/{rx_id}/confirm",
        headers=headers,
        json={"add_to_medicines": False},
    )
    assert early_confirm.status_code == 400

    # User reviews and saves corrections (original_extraction remains intact)
    review_resp = await client.put(
        f"/prescriptions/{rx_id}/review",
        headers=headers,
        json={
            "prescription_date": "2026-12-01",
            "prescribing_doctor": "Dr. Synthetic Tester",
            "medicines": [
                {
                    "name": "SampleMed",
                    "strength": "500 mg",
                    "dosage_instructions": "Take orally as instructed",
                    "frequency": "Twice daily",
                    "duration": "7 days",
                    "route_of_administration": "oral",
                }
            ],
            "notes": "Verified by user",
        },
    )
    assert review_resp.status_code == 200
    reviewed = review_resp.json()
    assert reviewed["verification_status"] == "reviewed"
    assert reviewed["reviewed_extraction"]["medicines"][0]["name"] == "SampleMed"
    assert reviewed["original_extraction"]["medicines"][0]["medicine_name"]["value"] == "SampleMed"

    # Adding to medicines without disclaimer acknowledgment is blocked
    no_ack = await client.post(
        f"/prescriptions/{rx_id}/confirm",
        headers=headers,
        json={"add_to_medicines": True, "acknowledged_safety_disclaimer": False},
    )
    assert no_ack.status_code == 400

    # Explicit confirmation with acknowledgment creates medicine record
    confirm_resp = await client.post(
        f"/prescriptions/{rx_id}/confirm",
        headers=headers,
        json={"add_to_medicines": True, "acknowledged_safety_disclaimer": True},
    )
    assert confirm_resp.status_code == 200
    confirmed = confirm_resp.json()
    assert confirmed["processing_status"] == "confirmed"
    assert confirmed["verification_status"] == "confirmed"
    assert len(confirmed["created_medicine_ids"]) == 1

    meds_after = await client.get("/medicines", headers=headers)
    assert len(meds_after.json()) == 1
    assert meds_after.json()[0]["name"] == "SampleMed"
    assert meds_after.json()[0]["data_source"] == "prescription_extracted"

    # Download document works for owner
    dl_resp = await client.get(f"/prescriptions/{rx_id}/document", headers=headers)
    assert dl_resp.status_code == 200
    assert dl_resp.content.startswith(b"%PDF-")


@pytest.mark.asyncio
async def test_valid_image_upload_handles_missing_tesseract_gracefully(
    client: AsyncClient,
) -> None:
    _, headers = await _register_and_login(
        client,
        full_name="Image User",
        email="rx_img@example.com",
    )
    png_bytes = _make_synthetic_png()

    resp = await client.post(
        "/prescriptions/upload",
        headers=headers,
        files={"file": ("sample.png", png_bytes, "image/png")},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["mime_type"] == "image/png"
    assert data["page_count"] == 1
    # Either OCR succeeded (if Tesseract installed) or failed gracefully without fabricating data
    assert data["processing_status"] in ("needs_review", "processed", "failed")
    if data["processing_status"] == "failed":
        assert data["ocr_text"] == ""
        assert data["error_message"] is not None


@pytest.mark.asyncio
async def test_reject_unsupported_empty_oversized_and_spoofed_files(
    client: AsyncClient,
) -> None:
    _, headers = await _register_and_login(
        client,
        full_name="Upload Guard",
        email="rx_guard@example.com",
    )

    # Unsupported extension
    bad_ext = await client.post(
        "/prescriptions/upload",
        headers=headers,
        files={"file": ("malware.exe", b"MZ1234", "application/octet-stream")},
    )
    assert bad_ext.status_code == 415

    # Empty file
    empty_resp = await client.post(
        "/prescriptions/upload",
        headers=headers,
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty_resp.status_code == 400

    # Oversized file (> 1 MB test limit)
    big_bytes = b"%PDF-1.4\n" + (b"0" * (1024 * 1024 + 50))
    big_resp = await client.post(
        "/prescriptions/upload",
        headers=headers,
        files={"file": ("huge.pdf", big_bytes, "application/pdf")},
    )
    assert big_resp.status_code == 413

    # Spoofed extension (plain text disguised as .pdf)
    spoof_resp = await client.post(
        "/prescriptions/upload",
        headers=headers,
        files={"file": ("fake.pdf", b"not actually a pdf", "application/pdf")},
    )
    assert spoof_resp.status_code == 415


@pytest.mark.asyncio
async def test_cross_user_isolation_and_delete_removes_file(
    client: AsyncClient,
    tmp_path: Path,
) -> None:
    _, headers_a = await _register_and_login(
        client,
        full_name="User A",
        email="rx_a@example.com",
    )
    _, headers_b = await _register_and_login(
        client,
        full_name="User B",
        email="rx_b@example.com",
    )

    pdf_bytes = _make_synthetic_pdf(["Private synthetic prescription content"])
    up_a = await client.post(
        "/prescriptions/upload",
        headers=headers_a,
        files={"file": ("private.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_a.status_code == 201
    rx_id = up_a.json()["id"]

    # Confirm file exists on disk in isolated upload dir
    upload_dir = tmp_path / "uploads"
    assert len(list(upload_dir.iterdir())) == 1

    # User B cannot see, access, download, reprocess, review, confirm, or delete
    assert (await client.get("/prescriptions", headers=headers_b)).json() == []
    assert (await client.get(f"/prescriptions/{rx_id}", headers=headers_b)).status_code == 404
    assert (await client.get(f"/prescriptions/{rx_id}/document", headers=headers_b)).status_code == 404
    assert (await client.post(f"/prescriptions/{rx_id}/process", headers=headers_b)).status_code == 404
    assert (
        await client.put(
            f"/prescriptions/{rx_id}/review",
            headers=headers_b,
            json={"medicines": [{"name": "Tampered"}]},
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/prescriptions/{rx_id}/confirm",
            headers=headers_b,
            json={"add_to_medicines": False},
        )
    ).status_code == 404
    assert (await client.delete(f"/prescriptions/{rx_id}", headers=headers_b)).status_code == 404

    # User A deletes prescription and its stored document is removed
    del_resp = await client.delete(f"/prescriptions/{rx_id}", headers=headers_a)
    assert del_resp.status_code == 204
    assert list(upload_dir.iterdir()) == []
    assert (await client.get(f"/prescriptions/{rx_id}", headers=headers_a)).status_code == 404
