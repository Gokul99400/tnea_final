"""Local, deterministic PDF marksheet extraction for the TNEA counselling app."""

from __future__ import annotations

import os
import re
import shutil
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pymupdf
from PIL import Image

from config.constants import (
    LOW_OCR_CONFIDENCE,
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    OCR_DPI,
    VERY_LOW_OCR_CONFIDENCE,
)
from utils.ocr_utils import (
    ocr_installation_message,
    ocr_page_image,
    preprocess_image_for_ocr,
    reconstruct_ocr_lines,
    resolve_tesseract_cmd,
    run_tesseract_on_image,
)
from utils.pdf_utils import (
    extract_pdf_page_text as _extract_pdf_page_text,
    is_meaningful_text as _is_meaningful_text_util,
    open_pdf_bytes as _open_pdf_bytes,
    validate_pdf_bytes as _validate_pdf_bytes_util,
)

try:
    import pytesseract
except ImportError:  # pragma: no cover - handled gracefully when dependency is missing
    pytesseract = None

SUBJECT_PATTERNS = {
    "mathematics": re.compile(
        r"(?<!\w)(?:mathematics(?:\s*[-–]?\s*(?:i|ii))?|maths?|core\s+mathematics)(?!\w)",
        re.I,
    ),
    "physics": re.compile(
        r"(?<!\w)(?:physics|phy\.?(?!\s*(?:ed|edu|education)\b))(?!\w)",
        re.I,
    ),
    "chemistry": re.compile(
        r"(?<!\w)(?:chemistry|chem\.?)(?!\w)",
        re.I,
    ),
}
SUBJECT_LABELS = {
    "mathematics": "Mathematics",
    "physics": "Physics",
    "chemistry": "Chemistry",
}


class PDFMarksheetsError(ValueError):
    """A safe, user-displayable marksheet processing error."""


