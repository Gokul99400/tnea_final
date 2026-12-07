"""Stage 4 knowledge-service adapter for the Saathi RAG pipeline."""

from __future__ import annotations

from typing import Dict, Optional, Protocol
import re
from functools import lru_cache


class KnowledgeService(Protocol):
    def answer(
        self,
        query: str,
        context: Optional[Dict] = None,
        admission_year: Optional[str] = None,
    ) -> str:
        ...


class DeterministicKnowledgeFallback:
    """Stage 4 fallback with no unverified knowledge generation."""

    def answer(
        self,
        query: str,
        context: Optional[Dict] = None,
        admission_year: Optional[str] = None,
    ) -> str:
        return (
            "I cannot verify a factual answer for that TNEA question from the local "
            "structured data in this conversation. Please consult the official TNEA "
            "or Directorate of Technical Education source."
        )


@lru_cache(maxsize=1)
def get_cached_rag_service():
    from rag.rag_service import RAGService

    return RAGService()


class RAGKnowledgeService:
    """Adapter exposing the existing RAGService through the Stage 4 interface."""

    def __init__(self) -> None:
        self._rag_service = None

    def _get_service(self):
        if self._rag_service is None:
            self._rag_service = get_cached_rag_service()
        return self._rag_service

    def _ensure_ready(self, service) -> None:
        if not service.config.rag_enabled or service.is_ready():
            return
        manifest = service.config.knowledge_base_dir / "source_manifest.csv"
        if not manifest.exists():
            return
        from scripts.startup_check import ensure_persistent_indexes

        status = ensure_persistent_indexes(config=service.config)
        if status.get("rag_ready"):
            # Rebind cached service stores if empty collections were initialized lazily
            get_cached_rag_service.cache_clear()
            self._rag_service = get_cached_rag_service()

    def answer_response(
        self,
        query: str,
        context: Optional[Dict] = None,
        admission_year: Optional[str] = None,
    ):
        year = None
        if admission_year is not None:
            match = re.search(r"\b20\d{2}\b", str(admission_year))
            year = int(match.group(0)) if match else None

        chat_history = (context or {}).get("chat_history")
        service = self._get_service()
        self._ensure_ready(service)
        service = self._get_service()
        from rag.query_router import route_query

        processed = route_query(query, chat_history=chat_history)
        if year is not None:
            processed.admission_year = year
        return service.answer_knowledge_query(
            user_question=query,
            chat_history=chat_history,
            processed_query=processed,
        )

    def answer(
        self,
        query: str,
        context: Optional[Dict] = None,
        admission_year: Optional[str] = None,
    ) -> str:
        try:
            response = self.answer_response(query, context=context, admission_year=admission_year)
            return response.answer_markdown
        except Exception as exc:
            return (
                "The TNEA document knowledge service is temporarily unavailable "
                f"({type(exc).__name__}). Structured college recommendations remain available."
            )
