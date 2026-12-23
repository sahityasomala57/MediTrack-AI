"""Async API tests for reminders, notifications, medication logs, and adherence."""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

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

TEST_DATABASE_NAME = "meditrack_ai_test"


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient wired to a clean, isolated test MongoDB database."""
    original_db_name = settings.DATABASE_NAME
    original_secret = settings.SECRET_KEY

    settings.DATABASE_NAME = TEST_DATABASE_NAME
    if not settings.SECRET_KEY:
        settings.SECRET_KEY = "test-only-ephemeral-secret-key-do-not-use-in-prod"

    await close_mongodb_connection()
    connected = await connect_to_mongodb()
    assert connected, "Local MongoDB must be running to execute reminder tests."

    for col in ("users", "family_profiles", "medicines", "reminders", "notifications", "medication_logs"):
        await get_collection(col).delete_many({})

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


async def _register_login_and_med(
    client: AsyncClient,
    full_name: str,
    email: str,
    med_name: str = "SampleMed",
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    reg_resp = await client.post(
        "/auth/register",
        json={
            "full_name": full_name,
            "email": email,
            "password": "StrongPassword!123",
            "confirm_password": "StrongPassword!123",
        },
    )
    assert reg_resp.status_code == 201
    login_resp = await client.post(
        "/auth/login",
        json={"email": email, "password": "StrongPassword!123"},
    )
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    med_resp = await client.post(
        "/medicines",
        headers=headers,
        json={"name": med_name, "stock_quantity": 30, "stock_unit": "tablets"},
    )
    assert med_resp.status_code == 201
    return reg_resp.json(), headers, med_resp.json()


@pytest.mark.asyncio
async def test_reminder_crud_recurrences_and_status(client: AsyncClient) -> None:
    _, headers, med = await _register_login_and_med(
        client,
        "Rem User",
        "rem@example.com",
    )
    today = date.today()

    # 1. Daily reminder
    daily_resp = await client.post(
        "/reminders",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "title": "Morning Dose",
            "reminder_time": "08:00",
            "timezone": "Asia/Kolkata",
            "recurrence_type": "daily",
            "start_date": today.isoformat(),
        },
    )
    assert daily_resp.status_code == 201
    daily = daily_resp.json()
    assert daily["recurrence_type"] == "daily"
    assert daily["timezone"] == "Asia/Kolkata"

    # 2. Weekly reminder
    weekly_resp = await client.post(
        "/reminders",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "title": "Weekly Dose",
            "reminder_time": "09:30",
            "timezone": "UTC",
            "recurrence_type": "weekly",
            "weekdays": [0],
            "start_date": today.isoformat(),
        },
    )
    assert weekly_resp.status_code == 201

    # 3. Custom weekday reminder
    custom_resp = await client.post(
        "/reminders",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "title": "MWF Dose",
            "reminder_time": "20:00",
            "timezone": "UTC",
            "recurrence_type": "custom_weekdays",
            "weekdays": [0, 2, 4],
            "start_date": today.isoformat(),
        },
    )
    assert custom_resp.status_code == 201

    # Weekly without weekdays rejected
    bad_weekly = await client.post(
        "/reminders",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "title": "Bad Weekly",
            "reminder_time": "10:00",
            "timezone": "UTC",
            "recurrence_type": "weekly",
            "weekdays": [],
            "start_date": today.isoformat(),
        },
    )
    assert bad_weekly.status_code == 422

    # List & filter
    all_rems = await client.get("/reminders", headers=headers)
    assert len(all_rems.json()) == 3

    # Update
    upd = await client.put(
        f"/reminders/{daily['id']}",
        headers=headers,
        json={"title": "Morning Dose Updated", "reminder_time": "08:30"},
    )
    assert upd.status_code == 200
    assert upd.json()["title"] == "Morning Dose Updated"
    assert upd.json()["reminder_time"] == "08:30"

    # Deactivate & reactivate
    off = await client.patch(
        f"/reminders/{daily['id']}/status",
        headers=headers,
        json={"is_active": False},
    )
    assert off.status_code == 200
    assert off.json()["is_active"] is False

    active_only = await client.get("/reminders", headers=headers, params={"is_active": True})
    assert len(active_only.json()) == 2

    # Delete
    del_resp = await client.delete(f"/reminders/{daily['id']}", headers=headers)
    assert del_resp.status_code == 204
    assert (await client.get(f"/reminders/{daily['id']}", headers=headers)).status_code == 404


@pytest.mark.asyncio
async def test_cross_user_and_ownership_protection(client: AsyncClient) -> None:
    _, headers_a, med_a = await _register_login_and_med(
        client,
        "User A",
        "rem_a@example.com",
    )
    _, headers_b, med_b = await _register_login_and_med(
        client,
        "User B",
        "rem_b@example.com",
    )

    fp_a = await client.post(
        "/family-profiles",
        headers=headers_a,
        json={"full_name": "A Relative", "relationship": "Spouse"},
    )
    fp_a_id = fp_a.json()["id"]

    # User B cannot create reminder for User A's medicine
    cross_med = await client.post(
        "/reminders",
        headers=headers_b,
        json={
            "medicine_id": med_a["id"],
            "title": "Unauthorized",
            "reminder_time": "08:00",
            "timezone": "UTC",
            "recurrence_type": "daily",
            "start_date": date.today().isoformat(),
        },
    )
    assert cross_med.status_code == 404

    # User B cannot link User A's family profile
    cross_fp = await client.post(
        "/reminders",
        headers=headers_b,
        json={
            "medicine_id": med_b["id"],
            "family_profile_id": fp_a_id,
            "title": "Unauthorized FP",
            "reminder_time": "08:00",
            "timezone": "UTC",
            "recurrence_type": "daily",
            "start_date": date.today().isoformat(),
        },
    )
    assert cross_fp.status_code == 404

    # User A creates valid reminder; User B cannot read/update/delete it
    rem_a = await client.post(
        "/reminders",
        headers=headers_a,
        json={
            "medicine_id": med_a["id"],
            "title": "Private Reminder",
            "reminder_time": "09:00",
            "timezone": "UTC",
            "recurrence_type": "daily",
            "start_date": date.today().isoformat(),
        },
    )
    rem_id = rem_a.json()["id"]
    assert (await client.get(f"/reminders/{rem_id}", headers=headers_b)).status_code == 404
    assert (await client.put(f"/reminders/{rem_id}", headers=headers_b, json={"title": "Tampered"})).status_code == 404
    assert (await client.delete(f"/reminders/{rem_id}", headers=headers_b)).status_code == 404


@pytest.mark.asyncio
async def test_notifications_timezone_and_idempotency(client: AsyncClient) -> None:
    _, headers, med = await _register_login_and_med(
        client,
        "Notif User",
        "notif@example.com",
    )

    # Create daily reminder at 08:00 Asia/Kolkata (02:30 UTC)
    rem_resp = await client.post(
        "/reminders",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "title": "IST Morning Dose",
            "reminder_time": "08:00",
            "timezone": "Asia/Kolkata",
            "recurrence_type": "daily",
            "start_date": "2026-12-20",
        },
    )
    assert rem_resp.status_code == 201

    # Reference time: 2026-12-20T03:00:00Z (08:30 IST — due 30 min ago!)
    ref_time = "2026-12-20T03:00:00Z"

    # Today endpoint respects timezone boundary
    today_ist = await client.get(
        "/reminders/today",
        headers=headers,
        params={"timezone": "Asia/Kolkata", "reference_time": ref_time},
    )
    assert today_ist.status_code == 200
    assert len(today_ist.json()) == 1
    assert today_ist.json()[0]["scheduled_at_utc"].startswith("2026-12-20T02:30:00")

    # Generate due notifications twice — second run must create 0 duplicates
    gen1 = await client.post(
        "/notifications/generate-due",
        headers=headers,
        params={"reference_time": ref_time, "lookback_hours": 12},
    )
    assert gen1.status_code == 200
    assert gen1.json()["generated_count"] == 1
    notif_id = gen1.json()["notifications"][0]["id"]

    gen2 = await client.post(
        "/notifications/generate-due",
        headers=headers,
        params={"reference_time": ref_time, "lookback_hours": 12},
    )
    assert gen2.status_code == 200
    assert gen2.json()["generated_count"] == 0

    # Unread count & mark read
    unread = await client.get("/notifications/unread-count", headers=headers)
    assert unread.json()["unread_count"] == 1

    read_resp = await client.patch(f"/notifications/{notif_id}/read", headers=headers)
    assert read_resp.status_code == 200
    assert read_resp.json()["is_read"] is True

    unread_after = await client.get("/notifications/unread-count", headers=headers)
    assert unread_after.json()["unread_count"] == 0


@pytest.mark.asyncio
async def test_logs_missed_doses_corrections_and_adherence_reports(
    client: AsyncClient,
) -> None:
    _, headers, med = await _register_login_and_med(
        client,
        "Adh User",
        "adh@example.com",
        med_name="AdhMed",
    )

    today = datetime.now(UTC).date()
    start_day = today - timedelta(days=3)

    rem_resp = await client.post(
        "/reminders",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "title": "Daily Adh Reminder",
            "reminder_time": "08:00",
            "timezone": "UTC",
            "recurrence_type": "daily",
            "start_date": start_day.isoformat(),
        },
    )
    rem_id = rem_resp.json()["id"]

    occ_day0 = datetime(start_day.year, start_day.month, start_day.day, 8, 0, tzinfo=UTC)
    occ_day1 = occ_day0 + timedelta(days=1)
    occ_day2 = occ_day0 + timedelta(days=2)
    future_ref = occ_day2 + timedelta(hours=3)

    # Record Taken for day 0
    log1 = await client.post(
        "/medication-logs",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "reminder_id": rem_id,
            "scheduled_at": occ_day0.isoformat(),
            "recorded_at": occ_day0.isoformat(),
            "status": "Taken",
        },
    )
    assert log1.status_code == 201

    # Duplicate log for same reminder occurrence rejected (409)
    dup_log = await client.post(
        "/medication-logs",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "reminder_id": rem_id,
            "scheduled_at": occ_day0.isoformat(),
            "status": "Taken",
        },
    )
    assert dup_log.status_code == 409

    # Record Skipped for day 1
    log2 = await client.post(
        "/medication-logs",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "reminder_id": rem_id,
            "scheduled_at": occ_day1.isoformat(),
            "recorded_at": occ_day1.isoformat(),
            "status": "Skipped",
        },
    )
    assert log2.status_code == 201

    # Identify missed doses as of occ_day2 + 3h (grace 60m) -> day 2 is Missed, future NOT missed
    missed_resp = await client.get(
        "/medication-logs/missed",
        headers=headers,
        params={
            "reference_time": future_ref.isoformat(),
            "lookback_days": 5,
            "grace_minutes": 60,
        },
    )
    assert missed_resp.status_code == 200
    missed_items = missed_resp.json()
    assert len(missed_items) == 1
    assert missed_items[0]["auto_marked_missed"] is True
    missed_id = missed_items[0]["id"]

    # Calling /missed again does not duplicate missed records
    missed_again = await client.get(
        "/medication-logs/missed",
        headers=headers,
        params={
            "reference_time": future_ref.isoformat(),
            "lookback_days": 5,
            "grace_minutes": 60,
        },
    )
    assert len(missed_again.json()) == 1

    # Summary before correction: 1 Taken, 1 Skipped, 1 Missed -> 33.33%
    sum1 = await client.get("/adherence/summary", headers=headers)
    assert sum1.status_code == 200
    assert sum1.json()["taken_count"] == 1
    assert sum1.json()["skipped_count"] == 1
    assert sum1.json()["missed_count"] == 1
    assert sum1.json()["adherence_percentage"] == 33.33

    # User explicitly corrects missed dose -> Taken
    corr = await client.put(
        f"/medication-logs/{missed_id}",
        headers=headers,
        json={"status": "Taken", "note": "Forgot to log earlier"},
    )
    assert corr.status_code == 200
    assert corr.json()["status"] == "Taken"
    assert corr.json()["auto_marked_missed"] is False

    # Summary after correction: 2 Taken, 1 Skipped, 0 Missed -> 66.67%
    sum2 = await client.get("/adherence/summary", headers=headers)
    assert sum2.json()["taken_count"] == 2
    assert sum2.json()["missed_count"] == 0
    assert sum2.json()["adherence_percentage"] == 66.67

    # Medicine-specific report
    med_rep = await client.get(f"/adherence/medicine/{med['id']}", headers=headers)
    assert med_rep.status_code == 200
    assert med_rep.json()["medicine_name"] == "AdhMed"
    assert med_rep.json()["adherence_percentage"] == 66.67

    # Weekly trend report
    weekly = await client.get("/adherence/weekly", headers=headers, params={"weeks": 4})
    assert weekly.status_code == 200
    assert weekly.json()["weeks"] == 4
    assert len(weekly.json()["data"]) == 4


@pytest.mark.asyncio
async def test_future_reminder_never_marked_missed(client: AsyncClient) -> None:
    _, headers, med = await _register_login_and_med(
        client,
        "Future User",
        "future@example.com",
    )
    tomorrow = date.today() + timedelta(days=1)

    await client.post(
        "/reminders",
        headers=headers,
        json={
            "medicine_id": med["id"],
            "title": "Tomorrow Dose",
            "reminder_time": "10:00",
            "timezone": "UTC",
            "recurrence_type": "once",
            "start_date": tomorrow.isoformat(),
        },
    )

    missed = await client.get("/medication-logs/missed", headers=headers)
    assert missed.status_code == 200
    assert missed.json() == []
