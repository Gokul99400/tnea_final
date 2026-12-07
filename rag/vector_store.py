"""Persistent ChromaDB vector store for Saathi TNEA RAG."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from rag.chunking import DocumentChunk
from rag.config import RAGConfig, get_config


logger = logging.getLogger(__name__)


AUTHORITATIVE_STATUSES = ["OFFICIALLY_VERIFIED", "PARTIALLY_VERIFIED"]
HISTORICAL_ALLOWED_STATUSES = ["OFFICIALLY_VERIFIED", "PARTIALLY_VERIFIED", "ARCHIVED"]


@dataclass
class VectorHit:
    chunk_id: str
    text: str
    metadata: Dict[str, Any]
    dense_score: float
    dense_rank: int


class ChromaVectorStore:
    """Wrapper over persistent ChromaDB collection with metadata filtering."""

    def __init__(
        self,
        config: Optional[RAGConfig] = None,
        persist_directory: Optional[Path] = None,
        collection_name: Optional[str] = None,
        in_memory: bool = False,
    ) -> None:
        self.config = config or get_config()
        self.persist_directory = Path(persist_directory or self.config.persist_directory)
        self.collection_name = collection_name or self.config.collection_name
        self.in_memory = in_memory
        self._client = None
        self._collection = None
        self.available = False
        self.init_error: Optional[str] = None

        try:
            import chromadb

            if in_memory:
                self._client = chromadb.EphemeralClient()
            else:
                self.persist_directory.mkdir(parents=True, exist_ok=True)
                self._client = chromadb.PersistentClient(path=str(self.persist_directory))

            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine", "embedding_model": self.config.embedding_model},
            )
            self.available = True
        except Exception as exc:
            self.init_error = str(exc)
            logger.warning("ChromaVectorStore unavailable; continuing with lexical retrieval: %s", exc)

    def is_available(self) -> bool:
        return bool(self.available and self._collection is not None)

    def count(self) -> int:
        if not self.is_available():
            return 0
        try:
            return int(self._collection.count())
        except Exception:
            return 0

    def upsert_chunks(
        self,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> int:
        if not chunks or not self.is_available():
            return 0
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings length mismatch")

        batch_size = 100
        for start in range(0, len(chunks), batch_size):
            batch_c = chunks[start: start + batch_size]
            batch_e = [list(map(float, emb)) for emb in embeddings[start: start + batch_size]]
            self._collection.upsert(
                ids=[c.chunk_id for c in batch_c],
                documents=[c.original_text for c in batch_c],
                metadatas=[c.to_metadata() for c in batch_c],
                embeddings=batch_e,
            )
        return len(chunks)

    def delete_document(self, document_id: str) -> None:
        if not self.is_available():
            return
        try:
            self._collection.delete(where={"document_id": str(document_id)})
        except Exception:
            pass

    def get_document_chunk_ids(self, document_id: str) -> List[str]:
        if not self.is_available():
            return []
        try:
            res = self._collection.get(where={"document_id": str(document_id)}, include=[])
            return list(res.get("ids") or [])
        except Exception:
            return []

    def reset_collection(self) -> None:
        if not self.is_available() or self._client is None:
            return
        try:
            self._client.delete_collection(self.collection_name)
        except Exception:
            pass
        try:
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine", "embedding_model": self.config.embedding_model},
            )
        except Exception:
            self._collection = None
            self.available = False

    @staticmethod
    def build_where_filter(
        admission_year: Optional[int] = None,
        admission_years: Optional[Sequence[int]] = None,
        publisher: Optional[str] = None,
        document_type: Optional[str] = None,
        verification_statuses: Optional[Sequence[str]] = None,
        include_archived: bool = False,
    ) -> Optional[Dict[str, Any]]:
        clauses: List[Dict[str, Any]] = []

        if admission_years:
            yrs = [int(y) for y in admission_years]
            if len(yrs) == 1:
                clauses.append({"admission_year": yrs[0]})
            else:
                clauses.append({"admission_year": {"$in": yrs}})
        elif admission_year is not None:
            clauses.append({"admission_year": int(admission_year)})

        if publisher:
            clauses.append({"publisher": str(publisher)})
        if document_type:
            clauses.append({"document_type": str(document_type)})

        allowed_statuses = (
            list(verification_statuses)
            if verification_statuses
            else (HISTORICAL_ALLOWED_STATUSES if include_archived else AUTHORITATIVE_STATUSES)
        )
        if len(allowed_statuses) == 1:
            clauses.append({"verification_status": allowed_statuses[0]})
        else:
            clauses.append({"verification_status": {"$in": allowed_statuses}})

        if not include_archived:
            clauses.append({"active_status": "active"})

        if not clauses:
            return None
        if len(clauses) == 1:
            return clauses[0]
        return {"$and": clauses}

    def query(
        self,
        query_embedding: Sequence[float],
        top_k: int = 10,
        admission_year: Optional[int] = None,
        admission_years: Optional[Sequence[int]] = None,
        publisher: Optional[str] = None,
        document_type: Optional[str] = None,
        verification_statuses: Optional[Sequence[str]] = None,
        include_archived: bool = False,
    ) -> List[VectorHit]:
        total = self.count()
        if total == 0:
            return []

        where = self.build_where_filter(
            admission_year=admission_year,
            admission_years=admission_years,
            publisher=publisher,
            document_type=document_type,
            verification_statuses=verification_statuses,
            include_archived=include_archived,
        )

        # Query up to min(top_k, total); Chroma throws if n_results > matching docs in some versions
        n_req = max(1, min(int(top_k), total))
        try:
            res = self._collection.query(
                query_embeddings=[list(map(float, query_embedding))],
                n_results=n_req,
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception:
            # Fallback if filtered subset has fewer items than n_req in strict Chroma index
            try:
                subset = self._collection.get(where=where, include=[])
                sub_count = len(subset.get("ids") or [])
                if sub_count == 0:
                    return []
                res = self._collection.query(
                    query_embeddings=[list(map(float, query_embedding))],
                    n_results=min(n_req, sub_count),
                    where=where,
                    include=["documents", "metadatas", "distances"],
                )
            except Exception:
                return []

        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]

        hits: List[VectorHit] = []
        for idx, cid in enumerate(ids):
            dist = float(dists[idx]) if idx < len(dists) else 1.0
            sim = max(0.0, min(1.0, 1.0 - dist))
            hits.append(
                VectorHit(
                    chunk_id=str(cid),
                    text=str(docs[idx]) if idx < len(docs) else "",
                    metadata=dict(metas[idx]) if idx < len(metas) and metas[idx] else {},
                    dense_score=sim,
                    dense_rank=idx + 1,
                )
            )
        return hits
