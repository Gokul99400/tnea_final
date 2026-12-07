"""Multi-format document parsing for the Saathi TNEA RAG ingestion pipeline.

Supports PDF (via PyMuPDF), TXT, Markdown, DOCX, and HTML.
Detects scanned/low-text PDFs and marks them as OCR_REQUIRED instead of
silently indexing empty or garbled content.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
import re
from typing import Dict, List, Optional

import pymupdf


MIN_PAGE_MEANINGFUL_CHARS = 35
MIN_TOTAL_MEANINGFUL_CHARS = 80
LOW_TEXT_PAGE_RATIO_THRESHOLD = 0.65
MAX_PDF_PAGES = 150

VERIFICATION_STATUSES = {
    "OFFICIALLY_VERIFIED",
    "PARTIALLY_VERIFIED",
    "UNVERIFIED",
    "ARCHIVED",
    "EXPIRED",
    "REJECTED",
}

BLOCKED_STRUCTURED_FILENAMES = {
    "data.txt",
    "data_cleaned.txt",
    "data_original_backup.txt",
    "data_normalized.csv",
    "college_master.csv",
    "college_info.json",
    "college_branch_mapping.csv",
    "cutoff_data_quality_report.csv",
}


class DocumentParseError(RuntimeError):
    """Raised when a document cannot be safely parsed."""


@dataclass
class ExtractedPage:
    """Single extracted logical page with preserved headings, tables, and text."""

    page_number: int
    text: str
    headings: List[str] = field(default_factory=list)
    tables: List[str] = field(default_factory=list)
    meaningful_chars: int = 0
    is_low_text: bool = False
    has_scanned_image: bool = False


@dataclass
class ParsedDocument:
    """Result of parsing a source document."""

    file_path: Path
    file_format: str
    title: str
    pages: List[ExtractedPage]
    status: str  # "PARSED" | "OCR_REQUIRED" | "FAILED"
    error_message: Optional[str] = None
    ocr_required_pages: List[int] = field(default_factory=list)
    metadata: Dict[str, str] = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text.strip())


class _SimpleHTMLTextExtractor(HTMLParser):
    """Lightweight HTML parser preserving headings, lists, and table rows."""

    def __init__(self) -> None:
        super().__init__()
        self._chunks: List[str] = []
        self._skip_depth = 0
        self._in_tag: Optional[str] = None
        self._row_cells: List[str] = []
        self._in_cell = False
        self._cell_buf: List[str] = []
        self.title: str = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"}:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if t == "title":
            self._in_title = True
        elif t in {"h1", "h2", "h3", "h4"}:
            level = "#" * int(t[1])
            self._chunks.append(f"\n{level} ")
            self._in_tag = t
        elif t in {"p", "div", "section", "br"}:
            self._chunks.append("\n")
        elif t == "li":
            self._chunks.append("\n- ")
        elif t == "tr":
            self._row_cells = []
        elif t in {"td", "th"}:
            self._in_cell = True
            self._cell_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if t == "title":
            self._in_title = False
        elif t in {"h1", "h2", "h3", "h4"}:
            self._chunks.append("\n")
            self._in_tag = None
        elif t in {"p", "li"}:
            self._chunks.append("\n")
        elif t in {"td", "th"} and self._in_cell:
            cell_txt = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()
            self._row_cells.append(cell_txt)
            self._in_cell = False
            self._cell_buf = []
        elif t == "tr" and self._row_cells:
            self._chunks.append("\n| " + " | ".join(self._row_cells) + " |\n")
            self._row_cells = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title += data.strip()
        if self._in_cell:
            self._cell_buf.append(data)
        else:
            self._chunks.append(data)

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        raw = re.sub(r"[ \t]+", " ", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def _meaningful_char_count(text: str) -> int:
    # Count ASCII/alphanumeric readable words so custom-font gibberish isn't overcounted
    clean = re.sub(r"[^A-Za-z0-9\u0B80-\u0BFF]", "", text or "")
    return len(clean)


def _format_table_rows(rows: List[List[Optional[str]]]) -> str:
    """Convert extracted table cell matrix into clean Markdown table text."""
    cleaned_rows: List[List[str]] = []
    for row in rows:
        cells = [re.sub(r"\s+", " ", str(c or "")).strip() for c in row]
        if any(cells):
            cleaned_rows.append(cells)
    if not cleaned_rows:
        return ""
    max_cols = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (max_cols - len(r)) for r in cleaned_rows]
    lines = ["| " + " | ".join(padded[0]) + " |"]
    lines.append("| " + " | ".join("---" for _ in range(max_cols)) + " |")
    for row in padded[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _detect_headings_from_text(text: str) -> List[str]:
    """Identify likely section headings while preserving numbered policy headers."""
    headings: List[str] = []
    for raw_line in text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line or len(line) > 120:
            continue
        if re.match(r"^#{1,4}\s+.+", line):
            headings.append(re.sub(r"^#{1,4}\s+", "", line))
        elif re.match(r"^(?:\d+(?:\.\d+)*\.?\s+|ANNEXURE\s*[-–]?\s*[IVX0-9]+|CERTIFICATE\s+No\.\s*[IVX0-9]+)", line, re.I):
            if len(line) <= 95 and not line.endswith("."):
                headings.append(line)
        elif line.isupper() and len(line) >= 5 and re.search(r"[A-Z]{3,}", line):
            headings.append(line)
    return headings


def _clean_extracted_text(text: str) -> str:
    """Lightly normalize whitespace without removing legal terms, numbers, or labels."""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    # Remove isolated page-number-only first/last lines if purely digits? Keep page markers separate.
    lines = [re.sub(r"[ \t]+", " ", ln).rstrip() for ln in text.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _parse_pdf(path: Path, title_override: Optional[str] = None, ocr_enabled: bool = False) -> ParsedDocument:
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        return ParsedDocument(
            file_path=path,
            file_format="pdf",
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message=f"Could not open PDF safely: {exc}",
        )

    try:
        if doc.needs_pass:
            return ParsedDocument(
                file_path=path,
                file_format="pdf",
                title=title_override or path.stem,
                pages=[],
                status="FAILED",
                error_message="PDF is password-protected.",
            )
        if doc.page_count == 0:
            return ParsedDocument(
                file_path=path,
                file_format="pdf",
                title=title_override or path.stem,
                pages=[],
                status="FAILED",
                error_message="PDF contains zero pages.",
            )
        if doc.page_count > MAX_PDF_PAGES:
            return ParsedDocument(
                file_path=path,
                file_format="pdf",
                title=title_override or path.stem,
                pages=[],
                status="FAILED",
                error_message=f"PDF exceeds the {MAX_PDF_PAGES}-page processing limit.",
            )

        pdf_meta = doc.metadata or {}
        doc_title = (title_override or pdf_meta.get("title") or path.stem).strip()
        if doc_title.lower().startswith("microsoft word - "):
            doc_title = doc_title[len("microsoft word - "):].strip()

        extracted_pages: List[ExtractedPage] = []
        ocr_pages: List[int] = []

        for page_idx, page in enumerate(doc, start=1):
            raw_text = page.get_text("text") or ""
            cleaned_text = _clean_extracted_text(raw_text)

            # Detect structured tables via PyMuPDF
            tables_md: List[str] = []
            try:
                finder = page.find_tables()
                for tbl in getattr(finder, "tables", []) or []:
                    extracted_tbl = tbl.extract()
                    md_tbl = _format_table_rows(extracted_tbl)
                    if md_tbl:
                        tables_md.append(md_tbl)
            except Exception:
                pass

            # Append structured table blocks if not already cleanly represented
            page_text = cleaned_text
            if tables_md:
                table_section = "\n\n[Extracted Structured Table]\n" + "\n\n".join(tables_md)
                if table_section.strip() not in page_text:
                    page_text = (page_text + "\n\n" + table_section).strip()

            # Check image coverage to detect scanned pages
            page_area = max(page.rect.width * page.rect.height, 1.0)
            image_coverage = 0.0
            try:
                image_coverage = max(
                    (
                        ((bbox[2] - bbox[0]) * (bbox[3] - bbox[1])) / page_area
                        for img in page.get_image_info()
                        if (bbox := img.get("bbox")) and len(bbox) == 4
                    ),
                    default=0.0,
                )
            except Exception:
                image_coverage = 0.0

            meaningful = _meaningful_char_count(raw_text)
            has_scanned = image_coverage >= 0.25
            is_low = meaningful < MIN_PAGE_MEANINGFUL_CHARS
            if is_low and (has_scanned or meaningful < 15):
                ocr_pages.append(page_idx)

            headings = _detect_headings_from_text(cleaned_text)
            extracted_pages.append(
                ExtractedPage(
                    page_number=page_idx,
                    text=page_text,
                    headings=headings,
                    tables=tables_md,
                    meaningful_chars=meaningful,
                    is_low_text=is_low,
                    has_scanned_image=has_scanned,
                )
            )

        total_meaningful = sum(p.meaningful_chars for p in extracted_pages)
        low_ratio = len(ocr_pages) / max(len(extracted_pages), 1)
        if total_meaningful < MIN_TOTAL_MEANINGFUL_CHARS or low_ratio >= LOW_TEXT_PAGE_RATIO_THRESHOLD:
            msg = (
                f"Insufficient embedded text ({total_meaningful} meaningful chars across "
                f"{len(extracted_pages)} pages; {len(ocr_pages)} pages need OCR). "
                + ("OCR pipeline hook is enabled but external OCR engine is not configured." if ocr_enabled else "OCR is disabled (RAG_OCR_ENABLED=false).")
            )
            return ParsedDocument(
                file_path=path,
                file_format="pdf",
                title=doc_title,
                pages=extracted_pages,
                status="OCR_REQUIRED",
                error_message=msg,
                ocr_required_pages=ocr_pages,
                metadata={k: str(v or "") for k, v in pdf_meta.items()},
            )

        return ParsedDocument(
            file_path=path,
            file_format="pdf",
            title=doc_title,
            pages=extracted_pages,
            status="PARSED",
            ocr_required_pages=ocr_pages,
            metadata={k: str(v or "") for k, v in pdf_meta.items()},
        )
    except Exception as exc:
        return ParsedDocument(
            file_path=path,
            file_format="pdf",
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message=f"Error reading PDF pages: {exc}",
        )
    finally:
        doc.close()


def _parse_text_or_markdown(path: Path, fmt: str, title_override: Optional[str] = None) -> ParsedDocument:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raw = path.read_text(encoding="latin-1", errors="replace")
    cleaned = _clean_extracted_text(raw)
    if _meaningful_char_count(cleaned) < 20:
        return ParsedDocument(
            file_path=path,
            file_format=fmt,
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message="Text document has insufficient readable content.",
        )
    headings = _detect_headings_from_text(cleaned)
    title = title_override or (headings[0] if headings else path.stem)
    return ParsedDocument(
        file_path=path,
        file_format=fmt,
        title=title,
        pages=[
            ExtractedPage(
                page_number=1,
                text=cleaned,
                headings=headings,
                meaningful_chars=_meaningful_char_count(cleaned),
            )
        ],
        status="PARSED",
    )


def _parse_docx(path: Path, title_override: Optional[str] = None) -> ParsedDocument:
    try:
        import docx  # python-docx
    except ImportError as exc:
        return ParsedDocument(
            file_path=path,
            file_format="docx",
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message=f"python-docx not available: {exc}",
        )
    try:
        document = docx.Document(str(path))
        blocks: List[str] = []
        headings: List[str] = []
        for para in document.paragraphs:
            txt = para.text.strip()
            if not txt:
                continue
            style_name = (para.style.name if para.style else "") or ""
            if style_name.lower().startswith("heading"):
                headings.append(txt)
                blocks.append(f"\n## {txt}")
            else:
                blocks.append(txt)
        tables_md: List[str] = []
        for tbl in document.tables:
            rows = [[cell.text for cell in row.cells] for row in tbl.rows]
            md = _format_table_rows(rows)
            if md:
                tables_md.append(md)
                blocks.append("\n" + md)
        full = _clean_extracted_text("\n".join(blocks))
        if _meaningful_char_count(full) < 20:
            return ParsedDocument(
                file_path=path,
                file_format="docx",
                title=title_override or path.stem,
                pages=[],
                status="FAILED",
                error_message="DOCX file contains insufficient readable text.",
            )
        return ParsedDocument(
            file_path=path,
            file_format="docx",
            title=title_override or (headings[0] if headings else path.stem),
            pages=[
                ExtractedPage(
                    page_number=1,
                    text=full,
                    headings=headings,
                    tables=tables_md,
                    meaningful_chars=_meaningful_char_count(full),
                )
            ],
            status="PARSED",
        )
    except Exception as exc:
        return ParsedDocument(
            file_path=path,
            file_format="docx",
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message=f"Failed to parse DOCX: {exc}",
        )


def _parse_html(path: Path, title_override: Optional[str] = None) -> ParsedDocument:
    try:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        extractor = _SimpleHTMLTextExtractor()
        extractor.feed(raw)
        cleaned = _clean_extracted_text(extractor.get_text())
        if _meaningful_char_count(cleaned) < 20:
            return ParsedDocument(
                file_path=path,
                file_format="html",
                title=title_override or path.stem,
                pages=[],
                status="FAILED",
                error_message="HTML document contains insufficient readable text.",
            )
        headings = _detect_headings_from_text(cleaned)
        title = title_override or extractor.title or (headings[0] if headings else path.stem)
        return ParsedDocument(
            file_path=path,
            file_format="html",
            title=title,
            pages=[
                ExtractedPage(
                    page_number=1,
                    text=cleaned,
                    headings=headings,
                    meaningful_chars=_meaningful_char_count(cleaned),
                )
            ],
            status="PARSED",
        )
    except Exception as exc:
        return ParsedDocument(
            file_path=path,
            file_format="html",
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message=f"Failed to parse HTML: {exc}",
        )


def parse_document(
    file_path: Path,
    title_override: Optional[str] = None,
    ocr_enabled: bool = False,
) -> ParsedDocument:
    """Parse PDF, TXT, Markdown, DOCX, or HTML safely while guarding structured datasets."""
    path = Path(file_path)
    if path.name.lower() in BLOCKED_STRUCTURED_FILENAMES:
        return ParsedDocument(
            file_path=path,
            file_format=path.suffix.lstrip(".").lower(),
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message=f"Blocked structured dataset '{path.name}' from RAG ingestion.",
        )
    if not path.exists():
        return ParsedDocument(
            file_path=path,
            file_format=path.suffix.lstrip(".").lower(),
            title=title_override or path.stem,
            pages=[],
            status="FAILED",
            error_message=f"File does not exist: {path}",
        )

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(path, title_override=title_override, ocr_enabled=ocr_enabled)
    if suffix == ".txt":
        return _parse_text_or_markdown(path, "txt", title_override=title_override)
    if suffix in {".md", ".markdown"}:
        return _parse_text_or_markdown(path, "markdown", title_override=title_override)
    if suffix == ".docx":
        return _parse_docx(path, title_override=title_override)
    if suffix in {".html", ".htm"}:
        return _parse_html(path, title_override=title_override)

    return ParsedDocument(
        file_path=path,
        file_format=suffix.lstrip("."),
        title=title_override or path.stem,
        pages=[],
        status="FAILED",
        error_message=f"Unsupported file format: {suffix}",
    )
