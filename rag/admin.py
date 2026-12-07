"""Controlled administrative workflow for managing TNEA RAG source documents and indexing.

Never expose unverified document ingestion to normal student users.
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

from rag.chunking import DocumentChunk, chunk_document
from rag.config import RAGConfig, get_config
from rag.document_parser import BLOCKED_STRUCTURED_FILENAMES, VERIFICATION_STATUSES, ParsedDocument, parse_document
from rag.ingestion import (
    IngestionItemResult,
    IngestionPipeline,
    SourceRecord,
    compute_sha256,
    load_manifest,
    save_manifest,
)


def validate_manifest_entry(record: SourceRecord, kb_dir: Path) -> List[str]:
    errors: List[str] = []
    if not record.document_id.strip():
        errors.append("document_id is required.")
    if not record.document_title.strip():
        errors.append("document_title is required.")
    if not record.issuing_organization.strip():
        errors.append("issuing_organization is required.")
    if record.verification_status not in VERIFICATION_STATUSES:
        errors.append(f"verification_status must be one of {sorted(VERIFICATION_STATUSES)}.")
    if record.admission_year < 2015 or record.admission_year > 2035:
        errors.append("admission_year must be a valid 4-digit year (2015-2035).")
    if record.active_status not in {"active", "archived"}:
        errors.append("active_status must be 'active' or 'archived'.")
    p = Path(record.file_location)
    resolved = p if p.is_absolute() else (kb_dir / p)
    if resolved.name.lower() in BLOCKED_STRUCTURED_FILENAMES:
        errors.append(f"Blocked structured dataset cannot be registered: {resolved.name}")
    if not resolved.exists():
        errors.append(f"File not found at {resolved}")
    return errors


class RAGAdminManager:
    """Admin workflow for inspecting, previewing, approving, archiving, and re-indexing sources."""

    def __init__(self, config: Optional[RAGConfig] = None) -> None:
        self.config = config or get_config()
        self.kb_dir = Path(self.config.knowledge_base_dir)
        self.manifest_path = self.kb_dir / "source_manifest.csv"
        self.pipeline = IngestionPipeline(self.config)

    def inspect_registered_documents(self) -> List[Dict[str, object]]:
        records = load_manifest(self.manifest_path)
        state = self.pipeline._load_state()
        out: List[Dict[str, object]] = []
        for rec in records:
            st_info = state.get(rec.document_id, {})
            out.append({
                **rec.to_dict(),
                "indexed_status": st_info.get("status", "NOT_INGESTED"),
                "indexed_chunks": st_info.get("chunks_count", 0),
                "last_ingested_at": st_info.get("last_ingested_at", ""),
            })
        return out

    def add_approved_source(
        self,
        document_id: str,
        document_title: str,
        source_url: str,
        issuing_organization: str,
        document_type: str,
        publication_date: str,
        admission_year: int,
        file_location: str,
        verification_status: str = "OFFICIALLY_VERIFIED",
        effective_date: str = "",
        expiry_date: str = "",
        active_status: str = "active",
    ) -> SourceRecord:
        p = Path(file_location)
        resolved = p if p.is_absolute() else (self.kb_dir / p)
        sha = compute_sha256(resolved) if resolved.exists() else ""
        rec = SourceRecord(
            document_id=document_id,
            document_title=document_title,
            source_url=source_url,
            issuing_organization=issuing_organization,
            document_type=document_type,
            publication_date=publication_date,
            admission_year=int(admission_year),
            effective_date=effective_date or publication_date,
            expiry_date=expiry_date,
            retrieval_date=date.today().isoformat(),
            sha256_hash=sha,
            verification_status=verification_status,
            file_location=file_location,
            active_status=active_status,
        )
        errors = validate_manifest_entry(rec, self.kb_dir)
        if errors:
            raise ValueError("; ".join(errors))

        existing = [r for r in load_manifest(self.manifest_path) if r.document_id != document_id]
        existing.append(rec)
        save_manifest(self.manifest_path, existing)
        return rec

    def preview_extracted_pages(self, file_location: str) -> ParsedDocument:
        p = Path(file_location)
        resolved = p if p.is_absolute() else (self.kb_dir / p)
        return parse_document(resolved, ocr_enabled=self.config.ocr_enabled)

    def preview_chunks(self, record: SourceRecord) -> List[DocumentChunk]:
        parsed = self.preview_extracted_pages(record.file_location)
        return chunk_document(
            parsed,
            metadata=record.to_dict(),
            chunk_size=self.config.chunk_size,
            chunk_overlap=self.config.chunk_overlap,
            max_model_tokens=self.config.max_model_tokens,
            use_e5_prefix=self.config.is_e5_model,
        )

    def run_ingestion(
        self,
        force: bool = False,
        report_csv_path: Optional[Path] = None,
    ) -> List[IngestionItemResult]:
        return self.pipeline.ingest_manifest(
            manifest_path=self.manifest_path,
            force=force,
            report_csv_path=report_csv_path,
        )

    def archive_document(self, document_id: str) -> List[IngestionItemResult]:
        records = load_manifest(self.manifest_path)
        found = False
        for rec in records:
            if rec.document_id == document_id:
                rec.verification_status = "ARCHIVED"
                rec.active_status = "archived"
                found = True
        if not found:
            raise KeyError(f"Document ID '{document_id}' not found in manifest.")
        save_manifest(self.manifest_path, records)
        return self.run_ingestion(force=False)

    def get_failed_jobs(self) -> List[Dict[str, object]]:
        state = self.pipeline._load_state()
        return [
            {"document_id": doc_id, **info}
            for doc_id, info in state.items()
            if info.get("status") in {"FAILED", "OCR_REQUIRED"}
        ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Saathi TNEA RAG Admin CLI")
    parser.add_argument("action", choices=["list", "ingest", "reindex", "failed", "archive"])
    parser.add_argument("--doc-id", default="", help="Document ID for archive action")
    parser.add_argument(
        "--report",
        default="docs/reports/artifacts/rag_ingestion_report.csv",
        help="Ingestion report CSV output path",
    )
    args = parser.parse_args()

    mgr = RAGAdminManager()
    if args.action == "list":
        for row in mgr.inspect_registered_documents():
            print(f"{row['document_id']} | {row['admission_year']} | {row['verification_status']} | {row['indexed_status']} ({row['indexed_chunks']} chunks)")
    elif args.action in {"ingest", "reindex"}:
        results = mgr.run_ingestion(
            force=(args.action == "reindex"),
            report_csv_path=Path(args.report),
        )
        for r in results:
            print(f"[{r.action}] {r.document_id}: {r.message}")
    elif args.action == "failed":
        for job in mgr.get_failed_jobs():
            print(job)
    elif args.action == "archive":
        if not args.doc_id:
            raise SystemExit("--doc-id is required for archive")
        for r in mgr.archive_document(args.doc_id):
            print(f"[{r.action}] {r.document_id}: {r.message}")


if __name__ == "__main__":
    main()
