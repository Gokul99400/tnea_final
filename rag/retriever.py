"""Hybrid retriever combining Chroma dense search, SQLite FTS5 lexical search,
Reciprocal Rank Fusion (RRF), admission-year safeguards, and optional reranking.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from rag.config import RAGConfig, get_config
from rag.embedding_service import EmbeddingService, EmbeddingServiceError
from rag.lexical_retriever import LexicalHit, LexicalRetriever
from rag.reranker import CrossEncoderReranker
from rag.vector_store import ChromaVectorStore, VectorHit


@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    metadata: Dict[str, Any]
    dense_rank: Optional[int] = None
    lexical_rank: Optional[int] = None
    combined_rank: int = 0
    dense_score: Optional[float] = None
    lexical_score: Optional[float] = None
    rrf_score: float = 0.0
    rerank_score: Optional[float] = None


@dataclass
class RetrievalResult:
    query: str
    chunks: List[RetrievedChunk] = field(default_factory=list)
    sufficient_evidence: bool = False
    abstention_reason: Optional[str] = None
    outdated_warning: bool = False
    conflict_detected: bool = False
    conflict_years: List[int] = field(default_factory=list)
    requested_admission_year: Optional[int] = None
    used_admission_years: List[int] = field(default_factory=list)
    dense_available: bool = True
    reranked: bool = False


class HybridRetriever:
    """Hybrid dense + lexical retriever with RRF fusion and year/status safeguards."""

    def __init__(
        self,
        config: Optional[RAGConfig] = None,
        embedding_service: Optional[EmbeddingService] = None,
        vector_store: Optional[ChromaVectorStore] = None,
        lexical_retriever: Optional[LexicalRetriever] = None,
        reranker: Optional[CrossEncoderReranker] = None,
    ) -> None:
        self.config = config or get_config()
        self.embedding_service = embedding_service or EmbeddingService(self.config)
        self.vector_store = vector_store or ChromaVectorStore(self.config)
        self.lexical_retriever = lexical_retriever or LexicalRetriever(self.config)
        self.reranker = reranker or CrossEncoderReranker(self.config)

    def _fuse_candidates(
        self,
        dense_hits: Sequence[VectorHit],
        lexical_hits: Sequence[LexicalHit],
        rrf_k: int,
    ) -> List[RetrievedChunk]:
        merged: Dict[str, RetrievedChunk] = {}

        for hit in dense_hits:
            entry = merged.setdefault(
                hit.chunk_id,
                RetrievedChunk(chunk_id=hit.chunk_id, text=hit.text, metadata=hit.metadata),
            )
            entry.dense_rank = hit.dense_rank
            entry.dense_score = round(hit.dense_score, 4)
            entry.rrf_score += 1.0 / (rrf_k + hit.dense_rank)

        for hit in lexical_hits:
            entry = merged.setdefault(
                hit.chunk_id,
                RetrievedChunk(chunk_id=hit.chunk_id, text=hit.text, metadata=hit.metadata),
            )
            entry.lexical_rank = hit.lexical_rank
            entry.lexical_score = round(hit.lexical_score, 4)
            entry.rrf_score += 1.0 / (rrf_k + hit.lexical_rank)

        candidates = list(merged.values())
        candidates.sort(
            key=lambda c: (
                -c.rrf_score,
                -(c.dense_score or 0.0),
                -(c.lexical_score or 0.0),
                c.chunk_id,
            )
        )
        for idx, c in enumerate(candidates, start=1):
            c.combined_rank = idx
            c.rrf_score = round(c.rrf_score, 6)
        return candidates

    def _run_search(
        self,
        query: str,
        top_k: int,
        admission_year: Optional[int] = None,
        admission_years: Optional[Sequence[int]] = None,
        publisher: Optional[str] = None,
        document_type: Optional[str] = None,
        include_archived: bool = False,
    ) -> tuple[List[RetrievedChunk], bool]:
        dense_hits: List[VectorHit] = []
        dense_ok = True
        if not self.vector_store.is_available() or self.vector_store.count() == 0:
            dense_ok = False
        else:
            try:
                q_emb = self.embedding_service.encode_query(query)
                dense_hits = self.vector_store.query(
                    query_embedding=q_emb,
                    top_k=top_k,
                    admission_year=admission_year,
                    admission_years=admission_years,
                    publisher=publisher,
                    document_type=document_type,
                    include_archived=include_archived,
                )
            except Exception:
                dense_ok = False

        lexical_hits = self.lexical_retriever.query(
            query_text=query,
            top_k=top_k,
            admission_year=admission_year,
            admission_years=admission_years,
            publisher=publisher,
            document_type=document_type,
            include_archived=include_archived,
        )

        fused = self._fuse_candidates(dense_hits, lexical_hits, rrf_k=self.config.rrf_k)
        return fused, dense_ok

    def _passes_relevance_gate(self, candidates: Sequence[RetrievedChunk], dense_ok: bool) -> bool:
        if not candidates:
            return False
        top = candidates[0]
        dense_pass = (top.dense_score is not None and top.dense_score >= self.config.min_relevance_threshold)
        # Dual agreement (both dense and lexical returned top chunk or strong lexical match)
        dual_agreement = (
            top.dense_rank is not None
            and top.lexical_rank is not None
            and top.rrf_score >= self.config.min_rrf_threshold
            and (top.dense_score is None or top.dense_score >= max(0.65, self.config.min_relevance_threshold - 0.08))
        )
        lexical_only_pass = (
            not dense_ok
            and top.lexical_score is not None
            and top.lexical_score >= 3.0
        )
        return dense_pass or dual_agreement or lexical_only_pass

    def retrieve(
        self,
        query: str,
        top_k: Optional[int] = None,
        final_top_k: Optional[int] = None,
        admission_year: Optional[int] = None,
        compare_years: bool = False,
        publisher: Optional[str] = None,
        document_type: Optional[str] = None,
        include_archived: Optional[bool] = None,
    ) -> RetrievalResult:
        k_cand = min(int(top_k or self.config.top_k), int(self.config.max_retrieval_candidates))
        k_final = min(int(final_top_k or self.config.final_top_k), k_cand)
        current_year = int(self.config.current_admission_year)

        outdated_warning = False
        conflict_detected = False
        conflict_years: List[int] = []

        if compare_years:
            # Retrieve both active current-year and archived prior-year docs to compare rules
            cur_cands, dense_ok = self._run_search(
                query,
                top_k=k_cand,
                admission_year=current_year,
                publisher=publisher,
                document_type=document_type,
                include_archived=False,
            )
            hist_cands, dense_ok2 = self._run_search(
                query,
                top_k=k_cand,
                publisher=publisher,
                document_type=document_type,
                include_archived=True,
            )
            hist_only = [c for c in hist_cands if int(c.metadata.get("admission_year") or 0) != current_year]
            combined = []
            seen_ids = set()
            for c in cur_cands[: max(2, k_final // 2 + 1)] + hist_only[: max(2, k_final // 2 + 1)]:
                if c.chunk_id not in seen_ids:
                    seen_ids.add(c.chunk_id)
                    combined.append(c)
            for idx, c in enumerate(combined, start=1):
                c.combined_rank = idx
            candidates = combined
            dense_ok = dense_ok or dense_ok2
            years_found = sorted({int(c.metadata.get("admission_year") or 0) for c in candidates if c.metadata.get("admission_year")})
            if len(years_found) > 1:
                conflict_detected = True
                conflict_years = years_found
        elif admission_year is not None:
            # Explicit year requested: strictly filter to that year (allow archived if historical year)
            allow_arch = include_archived if include_archived is not None else (admission_year < current_year)
            candidates, dense_ok = self._run_search(
                query,
                top_k=k_cand,
                admission_year=int(admission_year),
                publisher=publisher,
                document_type=document_type,
                include_archived=allow_arch,
            )
            if not candidates:
                return RetrievalResult(
                    query=query,
                    chunks=[],
                    sufficient_evidence=False,
                    abstention_reason=f"No verified TNEA documents were found for admission year {admission_year}.",
                    requested_admission_year=int(admission_year),
                    dense_available=dense_ok,
                )
            if admission_year < current_year:
                outdated_warning = True
        else:
            # Default: active current-year authoritative sources only
            allow_arch = bool(include_archived) if include_archived is not None else False
            candidates, dense_ok = self._run_search(
                query,
                top_k=k_cand,
                admission_year=None if allow_arch else current_year,
                publisher=publisher,
                document_type=document_type,
                include_archived=allow_arch,
            )
            # If current year has no verified chunks at all or fails relevance gate, check active non-year-pinned docs
            if not self._passes_relevance_gate(candidates, dense_ok) and not allow_arch:
                # Check if active documents from other years exist before falling back to archived
                active_any, dense_ok2 = self._run_search(
                    query,
                    top_k=k_cand,
                    admission_year=None,
                    publisher=publisher,
                    document_type=document_type,
                    include_archived=False,
                )
                if self._passes_relevance_gate(active_any, dense_ok2):
                    candidates = active_any
                    dense_ok = dense_ok2
                else:
                    # Check archived only to detect whether ONLY historical docs cover it
                    arch_cands, dense_ok3 = self._run_search(
                        query,
                        top_k=k_cand,
                        admission_year=None,
                        publisher=publisher,
                        document_type=document_type,
                        include_archived=True,
                    )
                    if self._passes_relevance_gate(arch_cands, dense_ok3):
                        candidates = arch_cands
                        dense_ok = dense_ok3
                        outdated_warning = True

        # Optional CrossEncoder reranking
        reranked = False
        if candidates and self.reranker.enabled:
            scores = self.reranker.score_pairs(query, [c.text for c in candidates])
            if scores is not None and len(scores) == len(candidates):
                for c, s in zip(candidates, scores):
                    c.rerank_score = round(s, 4)
                candidates.sort(key=lambda c: (-(c.rerank_score or -999.0), -c.rrf_score))
                for idx, c in enumerate(candidates, start=1):
                    c.combined_rank = idx
                reranked = True

        if not self._passes_relevance_gate(candidates, dense_ok):
            return RetrievalResult(
                query=query,
                chunks=candidates[:k_final],
                sufficient_evidence=False,
                abstention_reason="Retrieved candidates fell below calibrated relevance thresholds.",
                outdated_warning=outdated_warning,
                requested_admission_year=admission_year,
                dense_available=dense_ok,
                reranked=reranked,
            )

        selected = candidates[:k_final]
        used_years = sorted({
            int(c.metadata.get("admission_year"))
            for c in selected
            if c.metadata.get("admission_year")
        })
        # Check if selected chunks span multiple distinct years or statuses indicating conflict
        if len(used_years) > 1 and not compare_years:
            conflict_detected = True
            conflict_years = used_years
        if any(
            c.metadata.get("active_status") != "active"
            or c.metadata.get("verification_status") in {"ARCHIVED", "EXPIRED"}
            or (int(c.metadata.get("admission_year") or current_year) < current_year)
            for c in selected
        ) and not compare_years:
            outdated_warning = True

        return RetrievalResult(
            query=query,
            chunks=selected,
            sufficient_evidence=True,
            outdated_warning=outdated_warning,
            conflict_detected=conflict_detected,
            conflict_years=conflict_years,
            requested_admission_year=admission_year,
            used_admission_years=used_years,
            dense_available=dense_ok,
            reranked=reranked,
        )
