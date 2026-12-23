"""Embedding generation service using Hugging Face Sentence Transformers.

Uses `intfloat/multilingual-e5-base` with the model's required prefixes:
- `"passage: "` for medical knowledge document chunks.
- `"query: "` for user questions.

The model is loaded lazily on first use so application startup and mocked
automated tests remain fast and lightweight.
"""

from functools import lru_cache
from typing import Any

import numpy as np

from app.config import settings


@lru_cache(maxsize=1)
def _load_model() -> Any:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError(
            "sentence-transformers is not installed. Run "
            "'pip install sentence-transformers' to enable local embeddings."
        ) from exc
    return SentenceTransformer(settings.EMBEDDING_MODEL)


def embed_passages(texts: list[str]) -> np.ndarray:
    """Encode medical knowledge chunks with the E5 'passage: ' prefix."""
    if not texts:
        return np.empty((0, 0), dtype=np.float32)
    prefixed = [f"passage: {text.strip()}" for text in texts]
    model = _load_model()
    vectors = model.encode(
        prefixed,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    return np.asarray(vectors, dtype=np.float32)


def embed_query(text: str) -> np.ndarray:
    """Encode a user question with the E5 'query: ' prefix."""
    prefixed = [f"query: {text.strip()}"]
    model = _load_model()
    vectors = model.encode(
        prefixed,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    return np.asarray(vectors, dtype=np.float32)