class PDFMarksheetsService:
    """Extract subject marks from embedded text, using pytesseract OCR only as a fallback."""

    def __init__(self, max_pdf_bytes: int = MAX_PDF_BYTES, ocr_dpi: int = OCR_DPI):
        self.max_pdf_bytes = max_pdf_bytes
        self.ocr_dpi = ocr_dpi

    def _validate_pdf_bytes(self, pdf_bytes: bytes) -> None:
        _validate_pdf_bytes_util(pdf_bytes, max_pdf_bytes=self.max_pdf_bytes, error_cls=PDFMarksheetsError)

    def _open_pdf(self, pdf_bytes: bytes):
        return _open_pdf_bytes(
            pdf_bytes,
            max_pdf_bytes=self.max_pdf_bytes,
            max_pdf_pages=MAX_PDF_PAGES,
            error_cls=PDFMarksheetsError,
        )

    @staticmethod
    def _is_meaningful_text(text: str) -> bool:
        return _is_meaningful_text_util(text)

    def _resolve_tesseract_cmd(self) -> Optional[str]:
        """Locate the Tesseract executable without hardcoded platform-specific paths."""
        return resolve_tesseract_cmd()

    def is_ocr_available(self) -> bool:
        """Return True when pytesseract and the tesseract binary are both available."""
        return pytesseract is not None and self._resolve_tesseract_cmd() is not None

    def extract_pdf_page_text(self, pdf_bytes: bytes) -> List[Dict[str, object]]:
        """Return native text per page, with one-based page numbers."""
        return _extract_pdf_page_text(
            pdf_bytes,
            max_pdf_bytes=self.max_pdf_bytes,
            max_pdf_pages=MAX_PDF_PAGES,
            error_cls=PDFMarksheetsError,
        )

    def extract_pdf_text(self, pdf_bytes: bytes) -> str:
        """Extract native text and retain page boundaries in the returned string."""
        pages = self.extract_pdf_page_text(pdf_bytes)
        return "\n\n".join(f"[Page {page['page']}]\n{page['text']}" for page in pages)

    def detect_scanned_pages(
        self,
        pdf_bytes: bytes,
        page_texts: Optional[Sequence[Dict[str, object]]] = None,
    ) -> List[int]:
        """Identify pages with insufficient embedded text for reliable reading."""
        texts = list(page_texts) if page_texts is not None else self.extract_pdf_page_text(pdf_bytes)
        scanned_pages = []
        for page in texts:
            text = str(page.get("text") or "")
            marks_valid, _ = self.validate_marks(self.extract_marks(text))
            if (
                not self._is_meaningful_text(text)
                or (page.get("has_scanned_image") and not marks_valid)
            ):
                scanned_pages.append(int(page["page"]))
        return scanned_pages

    @staticmethod
    def _ocr_installation_error() -> PDFMarksheetsError:
        return PDFMarksheetsError(ocr_installation_message())

    @staticmethod
    def _preprocess_image_for_ocr(image: Image.Image, enhance: bool = False) -> Image.Image:
        """Normalize grayscale, resolution, and contrast before running Tesseract."""
        return preprocess_image_for_ocr(image, enhance=enhance)

    @staticmethod
    def _reconstruct_ocr_lines(data: Dict[str, Sequence[object]]) -> Tuple[str, Optional[float]]:
        """Rebuild visual lines with column spacing and compute mean word confidence."""
        return reconstruct_ocr_lines(data)

    def _run_tesseract_on_image(
        self,
        image: Image.Image,
        page_number: int,
        config: str = "--psm 6",
    ) -> Tuple[str, Optional[float]]:
        """Execute pytesseract image_to_data and return (text, confidence_0_to_1)."""
        return run_tesseract_on_image(
            image,
            page_number=page_number,
            config=config,
            error_cls=PDFMarksheetsError,
            ocr_module=pytesseract,
        )

    def _ocr_page_image(
        self,
        image: Image.Image,
        page_number: int,
    ) -> Tuple[str, Optional[float]]:
        """Run pytesseract on a rendered PDF page with adaptive enhancement for blurry scans."""
        return ocr_page_image(
            image,
            page_number=page_number,
            subject_counter=lambda txt: sum(1 for v in self.identify_subjects(txt).values() if v),
            run_ocr_fn=lambda img, pg, cfg: self._run_tesseract_on_image(img, page_number=pg, config=cfg),
            preprocess_fn=self._preprocess_image_for_ocr,
        )

    def extract_with_ocr(
        self,
        pdf_bytes: bytes,
        pages: Optional[Iterable[int]] = None,
    ) -> List[Dict[str, object]]:
        """Render selected one-based pages via PyMuPDF and OCR them with pytesseract."""
        self._validate_pdf_bytes(pdf_bytes)
        if pytesseract is None:
            raise self._ocr_installation_error()
        tesseract_cmd = self._resolve_tesseract_cmd()
        if not tesseract_cmd:
            raise self._ocr_installation_error()
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd

        document = self._open_pdf(pdf_bytes)
        try:
            selected = set(pages) if pages is not None else set(range(1, document.page_count + 1))
            output: List[Dict[str, object]] = []
            for page_number, page in enumerate(document, start=1):
                if page_number not in selected:
                    continue
                try:
                    pixmap = page.get_pixmap(dpi=self.ocr_dpi, alpha=False)
                    image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
                except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
                    raise PDFMarksheetsError(
                        f"Could not render PDF page {page_number} for OCR."
                    ) from exc
                text, ocr_confidence = self._ocr_page_image(image, page_number=page_number)
                output.append({
                    "page": page_number,
                    "text": text,
                    "ocr_confidence": ocr_confidence,
                })
            return output
        finally:
            document.close()

    @staticmethod
    def identify_board(text: str) -> str:
        lower = text.lower()
        if re.search(
            r"tamil\s+nadu.{0,30}(?:state\s+board|higher\s+secondary|hsc)|"
            r"(?:state\s+board|tn\s+board|tnhsc|tn\s+hsc)",
            lower,
        ):
            return "Tamil Nadu State Board"
        if re.search(r"\bcbse\b|central\s+board\s+of\s+secondary\s+education", lower):
            return "CBSE"
        if re.search(r"\bicse\b|\bisc\b|council\s+for\s+the\s+indian\s+school", lower):
            return "ICSE"
        if re.search(
            r"\b(?:board\s+of\s+(?:intermediate|secondary|higher\s+secondary)\s+education|"
            r"board\s+of\s+school\s+education|national\s+institute\s+of\s+open\s+schooling|"
            r"recognized\s+board)\b",
            lower,
        ):
            return "Other recognized board"
        return "Unknown"

    @staticmethod
    def identify_stream(text: str) -> str:
        return "Vocational" if re.search(r"\bvocational\b|\btrade\s+theory\b", text, re.I) else "Academic"

    @staticmethod
    def identify_subjects(text: str) -> Dict[str, bool]:
        return {
            subject: bool(pattern.search(text))
            for subject, pattern in SUBJECT_PATTERNS.items()
        }

    @staticmethod
    def extract_student_name(text: str) -> Optional[str]:
        """Extract candidate/student name if clearly labeled in the marksheet."""
        match = re.search(
            r"(?im)^[^\S\r\n]*(?:name\s+of\s+(?:the\s+)?(?:candidate|student)|"
            r"(?:candidate|student)(?:'s)?\s+name|name)\s*[:=\-]\s*"
            r"([A-Za-z][A-Za-z.\s']{1,60}?)"
            r"(?=\s{3,}|\s+(?:register|reg\.?|roll|dob|date|father|mother|school|board|stream)\b|$)",
            text,
        )
        if not match:
            return None
        candidate = re.sub(r"\s+", " ", match.group(1)).strip(" .:-")
        if len(candidate) < 2:
            return None
        if re.fullmatch(r"(?:of|the|candidate|student|board|subject|examination)", candidate, re.I):
            return None
        return candidate

    @staticmethod
    def extract_registration_number(text: str) -> Optional[str]:
        """Extract registration / roll number if clearly labeled in the marksheet."""
        match = re.search(
            r"(?i)\b(?:permanent\s+register\s+(?:no\.?|number)|"
            r"register(?:ation)?\s*(?:no\.?|number)|reg\.?\s*(?:no\.?|number)|"
            r"roll\s*(?:no\.?|number))\s*[:=\-]?\s*([A-Z0-9][A-Z0-9\-/]{3,24})\b",
            text,
        )
        if not match:
            return None
        value = match.group(1).strip()
        if not any(ch.isdigit() for ch in value):
            return None
        return value

    @staticmethod
    def _subject_occurrences(lines: Sequence[str]) -> List[Tuple[int, str]]:
        occurrences = []
        for index, line in enumerate(lines):
            for subject, pattern in SUBJECT_PATTERNS.items():
                if pattern.search(line):
                    occurrences.append((index, subject))
        return sorted(occurrences)

    @staticmethod
    def _extract_table_mark(
        header_lines: Sequence[str],
        row: str,
        subject: Optional[str] = None,
    ) -> Tuple[Optional[Tuple[float, float]], Optional[float]]:
        """Extract (obtained, maximum) from a tabular row using header context.

        Returns ((obtained, maximum), invalid_value) where invalid_value is set when
        an explicit obtained column value is out of range for the declared maximum.
        """
        obtained_pattern = re.compile(
            r"\b(?:marks?\s*(?:obtained|secured|scored)|"
            r"(?:obtained|secured|scored)\s*marks?|total\s*marks?|subject\s*total|\btotal\b)\b",
            re.I,
        )
        maximum_pattern = re.compile(r"\b(?:maximum|max\.?)\s*(?:marks?)?\b", re.I)
        component_header_pattern = re.compile(r"\b(?:theory|practical|prac|internal)\b", re.I)

        header = next(
            (
                line for line in reversed(header_lines)
                if re.search(r"\bsubject\b", line, re.I)
                and obtained_pattern.search(line)
                and (maximum_pattern.search(line) or component_header_pattern.search(line) or re.search(r"\bmarks?\s*(?:obtained|secured|scored)|(?:obtained|secured|scored)\s*marks?", line, re.I))
            ),
            None,
        )
        if header is None:
            return None, None

        splitter = re.compile(r"\t+|\s{2,}|\s*\|\s*")
        header_cells = [cell.strip() for cell in splitter.split(header.strip()) if cell.strip()]
        row_cells = [cell.strip() for cell in splitter.split(row.strip()) if cell.strip()]
        obtained_index = next(
            (index for index, cell in enumerate(header_cells) if obtained_pattern.search(cell) and not re.search(r"\bin\s+words\b", cell, re.I)),
            None,
        )
        maximum_index = next(
            (index for index, cell in enumerate(header_cells) if maximum_pattern.search(cell)),
            None,
        )
        if obtained_index is None:
            return None, None

        if obtained_index < len(row_cells):
            obtained_values = re.findall(r"-?\d{1,3}(?:\.\d+)?", row_cells[obtained_index])
            if obtained_values:
                obtained = float(obtained_values[-1])
                maximum = 100.0
                if maximum_index is not None and maximum_index < len(row_cells):
                    maximum_values = re.findall(r"\b\d{1,3}(?:\.\d+)?\b", row_cells[maximum_index])
                    if maximum_values:
                        maximum = float(maximum_values[-1])
                if 0 <= obtained <= maximum <= 100:
                    return (obtained, maximum), None
                if obtained < 0 or obtained > maximum:
                    return None, obtained

        # Fallback when OCR collapses column gaps in a known table row:
        # examine only numbers appearing AFTER the subject name on the row.
        row_tail = row
        if subject and subject in SUBJECT_PATTERNS:
            subj_match = SUBJECT_PATTERNS[subject].search(row)
            if subj_match:
                row_tail = row[subj_match.end():]

        raw_numbers = [
            float(value)
            for value in re.findall(r"(?<![A-Za-z])-?\d{1,3}(?:\.\d+)?(?![A-Za-z])", row_tail)
        ]
        # Component sum verification (e.g. Theory + Practical [+ Internal] == Total)
        nums_le_100 = [n for n in raw_numbers if 0 <= n <= 100]
        if len(nums_le_100) >= 3:
            if abs(sum(nums_le_100[:-1]) - nums_le_100[-1]) < 1e-6:
                return (nums_le_100[-1], 100.0), None
            if nums_le_100[0] == 100 and len(nums_le_100) >= 4 and abs(sum(nums_le_100[1:-1]) - nums_le_100[-1]) < 1e-6:
                return (nums_le_100[-1], 100.0), None

        if maximum_index is not None:
            numbers = [value for value in raw_numbers if 0 <= value <= 100]
            if len(numbers) >= 2:
                maximum_before_obtained = maximum_index < obtained_index
                maximum = numbers[0] if maximum_before_obtained else numbers[1]
                obtained = numbers[1] if maximum_before_obtained else numbers[0]
                if 0 <= obtained <= maximum <= 100:
                    return (obtained, maximum), None
        elif len(nums_le_100) == 1 and re.search(r"\bmarks?\s*(?:obtained|secured|scored)|(?:obtained|secured|scored)\s*marks?", header, re.I):
            return (nums_le_100[0], 100.0), None
        return None, None

    @staticmethod
    def _parse_subject_section(
        section: Sequence[str],
    ) -> Tuple[List[float], Optional[float], List[float]]:
        usable_lines = [
            line for line in section
            if not re.search(r"\b(?:internal|school\s+assessment|unit\s+test)\b", line, re.I)
        ]
        if not usable_lines:
            return [], None, []
        text = " ".join(usable_lines)

        maximum: Optional[float] = None
        maximum_match = re.search(
            r"\b(?:maximum|max\.?)\s*(?:marks?)?\s*[:=\-]?\s*(\d{1,3}(?:\.\d+)?)",
            text,
            re.I,
        )
        if maximum_match:
            maximum = float(maximum_match.group(1))

        values: List[float] = []
        invalid_values: List[float] = []

        explicit_obtained = re.findall(
            r"\b(?:marks?\s*obtained|obtained\s*marks?|total\s*marks?|subject\s*total|total)"
            r"\s*[:=\-]\s*(-?\d{1,3}(?:\.\d+)?)",
            text,
            re.I,
        )
        # Also match "Total 85" without punctuation when "Total" is explicit
        if not explicit_obtained:
            explicit_obtained = re.findall(
                r"\b(?:marks?\s*obtained|obtained\s*marks?|total\s*marks?|subject\s*total)"
                r"\s*[:=\-]?\s*(-?\d{1,3}(?:\.\d+)?)",
                text,
                re.I,
            )
        for raw_val in explicit_obtained:
            val = float(raw_val)
            if 0 <= val <= 100:
                values.append(val)
            else:
                invalid_values.append(val)

        components: Dict[str, List[float]] = {"theory": [], "practical": []}
        component_maxima: Dict[str, List[float]] = {"theory": [], "practical": []}
        ratios = re.finditer(
            r"(-?\d{1,3}(?:\.\d+)?)\s*/\s*(\d{1,3}(?:\.\d+)?)\b",
            text,
        )
        for ratio in ratios:
            obtained_value, total_value = float(ratio.group(1)), float(ratio.group(2))
            if 0 <= obtained_value <= total_value <= 100:
                context = text[max(0, ratio.start() - 24):ratio.start()]
                component_match = re.search(r"\b(theory|practical)\b[^,;]*$", context, re.I)
                if component_match:
                    component = component_match.group(1).lower()
                    components[component].append(obtained_value)
                    component_maxima[component].append(total_value)
                else:
                    values.append(obtained_value)
                    maximum = total_value
            elif total_value <= 100 and (obtained_value < 0 or obtained_value > total_value):
                invalid_values.append(obtained_value)

        for component in ("theory", "practical"):
            matches = re.findall(
                rf"\b{component}\b(?!\s+(?:maximum|max))\s*(?:marks?)?\s*[:=\-]?\s*(\d{{1,3}}(?:\.\d+)?)",
                text,
                re.I,
            )
            components[component].extend(float(value) for value in matches if float(value) <= 100)
        if components["theory"] and components["practical"]:
            component_totals = {
                round(theory + practical, 4)
                for theory in components["theory"]
                for practical in components["practical"]
                if theory + practical <= 100
            }
            values.extend(component_totals)
            maximum_totals = {
                round(theory + practical, 4)
                for theory in component_maxima["theory"]
                for practical in component_maxima["practical"]
                if theory + practical <= 100
            }
            if maximum is None and len(maximum_totals) == 1:
                maximum = next(iter(maximum_totals))

        # Check explicit "Subject: <invalid>" out-of-range marks
        explicit_subject_matches = re.findall(
            r"\b(?:mathematics(?:\s*[-–]?\s*(?:i|ii))?|maths?|physics|chemistry)\s*[:=]\s*(-?\d{1,4}(?:\.\d+)?)",
            text,
            re.I,
        )
        for raw_val in explicit_subject_matches:
            val = float(raw_val)
            max_bound = maximum if maximum is not None else 100.0
            if val < 0 or val > max_bound:
                invalid_values.append(val)

        if not values and not invalid_values:
            # Check for unambiguous component-summed row (e.g. "041 MATHEMATICS 75 20 95")
            first_line = usable_lines[0]
            subj_match = re.search(
                r"(?<!\w)(?:mathematics(?:\s*[-–]?\s*(?:i|ii))?|maths?|physics|phy\.?|chemistry|chem\.?)(?!\w)",
                first_line,
                re.I,
            )
            if subj_match:
                tail = first_line[subj_match.end():]
                row_nums = [
                    float(v)
                    for v in re.findall(r"\b\d{1,3}(?:\.\d+)?\b", tail)
                    if float(v) <= 100
                ]
                if len(row_nums) >= 3 and abs(sum(row_nums[:-1]) - row_nums[-1]) < 1e-6:
                    values.append(row_nums[-1])
                elif len(row_nums) >= 4 and row_nums[0] == 100 and abs(sum(row_nums[1:-1]) - row_nums[-1]) < 1e-6:
                    values.append(row_nums[-1])

        if not values and not invalid_values:
            # Do not mistake register/subject codes for marks or guess between columns.
            stripped = re.sub(
                r"\b(?:register|registration|subject)\s*(?:no\.?|number|code)\s*[:=\-]?\s*\d+\b",
                " ",
                text,
                flags=re.I,
            )
            if maximum_match:
                start, end = maximum_match.span(1)
                stripped = stripped[:start] + " " + stripped[end:]
            numbers = [
                float(value)
                for value in re.findall(r"\b\d{1,3}(?:\.\d+)?\b", stripped)
                if float(value) <= 100
            ]
            explicit_subject_mark = bool(
                re.search(
                    r"\b(?:mathematics(?:\s*[-–]?\s*(?:i|ii))?|maths?|physics|chemistry)\s*[:=]\s*\d",
                    text,
                    re.I,
                )
            )
            if len(numbers) == 1 and (numbers[0] != 100 or explicit_subject_mark):
                values.append(numbers[0])

        unique_values = sorted(set(round(value, 4) for value in values))
        unique_invalid = sorted(set(round(value, 4) for value in invalid_values))
        return unique_values, maximum, unique_invalid

    def extract_marks(
        self,
        text: str,
        page_texts: Optional[Sequence[Dict[str, object]]] = None,
    ) -> Dict[str, Dict[str, object]]:
        """Recognize PCM marks without selecting between ambiguous values."""
        if page_texts is None:
            page_texts = [{"page": 1, "text": text}]
        candidates: Dict[str, List[Tuple[float, Optional[float], int, float]]] = {
            subject: [] for subject in SUBJECT_PATTERNS
        }
        invalid_candidates: Dict[str, List[float]] = {
            subject: [] for subject in SUBJECT_PATTERNS
        }
        found_subjects = set()

        for page_data in page_texts:
            page_number = int(page_data.get("page") or 1)
            page_ocr_conf = page_data.get("ocr_confidence")
            if isinstance(page_ocr_conf, (int, float)):
                cand_conf = round(min(0.94, max(0.05, float(page_ocr_conf))), 2)
            else:
                cand_conf = 0.94

            lines = str(page_data.get("text") or "").splitlines()
            occurrences = self._subject_occurrences(lines)
            for position, (start, subject) in enumerate(occurrences):
                found_subjects.add(subject)
                next_subject = (
                    occurrences[position + 1][0]
                    if position + 1 < len(occurrences)
                    else min(len(lines), start + 4)
                )
                end = max(start + 1, next_subject)
                section = lines[start:end]
                table_mark, table_invalid = self._extract_table_mark(
                    lines[max(0, start - 5):start],
                    lines[start],
                    subject=subject,
                )
                if table_invalid is not None:
                    invalid_candidates[subject].append(table_invalid)
                    continue
                if table_mark:
                    values, maximum = [table_mark[0]], table_mark[1]
                else:
                    values, maximum, invalid_vals = self._parse_subject_section(section)
                    invalid_candidates[subject].extend(invalid_vals)
                for value in values:
                    candidates[subject].append((value, maximum, page_number, cand_conf))

        result: Dict[str, Dict[str, object]] = {}
        for subject in SUBJECT_PATTERNS:
            entries = candidates[subject]
            invalid_vals = sorted(set(invalid_candidates[subject]))
            values = sorted({entry[0] for entry in entries})
            explicit_maximums = {entry[1] for entry in entries if entry[1] is not None}
            maximum = next(iter(explicit_maximums)) if len(explicit_maximums) == 1 else 100
            if len(explicit_maximums) > 1:
                values = values + [float("nan")]
            conflicting = len(values) > 1 or any(value != value for value in values)
            obtained = values[0] if len(values) == 1 and not conflicting and not invalid_vals else None
            if obtained is not None:
                subject_conf: Optional[float] = min(entry[3] for entry in entries)
            elif subject in found_subjects:
                subject_conf = 0.25
            else:
                subject_conf = None
            result[subject] = {
                "obtained_marks": obtained,
                "maximum_marks": maximum,
                "page": entries[0][2] if entries and obtained is not None else None,
                "confidence": subject_conf,
                "conflicting_values": sorted({entry[0] for entry in entries}) if conflicting else [],
                "invalid_values": invalid_vals,
            }
        return result

    @staticmethod
    def validate_marks(subjects: Dict[str, Dict[str, object]]) -> Tuple[bool, List[str]]:
        errors = []
        for subject, label in SUBJECT_LABELS.items():
            record = subjects.get(subject, {})
            obtained = record.get("obtained_marks")
            maximum = record.get("maximum_marks")
            invalid_values = record.get("invalid_values") or []
            if obtained is None:
                if invalid_values:
                    bad_str = ", ".join(f"{v:g}" for v in invalid_values)
                    errors.append(
                        f"{label} extracted an out-of-range mark ({bad_str}); "
                        f"marks must be between 0 and {maximum}."
                    )
                elif record.get("conflicting_values"):
                    errors.append(f"{label} has conflicting marks.")
                else:
                    errors.append(f"{label} marks were not found.")
                continue
            if isinstance(obtained, bool) or not isinstance(obtained, (int, float)):
                errors.append(f"{label} marks are not a valid number.")
                continue
            if not isinstance(maximum, (int, float)) or maximum <= 0 or obtained < 0 or obtained > maximum:
                errors.append(f"{label} marks must be between 0 and its maximum of {maximum}.")
        return not errors, errors

    @staticmethod
    def calculate_extraction_confidence(subjects: Dict[str, Dict[str, object]]) -> Optional[float]:
        confidences = [
            float(record["confidence"])
            for record in subjects.values()
            if record.get("obtained_marks") is not None and record.get("confidence") is not None
        ]
        return round(sum(confidences) / len(confidences), 2) if confidences else None

    def _assemble_result(
        self,
        page_texts: Sequence[Dict[str, object]],
        extraction_method: str,
        ocr_pages: Optional[Sequence[Dict[str, object]]] = None,
    ) -> Dict[str, object]:
        full_text = "\n".join(str(page.get("text") or "") for page in page_texts)
        subjects = self.extract_marks(full_text, page_texts)
        valid, errors = self.validate_marks(subjects)
        year_match = re.search(
            r"\b(?:academic\s+year|session|exam(?:ination)?\s+year)\s*[:\-]?\s*"
            r"((?:19|20)\d{2}(?:\s*[-/]\s*(?:19|20)?\d{2})?)",
            full_text,
            re.I,
        )

        ocr_confs = [
            float(page["ocr_confidence"])
            for page in (ocr_pages or [])
            if isinstance(page.get("ocr_confidence"), (int, float))
        ]
        ocr_confidence = round(sum(ocr_confs) / len(ocr_confs), 2) if ocr_confs else None

        warnings: List[str] = []
        if extraction_method == "OCR":
            if ocr_confidence is not None and ocr_confidence < LOW_OCR_CONFIDENCE:
                warnings.append(
                    f"OCR confidence is low ({ocr_confidence:.0%}). "
                    "The scan may be blurry or low-resolution; please verify and edit the extracted marks."
                )
            if not self._is_meaningful_text(full_text):
                warnings.append(
                    "The scanned PDF produced very little readable text. "
                    "Upload a clearer scan or enter your marks manually."
                )

        return {
            "board": self.identify_board(full_text),
            "stream": self.identify_stream(full_text),
            "academic_year": year_match.group(1).strip() if year_match else "unavailable",
            "student_name": self.extract_student_name(full_text),
            "registration_number": self.extract_registration_number(full_text),
            "subjects": subjects,
            "extraction_method": extraction_method,
            "ocr_confidence": ocr_confidence,
            "warnings": warnings,
            "needs_manual_confirmation": True,
            "validation_errors": errors,
            "is_valid": valid,
            "confidence": self.calculate_extraction_confidence(subjects),
        }

    def extract_from_text(self, text: str) -> Dict[str, object]:
        return self._assemble_result([{"page": 1, "text": text}], "native_text")

    def extract_marksheet(self, pdf_bytes: bytes) -> Dict[str, object]:
        """Use embedded PDF text first, then OCR only pages with insufficient text."""
        native_pages = self.extract_pdf_page_text(pdf_bytes)
        native_result = self._assemble_result(native_pages, "native_text")
        if native_result["is_valid"]:
            return native_result

        unreadable_pages = self.detect_scanned_pages(pdf_bytes, native_pages)
        pages = {int(page["page"]): dict(page) for page in native_pages}
        for page in native_pages:
            if page.get("has_scanned_image") and int(page["page"]) not in unreadable_pages:
                unreadable_pages.append(int(page["page"]))
        if not unreadable_pages:
            return native_result

        extraction_method = "native_text"
        ocr_pages: List[Dict[str, object]] = []

        if unreadable_pages:
            ocr_pages = self.extract_with_ocr(pdf_bytes, unreadable_pages)
            extraction_method = "OCR"
            for page in ocr_pages:
                page_number = int(page["page"])
                ocr_text = str(page.get("text") or "")
                native_text = str(pages[page_number].get("text") or "")
                combined_text = f"{native_text}\n{ocr_text}".strip() if native_text.strip() else ocr_text
                pages[page_number] = {
                    "page": page_number,
                    "text": combined_text,
                    "ocr_confidence": page.get("ocr_confidence"),
                }

        ordered_pages = [pages[number] for number in sorted(pages)]
        return self._assemble_result(ordered_pages, extraction_method, ocr_pages=ocr_pages)
