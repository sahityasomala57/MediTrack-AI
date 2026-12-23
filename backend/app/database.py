"""Asynchronous MongoDB connection, lifecycle, and index management.

Uses the modern PyMongo Async API (`AsyncMongoClient`), supporting both
local MongoDB instances (`mongodb://`) and MongoDB Atlas (`mongodb+srv://`).
"""

import logging
from typing import Any

from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import CollectionInvalid, PyMongoError

from app.config import settings

logger = logging.getLogger(__name__)

# Initial domain collections for MediTrack AI
REQUIRED_COLLECTIONS: tuple[str, ...] = (
    "users",
    "family_profiles",
    "medicines",
    "prescriptions",
    "reminders",
    "notifications",
    "medication_logs",
    "chat_history",
    "assistant_feedback",
    "medical_documents",
    "medical_chunks",
)


class _MongoManager:
    """Holds the shared AsyncMongoClient and active database handle."""

    client: AsyncMongoClient[dict[str, Any]] | None = None
    database: AsyncDatabase[dict[str, Any]] | None = None
    initialized: bool = False


_manager = _MongoManager()


def _create_client() -> AsyncMongoClient[dict[str, Any]]:
    """Instantiate a configured AsyncMongoClient without logging credentials."""
    return AsyncMongoClient(
        settings.MONGODB_URI,
        serverSelectionTimeoutMS=settings.MONGODB_TIMEOUT_MS,
        connectTimeoutMS=settings.MONGODB_TIMEOUT_MS,
        appname=settings.APP_NAME,
    )


