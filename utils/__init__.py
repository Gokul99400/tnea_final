"""Shared low-level utilities for PDF parsing, OCR, text cleaning, and validation."""

from utils.helpers import file_fingerprint, is_any, is_dna_value, short_name, to_finite_float, verified_or_dna
from utils.ocr_utils import (
    ocr_installation_message,
    ocr_page_image,
    preprocess_image_for_ocr,
    reconstruct_ocr_lines,
    resolve_tesseract_cmd,
    run_tesseract_on_image,
)
from utils.pdf_utils import extract_pdf_page_text, is_meaningful_text, open_pdf_bytes, validate_pdf_bytes
from utils.text_cleaner import collapse_whitespace, normalize_casefold
from utils.validators import validate_subject_mark, validate_tnea_marks

__all__ = [
    "collapse_whitespace",
    "extract_pdf_page_text",
    "file_fingerprint",
    "is_any",
    "is_dna_value",
    "is_meaningful_text",
    "normalize_casefold",
    "ocr_installation_message",
    "ocr_page_image",
    "open_pdf_bytes",
    "preprocess_image_for_ocr",
    "reconstruct_ocr_lines",
    "resolve_tesseract_cmd",
    "run_tesseract_on_image",
    "short_name",
    "to_finite_float",
    "validate_pdf_bytes",
    "validate_subject_mark",
    "validate_tnea_marks",
    "verified_or_dna",
]
