"""Local, deterministic PDF marksheet extraction for the TNEA counselling app."""

from __future__ import annotations

import os
import re
import shutil
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pymupdf


MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_PDF_PAGES = 100
OCR_DPI = 280
SUBJECT_PATTERNS = {
    "mathematics": re.compile(r"(?<!\w)(?:mathematics(?:\s+(?:i|ii))?|maths)(?!\w)", re.I),
    "physics": re.compile(r"(?<!\w)physics(?!\w)", re.I),
    "chemistry": re.compile(r"(?<!\w)chemistry(?!\w)", re.I),
}
SUBJECT_LABELS = {
    "mathematics": "Mathematics",
    "physics": "Physics",
    "chemistry": "Chemistry",
}


class PDFMarksheetsError(ValueError):
    """A safe, user-displayable marksheet processing error."""


class PDFMarksheetsService:
    """Extract subject marks from embedded text, using OCR only as a fallback."""

    def __init__(self, max_pdf_bytes: int = MAX_PDF_BYTES, ocr_dpi: int = OCR_DPI):
        self.max_pdf_bytes = max_pdf_bytes
        self.ocr_dpi = ocr_dpi

    def _validate_pdf_bytes(self, pdf_bytes: bytes) -> None:
        if not isinstance(pdf_bytes, bytes) or not pdf_bytes:
            raise PDFMarksheetsError("The uploaded PDF is empty.")
        if len(pdf_bytes) > self.max_pdf_bytes:
            limit_mb = self.max_pdf_bytes // (1024 * 1024)
            raise PDFMarksheetsError(f"The PDF exceeds the {limit_mb} MB upload limit.")
        if b"%PDF-" not in pdf_bytes[:1024]:
            raise PDFMarksheetsError("The uploaded file does not have a valid PDF signature.")

    def _open_pdf(self, pdf_bytes: bytes):
        self._validate_pdf_bytes(pdf_bytes)
        try:
            document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
            raise PDFMarksheetsError("The PDF is corrupted or unsupported and could not be opened.") from exc
        if document.needs_pass:
            document.close()
            raise PDFMarksheetsError("This PDF is password-protected. Upload an unlocked copy.")
        if not document.page_count:
            document.close()
            raise PDFMarksheetsError("The PDF contains no pages.")
        if document.page_count > MAX_PDF_PAGES:
            document.close()
            raise PDFMarksheetsError(
                f"The PDF exceeds the {MAX_PDF_PAGES}-page processing limit."
            )
        return document

    @staticmethod
    def _is_meaningful_text(text: str) -> bool:
        readable = re.sub(r"\W", "", text, flags=re.UNICODE)
        words = re.findall(r"\b[\w]{2,}\b", text, flags=re.UNICODE)
        return len(readable) >= 24 and len(words) >= 4

    def extract_pdf_page_text(self, pdf_bytes: bytes) -> List[Dict[str, object]]:
        """Return native text per page, with one-based page numbers."""
        document = self._open_pdf(pdf_bytes)
        try:
            pages = []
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
            raise PDFMarksheetsError("The PDF is corrupted or unsupported and its pages could not be read.") from exc
        finally:
            document.close()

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
        return PDFMarksheetsError(
            "The PDF has insufficient embedded text and OCR is unavailable. "
            "Install Tesseract OCR and make sure its executable is on PATH, then restart the app. "
            "You can also enter the marks manually."
        )

    def extract_with_ocr(
        self,
        pdf_bytes: bytes,
        pages: Optional[Iterable[int]] = None,
    ) -> List[Dict[str, object]]:
        """OCR selected one-based pages using PyMuPDF's Tesseract integration."""
        self._validate_pdf_bytes(pdf_bytes)
        if shutil.which("tesseract") is None:
            raise self._ocr_installation_error()

        document = self._open_pdf(pdf_bytes)
        try:
            selected = set(pages) if pages is not None else set(range(1, document.page_count + 1))
            output = []
            tessdata = os.getenv("TESSDATA_PREFIX")
            tessdata = tessdata if tessdata and os.path.isdir(tessdata) else None
            for page_number, page in enumerate(document, start=1):
                if page_number not in selected:
                    continue
                try:
                    text_page = page.get_textpage_ocr(
                        language="eng",
                        dpi=self.ocr_dpi,
                        full=True,
                        tessdata=tessdata,
                    )
                    text = page.get_text("text", textpage=text_page)
                except RuntimeError as exc:
                    if "tesseract" in str(exc).lower() or "tessdata" in str(exc).lower():
                        raise self._ocr_installation_error() from exc
                    raise PDFMarksheetsError(
                        f"OCR could not process PDF page {page_number}. "
                        "Try a clearer, upright scan or enter marks manually."
                    ) from exc
                output.append({"page": page_number, "text": text})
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
    ) -> Optional[Tuple[float, float]]:
        obtained_pattern = re.compile(
            r"\b(?:marks?\s*(?:obtained|secured|scored)|"
            r"(?:obtained|secured|scored)\s*marks?)\b",
            re.I,
        )
        maximum_pattern = re.compile(r"\b(?:maximum|max)\s*marks?\b", re.I)
        header = next(
            (
                line for line in reversed(header_lines)
                if re.search(r"\bsubject\b", line, re.I)
                and obtained_pattern.search(line)
                and maximum_pattern.search(line)
            ),
            None,
        )
        if header is None:
            return None

        splitter = re.compile(r"\t+|\s{2,}|\s*\|\s*")
        header_cells = [cell.strip() for cell in splitter.split(header.strip()) if cell.strip()]
        row_cells = [cell.strip() for cell in splitter.split(row.strip()) if cell.strip()]
        obtained_index = next(
            (index for index, cell in enumerate(header_cells) if obtained_pattern.search(cell)),
            None,
        )
        maximum_index = next(
            (index for index, cell in enumerate(header_cells) if maximum_pattern.search(cell)),
            None,
        )
        if (
            obtained_index is not None
            and maximum_index is not None
            and obtained_index < len(row_cells)
            and maximum_index < len(row_cells)
        ):
            obtained_values = re.findall(r"\b\d{1,3}(?:\.\d+)?\b", row_cells[obtained_index])
            maximum_values = re.findall(r"\b\d{1,3}(?:\.\d+)?\b", row_cells[maximum_index])
            if obtained_values and maximum_values:
                obtained, maximum = float(obtained_values[-1]), float(maximum_values[-1])
                if 0 <= obtained <= maximum <= 100:
                    return obtained, maximum

        numbers = [
            float(value)
            for value in re.findall(r"\b\d{1,3}(?:\.\d+)?\b", row)
            if float(value) <= 100
        ]
        code_header = any(re.search(r"\b(?:subject\s*)?code\b", cell, re.I) for cell in header_cells)
        if code_header and numbers:
            numbers = numbers[1:]
        if len(numbers) < 2:
            return None
        maximum_before_obtained = maximum_index < obtained_index
        maximum = numbers[0] if maximum_before_obtained else numbers[1]
        obtained = numbers[1] if maximum_before_obtained else numbers[0]
        if 0 <= obtained <= maximum <= 100:
            return obtained, maximum
        return None

    @staticmethod
    def _parse_subject_section(section: Sequence[str]) -> Tuple[List[float], Optional[float]]:
        usable_lines = [
            line for line in section
            if not re.search(r"\b(?:internal|school\s+assessment|unit\s+test)\b", line, re.I)
        ]
        if not usable_lines:
            return [], None
        text = " ".join(usable_lines)

        maximum: Optional[float] = None
        maximum_match = re.search(
            r"\b(?:maximum|max)\s*(?:marks?)?\s*[:=\-]?\s*(\d{1,3}(?:\.\d+)?)",
            text,
            re.I,
        )
        if maximum_match:
            maximum = float(maximum_match.group(1))

        values: List[float] = []
        explicit_obtained = re.findall(
            r"\b(?:marks?\s*obtained|obtained\s*marks?|total\s*marks?|subject\s*total)"
            r"\s*[:=\-]?\s*(\d{1,3}(?:\.\d+)?)",
            text,
            re.I,
        )
        values.extend(float(value) for value in explicit_obtained if float(value) <= 100)

        components: Dict[str, List[float]] = {"theory": [], "practical": []}
        component_maxima: Dict[str, List[float]] = {"theory": [], "practical": []}
        ratios = re.finditer(
            r"\b(\d{1,3}(?:\.\d+)?)\s*/\s*(\d{1,3}(?:\.\d+)?)\b",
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

        if not values:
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
                re.search(r"\b(?:mathematics(?:\s+(?:i|ii))?|maths|physics|chemistry)\s*[:=]\s*\d", text, re.I)
            )
            if len(numbers) == 1 and (numbers[0] != 100 or explicit_subject_mark):
                values.append(numbers[0])

        unique_values = sorted(set(round(value, 4) for value in values))
        return unique_values, maximum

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
        found_subjects = set()

        for page_data in page_texts:
            page_number = int(page_data.get("page") or 1)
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
                table_mark = self._extract_table_mark(lines[max(0, start - 5):start], lines[start])
                if table_mark:
                    values, maximum = [table_mark[0]], table_mark[1]
                else:
                    values, maximum = self._parse_subject_section(section)
                for value in values:
                    candidates[subject].append((value, maximum, page_number, 0.94))

        result: Dict[str, Dict[str, object]] = {}
        for subject in SUBJECT_PATTERNS:
            entries = candidates[subject]
            values = sorted({entry[0] for entry in entries})
            explicit_maximums = {entry[1] for entry in entries if entry[1] is not None}
            maximum = next(iter(explicit_maximums)) if len(explicit_maximums) == 1 else 100
            if len(explicit_maximums) > 1:
                values = values + [float("nan")]
            conflicting = len(values) > 1 or any(value != value for value in values)
            obtained = values[0] if len(values) == 1 and not conflicting else None
            result[subject] = {
                "obtained_marks": obtained,
                "maximum_marks": maximum,
                "page": entries[0][2] if entries and not conflicting else None,
                "confidence": 0.94 if obtained is not None else (0.25 if subject in found_subjects else None),
                "conflicting_values": sorted({entry[0] for entry in entries}) if conflicting else [],
            }
        return result

    @staticmethod
    def validate_marks(subjects: Dict[str, Dict[str, object]]) -> Tuple[bool, List[str]]:
        errors = []
        for subject, label in SUBJECT_LABELS.items():
            record = subjects.get(subject, {})
            obtained = record.get("obtained_marks")
            maximum = record.get("maximum_marks")
            if obtained is None:
                if record.get("conflicting_values"):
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
    ) -> Dict[str, object]:
        full_text = "\n".join(str(page.get("text") or "") for page in page_texts)
        subjects = self.extract_marks(full_text, page_texts)
        valid, errors = self.validate_marks(subjects)
        year_match = re.search(r"\b(?:academic\s+year|session|exam(?:ination)?\s+year)\s*[:\-]?\s*((?:19|20)\d{2}(?:\s*[-/]\s*(?:19|20)?\d{2})?)", full_text, re.I)
        return {
            "board": self.identify_board(full_text),
            "stream": self.identify_stream(full_text),
            "academic_year": year_match.group(1).strip() if year_match else "unavailable",
            "subjects": subjects,
            "extraction_method": extraction_method,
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
        pages = {int(page["page"]): page for page in native_pages}
        for page in native_pages:
            if page.get("has_scanned_image") and int(page["page"]) not in unreadable_pages:
                unreadable_pages.append(int(page["page"]))
        if not unreadable_pages:
            return native_result

        extraction_method = "native_text"

        if unreadable_pages:
            ocr_pages = self.extract_with_ocr(pdf_bytes, unreadable_pages)
            for page in ocr_pages:
                if self._is_meaningful_text(str(page.get("text") or "")):
                    page_number = int(page["page"])
                    native_text = str(pages[page_number].get("text") or "")
                    pages[page_number] = {
                        "page": page_number,
                        "text": f"{native_text}\n{page['text']}",
                    }
                    extraction_method = "OCR"

        ordered_pages = [pages[number] for number in sorted(pages)]
        return self._assemble_result(ordered_pages, extraction_method)
