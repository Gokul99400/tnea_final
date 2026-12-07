"""Section-aware, page-preserving chunking for Saathi TNEA RAG."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from typing import Dict, List, Optional, Sequence, Tuple

from rag.document_parser import ExtractedPage, ParsedDocument


@dataclass
class DocumentChunk:
    """A single indexed chunk with both original text and embedding-ready text."""

    chunk_id: str
    document_id: str
    document_title: str
    source_url: str
    publisher: str
    document_type: str
    admission_year: int
    publication_date: str
    effective_from: str
    effective_to: str
    verification_status: str
    active_status: str
    page_start: int
    page_end: int
    section_title: str
    chunk_index: int
    token_count: int
    original_text: str
    embedding_text: str

    def to_metadata(self) -> Dict[str, object]:
        """Return Chroma-safe metadata dictionary (primitives only)."""
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "document_title": self.document_title,
            "source_url": self.source_url,
            "publisher": self.publisher,
            "document_type": self.document_type,
            "admission_year": int(self.admission_year) if self.admission_year is not None else 0,
            "publication_date": self.publication_date or "Unavailable",
            "effective_from": self.effective_from or "Unavailable",
            "effective_to": self.effective_to or "Unavailable",
            "verification_status": self.verification_status,
            "active_status": self.active_status,
            "page_start": int(self.page_start),
            "page_end": int(self.page_end),
            "section_title": self.section_title or "General",
            "chunk_index": int(self.chunk_index),
            "token_count": int(self.token_count),
        }


def estimate_tokens(text: str) -> int:
    """Conservative subword-aligned token estimator (~1.35 tokens per whitespace word)."""
    if not text:
        return 0
    words = re.findall(r"\S+", text)
    # Count punctuation/symbols that split into extra subword tokens in SentencePiece
    punct = len(re.findall(r"[,.;:()\[\]/%|-]", text))
    return int(len(words) * 1.28 + punct * 0.35)


def _is_heading_line(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 110:
        return False
    if re.match(r"^#{1,4}\s+\S+", s):
        return True
    if re.match(r"^(?:ANNEXURE\s*[-–]?\s*[IVX0-9]+|CERTIFICATE\s+No\.\s*[IVX0-9]+)\b", s, re.I):
        return True
    if re.match(r"^\d+(?:\.\d+){0,2}\.?\s+[A-Z][A-Za-z0-9 &,/().\-]{2,80}$", s) and not s.endswith("."):
        return True
    if s.isupper() and len(s) >= 6 and re.search(r"[A-Z]{3,}", s) and not re.search(r"\d{4,}", s):
        return True
    return False


def _is_list_item(line: str) -> bool:
    return bool(
        re.match(
            r"^\s*(?:[-*•]|\d+[.)]|\([a-zA-Z0-9]+\)|[ivxIVX]+[.)])\s+",
            line,
        )
    )


def _is_table_line(line: str) -> bool:
    s = line.strip()
    return s.startswith("|") and s.endswith("|")


def _split_into_units(page_text: str, current_section: str) -> List[Tuple[str, str, str]]:
    """Split page text into semantic units: (unit_type, section_title, unit_text).

    unit_type is one of 'heading', 'table', 'list', 'paragraph'.
    """
    lines = page_text.splitlines()
    units: List[Tuple[str, str, str]] = []
    section = current_section
    buf: List[str] = []
    mode: Optional[str] = None

    def flush() -> None:
        nonlocal buf, mode
        if buf:
            text = "\n".join(buf).strip()
            if text:
                units.append((mode or "paragraph", section, text))
        buf = []
        mode = None

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            flush()
            continue

        if stripped == "[Extracted Structured Table]":
            flush()
            continue

        if _is_heading_line(stripped):
            flush()
            clean_heading = re.sub(r"^#{1,4}\s+", "", stripped)
            section = clean_heading
            units.append(("heading", section, clean_heading))
            continue

        if _is_table_line(stripped):
            if mode != "table":
                flush()
                mode = "table"
            buf.append(stripped)
            continue

        if _is_list_item(stripped):
            if mode not in {"list"}:
                flush()
                mode = "list"
            buf.append(stripped)
            continue

        if mode == "table":
            flush()
        elif mode == "list":
            # Continuation line of a list item if indented or lowercase start
            if not re.match(r"^[A-Z0-9]", stripped):
                buf.append(stripped)
                continue
            flush()

        mode = "paragraph"
        buf.append(stripped)

    flush()
    return units


def _split_oversized_unit(
    unit_type: str,
    text: str,
    max_tokens: int,
    overlap_tokens: int,
) -> List[str]:
    """Split an oversized table, list, or paragraph safely within max_tokens."""
    if estimate_tokens(text) <= max_tokens:
        return [text]

    if unit_type == "table":
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) >= 3 and _is_table_line(lines[0]):
            header = lines[:2] if "---" in lines[1] else [lines[0]]
            body = lines[len(header):]
            parts: List[str] = []
            cur = list(header)
            for row in body:
                candidate = "\n".join(cur + [row])
                if estimate_tokens(candidate) > max_tokens and len(cur) > len(header):
                    parts.append("\n".join(cur))
                    cur = list(header) + [row]
                else:
                    cur.append(row)
            if len(cur) > len(header):
                parts.append("\n".join(cur))
            if parts:
                return parts

    if unit_type == "list":
        lines = text.splitlines()
        parts = []
        cur_lines: List[str] = []
        for ln in lines:
            candidate = "\n".join(cur_lines + [ln])
            if estimate_tokens(candidate) > max_tokens and cur_lines:
                parts.append("\n".join(cur_lines))
                cur_lines = [ln]
            else:
                cur_lines.append(ln)
        if cur_lines:
            parts.append("\n".join(cur_lines))
        # Ensure none still exceed max_tokens
        final_parts: List[str] = []
        for p in parts:
            if estimate_tokens(p) <= max_tokens:
                final_parts.append(p)
            else:
                final_parts.extend(_split_by_sentences(p, max_tokens, overlap_tokens))
        return final_parts

    return _split_by_sentences(text, max_tokens, overlap_tokens)


def _split_by_sentences(text: str, max_tokens: int, overlap_tokens: int) -> List[str]:
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\[])", text)
    if len(sentences) <= 1:
        # Word-window split as last resort
        words = text.split()
        step_words = max(40, int(max_tokens / 1.35))
        ov_words = max(10, int(overlap_tokens / 1.35))
        if ov_words >= step_words:
            ov_words = step_words // 4
        out = []
        idx = 0
        while idx < len(words):
            chunk = " ".join(words[idx: idx + step_words])
            out.append(chunk)
            if idx + step_words >= len(words):
                break
            idx += max(1, step_words - ov_words)
        return out

    chunks: List[str] = []
    cur: List[str] = []
    for sent in sentences:
        if estimate_tokens(sent) > max_tokens:
            if cur:
                chunks.append(" ".join(cur))
                cur = []
            chunks.extend(_split_by_sentences(sent, max_tokens, overlap_tokens) if sent != text else [sent[: max_tokens * 3]])
            continue
        candidate = " ".join(cur + [sent])
        if estimate_tokens(candidate) > max_tokens and cur:
            chunks.append(" ".join(cur))
            # Retain trailing sentence(s) up to overlap_tokens
            ov: List[str] = []
            for prev_s in reversed(cur):
                if estimate_tokens(" ".join([prev_s] + ov)) <= overlap_tokens:
                    ov.insert(0, prev_s)
                else:
                    break
            cur = ov + [sent]
        else:
            cur.append(sent)
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def _build_stable_chunk_id(
    document_id: str,
    page_start: int,
    chunk_index: int,
    original_text: str,
) -> str:
    digest = hashlib.sha256(
        f"{document_id}|{page_start}|{chunk_index}|{original_text}".encode("utf-8")
    ).hexdigest()[:12]
    return f"{document_id}::p{page_start}::c{chunk_index:04d}::{digest}"


def chunk_document(
    parsed_doc: ParsedDocument,
    metadata: Dict[str, object],
    chunk_size: int = 400,
    chunk_overlap: int = 60,
    max_model_tokens: int = 480,
    use_e5_prefix: bool = True,
) -> List[DocumentChunk]:
    """Create section-aware, page-preserving chunks for a parsed document."""
    if parsed_doc.status != "PARSED" or not parsed_doc.pages:
        return []

    document_id = str(metadata["document_id"])
    document_title = str(metadata.get("document_title") or parsed_doc.title)
    source_url = str(metadata.get("source_url") or "")
    publisher = str(metadata.get("issuing_organization") or metadata.get("publisher") or "Unavailable")
    document_type = str(metadata.get("document_type") or "official_document")
    admission_year = int(metadata.get("admission_year") or 0)
    publication_date = str(metadata.get("publication_date") or "Unavailable")
    effective_from = str(metadata.get("effective_date") or metadata.get("effective_from") or "Unavailable")
    effective_to = str(metadata.get("expiry_date") or metadata.get("effective_to") or "Unavailable")
    verification_status = str(metadata.get("verification_status") or "UNVERIFIED")
    active_status = str(metadata.get("active_status") or "active")

    header_reserve = estimate_tokens(f"[{document_title} | {admission_year} | Section: XXXXX]") + 8
    effective_target = max(120, min(chunk_size, max_model_tokens - header_reserve))
    effective_max = max(effective_target, max_model_tokens - header_reserve)

    # Flatten page units across the document while remembering each unit's page_number
    all_units: List[Tuple[int, str, str, str]] = []
    current_section = "Overview"
    for page in parsed_doc.pages:
        if not page.text.strip():
            continue
        page_units = _split_into_units(page.text, current_section)
        for u_type, u_section, u_text in page_units:
            current_section = u_section
            for split_txt in _split_oversized_unit(u_type, u_text, effective_max, chunk_overlap):
                all_units.append((page.page_number, u_type, u_section, split_txt))

    chunks: List[DocumentChunk] = []
    buf_units: List[Tuple[int, str, str, str]] = []

    def emit_buffer() -> None:
        if not buf_units:
            return
        # If buffer only has a single bare heading with nothing else, skip emitting empty heading
        if all(u[1] == "heading" for u in buf_units) and len(buf_units) == 1:
            return
        p_start = buf_units[0][0]
        p_end = buf_units[-1][0]
        # Prefer first non-trivial section title in buffer
        sec_title = next((u[2] for u in buf_units if u[2]), "General")
        body_parts: List[str] = []
        for _, u_type, _, u_txt in buf_units:
            if u_type == "heading":
                body_parts.append(f"## {u_txt}")
            else:
                body_parts.append(u_txt)
        original_text = "\n\n".join(body_parts).strip()
        if not original_text:
            return

        prefix_header = f"{document_title} (TNEA {admission_year}, Section: {sec_title}, p.{p_start})\n"
        emb_body = prefix_header + original_text
        emb_text = f"passage: {emb_body}" if use_e5_prefix else emb_body

        c_idx = len(chunks)
        chunk_id = _build_stable_chunk_id(document_id, p_start, c_idx, original_text)
        chunks.append(
            DocumentChunk(
                chunk_id=chunk_id,
                document_id=document_id,
                document_title=document_title,
                source_url=source_url,
                publisher=publisher,
                document_type=document_type,
                admission_year=admission_year,
                publication_date=publication_date,
                effective_from=effective_from,
                effective_to=effective_to,
                verification_status=verification_status,
                active_status=active_status,
                page_start=p_start,
                page_end=p_end,
                section_title=sec_title,
                chunk_index=c_idx,
                token_count=estimate_tokens(original_text),
                original_text=original_text,
                embedding_text=emb_text,
            )
        )

    for unit in all_units:
        pg, u_type, u_sec, u_txt = unit
        # Start a new chunk cleanly on major top-level headings if buffer already has content
        if u_type == "heading" and buf_units:
            buf_tokens = estimate_tokens("\n\n".join(u[3] for u in buf_units))
            if buf_tokens >= max(80, effective_target // 3):
                emit_buffer()
                buf_units = [unit]
                continue

        candidate_text = "\n\n".join([u[3] for u in buf_units] + [u_txt])
        if estimate_tokens(candidate_text) > effective_target and buf_units:
            emit_buffer()
            # Carry overlap from tail of previous buffer (never carry a table wholesale as overlap)
            overlap_units: List[Tuple[int, str, str, str]] = []
            ov_tokens = 0
            for prev in reversed(buf_units):
                if prev[1] == "table":
                    break
                t_len = estimate_tokens(prev[3])
                if ov_tokens + t_len <= chunk_overlap:
                    overlap_units.insert(0, prev)
                    ov_tokens += t_len
                else:
                    break
            buf_units = overlap_units + [unit]
        else:
            buf_units.append(unit)

    emit_buffer()
    return chunks
