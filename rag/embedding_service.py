"""Embedding service for Saathi TNEA RAG using intfloat/multilingual-e5-small."""

from __future__ import annotations

import logging
import os
import sys
from typing import Callable, List, Optional, Sequence, Tuple

from rag.config import RAGConfig, get_config


logger = logging.getLogger(__name__)


class EmbeddingServiceError(RuntimeError):
    """Raised when embeddings cannot be generated."""


def _read_linux_meminfo_mb() -> Tuple[Optional[int], Optional[int]]:
    """Return (MemTotal MB, MemAvailable MB) on Linux from /proc/meminfo."""
    if not sys.platform.startswith("linux"):
        return None, None
    try:
        mem_total_kb = None
        mem_avail_kb = None
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_total_kb = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    mem_avail_kb = int(line.split()[1])
        return (
            mem_total_kb // 1024 if mem_total_kb is not None else None,
            mem_avail_kb // 1024 if mem_avail_kb is not None else None,
        )
    except Exception:
        return None, None


def _has_sufficient_ram_for_dense() -> Tuple[bool, Optional[str]]:
    """Avoid Linux OOM kills on <=1 GB containers (e.g., Streamlit Community Cloud)."""
    if os.getenv("RAG_DENSE_ENABLED", "true").strip().lower() in {"0", "false", "no", "off"}:
        return False, "Dense embeddings disabled via RAG_DENSE_ENABLED; using lexical BM25 retrieval."
    if os.getenv("RAG_FORCE_DENSE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return True, None
    total_mb, avail_mb = _read_linux_meminfo_mb()
    if total_mb is not None and total_mb < 1600:
        return (
            False,
            f"Container RAM ({total_mb} MB) is below 1600 MB threshold for dense E5 model; using SQLite BM25 lexical fallback.",
        )
    if avail_mb is not None and avail_mb < 750:
        return (
            False,
            f"Available RAM ({avail_mb} MB) is below 750 MB threshold for dense E5 model; using SQLite BM25 lexical fallback.",
        )
    return True, None


class EmbeddingService:
    """Loads the configured sentence embedding model and produces normalized vectors.

    Kept completely independent from LLM generation. Supports dependency injection
    of a custom encode function for fast deterministic unit testing.
    """

    def __init__(
        self,
        config: Optional[RAGConfig] = None,
        encode_fn: Optional[Callable[[List[str]], List[List[float]]]] = None,
    ) -> None:
        self.config = config or get_config()
        self.model_name = self.config.embedding_model
        self.expected_dim = self.config.expected_embedding_dim
        self.is_e5 = self.config.is_e5_model
        self._custom_encode_fn = encode_fn
        self._model = None
        self.load_error: Optional[str] = None
        self.actual_dim: Optional[int] = None

    @property
    def model_version(self) -> str:
        return f"{self.model_name}::dim={self.actual_dim or self.expected_dim}"

    def _ensure_model(self):
        if self._custom_encode_fn is not None:
            return None
        if self._model is not None:
            return self._model
        ok, reason = _has_sufficient_ram_for_dense()
        if not ok:
            self.load_error = reason
            logger.info("Skipping dense embedding model load: %s", reason)
            raise EmbeddingServiceError(reason or "Dense embeddings disabled.")
        try:
            os.environ.setdefault("OMP_NUM_THREADS", "1")
            os.environ.setdefault("MKL_NUM_THREADS", "1")
            os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
            os.environ.setdefault("TORCH_NUM_THREADS", "1")
            os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
            dim_fn = getattr(self._model, "get_embedding_dimension", None) or getattr(
                self._model, "get_sentence_embedding_dimension", None
            )
            dim = dim_fn() if callable(dim_fn) else None
            self.actual_dim = int(dim) if dim is not None else None
            if self.expected_dim and self.actual_dim and self.actual_dim != self.expected_dim:
                raise EmbeddingServiceError(
                    f"Embedding dimension mismatch for {self.model_name}: "
                    f"expected {self.expected_dim}, got {self.actual_dim}."
                )
            self.load_error = None
            return self._model
        except EmbeddingServiceError:
            raise
        except (Exception, MemoryError) as exc:
            self.load_error = str(exc)
            logger.warning("Failed to load embedding model %s: %s", self.model_name, exc)
            raise EmbeddingServiceError(f"Failed to load embedding model '{self.model_name}': {exc}") from exc

    def is_available(self) -> bool:
        if self._custom_encode_fn is not None:
            return True
        try:
            self._ensure_model()
            return True
        except EmbeddingServiceError:
            return False

    def format_document_text(self, text: str) -> str:
        clean = (text or "").strip()
        if self.is_e5 and not clean.lower().startswith("passage:"):
            return f"passage: {clean}"
        return clean

    def format_query_text(self, text: str) -> str:
        clean = (text or "").strip()
        if self.is_e5 and not clean.lower().startswith("query:"):
            return f"query: {clean}"
        return clean

    @staticmethod
    def _normalize_vector(vec: Sequence[float]) -> List[float]:
        norm_sq = sum(float(x) * float(x) for x in vec)
        if norm_sq <= 0.0:
            return [0.0 for _ in vec]
        inv = norm_sq ** -0.5
        return [float(x) * inv for x in vec]

    def _encode_raw(self, texts: List[str], batch_size: int = 32) -> List[List[float]]:
        if not texts:
            return []
        if self._custom_encode_fn is not None:
            vectors = self._custom_encode_fn(texts)
            normalized = [self._normalize_vector(v) for v in vectors]
        else:
            model = self._ensure_model()
            arr = model.encode(
                texts,
                batch_size=batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            normalized = [[float(x) for x in row] for row in arr]

        if normalized:
            dim = len(normalized[0])
            self.actual_dim = dim
            if self.expected_dim and dim != self.expected_dim:
                raise EmbeddingServiceError(
                    f"Embedding output dimension mismatch: expected {self.expected_dim}, got {dim}."
                )
        return normalized

    def encode_documents(self, texts: Sequence[str], batch_size: int = 32) -> List[List[float]]:
        """Encode document passages in batches with E5 passage prefixing and L2 normalization."""
        formatted = [self.format_document_text(t) for t in texts]
        return self._encode_raw(formatted, batch_size=batch_size)

    def encode_query(self, query: str) -> List[float]:
        """Encode a single search query with E5 query prefixing and L2 normalization."""
        formatted = [self.format_query_text(query)]
        vectors = self._encode_raw(formatted, batch_size=1)
        if not vectors:
            raise EmbeddingServiceError("Query embedding returned empty output.")
        return vectors[0]

    def encode_queries(self, queries: Sequence[str], batch_size: int = 32) -> List[List[float]]:
        formatted = [self.format_query_text(q) for q in queries]
        return self._encode_raw(formatted, batch_size=batch_size)
