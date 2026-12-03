"""SQLite FTS5 + BM25 lexical retrieval for Saathi TNEA RAG.

Supports exact phrases, TNEA acronyms (TFC, MBC, BCM, SCA, HSC, CBSE, TFW),
section numbers, official G.O. references, and metadata filtering.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from rag.chunking import DocumentChunk
from rag.config import RAGConfig, get_config
from rag.vector_store import AUTHORITATIVE_STATUSES, HISTORICAL_ALLOWED_STATUSES


@dataclass
class LexicalHit:
    chunk_id: str
    text: str
    metadata: Dict[str, Any]
    lexical_score: float
    lexical_rank: int


_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "in", "on", "at", "to", "for", "of", "with", "by", "from", "as",
    "and", "or", "but", "if", "then", "so", "than", "that", "this", "these",
    "those", "what", "which", "who", "whom", "whose", "when", "where", "why",
    "how", "can", "could", "should", "would", "will", "shall", "may", "might",
    "do", "does", "did", "have", "has", "had", "i", "me", "my", "we", "you",
    "your", "it", "its", "they", "their", "about", "into", "tell", "explain",
    "please", "give", "know", "need", "required",
}


def _tokenize_query(query: str) -> List[str]:
    """Extract informative lexical tokens preserving TNEA acronyms and codes."""
    raw_tokens = re.findall(r"[A-Za-z0-9]+(?:[./%-][A-Za-z0-9]+)*", query)
    tokens: List[str] = []
    for tok in raw_tokens:
        low = tok.lower()
        if low in _STOPWORDS:
            continue
        if len(low) == 1 and not low.isdigit():
            continue
        tokens.append(low)
        # Also add split parts of slash/dot tokens like MBC/DNC or 7.5%
        for part in re.split(r"[./%-]", low):
            if part and part not in _STOPWORDS and (len(part) >= 2 or part.isdigit()):
                if part not in tokens:
                    tokens.append(part)
    return tokens


def _extract_exact_phrases(query: str) -> List[str]:
    quoted = re.findall(r'"([^"]+)"', query)
    phrases = [q.strip().lower() for q in quoted if len(q.strip()) >= 3]
    # Domain phrases worth exact-matching when present in query
    domain_phrases = [
        "accept and join",
        "accept and upward",
        "decline and upward",
        "decline and quit",
        "7.5%",
        "7.5 percentage",
        "first graduate",
        "nativity certificate",
        "community certificate",
        "transfer certificate",
        "post matric scholarship",
        "tuition fee waiver",
        "choice filling",
        "random number",
        "inter-se merit",
        "normalisation of marks",
        "normalization of marks",
        "supplementary counselling",
        "ex-servicemen",
        "eminent sports",
        "differently abled",
        "benchmark disabilities",
        "vocational stream",
        "marine engineering",
        "mining engineering",
        "srilankan tamil refugee",
        "overseas citizen of india",
        "b.arch",
        "b.plan",
        "tfc",
    ]
    q_low = query.lower()
    for p in domain_phrases:
        if p in q_low and p not in phrases:
            phrases.append(p)
    return phrases


class LexicalRetriever:
    """Persisted SQLite FTS5 lexical retriever with metadata filtering and exact-match boost."""

    def __init__(
        self,
        config: Optional[RAGConfig] = None,
        db_path: Optional[Path] = None,
        in_memory: bool = False,
    ) -> None:
        self.config = config or get_config()
        self.in_memory = in_memory
        self.db_path = Path(":memory:") if in_memory else Path(db_path or self.config.lexical_db_path)
        if not in_memory:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                document_title TEXT NOT NULL,
                publisher TEXT NOT NULL,
                document_type TEXT NOT NULL,
                admission_year INTEGER NOT NULL,
                verification_status TEXT NOT NULL,
                active_status TEXT NOT NULL,
                section_title TEXT NOT NULL,
                page_start INTEGER NOT NULL,
                page_end INTEGER NOT NULL,
                original_text TEXT NOT NULL,
                metadata_json TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                chunk_id UNINDEXED,
                section_title,
                document_title,
                original_text,
                tokenize='unicode61'
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    def count(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) AS cnt FROM chunks").fetchone()
        return int(row["cnt"]) if row else 0

    def upsert_chunks(self, chunks: Sequence[DocumentChunk]) -> int:
        if not chunks:
            return 0
        cur = self._conn.cursor()
        for c in chunks:
            meta_json = json.dumps(c.to_metadata(), ensure_ascii=False)
            cur.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (c.chunk_id,))
            cur.execute(
                """
                INSERT OR REPLACE INTO chunks (
                    chunk_id, document_id, document_title, publisher, document_type,
                    admission_year, verification_status, active_status, section_title,
                    page_start, page_end, original_text, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    c.chunk_id,
                    c.document_id,
                    c.document_title,
                    c.publisher,
                    c.document_type,
                    int(c.admission_year),
                    c.verification_status,
                    c.active_status,
                    c.section_title,
                    int(c.page_start),
                    int(c.page_end),
                    c.original_text,
                    meta_json,
                ),
            )
            cur.execute(
                """
                INSERT INTO chunks_fts (chunk_id, section_title, document_title, original_text)
                VALUES (?, ?, ?, ?)
                """,
                (c.chunk_id, c.section_title, c.document_title, c.original_text),
            )
        self._conn.commit()
        return len(chunks)

    def delete_document(self, document_id: str) -> None:
        cur = self._conn.cursor()
        rows = cur.execute("SELECT chunk_id FROM chunks WHERE document_id = ?", (str(document_id),)).fetchall()
        for r in rows:
            cur.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (r["chunk_id"],))
        cur.execute("DELETE FROM chunks WHERE document_id = ?", (str(document_id),))
        self._conn.commit()

    def reset(self) -> None:
        cur = self._conn.cursor()
        cur.execute("DELETE FROM chunks_fts")
        cur.execute("DELETE FROM chunks")
        self._conn.commit()

    def query(
        self,
        query_text: str,
        top_k: int = 10,
        admission_year: Optional[int] = None,
        admission_years: Optional[Sequence[int]] = None,
        publisher: Optional[str] = None,
        document_type: Optional[str] = None,
        verification_statuses: Optional[Sequence[str]] = None,
        include_archived: bool = False,
    ) -> List[LexicalHit]:
        if self.count() == 0:
            return []

        tokens = _tokenize_query(query_text)
        if not tokens:
            return []

        # FTS5 safe token match query (OR across informative terms, scored by bm25)
        fts_terms = []
        for tok in tokens[:24]:
            safe = re.sub(r'[^A-Za-z0-9_]', ' ', tok).strip()
            for sub in safe.split():
                if sub:
                    fts_terms.append(f'"{sub}"')
        if not fts_terms:
            return []
        fts_query = " OR ".join(dict.fromkeys(fts_terms))

        where_clauses = ["chunks_fts MATCH ?"]
        params: List[Any] = [fts_query]

        if admission_years:
            yrs = [int(y) for y in admission_years]
            placeholders = ",".join("?" for _ in yrs)
            where_clauses.append(f"c.admission_year IN ({placeholders})")
            params.extend(yrs)
        elif admission_year is not None:
            where_clauses.append("c.admission_year = ?")
            params.append(int(admission_year))

        if publisher:
            where_clauses.append("c.publisher = ?")
            params.append(str(publisher))
        if document_type:
            where_clauses.append("c.document_type = ?")
            params.append(str(document_type))

        allowed_statuses = (
            list(verification_statuses)
            if verification_statuses
            else (HISTORICAL_ALLOWED_STATUSES if include_archived else AUTHORITATIVE_STATUSES)
        )
        placeholders = ",".join("?" for _ in allowed_statuses)
        where_clauses.append(f"c.verification_status IN ({placeholders})")
        params.extend(allowed_statuses)

        if not include_archived:
            where_clauses.append("c.active_status = 'active'")

        sql = f"""
            SELECT
                c.chunk_id,
                c.original_text,
                c.section_title,
                c.document_title,
                c.metadata_json,
                bm25(chunks_fts, 2.0, 1.5, 1.0) AS fts_bm25
            FROM chunks_fts
            JOIN chunks c ON c.chunk_id = chunks_fts.chunk_id
            WHERE {' AND '.join(where_clauses)}
            ORDER BY fts_bm25 ASC
            LIMIT ?
        """
        params.append(max(int(top_k) * 3, 25))

        try:
            rows = self._conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            return []

        phrases = _extract_exact_phrases(query_text)
        acronyms = [t.lower() for t in re.findall(r"\b[A-Z]{2,6}\b", query_text)]

        scored: List[tuple[float, sqlite3.Row]] = []
        for row in rows:
            # SQLite bm25() is negative (closer to -inf is better)
            raw_bm25 = -float(row["fts_bm25"] or 0.0)
            text_low = (row["original_text"] + " " + row["section_title"]).lower()

            # Boost exact phrase matches, acronym hits, and section/token coverage
            phrase_boost = sum(3.0 for p in phrases if p in text_low)
            acronym_boost = sum(1.5 for acr in acronyms if re.search(rf"\b{re.escape(acr)}\b", text_low))
            matched_terms = sum(1 for tok in set(tokens) if tok in text_low)
            coverage_boost = 2.0 * (matched_terms / max(len(set(tokens)), 1))

            total_score = raw_bm25 + phrase_boost + acronym_boost + coverage_boost
            scored.append((total_score, row))

        scored.sort(key=lambda item: -item[0])

        hits: List[LexicalHit] = []
        for idx, (score, row) in enumerate(scored[:top_k]):
            meta = json.loads(row["metadata_json"])
            hits.append(
                LexicalHit(
                    chunk_id=str(row["chunk_id"]),
                    text=str(row["original_text"]),
                    metadata=meta,
                    lexical_score=round(float(score), 4),
                    lexical_rank=idx + 1,
                )
            )
        return hits
