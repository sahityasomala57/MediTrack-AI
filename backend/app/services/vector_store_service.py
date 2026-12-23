"""Persistent FAISS vector store for public medical knowledge chunks.

Never stores patient information, prescriptions, or private user data.
"""

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

from app.config import settings

logger = logging.getLogger(__name__)

_INDEX_FILENAME = "medical_index.faiss"
_MAP_FILENAME = "id_map.json"


class _VectorStoreState:
    index: Any = None
    id_map: list[str] = []


_state = _VectorStoreState()


def _store_dir() -> Path:
    path = Path(settings.VECTOR_STORE_DIR).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path() -> Path:
    return _store_dir() / _INDEX_FILENAME


def _map_path() -> Path:
    return _store_dir() / _MAP_FILENAME


def _import_faiss() -> Any:
    try:
        import faiss
    except ImportError as exc:
        raise RuntimeError(
            "faiss-cpu is not installed. Run 'pip install faiss-cpu' to enable vector search."
        ) from exc
    return faiss


def load_index() -> bool:
    """Load persisted FAISS index and chunk ID mapping on application startup."""
    idx_file = _index_path()
    map_file = _map_path()

    if not idx_file.is_file() or not map_file.is_file():
        _state.index = None
        _state.id_map = []
        return False

    try:
        faiss = _import_faiss()
        _state.index = faiss.read_index(str(idx_file))
        _state.id_map = json.loads(map_file.read_text(encoding="utf-8"))
        logger.info("Loaded FAISS medical knowledge index (%d vectors).", len(_state.id_map))
        return True
    except Exception:
        logger.warning("Failed to load persisted FAISS index; starting with empty index.")
        _state.index = None
        _state.id_map = []
        return False


def save_index(index: Any, id_map: list[str]) -> None:
    """Persist FAISS index and chunk ID map to disk."""
    faiss = _import_faiss()
    faiss.write_index(index, str(_index_path()))
    _map_path().write_text(json.dumps(id_map), encoding="utf-8")
    _state.index = index
    _state.id_map = id_map


def rebuild_index(chunk_ids: list[str], embeddings: np.ndarray) -> int:
    """Rebuild the FAISS IndexFlatIP (cosine similarity on normalized vectors)."""
    if not chunk_ids or embeddings.size == 0:
        _state.index = None
        _state.id_map = []
        for path in (_index_path(), _map_path()):
            path.unlink(missing_ok=True)
        return 0

    faiss = _import_faiss()
    vectors = np.asarray(embeddings, dtype=np.float32)
    if vectors.ndim == 1:
        vectors = vectors.reshape(1, -1)

    faiss.normalize_L2(vectors)
    dimension = vectors.shape[1]
    index = faiss.IndexFlatIP(dimension)
    index.add(vectors)
    save_index(index, chunk_ids)
    return len(chunk_ids)


def search_similar(
    query_vector: np.ndarray,
    top_k: int | None = None,
    min_similarity: float | None = None,
) -> list[tuple[str, float]]:
    """Search the FAISS index and return (chunk_id, similarity_score) pairs."""
    if _state.index is None or not _state.id_map:
        return []

    k = min(top_k or settings.RAG_TOP_K, len(_state.id_map))
    threshold = (
        settings.RAG_MIN_SIMILARITY if min_similarity is None else min_similarity
    )

    faiss = _import_faiss()
    qvec = np.asarray(query_vector, dtype=np.float32)
    if qvec.ndim == 1:
        qvec = qvec.reshape(1, -1)
    faiss.normalize_L2(qvec)

    scores, indices = _state.index.search(qvec, k)
    results: list[tuple[str, float]] = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0 or idx >= len(_state.id_map):
            continue
        sim = float(score)
        if sim >= threshold:
            results.append((_state.id_map[idx], round(sim, 4)))
    return results
