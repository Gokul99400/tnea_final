"""Unified RAG orchestration service for Saathi TNEA Counselling Assistant."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from rag.citation_formatter import Citation
from rag.config import RAGConfig, get_config
from rag.embedding_service import EmbeddingService
from rag.generation import ABSTENTION_MESSAGE, GeneratedAnswer, RAGGenerator
from rag.lexical_retriever import LexicalRetriever
from rag.query_router import (
    OUT_OF_SCOPE_QUERY,
    ProcessedQuery,
    RAG_ROUTES,
    route_query,
)
from rag.reranker import CrossEncoderReranker
from rag.retriever import HybridRetriever, RetrievalResult, RetrievedChunk
from rag.vector_store import ChromaVectorStore


@dataclass
class RAGResponse:
    answer_markdown: str
    answer_text: str
    route: str
    processed_query: ProcessedQuery
    citations: List[Citation] = field(default_factory=list)
    retrieved_chunks: List[RetrievedChunk] = field(default_factory=list)
    abstained: bool = False
    outdated_warning: bool = False
    conflict_detected: bool = False
    used_llm: bool = False
    llm_error: Optional[str] = None
    rag_enabled: bool = True
    retrieval_result: Optional[RetrievalResult] = None


class RAGService:
    """High-level service connecting query routing, hybrid retrieval, and grounded generation."""

    def __init__(
        self,
        config: Optional[RAGConfig] = None,
        embedding_service: Optional[EmbeddingService] = None,
        vector_store: Optional[ChromaVectorStore] = None,
        lexical_retriever: Optional[LexicalRetriever] = None,
        reranker: Optional[CrossEncoderReranker] = None,
        generator: Optional[RAGGenerator] = None,
    ) -> None:
        self.config = config or get_config()
        self.embedding_service = embedding_service or EmbeddingService(self.config)
        self.vector_store = vector_store or ChromaVectorStore(self.config)
        self.lexical_retriever = lexical_retriever or LexicalRetriever(self.config)
        self.reranker = reranker or CrossEncoderReranker(self.config)
        self.retriever = HybridRetriever(
            config=self.config,
            embedding_service=self.embedding_service,
            vector_store=self.vector_store,
            lexical_retriever=self.lexical_retriever,
            reranker=self.reranker,
        )
        self.generator = generator or RAGGenerator(self.config)

    def is_ready(self) -> bool:
        if not self.config.rag_enabled or self.lexical_retriever.count() <= 0:
            return False
        if self.vector_store.count() > 0:
            return True
        if not self.vector_store.is_available() or self.embedding_service.load_error is not None:
            return True
        init_marker = self.config.ingestion_state_path.with_suffix(".complete")
        if init_marker.exists():
            try:
                return init_marker.read_text(encoding="utf-8").strip() == "lexical_only"
            except Exception:
                return False
        return False

    def answer_knowledge_query(
        self,
        user_question: str,
        chat_history: Optional[Sequence[Dict]] = None,
        processed_query: Optional[ProcessedQuery] = None,
    ) -> RAGResponse:
        pq = processed_query or route_query(user_question, chat_history=chat_history)

        if pq.route == OUT_OF_SCOPE_QUERY:
            msg = (
                "I'm designed specifically for Tamil Nadu Engineering Admissions (TNEA) counselling "
                "and college guidance, so I cannot answer unrelated external topics."
            )
            return RAGResponse(
                answer_markdown=msg,
                answer_text=msg,
                route=pq.route,
                processed_query=pq,
                abstained=True,
                rag_enabled=self.config.rag_enabled,
            )

        if not self.config.rag_enabled:
            msg = (
                "The TNEA document knowledge assistant (RAG) is currently disabled (`RAG_ENABLED=false`). "
                "You can still use structured college searches and cutoff tools."
            )
            return RAGResponse(
                answer_markdown=msg,
                answer_text=msg,
                route=pq.route,
                processed_query=pq,
                abstained=True,
                rag_enabled=False,
            )

        retrieval = self.retriever.retrieve(
            query=pq.resolved_query,
            admission_year=pq.admission_year,
            compare_years=pq.compare_years,
        )
        generated: GeneratedAnswer = self.generator.generate(
            user_question=user_question,
            retrieval=retrieval,
            chat_history=chat_history,
        )

        return RAGResponse(
            answer_markdown=generated.full_markdown,
            answer_text=generated.answer_text,
            route=pq.route,
            processed_query=pq,
            citations=generated.citations,
            retrieved_chunks=retrieval.chunks if not generated.abstained else [],
            abstained=generated.abstained,
            outdated_warning=generated.outdated_warning,
            conflict_detected=generated.conflict_detected,
            used_llm=generated.used_llm,
            llm_error=generated.llm_error,
            rag_enabled=True,
            retrieval_result=retrieval,
        )
