"""Reusable PDF validation and PyMuPDF page-text extraction utilities."""

from __future__ import annotations

import re
from typing import Dict, List

import pymupdf

from config.constants import MAX_PDF_BYTES, MAX_PDF_PAGES


def validate_pdf_bytes(
    pdf_bytes: bytes,
    max_pdf_bytes: int = MAX_PDF_BYTES,
    error_cls: type[Exception] = ValueError,
) -> None:
    """Validate uploaded PDF size and header signature."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes:
        raise error_cls("The uploaded PDF is empty.")
    if len(pdf_bytes) > max_pdf_bytes:
        limit_mb = max_pdf_bytes // (1024 * 1024)
        raise error_cls(f"The PDF exceeds the {limit_mb} MB upload limit.")
    if b"%PDF-" not in pdf_bytes[:1024]:
        raise error_cls("The uploaded file does not have a valid PDF signature.")


def open_pdf_bytes(
    pdf_bytes: bytes,
    max_pdf_bytes: int = MAX_PDF_BYTES,
    max_pdf_pages: int = MAX_PDF_PAGES,
    error_cls: type[Exception] = ValueError,
):
    """Open an unlocked PDF byte stream safely with page/size guards."""
    validate_pdf_bytes(pdf_bytes, max_pdf_bytes=max_pdf_bytes, error_cls=error_cls)
    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise error_cls("The PDF is corrupted or unsupported and could not be opened.") from exc
    if document.needs_pass:
        document.close()
        raise error_cls("This PDF is password-protected. Upload an unlocked copy.")
    if not document.page_count:
        document.close()
        raise error_cls("The PDF contains no pages.")
    if document.page_count > max_pdf_pages:
        document.close()
        raise error_cls(f"The PDF exceeds the {max_pdf_pages}-page processing limit.")
    return document


def is_meaningful_text(text: str) -> bool:
    """Return True when extracted text contains sufficient readable words."""
    readable = re.sub(r"\W", "", text, flags=re.UNICODE)
    words = re.findall(r"\b[\w]{2,}\b", text, flags=re.UNICODE)
    return len(readable) >= 24 and len(words) >= 4


def extract_pdf_page_text(
    pdf_bytes: bytes,
    max_pdf_bytes: int = MAX_PDF_BYTES,
    max_pdf_pages: int = MAX_PDF_PAGES,
    error_cls: type[Exception] = ValueError,
) -> List[Dict[str, object]]:
    """Extract embedded text and scanned-image coverage per one-based page."""
    document = open_pdf_bytes(
        pdf_bytes,
        max_pdf_bytes=max_pdf_bytes,
        max_pdf_pages=max_pdf_pages,
        error_cls=error_cls,
    )
    try:
        pages: List[Dict[str, object]] = []
        for page_number, page in enumerate(document, start=1):
            page_area = max(page.rect.width * page.rect.height, 1)
            image_coverage = max(
                (
                    (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]) / page_area
                    for image in page.get_image_info()
                    if (bbox := image.get("bbox")) and len(bbox) == 4
                ),
                default=0,
            )
            pages.append({
                "page": page_number,
                "text": page.get_text(),
                "has_scanned_image": image_coverage >= 0.25,
            })
        return pages
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise error_cls("The PDF is corrupted or unsupported and its pages could not be read.") from exc
    finally:
        document.close()