async def ensure_collections_and_indexes(
    db: AsyncDatabase[dict[str, Any]],
) -> None:
    """Create initial collections (if missing) and ensure required indexes."""
    existing_collections = set(await db.list_collection_names())

    for collection_name in REQUIRED_COLLECTIONS:
        if collection_name not in existing_collections:
            try:
                await db.create_collection(collection_name)
            except CollectionInvalid:
                # Collection was created concurrently by another worker.
                pass

    # Users: enforce unique email addresses
    await db["users"].create_index(
        [("email", ASCENDING)],
        unique=True,
        name="uq_users_email",
    )

    # Family profiles: fast lookup by owning user
    await db["family_profiles"].create_index(
        [("user_id", ASCENDING)],
        name="idx_family_profiles_user_id",
    )
    await db["family_profiles"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_family_profiles_owner_user_id",
    )

    # Medicines: user-scoped access, profile filtering, name, status, and expiry lookups
    await db["medicines"].create_index(
        [("user_id", ASCENDING)],
        name="idx_medicines_user_id",
    )
    await db["medicines"].create_index(
        [("user_id", ASCENDING), ("profile_id", ASCENDING)],
        name="idx_medicines_user_profile",
    )
    await db["medicines"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_medicines_owner_user_id",
    )
    await db["medicines"].create_index(
        [("owner_user_id", ASCENDING), ("family_profile_id", ASCENDING)],
        name="idx_medicines_owner_family_profile",
    )
    await db["medicines"].create_index(
        [("owner_user_id", ASCENDING), ("name", ASCENDING)],
        name="idx_medicines_owner_name",
    )
    await db["medicines"].create_index(
        [("owner_user_id", ASCENDING), ("expiry_date", ASCENDING)],
        name="idx_medicines_owner_expiry_date",
    )
    await db["medicines"].create_index(
        [("owner_user_id", ASCENDING), ("status", ASCENDING)],
        name="idx_medicines_owner_status",
    )

    # Prescriptions: user-scoped access, profile filtering, status, and upload recency
    await db["prescriptions"].create_index(
        [("user_id", ASCENDING)],
        name="idx_prescriptions_user_id",
    )
    await db["prescriptions"].create_index(
        [("user_id", ASCENDING), ("profile_id", ASCENDING)],
        name="idx_prescriptions_user_profile",
    )
    await db["prescriptions"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_prescriptions_owner_user_id",
    )
    await db["prescriptions"].create_index(
        [("owner_user_id", ASCENDING), ("family_profile_id", ASCENDING)],
        name="idx_prescriptions_owner_family_profile",
    )
    await db["prescriptions"].create_index(
        [("owner_user_id", ASCENDING), ("processing_status", ASCENDING)],
        name="idx_prescriptions_owner_status",
    )
    await db["prescriptions"].create_index(
        [("owner_user_id", ASCENDING), ("uploaded_at", DESCENDING)],
        name="idx_prescriptions_owner_uploaded_at",
    )

    # Reminders: user-scoped access, medicine/profile filtering, and active status
    await db["reminders"].create_index(
        [("user_id", ASCENDING)],
        name="idx_reminders_user_id",
    )
    await db["reminders"].create_index(
        [("user_id", ASCENDING), ("scheduled_at", ASCENDING)],
        name="idx_reminders_user_scheduled_at",
    )
    await db["reminders"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_reminders_owner_user_id",
    )
    await db["reminders"].create_index(
        [("owner_user_id", ASCENDING), ("medicine_id", ASCENDING)],
        name="idx_reminders_owner_medicine",
    )
    await db["reminders"].create_index(
        [("owner_user_id", ASCENDING), ("family_profile_id", ASCENDING)],
        name="idx_reminders_owner_family_profile",
    )
    await db["reminders"].create_index(
        [("owner_user_id", ASCENDING), ("is_active", ASCENDING)],
        name="idx_reminders_owner_active",
    )

    # Notifications: unique per reminder occurrence to guarantee idempotency
    await db["notifications"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_notifications_owner_user_id",
    )
    await db["notifications"].create_index(
        [("owner_user_id", ASCENDING), ("is_read", ASCENDING)],
        name="idx_notifications_owner_read",
    )
    await db["notifications"].create_index(
        [("owner_user_id", ASCENDING), ("scheduled_at", DESCENDING)],
        name="idx_notifications_owner_scheduled_at",
    )
    await db["notifications"].create_index(
        [
            ("owner_user_id", ASCENDING),
            ("reminder_id", ASCENDING),
            ("scheduled_at", ASCENDING),
        ],
        unique=True,
        name="uq_notifications_reminder_occurrence",
    )

    # Medication logs: user-scoped access, filtering, and unique reminder occurrence
    await db["medication_logs"].create_index(
        [("user_id", ASCENDING)],
        name="idx_medication_logs_user_id",
    )
    await db["medication_logs"].create_index(
        [("user_id", ASCENDING), ("logged_at", DESCENDING)],
        name="idx_medication_logs_user_logged_at",
    )
    await db["medication_logs"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_medication_logs_owner_user_id",
    )
    await db["medication_logs"].create_index(
        [("owner_user_id", ASCENDING), ("medicine_id", ASCENDING)],
        name="idx_medication_logs_owner_medicine",
    )
    await db["medication_logs"].create_index(
        [("owner_user_id", ASCENDING), ("family_profile_id", ASCENDING)],
        name="idx_medication_logs_owner_profile",
    )
    await db["medication_logs"].create_index(
        [("owner_user_id", ASCENDING), ("status", ASCENDING)],
        name="idx_medication_logs_owner_status",
    )
    await db["medication_logs"].create_index(
        [("owner_user_id", ASCENDING), ("scheduled_at", DESCENDING)],
        name="idx_medication_logs_owner_scheduled_at",
    )
    await db["medication_logs"].create_index(
        [
            ("owner_user_id", ASCENDING),
            ("reminder_id", ASCENDING),
            ("scheduled_at", ASCENDING),
        ],
        unique=True,
        partialFilterExpression={"reminder_id": {"$type": "string"}},
        name="uq_medication_logs_reminder_occurrence",
    )

    # Chat history: user-scoped access and newest-first retrieval
    await db["chat_history"].create_index(
        [("user_id", ASCENDING)],
        name="idx_chat_history_user_id",
    )
    await db["chat_history"].create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)],
        name="idx_chat_history_user_created_at",
    )
    await db["chat_history"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_chat_history_owner_user_id",
    )
    await db["chat_history"].create_index(
        [("owner_user_id", ASCENDING), ("updated_at", DESCENDING)],
        name="idx_chat_history_owner_updated_at",
    )

    # Assistant feedback: user-scoped feedback per conversation
    await db["assistant_feedback"].create_index(
        [("owner_user_id", ASCENDING)],
        name="idx_assistant_feedback_owner_user_id",
    )
    await db["assistant_feedback"].create_index(
        [("owner_user_id", ASCENDING), ("conversation_id", ASCENDING)],
        name="idx_assistant_feedback_owner_conversation",
    )

    # Medical documents & chunks: provenance and FAISS vector linkage
    await db["medical_documents"].create_index(
        [("user_id", ASCENDING)],
        name="idx_medical_documents_user_id",
    )
    await db["medical_documents"].create_index(
        [("user_id", ASCENDING), ("profile_id", ASCENDING)],
        name="idx_medical_documents_user_profile",
    )
    await db["medical_documents"].create_index(
        [("source_organization", ASCENDING)],
        name="idx_medical_documents_source_org",
    )
    await db["medical_documents"].create_index(
        [("uploaded_at", DESCENDING)],
        name="idx_medical_documents_uploaded_at",
    )
    await db["medical_chunks"].create_index(
        [("document_id", ASCENDING)],
        name="idx_medical_chunks_document_id",
    )
    await db["medical_chunks"].create_index(
        [("vector_id", ASCENDING)],
        name="idx_medical_chunks_vector_id",
    )


