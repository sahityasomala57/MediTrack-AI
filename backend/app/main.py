"""Entry point for the MediTrack AI FastAPI application."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

from app.config import settings
from app.database import (
    check_database_connection,
    close_mongodb_connection,
    connect_to_mongodb,
)
from app.middleware.metrics import (
    PrometheusMetricsMiddleware,
    build_metrics_response,
)
from app.middleware.security import RateLimitMiddleware, SecurityHeadersMiddleware
from app.routes.adherence import router as adherence_router
from app.routes.appointments import router as appointments_router
from app.routes.assistant import router as assistant_router
from app.routes.auth import router as auth_router
from app.routes.family_profiles import router as family_profiles_router
from app.routes.labels import router as labels_router
from app.routes.medication_logs import router as medication_logs_router
from app.routes.medicine_info import router as medicine_info_router
from app.routes.medicines import router as medicines_router
from app.routes.notifications import router as notifications_router
from app.routes.prescriptions import router as prescriptions_router
from app.routes.push import router as push_router
from app.routes.reminders import router as reminders_router
from app.routes.users import router as users_router
from app.services.embedding_service import preload_embedding_model
from app.services.knowledge_service import seed_default_knowledge_base
from app.services.langfuse_service import shutdown_langfuse
from app.services.prescription_service import (
    recover_stale_processing_prescriptions,
    shutdown_background_ocr_tasks,
)
from app.services.push_service import get_push_config_status
from app.services.scheduler_service import get_last_scheduler_tick, scheduler_loop
from app.services.storage_service import active_storage_backend
from app.services.vector_store_service import has_vectors, load_index


async def _warm_rag_resources() -> None:
    """Seed public medical references and optionally warm embeddings without blocking startup."""
    try:
        await seed_default_knowledge_base()
    except Exception as exc:
        logger.warning("Medical knowledge base startup sync skipped (%s).", type(exc).__name__)
    if settings.use_vector_rag and has_vectors():
        try:
            await asyncio.to_thread(preload_embedding_model)
        except Exception as exc:
            logger.warning("Embedding model warmup skipped (%s).", type(exc).__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown lifecycle for shared resources."""
    connected = await connect_to_mongodb()
    if settings.use_vector_rag:
        load_index()
    warmup_task: asyncio.Task[None] | None = None
    sched_task: asyncio.Task[None] | None = None
    stop_event = asyncio.Event()
    if connected:
        try:
            await recover_stale_processing_prescriptions()
        except Exception as exc:
            logger.warning("Stale PROCESSING prescription recovery skipped (%s).", type(exc).__name__)
        if settings.should_run_rag_startup_sync:
            warmup_task = asyncio.create_task(_warm_rag_resources())
        if settings.SCHEDULER_ENABLED:
            sched_task = asyncio.create_task(scheduler_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        tasks_to_await: list[asyncio.Task[None]] = []
        if sched_task is not None and not sched_task.done():
            sched_task.cancel()
            tasks_to_await.append(sched_task)
        if warmup_task is not None and not warmup_task.done():
            warmup_task.cancel()
            tasks_to_await.append(warmup_task)
        if tasks_to_await:
            await asyncio.gather(*tasks_to_await, return_exceptions=True)
        await shutdown_background_ocr_tasks()
        shutdown_langfuse()
        await close_mongodb_connection()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    debug=settings.DEBUG,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(PrometheusMetricsMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=(
        r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
        if settings.ENVIRONMENT.strip().lower() == "development"
        else None
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Ensure unexpected backend errors return structured JSON inside CORSMiddleware."""
    logger.exception("Unhandled backend error (%s).", type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "An internal backend error occurred. Please check backend logs."},
    )

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(family_profiles_router)
app.include_router(medicines_router)
app.include_router(prescriptions_router)
app.include_router(reminders_router)
app.include_router(notifications_router)
app.include_router(medication_logs_router)
app.include_router(adherence_router)
app.include_router(assistant_router)
app.include_router(appointments_router)
app.include_router(medicine_info_router)
app.include_router(labels_router)
app.include_router(push_router)


@app.get("/", tags=["Root"])
async def root() -> dict[str, str]:
    """Root endpoint returning basic application metadata."""
    return {
        "application": settings.APP_NAME,
        "message": "Backend API is running",
        "version": settings.APP_VERSION,
    }


@app.get("/health", tags=["Health"])
async def health_check() -> dict[str, str]:
    """Health check endpoint to verify backend availability."""
    return {
        "status": "ok",
        "application": settings.APP_NAME,
        "version": settings.APP_VERSION,
    }


@app.get("/metrics", tags=["Observability"], include_in_schema=False)
async def prometheus_metrics(request: Request) -> Response:
    """Expose lightweight Prometheus metrics with optional bearer-token protection."""
    return build_metrics_response(request)


@app.get("/health/database", tags=["Health"])
async def database_health_check() -> JSONResponse:
    """Check MongoDB connectivity without exposing credentials or internals."""
    is_connected, payload = await check_database_connection()
    status_code = (
        status.HTTP_200_OK
        if is_connected
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(status_code=status_code, content=payload)


@app.get("/health/ready", tags=["Health"])
async def readiness_check() -> JSONResponse:
    """Production readiness probe reporting subsystem states without secrets."""
    db_ok, _ = await check_database_connection()
    push_state = get_push_config_status()
    payload = {
        "status": "ready" if db_ok else "not_ready",
        "environment": settings.ENVIRONMENT,
        "database_connected": db_ok,
        "storage_backend": active_storage_backend(),
        "scheduler_enabled": settings.SCHEDULER_ENABLED,
        "last_scheduler_tick": get_last_scheduler_tick(),
        "web_push_configured": push_state["web_push_available"],
        "groq_configured": bool(settings.resolved_groq_api_key),
        "rag_mode": "vector" if settings.use_vector_rag else "lexical",
        "rag_vectors_loaded": has_vectors() if settings.use_vector_rag else False,
        "local_trocr_enabled": settings.is_local_trocr_enabled,
        "supabase_auth_configured": bool(settings.resolved_supabase_jwks_url),
    }
    return JSONResponse(
        status_code=status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload,
    )
