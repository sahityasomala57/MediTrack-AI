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
        oid = doc.setdefault("_id", ObjectId())
        inserted_docs.append(doc)
        return MagicMock(inserted_id=oid)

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
    fake_rems.update_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()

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
    fake_rems.delete_many = AsyncMock()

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


def test_resolve_schedule_slots_handles_explicit_slot_doses_and_4part_patterns() -> None:
    assert reminder_service._resolve_schedule_slots(
        None,
        None,
        morning_dose="1",
        evening_dose="1",
    ) == [("morning", "Morning"), ("evening", "Evening")]

    assert reminder_service._resolve_schedule_slots(
        "1-0-1-1",
        None,
    ) == [("morning", "Morning"), ("evening", "Evening"), ("bedtime", "Bedtime")]

    assert reminder_service._resolve_schedule_slots(
        None,
        "2x daily",
    ) == [("morning", "Morning"), ("evening", "Evening")]

    assert reminder_service._resolve_schedule_slots(
        None,
        "every night",
    ) == [("bedtime", "Bedtime")]

    assert reminder_service._resolve_schedule_slots(
        None,
        "PRN as needed",
        morning_dose="0",
        evening_dose="0",
    ) == []


@pytest.mark.asyncio
async def test_sync_reminders_updates_in_place_prunes_stale_and_respects_timezone() -> None:
    med_id = ObjectId()
    rem_morning_id = ObjectId()
    rem_evening_id = ObjectId()
    existing_rems = [
        {
            "_id": rem_morning_id,
            "owner_user_id": "u-tz",
            "medicine_id": str(med_id),
            "slot_period": "morning",
            "reminder_time": "08:00",
            "source_type": "manual",
            "start_date": "2026-12-27",
            "end_date": "2026-12-29",
        },
        {
            "_id": rem_evening_id,
            "owner_user_id": "u-tz",
            "medicine_id": str(med_id),
            "slot_period": "evening",
            "reminder_time": "20:00",
            "source_type": "manual",
            "start_date": "2026-12-27",
            "end_date": "2026-12-29",
        },
    ]
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u-tz",
        "name": "Amlodipine",
        "dosage_strength": "5 mg",
        "frequency": "once daily",
        "duration": "7 days",
        "start_date": "2026-12-27",
        "end_date": "2027-01-02",
        "status": "Active",
    }

    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=med_doc)
    fake_meds.update_one = AsyncMock()

    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(
        return_value={
            "supabase_user_id": "u-tz",
            "preferred_timezone": "America/New_York",
            "reminder_times": {
                "morning": "07:30",
                "afternoon": "12:30",
                "evening": "19:30",
                "bedtime": "22:30",
            },
        }
    )

    fake_rems = MagicMock()
    fake_cur = MagicMock()
    fake_cur.to_list = AsyncMock(return_value=existing_rems)
    fake_rems.find = MagicMock(return_value=fake_cur)
    fake_rems.update_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()
    fake_rems.insert_one = AsyncMock()

    cols = {"medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        created = await reminder_service.sync_reminders_for_medicine("u-tz", str(med_id))

    assert created == []
    fake_rems.insert_one.assert_not_awaited()
    fake_rems.delete_many.assert_awaited_once()
    deleted_query = fake_rems.delete_many.call_args.args[0]
    assert deleted_query["owner_user_id"] == "u-tz"
    assert deleted_query["_id"]["$in"] == [rem_evening_id]

    fake_rems.update_one.assert_awaited_once()
    upd_filter, upd_doc = fake_rems.update_one.call_args.args
    assert upd_filter == {"_id": rem_morning_id, "owner_user_id": "u-tz"}
    assert upd_doc["$set"]["reminder_time"] == "07:30"
    assert upd_doc["$set"]["timezone"] == "America/New_York"
    assert upd_doc["$set"]["end_date"] == "2027-01-02"


@pytest.mark.asyncio
async def test_sync_reminders_scopes_medicine_lookup_to_authenticated_owner() -> None:
    med_id = ObjectId()
    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=None)
    fake_rems = MagicMock()
    fake_rems.insert_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()
    cols = {"medicines": fake_meds, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        assert await reminder_service.sync_reminders_for_medicine("other-user", str(med_id)) == []
    fake_meds.find_one.assert_awaited_once_with({"_id": med_id, "owner_user_id": "other-user"})
    fake_rems.insert_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_manual_sync_never_deletes_prescription_confirmed_reminders() -> None:
    med_id = ObjectId()
    rx_morning_id = ObjectId()
    rx_evening_id = ObjectId()
    rx_legacy_id = ObjectId()
    rx_legacy_same_time_id = ObjectId()
    manual_morning_id = ObjectId()
    manual_stale_id = ObjectId()

    existing_rems = [
        {
            "_id": rx_morning_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": "morning",
            "reminder_time": "08:00",
            "source_type": "prescription_confirmed",
        },
        {
            "_id": rx_evening_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": "evening",
            "reminder_time": "20:00",
            "source_type": "prescription_confirmed",
        },
        {
            "_id": rx_legacy_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": None,
            "reminder_time": "21:30",
            "source_type": "prescription_confirmed",
        },
        {
            "_id": rx_legacy_same_time_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": None,
            "reminder_time": "08:00",
            "source_type": "prescription_confirmed",
        },
        {
            "_id": manual_morning_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": "morning",
            "reminder_time": "08:00",
            "source_type": "manual",
        },
        {
            "_id": manual_stale_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": "afternoon",
            "reminder_time": "13:00",
            "source_type": "manual",
        },
    ]
    rx_ids = {rx_morning_id, rx_evening_id, rx_legacy_id, rx_legacy_same_time_id}
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Metformin",
        "frequency": "once daily",
        "duration": "5 days",
        "start_date": "2026-12-27",
        "end_date": "2026-12-31",
        "status": "Active",
    }

    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=med_doc)
    fake_meds.update_one = AsyncMock()
    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(return_value=None)
    fake_cur = MagicMock()
    fake_cur.to_list = AsyncMock(return_value=existing_rems)
    fake_rems = MagicMock()
    fake_rems.find = MagicMock(return_value=fake_cur)
    fake_rems.update_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()
    fake_rems.insert_one = AsyncMock()

    cols = {"medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        await reminder_service.sync_reminders_for_medicine("u1", str(med_id))

    fake_rems.delete_many.assert_awaited_once()
    deleted_ids = fake_rems.delete_many.call_args.args[0]["_id"]["$in"]
    assert deleted_ids == [manual_stale_id]
    assert rx_ids.isdisjoint(deleted_ids)

    fake_rems.update_one.assert_awaited_once()
    upd_filter = fake_rems.update_one.call_args.args[0]
    assert upd_filter == {"_id": manual_morning_id, "owner_user_id": "u1"}
    assert upd_filter["_id"] not in rx_ids
    fake_rems.insert_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_prescription_sync_never_modifies_or_deletes_manual_reminders() -> None:
    rx_id = ObjectId()
    med_id = ObjectId()
    manual_morning_id = ObjectId()
    manual_legacy_same_time_id = ObjectId()
    manual_evening_id = ObjectId()
    rx_morning_id = ObjectId()
    rx_stale_afternoon_id = ObjectId()

    rx_doc = {
        "_id": rx_id,
        "owner_user_id": "u1",
        "verification_status": "confirmed",
        "created_medicine_ids": [str(med_id)],
        "prescription_date": "2026-12-27",
    }
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Atorvastatin",
        "frequency": "once daily",
        "duration": "7 days",
        "start_date": "2026-12-27",
        "end_date": "2027-01-02",
        "status": "Active",
    }
    existing_rems = [
        {
            "_id": manual_morning_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "prescription_id": str(rx_id),
            "slot_period": "morning",
            "reminder_time": "08:00",
            "source_type": "manual",
        },
        {
            "_id": manual_legacy_same_time_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "prescription_id": str(rx_id),
            "slot_period": None,
            "reminder_time": "08:00",
            "source_type": "manual",
        },
        {
            "_id": manual_evening_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "prescription_id": str(rx_id),
            "slot_period": "evening",
            "reminder_time": "20:00",
            "source_type": "manual",
        },
        {
            "_id": rx_morning_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "prescription_id": str(rx_id),
            "slot_period": "morning",
            "reminder_time": "08:00",
            "source_type": "prescription_confirmed",
        },
        {
            "_id": rx_stale_afternoon_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "prescription_id": str(rx_id),
            "slot_period": "afternoon",
            "reminder_time": "13:00",
            "source_type": "prescription_confirmed",
        },
    ]
    manual_ids = {manual_morning_id, manual_legacy_same_time_id, manual_evening_id}

    fake_rxs = MagicMock()
    fake_rxs.find_one = AsyncMock(return_value=rx_doc)
    fake_meds_cur = MagicMock()
    fake_meds_cur.to_list = AsyncMock(return_value=[med_doc])
    fake_meds = MagicMock()
    fake_meds.find = MagicMock(return_value=fake_meds_cur)
    fake_meds.update_one = AsyncMock()
    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(return_value=None)
    fake_rems_cur = MagicMock()
    fake_rems_cur.to_list = AsyncMock(return_value=existing_rems)
    fake_rems = MagicMock()
    fake_rems.find = MagicMock(return_value=fake_rems_cur)
    fake_rems.update_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()
    fake_rems.insert_one = AsyncMock()

    cols = {"prescriptions": fake_rxs, "medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        active_ids, skipped = await reminder_service.sync_confirmed_prescription_reminders("u1", str(rx_id))

    assert skipped == []
    assert active_ids == [str(rx_morning_id)]

    # Both the removed-medicine cleanup delete_many and the stale-slot delete_many must never touch manual IDs
    for call in fake_rems.delete_many.call_args_list:
        query = call.args[0]
        if "_id" in query:
            assert query["_id"]["$in"] == [rx_stale_afternoon_id]
            assert manual_ids.isdisjoint(query["_id"]["$in"])
        else:
            assert query["source_type"] == "prescription_confirmed"

    fake_rems.update_one.assert_awaited_once()
    upd_filter = fake_rems.update_one.call_args.args[0]
    assert upd_filter == {"_id": rx_morning_id, "owner_user_id": "u1"}
    assert upd_filter["_id"] not in manual_ids
    fake_rems.insert_one.assert_not_awaited()


@pytest.mark.asyncio
async def test_overlapping_legacy_reminders_without_slot_period_isolated_by_source() -> None:
    med_id = ObjectId()
    rx_legacy_id = ObjectId()
    manual_legacy_id = ObjectId()

    existing_rems = [
        {
            "_id": rx_legacy_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": None,
            "reminder_time": "08:00",
            "source_type": "prescription_confirmed",
        },
        {
            "_id": manual_legacy_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": None,
            "reminder_time": "08:00",
            "source_type": "manual",
        },
    ]
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Metformin",
        "frequency": "once daily",
        "duration": "5 days",
        "start_date": "2026-12-27",
        "end_date": "2026-12-31",
        "status": "Active",
    }

    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=med_doc)
    fake_meds.update_one = AsyncMock()
    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(return_value=None)
    fake_cur = MagicMock()
    fake_cur.to_list = AsyncMock(return_value=existing_rems)
    fake_rems = MagicMock()
    fake_rems.find = MagicMock(return_value=fake_cur)
    fake_rems.update_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()
    fake_rems.insert_one = AsyncMock()

    cols = {"medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        await reminder_service.sync_reminders_for_medicine("u1", str(med_id))

    fake_rems.delete_many.assert_not_awaited()
    fake_rems.insert_one.assert_not_awaited()
    fake_rems.update_one.assert_awaited_once()
    upd_filter = fake_rems.update_one.call_args.args[0]
    assert upd_filter == {"_id": manual_legacy_id, "owner_user_id": "u1"}
    assert upd_filter["_id"] != rx_legacy_id


@pytest.mark.asyncio
@pytest.mark.parametrize("existing_source,sync_source", [
    ("manual", "prescription_confirmed"),
    ("prescription_confirmed", "manual"),
])
async def test_exact_time_dedup_is_scoped_to_current_source_type(
    existing_source: str,
    sync_source: str,
) -> None:
    rx_id = ObjectId()
    med_id = ObjectId()
    other_rem_id = ObjectId()
    stored_rems: list[dict] = [
        {
            "_id": other_rem_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "prescription_id": str(rx_id),
            "slot_period": "morning",
            "reminder_time": "08:00",
            "source_type": existing_source,
        }
    ]
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Metformin",
        "frequency": "once daily",
        "duration": "5 days",
        "start_date": "2026-12-27",
        "end_date": "2026-12-31",
        "status": "Active",
    }
    rx_doc = {
        "_id": rx_id,
        "owner_user_id": "u1",
        "verification_status": "confirmed",
        "created_medicine_ids": [str(med_id)],
        "prescription_date": "2026-12-27",
    }

    async def _ins(doc: dict):
        oid = doc.setdefault("_id", ObjectId())
        stored_rems.append(doc)
        return MagicMock(inserted_id=oid)

    fake_rxs = MagicMock()
    fake_rxs.find_one = AsyncMock(return_value=rx_doc)
    fake_meds_cur = MagicMock()
    fake_meds_cur.to_list = AsyncMock(return_value=[med_doc])
    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=med_doc)
    fake_meds.find = MagicMock(return_value=fake_meds_cur)
    fake_meds.update_one = AsyncMock()
    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(return_value=None)
    fake_rems = MagicMock()
    fake_rems.find = lambda _q: MagicMock(to_list=AsyncMock(return_value=list(stored_rems)))
    fake_rems.insert_one = AsyncMock(side_effect=_ins)
    fake_rems.update_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()

    cols = {"prescriptions": fake_rxs, "medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        if sync_source == "manual":
            first_created = await reminder_service.sync_reminders_for_medicine("u1", str(med_id))
            second_created = await reminder_service.sync_reminders_for_medicine("u1", str(med_id))
            assert len(first_created) == 1
            assert second_created == []
        else:
            first_active, first_skipped = await reminder_service.sync_confirmed_prescription_reminders("u1", str(rx_id))
            second_active, second_skipped = await reminder_service.sync_confirmed_prescription_reminders("u1", str(rx_id))
            assert first_skipped == []
            assert second_skipped == []
            assert len(first_active) == 1
            assert second_active == first_active
            assert first_active[0] != str(other_rem_id)

    assert len(stored_rems) == 2
    assert {r["source_type"] for r in stored_rems} == {"manual", "prescription_confirmed"}
    assert all(r["reminder_time"] == "08:00" for r in stored_rems)
    for call in fake_rems.update_one.call_args_list:
        assert call.args[0]["_id"] != other_rem_id
    for call in fake_rems.delete_many.call_args_list:
        if "_id" in call.args[0]:
            assert other_rem_id not in call.args[0]["_id"]["$in"]


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_end", ["2026-12-29", "2027-01-10"])
async def test_explicit_end_date_takes_precedence_over_duration(explicit_end: str) -> None:
    med_id = ObjectId()
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Amoxicillin",
        "frequency": "once daily",
        "duration": "5 days",  # would derive 2026-12-31
        "start_date": "2026-12-27",
        "end_date": explicit_end,
        "status": "Active",
    }
    inserted: list[dict] = []

    async def _ins(doc: dict):
        oid = doc.setdefault("_id", ObjectId())
        inserted.append(doc)
        return MagicMock(inserted_id=oid)

    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=med_doc)
    fake_meds.update_one = AsyncMock()
    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(return_value=None)
    fake_cur = MagicMock()
    fake_cur.to_list = AsyncMock(return_value=[])
    fake_rems = MagicMock()
    fake_rems.find = MagicMock(return_value=fake_cur)
    fake_rems.insert_one = AsyncMock(side_effect=_ins)
    fake_rems.delete_many = AsyncMock()

    cols = {"medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        created = await reminder_service.sync_reminders_for_medicine("u1", str(med_id))

    assert len(created) == 1
    assert inserted[0]["end_date"] == explicit_end
    fake_meds.update_one.assert_not_awaited()


def test_prn_combined_with_daily_and_per_slot_parse_frequency_and_duration() -> None:
    from datetime import date

    assert reminder_service._resolve_schedule_slots(None, "once daily as needed") == []
    assert reminder_service._resolve_schedule_slots(None, "daily PRN") == []
    assert reminder_service._resolve_schedule_slots("1-0-1-0", None) == [
        ("morning", "Morning"),
        ("evening", "Evening"),
    ]

    understood, labels, days, end_dt = reminder_service.parse_frequency_and_duration(
        None,
        "5 days",
        date(2026, 12, 27),
        morning_dose="1",
        evening_dose="1",
    )
    assert understood is True
    assert labels == ["Morning", "Evening"]
    assert days == 5
    assert end_dt == date(2026, 12, 31)


@pytest.mark.asyncio
async def test_legacy_reminder_without_slot_period_updates_in_place() -> None:
    med_id = ObjectId()
    legacy_id = ObjectId()
    existing_rems = [
        {
            "_id": legacy_id,
            "owner_user_id": "u1",
            "medicine_id": str(med_id),
            "slot_period": None,
            "reminder_time": "08:00",
            "source_type": "manual",
            "start_date": "2026-12-27",
            "end_date": "2026-12-29",
        }
    ]
    med_doc = {
        "_id": med_id,
        "owner_user_id": "u1",
        "name": "Losartan",
        "dosage_strength": "50 mg",
        "frequency": "once daily",
        "duration": "7 days",
        "start_date": "2026-12-27",
        "end_date": "2027-01-02",
        "status": "Active",
    }

    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value=med_doc)
    fake_meds.update_one = AsyncMock()
    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(
        return_value={"supabase_user_id": "u1", "preferred_timezone": "Asia/Kolkata", "reminder_times": {"morning": "08:00"}}
    )
    fake_cur = MagicMock()
    fake_cur.to_list = AsyncMock(return_value=existing_rems)
    fake_rems = MagicMock()
    fake_rems.find = MagicMock(return_value=fake_cur)
    fake_rems.update_one = AsyncMock()
    fake_rems.insert_one = AsyncMock()
    fake_rems.delete_many = AsyncMock()

    cols = {"medicines": fake_meds, "users": fake_users, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        created = await reminder_service.sync_reminders_for_medicine("u1", str(med_id))

    assert created == []
    fake_rems.insert_one.assert_not_awaited()
    fake_rems.delete_many.assert_not_awaited()
    fake_rems.update_one.assert_awaited_once()
    upd_filter, upd_doc = fake_rems.update_one.call_args.args
    assert upd_filter == {"_id": legacy_id, "owner_user_id": "u1"}
    assert upd_doc["$set"]["slot_period"] == "morning"
    assert upd_doc["$set"]["end_date"] == "2027-01-02"


@pytest.mark.asyncio
async def test_sync_reminders_deactivates_manual_reminders_for_inactive_medicine() -> None:
    med_id = ObjectId()
    fake_meds = MagicMock()
    fake_meds.find_one = AsyncMock(return_value={"_id": med_id, "owner_user_id": "u1", "status": "Discontinued"})
    fake_rems = MagicMock()
    fake_rems.update_many = AsyncMock()

    cols = {"medicines": fake_meds, "reminders": fake_rems}
    with patch.object(reminder_service, "get_collection", side_effect=lambda name: cols[name]):
        assert await reminder_service.sync_reminders_for_medicine("u1", str(med_id)) == []

    fake_rems.update_many.assert_awaited_once()
    flt, upd = fake_rems.update_many.call_args.args
    assert flt == {"owner_user_id": "u1", "medicine_id": str(med_id), "source_type": "manual"}
    assert upd["$set"]["is_active"] is False


@pytest.mark.asyncio
async def test_invalid_timezone_raises_http_400() -> None:
    from fastapi import HTTPException

    fake_users = MagicMock()
    fake_users.find_one = AsyncMock(return_value={"supabase_user_id": "u1", "preferred_timezone": "Mars/Phobos"})
    with patch.object(reminder_service, "get_collection", return_value=fake_users):
        with pytest.raises(HTTPException) as exc_info:
            await reminder_service._load_user_reminder_preferences("u1")
    assert exc_info.value.status_code == 400


def test_medicine_response_exposes_bedtime_dose() -> None:
    from datetime import UTC, datetime
    from app.services import medicine_service

    now = datetime.now(UTC)
    resp = medicine_service._serialize_medicine(
        {
            "_id": ObjectId(),
            "owner_user_id": "u1",
            "name": "Melatonin",
            "bedtime_dose": "1",
            "status": "Active",
            "data_source": "user_entered",
            "created_at": now,
            "updated_at": now,
        }
    )
    assert resp.bedtime_dose == "1"


@pytest.mark.asyncio
async def test_sync_confirmed_medicines_preserves_individual_start_date_over_override() -> None:
    from datetime import UTC, date, datetime
    from app.services import prescription_service

    inserted: list[dict] = []

    async def _ins(doc: dict):
        oid = doc.setdefault("_id", ObjectId())
        inserted.append(doc)
        return MagicMock(inserted_id=oid)

    fake_meds = MagicMock()
    fake_meds.insert_one = AsyncMock(side_effect=_ins)
    fake_rems = MagicMock()
    cols = {"medicines": fake_meds, "reminders": fake_rems}

    reviewed = {
        "medicines": [
            {"name": "Med A", "start_date": "2026-12-30", "frequency": "once daily", "duration": "3 days"},
            {"name": "Med B", "start_date": None, "frequency": "once daily", "duration": "3 days"},
        ]
    }
    with patch.object(prescription_service, "get_collection", side_effect=lambda name: cols[name]):
        ids = await prescription_service._sync_confirmed_medicines(
            "u1",
            "rx1",
            {"created_medicine_ids": [], "prescription_date": "2026-12-20"},
            reviewed,
            datetime.now(UTC),
            override_start_date=date(2026, 12, 25),
        )

    assert len(ids) == 2
    assert inserted[0]["start_date"] == "2026-12-30"
    assert inserted[1]["start_date"] == "2026-12-25"