async def connect_to_mongodb() -> bool:
    """Initialize the MongoDB client, verify connectivity, and set up indexes.

    Returns True if connected and initialized, or False if unavailable.
    Never logs credentials, connection strings, or patient data.
    """
    if _manager.client is None:
        _manager.client = _create_client()
        _manager.database = _manager.client[settings.DATABASE_NAME]

    try:
        await _manager.client.admin.command("ping")
        if not _manager.initialized and _manager.database is not None:
            await ensure_collections_and_indexes(_manager.database)
            _manager.initialized = True
        logger.info("Connected to MongoDB database '%s'.", settings.DATABASE_NAME)
        return True
    except PyMongoError:
        logger.warning(
            "Unable to connect to MongoDB database '%s' during startup. "
            "Check MONGODB_URI and ensure MongoDB is running.",
            settings.DATABASE_NAME,
        )
        return False


async def close_mongodb_connection() -> None:
    """Close the shared MongoDB client cleanly on application shutdown."""
    if _manager.client is not None:
        await _manager.client.close()
        _manager.client = None
        _manager.database = None
        _manager.initialized = False
        logger.info("MongoDB connection closed.")


def get_database() -> AsyncDatabase[dict[str, Any]]:
    """Return the active MongoDB database handle for request handlers/services."""
    if _manager.database is None:
        raise RuntimeError("MongoDB client is not initialized.")
    return _manager.database


def get_collection(name: str) -> AsyncCollection[dict[str, Any]]:
    """Return a collection handle from the active MongoDB database."""
    return get_database()[name]


async def check_database_connection() -> tuple[bool, dict[str, Any]]:
    """Check live MongoDB connectivity without exposing sensitive details."""
    if _manager.client is None:
        return False, {
            "status": "disconnected",
            "database": settings.DATABASE_NAME,
            "message": "Database client is not initialized.",
        }

    try:
        await _manager.client.admin.command("ping")
        if not _manager.initialized and _manager.database is not None:
            await ensure_collections_and_indexes(_manager.database)
            _manager.initialized = True
        return True, {
            "status": "connected",
            "database": settings.DATABASE_NAME,
            "message": "MongoDB connection is healthy.",
            "collections": list(REQUIRED_COLLECTIONS),
        }
    except PyMongoError:
        return False, {
            "status": "disconnected",
            "database": settings.DATABASE_NAME,
            "message": "Unable to reach MongoDB. Verify database availability and configuration.",
        }
