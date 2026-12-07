"""Configuration management for the Saathi TNEA RAG system."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv


from config.settings import PROJECT_ROOT

BASE_DIR = PROJECT_ROOT
load_dotenv(BASE_DIR / ".env")


def _parse_bool(value: Optional[str], default: bool) -> bool:
    if value is None or not str(value).strip():
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: Optional[str], default: int) -> int:
    if value is None or not str(value).strip():
        return default
    try:
        return int(str(value).strip())
    except ValueError:
        return default


def _parse_float(value: Optional[str], default: float) -> float:
    if value is None or not str(value).strip():
        return default
    raw = str(value).strip().lower()
    if raw in {"calibrated_from_evaluation", "auto", "default"}:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _resolve_path(raw: Optional[str], default_rel: str) -> Path:
    val = (raw or "").strip() or default_rel
    p = Path(val)
    return p if p.is_absolute() else (BASE_DIR / p)


@dataclass
class RAGConfig:
    """Centralized, environment-configurable RAG settings."""

    rag_enabled: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("RAG_ENABLED"), True)
    )
    embedding_model: str = field(
        default_factory=lambda: os.getenv("RAG_EMBEDDING_MODEL", "intfloat/multilingual-e5-small").strip()
        or "intfloat/multilingual-e5-small"
    )
    expected_embedding_dim: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_EMBEDDING_DIM"), 384)
    )
    vector_db: str = field(
        default_factory=lambda: os.getenv("RAG_VECTOR_DB", "chroma").strip() or "chroma"
    )
    persist_directory: Path = field(
        default_factory=lambda: _resolve_path(os.getenv("RAG_PERSIST_DIRECTORY"), "data/database/chroma")
    )
    lexical_db_path: Path = field(
        default_factory=lambda: _resolve_path(os.getenv("RAG_LEXICAL_DB_PATH"), "data/database/lexical_fts.sqlite")
    )
    ingestion_state_path: Path = field(
        default_factory=lambda: _resolve_path(os.getenv("RAG_INGESTION_STATE_PATH"), "data/database/ingestion_state.json")
    )
    knowledge_base_dir: Path = field(
        default_factory=lambda: _resolve_path(os.getenv("RAG_KNOWLEDGE_BASE_DIR"), "data/knowledge_base")
    )
    collection_name: str = field(
        default_factory=lambda: os.getenv("RAG_COLLECTION", "saathi_tnea_knowledge").strip()
        or "saathi_tnea_knowledge"
    )
    chunk_size: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_CHUNK_SIZE"), 400)
    )
    chunk_overlap: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_CHUNK_OVERLAP"), 60)
    )
    max_model_tokens: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_MAX_MODEL_TOKENS"), 480)
    )
    top_k: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_TOP_K"), 10)
    )
    final_top_k: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_FINAL_TOP_K"), 5)
    )
    rerank_enabled: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("RAG_RERANK_ENABLED"), False)
    )
    rerank_model: str = field(
        default_factory=lambda: os.getenv("RAG_RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2").strip()
        or "cross-encoder/ms-marco-MiniLM-L-6-v2"
    )
    min_relevance_threshold: float = field(
        default_factory=lambda: _parse_float(os.getenv("RAG_MIN_RELEVANCE_THRESHOLD"), 0.74)
    )
    min_rrf_threshold: float = field(
        default_factory=lambda: _parse_float(os.getenv("RAG_MIN_RRF_THRESHOLD"), 0.012)
    )
    llm_provider: str = field(
        default_factory=lambda: os.getenv("RAG_LLM_PROVIDER", "openrouter").strip() or "openrouter"
    )
    openrouter_model: str = field(
        default_factory=lambda: os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini").strip()
        or "openai/gpt-4o-mini"
    )
    openrouter_timeout: float = field(
        default_factory=lambda: _parse_float(os.getenv("RAG_LLM_TIMEOUT"), 20.0)
    )
    ocr_enabled: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("RAG_OCR_ENABLED"), False)
    )
    current_admission_year: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_CURRENT_ADMISSION_YEAR"), 2026)
    )
    rrf_k: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_RRF_K"), 60)
    )
    max_query_chars: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_MAX_QUERY_CHARS"), 2000)
    )
    max_retrieval_candidates: int = field(
        default_factory=lambda: _parse_int(os.getenv("RAG_MAX_RETRIEVAL_CANDIDATES"), 20)
    )

    @property
    def is_e5_model(self) -> bool:
        return "e5" in self.embedding_model.lower()

    def chunk_config_signature(self) -> str:
        return f"{self.chunk_size}:{self.chunk_overlap}:{self.max_model_tokens}"


def get_config() -> RAGConfig:
    """Return a freshly loaded RAGConfig from current environment variables."""
    return RAGConfig()
