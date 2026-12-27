"""Application configuration loaded from environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Core runtime settings for MediTrack AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "MediTrack AI"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # MongoDB settings (supports local mongodb:// and Atlas mongodb+srv://)
    MONGODB_URI: str = "mongodb://localhost:27017"
    DATABASE_NAME: str = "meditrack_ai"
    MONGODB_TIMEOUT_MS: int = 5000

    # Supabase Auth JWT verification settings (JWKS asymmetric verification)
    SUPABASE_URL: str = ""
    SUPABASE_JWKS_URL: str = ""
    SUPABASE_JWT_ISSUER: str = ""
    SUPABASE_JWT_AUDIENCE: str = "authenticated"
    SUPABASE_JWKS_CACHE_SECONDS: int = 300

    # Deprecated legacy custom-JWT settings (unused — kept only so old .env files load cleanly)
    SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    HOST: str = "127.0.0.1"
    PORT: int = 8000

    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 10
    # Deprecated (no longer invoked in the active OCR path; kept so old .env files load cleanly)
    TESSERACT_CMD: str = ""
    # No-Tesseract Hybrid CPU OCR settings (TrOCR)
    OCR_ENABLE_HYBRID: bool = True
    OCR_ENABLE_LOCAL_TROCR: bool | None = None  # None = auto (False in production, True otherwise)
    OCR_PRINTED_MODEL: str = "microsoft/trocr-small-printed"
    OCR_HANDWRITTEN_MODEL: str = "microsoft/trocr-small-handwritten"
    OCR_ENABLE_PRINTED_MODEL: bool = True
    OCR_ENABLE_HANDWRITTEN_MODEL: bool = True
    OCR_MAX_IMAGE_DIMENSION: int = 1800
    OCR_MAX_LINES_PER_PAGE: int = 45
    OCR_MAX_NEW_TOKENS: int = 64
    OCR_PDF_DPI: int = 250
    OCR_LOW_CONFIDENCE_THRESHOLD: float = 0.55
    OCR_LOCAL_FILES_ONLY: bool = False
    # Groq structuring of redacted OCR text is strictly opt-in (disabled by default)
    OCR_GROQ_STRUCTURING_ENABLED: bool = False

    MISSED_DOSE_GRACE_MINUTES: int = 60
    VECTOR_STORE_DIR: str = "vector_store"
    MEDICAL_KNOWLEDGE_DIR: str = "data/medical_knowledge"

    # Durable object storage for private medical documents (Supabase Storage private bucket)
    # Leave SUPABASE_SERVICE_ROLE_KEY empty in local dev to fall back to local UPLOAD_DIR.
    STORAGE_BACKEND: str = "auto"  # "auto" | "supabase" | "local"
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_STORAGE_BUCKET: str = "prescriptions"
    STORAGE_SIGNED_URL_TTL_SECONDS: int = 300

    # Persistent server-side background scheduler (reminders, missed doses, appointments, alerts)
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_INTERVAL_SECONDS: int = 60
    SCHEDULER_SECRET: str = ""

    # Web Push notifications (VAPID) — backend-only private key
    VAPID_PUBLIC_KEY: str = ""
    VAPID_PRIVATE_KEY: str = ""
    VAPID_SUBJECT: str = "mailto:admin@meditrack.example"

    # External authoritative medicine information APIs (no API key required for public queries)
    OPENFDA_BASE_URL: str = "https://api.fda.gov"
    DAILYMED_BASE_URL: str = "https://dailymed.nlm.nih.gov/dailymed/services/v2"
    EXTERNAL_API_TIMEOUT_SECONDS: int = 12

    # Security & rate limiting
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_MINUTE: int = 120
    RATE_LIMIT_AUTH_PER_MINUTE: int = 30
    RATE_LIMIT_MAX_BUCKETS: int = 10000
    TRUSTED_PROXY_IPS: str = ""

    # Lightweight Prometheus metrics (external scraper; no embedded Prometheus/Grafana)
    METRICS_ENABLED: bool = True
    METRICS_TOKEN: str = ""

    # Optional Langfuse LLM observability (metadata-only; never captures prompts/PII)
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_BASE_URL: str = "https://cloud.langfuse.com"

    @property
    def trusted_proxy_ips_set(self) -> set[str]:
        """Return explicit proxy IPs permitted to supply X-Forwarded-For headers."""
        return {
            ip.strip()
            for ip in self.TRUSTED_PROXY_IPS.split(",")
            if ip.strip()
        }

    # Groq Cloud, OpenRouter & RAG settings (API keys must only be stored in .env)
    RAG_MODE: str = "auto"  # "auto" | "lexical" | "vector"
    RAG_STARTUP_SYNC_ENABLED: bool | None = None  # None = auto (False in production, True otherwise)
    AI_PRIMARY_PROVIDER: str = "groq"
    GROQ_API_KEY: str = ""
    AI_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    GROQ_FALLBACK_MODELS: str = "openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b"
    GROQ_TIMEOUT_SECONDS: int = 30
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_MODEL: str = "meta-llama/llama-3.3-70b-instruct:free"
    OPENROUTER_FALLBACK_MODELS: str = "openai/gpt-4o-mini,google/gemini-2.0-flash-001"
    OPENROUTER_TIMEOUT_SECONDS: int = 30
    EMBEDDING_MODEL: str = "intfloat/multilingual-e5-base"
    RAG_TOP_K: int = 5
    RAG_MIN_SIMILARITY: float = 0.79
    RAG_CHUNK_SIZE: int = 700
    RAG_CHUNK_OVERLAP: int = 120

    @property
    def use_vector_rag(self) -> bool:
        """Return True when FAISS + local E5 embedding retrieval should be used."""
        mode = self.RAG_MODE.strip().lower()
        if mode == "vector":
            return True
        if mode == "lexical":
            return False
        # "auto": avoid loading PyTorch / Sentence Transformers in production (512 MB limit)
        return self.ENVIRONMENT.strip().lower() != "production"

    @property
    def should_run_rag_startup_sync(self) -> bool:
        """Return True when startup should sync the medical knowledge base / warm embeddings."""
        if self.RAG_STARTUP_SYNC_ENABLED is not None:
            return bool(self.RAG_STARTUP_SYNC_ENABLED)
        return self.ENVIRONMENT.strip().lower() != "production"

    @property
    def is_local_trocr_enabled(self) -> bool:
        """Return True when local CPU TrOCR inference is permitted."""
        if not self.OCR_ENABLE_HYBRID:
            return False
        if self.OCR_ENABLE_LOCAL_TROCR is not None:
            return bool(self.OCR_ENABLE_LOCAL_TROCR)
        return self.ENVIRONMENT.strip().lower() != "production"

    @property
    def is_langfuse_configured(self) -> bool:
        """Return True when Langfuse public and secret keys are both configured."""
        return bool(self.LANGFUSE_PUBLIC_KEY.strip() and self.LANGFUSE_SECRET_KEY.strip())

    @property
    def is_supabase_storage_configured(self) -> bool:
        """Return True when private Supabase Storage credentials are configured."""
        mode = self.STORAGE_BACKEND.strip().lower()
        if mode == "local":
            return False
        return bool(
            self.SUPABASE_URL.strip()
            and self.SUPABASE_SERVICE_ROLE_KEY.strip()
            and self.SUPABASE_STORAGE_BUCKET.strip()
        )

    @property
    def is_web_push_configured(self) -> bool:
        """Return True when VAPID keys are configured for Web Push delivery."""
        return bool(self.VAPID_PUBLIC_KEY.strip() and self.VAPID_PRIVATE_KEY.strip())

    @property
    def resolved_groq_api_key(self) -> str:
        """Return configured Groq key, supporting legacy AI_API_KEY env alias (non-OpenRouter)."""
        primary = self.GROQ_API_KEY.strip()
        if primary:
            return primary
        legacy = self.AI_API_KEY.strip()
        if legacy and not legacy.startswith("sk-or-"):
            return legacy
        return ""

    @property
    def resolved_openrouter_api_key(self) -> str:
        """Return configured OpenRouter key, supporting AI_API_KEY when prefixed with sk-or-."""
        primary = self.OPENROUTER_API_KEY.strip()
        if primary:
            return primary
        legacy = self.AI_API_KEY.strip()
        if legacy.startswith("sk-or-"):
            return legacy
        return ""

    @property
    def openrouter_fallback_models_list(self) -> list[str]:
        """Return fallback OpenRouter model candidates in preference order."""
        return [
            model.strip()
            for model in self.OPENROUTER_FALLBACK_MODELS.split(",")
            if model.strip()
        ]

    @property
    def groq_fallback_models_list(self) -> list[str]:
        """Return fallback Groq chat model candidates in preference order."""
        return [
            model.strip()
            for model in self.GROQ_FALLBACK_MODELS.split(",")
            if model.strip()
        ]

    @property
    def resolved_supabase_issuer(self) -> str:
        """Return the expected JWT issuer URL for Supabase Auth tokens."""
        explicit = self.SUPABASE_JWT_ISSUER.strip().rstrip("/")
        if explicit:
            return explicit
        base = self.SUPABASE_URL.strip().rstrip("/")
        return f"{base}/auth/v1" if base else ""

    @property
    def resolved_supabase_jwks_url(self) -> str:
        """Return the Supabase JWKS discovery endpoint URL."""
        explicit = self.SUPABASE_JWKS_URL.strip()
        if explicit:
            return explicit
        issuer = self.resolved_supabase_issuer
        return f"{issuer}/.well-known/jwks.json" if issuer else ""

    @property
    def cors_origins_list(self) -> list[str]:
        """Return CORS_ORIGINS as a cleaned list of origin URLs."""
        return [
            origin.strip()
            for origin in self.CORS_ORIGINS.split(",")
            if origin.strip()
        ]


settings = Settings()
