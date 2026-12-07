"""Incremental, deduplicated document ingestion pipeline for Saathi TNEA RAG."""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from rag.chunking import DocumentChunk, chunk_document
from rag.config import RAGConfig, get_config
from rag.document_parser import BLOCKED_STRUCTURED_FILENAMES, VERIFICATION_STATUSES, parse_document
from rag.embedding_service import EmbeddingService
from rag.lexical_retriever import LexicalRetriever
from rag.vector_store import ChromaVectorStore


MANIFEST_COLUMNS = [
    "document_id",
    "document_title",
    "source_url",
    "issuing_organization",
    "document_type",
    "publication_date",
    "admission_year",
    "effective_date",
    "expiry_date",
    "retrieval_date",
    "sha256_hash",
    "verification_status",
    "file_location",
    "active_status",
]


@dataclass
class SourceRecord:
    document_id: str
    document_title: str
    source_url: str
    issuing_organization: str
    document_type: str
    publication_date: str
    admission_year: int
    effective_date: str
    expiry_date: str
    retrieval_date: str
    sha256_hash: str
    verification_status: str
    file_location: str
    active_status: str = "active"

    def metadata_fingerprint(self) -> str:
        payload = (
            f"{self.document_title}|{self.source_url}|{self.issuing_organization}|"
            f"{self.document_type}|{self.publication_date}|{self.admission_year}|"
            f"{self.effective_date}|{self.expiry_date}|{self.verification_status}|{self.active_status}"
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class IngestionItemResult:
    document_id: str
    document_title: str
    file_location: str
    admission_year: int
    verification_status: str
    active_status: str
    action: str  # INGESTED | REINDEXED | SKIPPED_UNCHANGED | DUPLICATE_SKIPPED | SKIPPED_UNVERIFIED | OCR_REQUIRED | FAILED | REMOVED
    chunks_count: int = 0
    pages_count: int = 0
    sha256_hash: str = ""
    message: str = ""


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def load_manifest(manifest_path: Path) -> List[SourceRecord]:
    if not manifest_path.exists():
        return []
    records: List[SourceRecord] = []
    with open(manifest_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not (row.get("document_id") or "").strip():
                continue
            try:
                year_val = int(str(row.get("admission_year") or "0").strip() or "0")
            except ValueError:
                year_val = 0
            records.append(
                SourceRecord(
                    document_id=str(row.get("document_id", "")).strip(),
                    document_title=str(row.get("document_title", "")).strip(),
                    source_url=str(row.get("source_url", "")).strip(),
                    issuing_organization=str(row.get("issuing_organization", "")).strip(),
                    document_type=str(row.get("document_type", "")).strip(),
                    publication_date=str(row.get("publication_date", "")).strip(),
                    admission_year=year_val,
                    effective_date=str(row.get("effective_date", "")).strip(),
                    expiry_date=str(row.get("expiry_date", "")).strip(),
                    retrieval_date=str(row.get("retrieval_date", "")).strip(),
                    sha256_hash=str(row.get("sha256_hash", "")).strip(),
                    verification_status=str(row.get("verification_status", "UNVERIFIED")).strip(),
                    file_location=str(row.get("file_location", "")).strip(),
                    active_status=str(row.get("active_status", "active")).strip() or "active",
                )
            )
    return records


def save_manifest(manifest_path: Path, records: Sequence[SourceRecord]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_COLUMNS)
        writer.writeheader()
        for rec in records:
            writer.writerow(rec.to_dict())


class IngestionPipeline:
    """Manages incremental, deduplicated ingestion into ChromaDB and SQLite FTS5."""

    def __init__(
        self,
        config: Optional[RAGConfig] = None,
        embedding_service: Optional[EmbeddingService] = None,
        vector_store: Optional[ChromaVectorStore] = None,
        lexical_retriever: Optional[LexicalRetriever] = None,
    ) -> None:
        self.config = config or get_config()
        self.embedding_service = embedding_service or EmbeddingService(self.config)
        self.vector_store = vector_store or ChromaVectorStore(self.config)
        self.lexical_retriever = lexical_retriever or LexicalRetriever(self.config)
        self.state_path = Path(self.config.ingestion_state_path)
        self.manifest_path = Path(self.config.knowledge_base_dir) / "source_manifest.csv"

    def _load_state(self) -> Dict[str, Dict]:
        if not self.state_path.exists():
            return {}
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_state(self, state: Dict[str, Dict]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")

    def _resolve_file(self, file_location: str) -> Path:
        p = Path(file_location)
        if p.is_absolute():
            return p
        kb_rel = Path(self.config.knowledge_base_dir) / p
        if kb_rel.exists():
            return kb_rel
        return self.config.knowledge_base_dir.parent / p

    def remove_document(self, document_id: str) -> IngestionItemResult:
        self.vector_store.delete_document(document_id)
        self.lexical_retriever.delete_document(document_id)
        state = self._load_state()
        state.pop(document_id, None)
        self._save_state(state)
        return IngestionItemResult(
            document_id=document_id,
            document_title=document_id,
            file_location="",
            admission_year=0,
            verification_status="REMOVED",
            active_status="removed",
            action="REMOVED",
            message=f"Removed document '{document_id}' from vector and lexical stores.",
        )

    def ingest_manifest(
        self,
        manifest_path: Optional[Path] = None,
        force: bool = False,
        report_csv_path: Optional[Path] = None,
    ) -> List[IngestionItemResult]:
        m_path = Path(manifest_path or self.manifest_path)
        records = load_manifest(m_path)
        state = self._load_state()
        results: List[IngestionItemResult] = []
        active_doc_ids = {r.document_id for r in records}

        # Clean up any removed documents that are no longer in the manifest
        for existing_id in list(state.keys()):
            if existing_id not in active_doc_ids:
                results.append(self.remove_document(existing_id))
                state = self._load_state()

        # Track seen file hashes across current manifest & state to prevent duplicate indexing
        hash_to_doc_id: Dict[str, str] = {}
        for doc_id, meta in state.items():
            if meta.get("status") in {"INGESTED", "REINDEXED"} and meta.get("sha256_hash"):
                hash_to_doc_id[meta["sha256_hash"]] = doc_id

        chunk_sig = self.config.chunk_config_signature()
        emb_model = self.config.embedding_model
        dense_available = self.vector_store.is_available()

        for rec in records:
            file_path = self._resolve_file(rec.file_location)
            if file_path.name.lower() in BLOCKED_STRUCTURED_FILENAMES:
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="FAILED",
                        message="Structured dataset file is blocked from RAG ingestion.",
                    )
                )
                continue

            if rec.verification_status not in VERIFICATION_STATUSES or rec.verification_status in {"UNVERIFIED", "REJECTED"}:
                # Ensure unverified/rejected docs are never left indexed
                self.vector_store.delete_document(rec.document_id)
                self.lexical_retriever.delete_document(rec.document_id)
                state[rec.document_id] = {
                    "sha256_hash": rec.sha256_hash,
                    "status": f"SKIPPED_{rec.verification_status}",
                    "last_ingested_at": datetime.now(timezone.utc).isoformat(),
                }
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="SKIPPED_UNVERIFIED",
                        sha256_hash=rec.sha256_hash,
                        message=f"Excluded due to verification_status={rec.verification_status}.",
                    )
                )
                continue

            if not file_path.exists():
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="FAILED",
                        message=f"Source file not found: {file_path}",
                    )
                )
                continue

            actual_sha = compute_sha256(file_path)
            if rec.sha256_hash and rec.sha256_hash != actual_sha:
                # Content changed on disk compared to manifest hash
                rec.sha256_hash = actual_sha
            elif not rec.sha256_hash:
                rec.sha256_hash = actual_sha

            # Duplicate content detection across distinct document IDs
            owner_id = hash_to_doc_id.get(actual_sha)
            if owner_id and owner_id != rec.document_id:
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="DUPLICATE_SKIPPED",
                        sha256_hash=actual_sha,
                        message=f"Exact SHA-256 duplicate of already-ingested document '{owner_id}'.",
                    )
                )
                continue

            prev = state.get(rec.document_id)
            meta_fp = rec.metadata_fingerprint()
            if (
                not force
                and prev
                and prev.get("status") in {"INGESTED", "REINDEXED"}
                and prev.get("sha256_hash") == actual_sha
                and prev.get("embedding_model") == emb_model
                and prev.get("chunk_config") == chunk_sig
                and prev.get("metadata_hash") == meta_fp
                and self.vector_store.get_document_chunk_ids(rec.document_id)
            ):
                hash_to_doc_id[actual_sha] = rec.document_id
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="SKIPPED_UNCHANGED",
                        chunks_count=int(prev.get("chunks_count", 0)),
                        pages_count=int(prev.get("pages_count", 0)),
                        sha256_hash=actual_sha,
                        message="No content, model, chunking, or metadata changes detected.",
                    )
                )
                continue

            parsed = parse_document(
                file_path,
                title_override=rec.document_title,
                ocr_enabled=self.config.ocr_enabled,
            )
            if parsed.status == "OCR_REQUIRED":
                self.vector_store.delete_document(rec.document_id)
                self.lexical_retriever.delete_document(rec.document_id)
                state[rec.document_id] = {
                    "sha256_hash": actual_sha,
                    "status": "OCR_REQUIRED",
                    "error": parsed.error_message,
                    "last_ingested_at": datetime.now(timezone.utc).isoformat(),
                }
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="OCR_REQUIRED",
                        pages_count=len(parsed.pages),
                        sha256_hash=actual_sha,
                        message=parsed.error_message or "PDF lacks sufficient embedded text; OCR required.",
                    )
                )
                continue

            if parsed.status != "PARSED":
                state[rec.document_id] = {
                    "sha256_hash": actual_sha,
                    "status": "FAILED",
                    "error": parsed.error_message,
                    "last_ingested_at": datetime.now(timezone.utc).isoformat(),
                }
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="FAILED",
                        sha256_hash=actual_sha,
                        message=parsed.error_message or "Document parsing failed.",
                    )
                )
                continue

            chunks: List[DocumentChunk] = chunk_document(
                parsed,
                metadata=rec.to_dict(),
                chunk_size=self.config.chunk_size,
                chunk_overlap=self.config.chunk_overlap,
                max_model_tokens=self.config.max_model_tokens,
                use_e5_prefix=self.config.is_e5_model,
            )
            if not chunks:
                results.append(
                    IngestionItemResult(
                        document_id=rec.document_id,
                        document_title=rec.document_title,
                        file_location=rec.file_location,
                        admission_year=rec.admission_year,
                        verification_status=rec.verification_status,
                        active_status=rec.active_status,
                        action="FAILED",
                        pages_count=len(parsed.pages),
                        sha256_hash=actual_sha,
                        message="Document produced zero chunks.",
                    )
                )
                continue

            # Build replacement embeddings when dense retrieval is available;
            # always index into SQLite FTS5 lexical retrieval so low-RAM environments still work.
            embeddings = None
            dense_error: Optional[str] = None
            if dense_available:
                try:
                    embeddings = self.embedding_service.encode_documents([c.embedding_text for c in chunks])
                except Exception as exc:
                    dense_available = False
                    dense_error = str(exc)

            is_reindex = bool(prev and prev.get("status") in {"INGESTED", "REINDEXED"})
            self.vector_store.delete_document(rec.document_id)
            self.lexical_retriever.delete_document(rec.document_id)
            if embeddings is not None and self.vector_store.is_available():
                self.vector_store.upsert_chunks(chunks, embeddings)
                action = "REINDEXED" if is_reindex else "INGESTED"
                msg = f"{action} {len(chunks)} chunks across {len(parsed.pages)} pages."
            else:
                action = "LEXICAL_ONLY"
                msg = (
                    f"Indexed {len(chunks)} chunks in lexical BM25 fallback"
                    + (f" (dense unavailable: {dense_error})." if dense_error else ".")
                )
            self.lexical_retriever.upsert_chunks(chunks)

            state[rec.document_id] = {
                "sha256_hash": actual_sha,
                "embedding_model": emb_model if embeddings is not None else "lexical_only",
                "chunk_config": chunk_sig,
                "metadata_hash": meta_fp,
                "chunks_count": len(chunks),
                "pages_count": len(parsed.pages),
                "status": action,
                "last_ingested_at": datetime.now(timezone.utc).isoformat(),
            }
            self._save_state(state)
            hash_to_doc_id[actual_sha] = rec.document_id

            results.append(
                IngestionItemResult(
                    document_id=rec.document_id,
                    document_title=rec.document_title,
                    file_location=rec.file_location,
                    admission_year=rec.admission_year,
                    verification_status=rec.verification_status,
                    active_status=rec.active_status,
                    action=action,
                    chunks_count=len(chunks),
                    pages_count=len(parsed.pages),
                    sha256_hash=actual_sha,
                    message=msg,
                )
            )

        self._save_state(state)
        if report_csv_path is not None:
            self.write_ingestion_report(results, Path(report_csv_path))
        return results

    @staticmethod
    def write_ingestion_report(results: Sequence[IngestionItemResult], output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fields = [
            "document_id",
            "document_title",
            "file_location",
            "admission_year",
            "verification_status",
            "active_status",
            "action",
            "pages_count",
            "chunks_count",
            "sha256_hash",
            "message",
        ]
        with open(output_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for r in results:
                writer.writerow(asdict(r))
