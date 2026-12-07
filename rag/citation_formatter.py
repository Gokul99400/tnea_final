"""Verified citation formatting and validation for Saathi TNEA RAG.

Ensures every user-facing citation resolves strictly to an actually retrieved chunk
and never exposes internal vector IDs.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, List, Sequence, Tuple

from rag.retriever import RetrievedChunk


@dataclass
class Citation:
    citation_id: int
    document_id: str
    document_title: str
    publisher: str
    admission_year: int
    page_start: int
    page_end: int
    section_title: str
    source_url: str
    verification_status: str
    active_status: str


def build_citations(chunks: Sequence[RetrievedChunk]) -> List[Citation]:
    """Create 1-based user-facing Citation objects from retrieved chunks."""
    citations: List[Citation] = []
    for idx, chunk in enumerate(chunks, start=1):
        meta = chunk.metadata or {}
        citations.append(
            Citation(
                citation_id=idx,
                document_id=str(meta.get("document_id") or ""),
                document_title=str(meta.get("document_title") or "TNEA Official Document"),
                publisher=str(meta.get("publisher") or "Directorate of Technical Education (DoTE)"),
                admission_year=int(meta.get("admission_year") or 0),
                page_start=int(meta.get("page_start") or 1),
                page_end=int(meta.get("page_end") or meta.get("page_start") or 1),
                section_title=str(meta.get("section_title") or "General"),
                source_url=str(meta.get("source_url") or ""),
                verification_status=str(meta.get("verification_status") or "UNVERIFIED"),
                active_status=str(meta.get("active_status") or "active"),
            )
        )
    return citations


def extract_referenced_citation_ids(text: str) -> List[int]:
    """Return ordered unique integer IDs from `[1]`, `[2]` style markers."""
    found: List[int] = []
    for m in re.finditer(r"\[(\d+)\]", text or ""):
        cid = int(m.group(1))
        if cid not in found:
            found.append(cid)
    return found


def validate_and_sanitize_citations(
    answer_text: str,
    citations: Sequence[Citation],
) -> Tuple[str, List[Citation], List[int]]:
    """Verify every [n] marker in answer_text corresponds to an actual retrieved chunk.

    Returns (sanitized_answer_text, used_citations, invalid_ids_removed).
    """
    valid_map: Dict[int, Citation] = {c.citation_id: c for c in citations}
    invalid_ids: List[int] = []

    def _replace_marker(match: re.Match) -> str:
        cid = int(match.group(1))
        if cid in valid_map:
            return f"[{cid}]"
        if cid not in invalid_ids:
            invalid_ids.append(cid)
        return ""

    sanitized = re.sub(r"\[(\d+)\]", _replace_marker, answer_text or "")
    sanitized = re.sub(r"[ \t]{2,}", " ", sanitized).strip()

    used_ids = extract_referenced_citation_ids(sanitized)
    if used_ids:
        used_citations = [valid_map[cid] for cid in used_ids if cid in valid_map]
    else:
        # Grounded fallback: attach [1] if answer has content and retrieved citations exist
        used_citations = list(citations[: min(2, len(citations))])
    return sanitized, used_citations, invalid_ids


def format_sources_markdown(citations: Sequence[Citation]) -> str:
    """Render clean Markdown source citations without exposing internal vector IDs."""
    if not citations:
        return ""
    lines = ["**Sources:**"]
    for c in citations:
        page_label = f"page {c.page_start}" if c.page_start == c.page_end else f"pages {c.page_start}-{c.page_end}"
        year_label = f"Admission Year {c.admission_year}" if c.admission_year else "Year unspecified"
        status_note = c.verification_status
        if c.active_status != "active" or c.verification_status in {"ARCHIVED", "EXPIRED"}:
            status_note = f"{c.verification_status} / Historical"
        title_part = f"[{c.document_title}]({c.source_url})" if c.source_url else c.document_title
        lines.append(
            f"[{c.citation_id}] {title_part} ({c.publisher}, {year_label}, {page_label}, "
            f"Section: {c.section_title}) — `{status_note}`"
        )
    return "\n".join(lines)
