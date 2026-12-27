"""Regression tests for customer-reported bugs (reminders auto-gen & interaction check)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bson import ObjectId

from app.services import medicine_info_service, reminder_service


@pytest.mark.asyncio
async def test_sync_reminders_for_manual_medicine_creates_slots_and_deduplicates() -> None:
    med_id = ObjectId()
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Metformin",
        "dosage_strength": "500 mg",
        "frequency": "twice daily",
        "duration": "3 days",
        "start_date": "2026-12-27",
        "end_date": "2026-12-29",
        "status": "Active",
    }
    inserted_docs: list[dict] = []

    async def _fake_insert_one(doc: dict):
        inserted_docs.append(doc)
        return MagicMock(inserted_id=ObjectId())

    def _fake_find_one_factory(doc):
        return AsyncMock(return_value=doc)

    fake_meds = MagicMock()
    fake_meds.find_one = _fake_find_one_factory(med_doc)

    fake_users = MagicMock()
    fake_users.find_one = _fake_find_one_factory({
        "supabase_user_id": "u1",
        "preferred_timezone": "Asia/Kolkata",
        "reminder_times": {"morning": "08:00", "afternoon": "13:00", "evening": "20:00", "bedtime": "22:00"},
    })

    def _fake_rem_find(_query):
        cur = MagicMock()
        cur.to_list = AsyncMock(return_value=list(inserted_docs))
        return cur

    fake_rems = MagicMock()
    fake_rems.find = _fake_rem_find
    fake_rems.insert_one = AsyncMock(side_effect=_fake_insert_one)

    cols = {"medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        first = await reminder_service.sync_reminders_for_medicine("u1", str(med_id))
        second = await reminder_service.sync_reminders_for_medicine("u1", str(med_id))

    assert len(first) == 2
    assert second == []
    assert sorted(d["reminder_time"] for d in inserted_docs) == ["08:00", "20:00"]
    assert all(d["start_date"] == "2026-12-27" and d["end_date"] == "2026-12-29" for d in inserted_docs)
    assert all(d["source_type"] == "manual" for d in inserted_docs)


@pytest.mark.asyncio
async def test_sync_reminders_for_medicine_never_fabricates_when_schedule_incomplete() -> None:
    med_id = ObjectId()
    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(return_value=None)
    fake_rems = MagicMock()
    fake_rems.insert_one = AsyncMock()

    # Case 1: missing duration & end_date
    fake_meds_no_dur = MagicMock()
    fake_meds_no_dur.find_one = AsyncMock(return_value={
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Vitamin D",
        "frequency": "once daily",
        "duration": None,
        "start_date": "2026-12-27",
        "end_date": None,
        "status": "Active",
    })
    with patch.object(
        reminder_service,
        "get_collection",
        side_effect=lambda name: {"medicines": fake_meds_no_dur, "users": fake_users, "reminders": fake_rems}[name],
    ):
        assert await reminder_service.sync_reminders_for_medicine("u1", str(med_id)) == []

    # Case 2: missing frequency
    fake_meds_no_freq = MagicMock()
    fake_meds_no_freq.find_one = AsyncMock(return_value={
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Gaviscon",
        "frequency": None,
        "duration": "5 days",
        "start_date": "2026-12-27",
        "end_date": "2026-12-31",
        "status": "Active",
    })
    with patch.object(
        reminder_service,
        "get_collection",
        side_effect=lambda name: {"medicines": fake_meds_no_freq, "users": fake_users, "reminders": fake_rems}[name],
    ):
        assert await reminder_service.sync_reminders_for_medicine("u1", str(med_id)) == []

    fake_rems.insert_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_interaction_check_matches_singular_class_stem_in_warnings_section() -> None:
    async def _fake_search(query: str, limit: int = 5):
        if query.lower() == "metformin":
            return {
                "status": "ok",
                "results": [
                    {
                        "id": "set-met",
                        "generic_name": "METFORMIN HYDROCHLORIDE",
                        "drug_interactions_text": None,
                        "warnings": "Concomitant use with a sulfonylurea may increase risk of hypoglycemia.",
                        "precautions": None,
                        "source_name": "openFDA Drug Labeling (FDA SPL)",
                        "source_url": "https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=set-met",
                        "last_updated": "2026-01-01",
                    }
                ],
            }
        return {"status": "not_found", "results": []}

    with patch.object(medicine_info_service, "search_openfda_medicines", side_effect=_fake_search):
        result = await medicine_info_service.check_drug_interactions(["Metformin", "Sulfonylureas"])

    assert len(result["findings"]) == 1
    assert result["findings"][0]["matched_term"] == "sulfonylurea"
    assert "hypoglycemia" in result["findings"][0]["evidence_excerpt"].lower()
    assert "Sulfonylureas" in result["unavailable_medicines"]
    assert "does NOT prove" in result["disclaimer"]


def test_plural_stemming_skips_ss_is_us_endings() -> None:
    assert medicine_info_service._candidate_term_variants("Sulfonylureas") == {"sulfonylureas", "sulfonylurea"}
    assert medicine_info_service._candidate_term_variants("Corticosteroids") == {"corticosteroids", "corticosteroid"}
    assert medicine_info_service._candidate_term_variants("Cannabis") == {"cannabis"}
    assert medicine_info_service._candidate_term_variants("Access") == {"access"}
    assert medicine_info_service._candidate_term_variants("Stimulus") == {"stimulus"}


@pytest.mark.asyncio
async def test_create_medicine_logs_warning_and_succeeds_when_reminder_sync_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging
    from app.schemas.medicine import MedicineCreateRequest
    from app.services import medicine_service

    med_oid = ObjectId()
    fake_col = MagicMock()
    fake_col.insert_one = AsyncMock(return_value=MagicMock(inserted_id=med_oid))

    payload = MedicineCreateRequest(
        name="Metformin",
        dosage_strength="500 mg",
        frequency="twice daily",
        duration="3 days",
    )
    with (
        caplog.at_level(logging.WARNING, logger="app.services.medicine_service"),
        patch.object(medicine_service, "get_collection", return_value=fake_col),
        patch.object(
            reminder_service,
            "sync_reminders_for_medicine",
            new=AsyncMock(side_effect=RuntimeError("reminder db glitch")),
        ),
    ):
        created = await medicine_service.create_medicine("u1", payload)

    assert created.id == str(med_oid)
    assert created.name == "Metformin"
    assert any("Auto-reminder sync failed after creating medicine" in r.message for r in caplog.records)
    assert not any("reminder db glitch" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_update_medicine_triggers_reminder_sync_and_preserves_logs() -> None:
    from datetime import UTC, datetime
    from app.schemas.medicine import MedicineUpdateRequest
    from app.services import medicine_service

    med_oid = ObjectId()
    now = datetime.now(UTC)
    existing = {
        "_id": med_oid,
        "owner_user_id": "u1",
        "name": "Metformin",
        "dosage_strength": "500 mg",
        "frequency": None,
        "duration": None,
        "start_date": "2026-12-27",
        "end_date": None,
        "status": "Active",
        "data_source": "user_entered",
        "stock_quantity": 10,
        "stock_unit": "tablets",
        "low_stock_threshold": 5,
        "created_at": now,
        "updated_at": now,
    }
    updated_doc = {**existing, "frequency": "twice daily", "duration": "3 days", "end_date": "2026-12-29"}

    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=existing)
    fake_meds.find_one_and_update = AsyncMock(return_value=updated_doc)
    fake_rems = MagicMock()
    fake_rems.update_many = AsyncMock()
    fake_rems.delete_many = AsyncMock()
    fake_logs = MagicMock()
    fake_logs.delete_many = AsyncMock()
    sync_mock = AsyncMock(return_value=["rem1", "rem2"])

    cols = {"medicines": fake_meds, "reminders": fake_rems, "medication_logs": fake_logs}
    with (
        patch.object(medicine_service, "get_collection", side_effect=lambda name: cols[name]),
        patch.object(reminder_service, "sync_reminders_for_medicine", new=sync_mock),
    ):
        res = await medicine_service.update_medicine(
            "u1",
            str(med_oid),
            MedicineUpdateRequest(frequency="twice daily", duration="3 days"),
        )

    assert res.frequency == "twice daily"
    sync_mock.assert_awaited_once_with("u1", str(med_oid))
    fake_rems.delete_many.assert_not_awaited()
    fake_logs.delete_many.assert_not_awaited()
