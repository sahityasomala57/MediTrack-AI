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

    CORS_ORIGINS: str = "http://localhost:5173"

    # MongoDB settings (supports local mongodb:// and Atlas mongodb+srv://)
    MONGODB_URI: str = "mongodb://localhost:27017"
    DATABASE_NAME: str = "meditrack_ai"
    MONGODB_TIMEOUT_MS: int = 5000

    # JWT authentication settings (SECRET_KEY must be set in .env)
    SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    HOST: str = "127.0.0.1"
    PORT: int = 8000

    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE_MB: int = 10
    TESSERACT_CMD: str = ""
    MISSED_DOSE_GRACE_MINUTES: int = 60
    VECTOR_STORE_DIR: str = "vector_store"
    MEDICAL_KNOWLEDGE_DIR: str = "data/medical_knowledge"

    # Groq Cloud & RAG settings (GROQ_API_KEY must only be stored in .env)
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    GROQ_TIMEOUT_SECONDS: int = 30
    EMBEDDING_MODEL: str = "intfloat/multilingual-e5-base"
    RAG_TOP_K: int = 5
    RAG_MIN_SIMILARITY: float = 0.45
    RAG_CHUNK_SIZE: int = 700
    RAG_CHUNK_OVERLAP: int = 120

    @property
    def cors_origins_list(self) -> list[str]:
        """Return CORS_ORIGINS as a cleaned list of origin URLs."""
        return [
            origin.strip()
            for origin in self.CORS_ORIGINS.split(",")
            if origin.strip()
        ]


settings = Settings()
