"""Entry point for the MediTrack AI FastAPI application."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import (
    check_database_connection,
    close_mongodb_connection,
    connect_to_mongodb,
)
from app.routes.adherence import router as adherence_router
from app.routes.auth import router as auth_router
from app.routes.family_profiles import router as family_profiles_router
from app.routes.medication_logs import router as medication_logs_router
from app.routes.medicines import router as medicines_router
from app.routes.notifications import router as notifications_router
from app.routes.prescriptions import router as prescriptions_router
from app.routes.reminders import router as reminders_router
from app.routes.users import router as users_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown lifecycle for shared resources."""
    await connect_to_mongodb()
    try:
        yield
    finally:
        await close_mongodb_connection()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    debug=settings.DEBUG,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
