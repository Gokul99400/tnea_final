"""Tesseract OCR discovery, image preprocessing, and line reconstruction helpers."""

from __future__ import annotations

import os
import re
import shutil
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageFilter, ImageOps

try:
    import pytesseract
except ImportError:  # pragma: no cover - handled gracefully when dependency is missing
    pytesseract = None


def resolve_tesseract_cmd() -> Optional[str]:
    """Locate the Tesseract executable without hardcoded platform-specific paths."""
    env_cmd = (os.getenv("TESSERACT_CMD") or os.getenv("PYTESSERACT_CMD") or "").strip()
    if env_cmd:
        resolved_env = shutil.which(env_cmd) or (env_cmd if os.path.isfile(env_cmd) else None)
        if resolved_env:
            return resolved_env
    return shutil.which("tesseract")


def ocr_installation_message() -> str:
    """User-safe message when Tesseract OCR is missing."""
    return (
        "The PDF has insufficient embedded text and OCR is unavailable. "
        "Install Tesseract OCR and make sure its executable is on PATH, then restart the app. "
        "You can also enter the marks manually."
    )


def preprocess_image_for_ocr(image: Image.Image, enhance: bool = False) -> Image.Image:
    """Normalize grayscale, resolution, and contrast before running Tesseract."""
    gray = ImageOps.grayscale(image)
    width, height = gray.size
    if width < 1400 and width > 0:
        scale = min(2.5, 1600.0 / float(width))
        new_size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
        resample = getattr(Image, "Resampling", Image).LANCZOS
        gray = gray.resize(new_size, resample=resample)
    processed = ImageOps.autocontrast(gray, cutoff=1)
    if enhance:
        processed = processed.filter(ImageFilter.UnsharpMask(radius=1.5, percent=150, threshold=3))
        processed = ImageOps.autocontrast(processed, cutoff=2)
    return processed


def reconstruct_ocr_lines(data: Dict[str, Sequence[object]]) -> Tuple[str, Optional[float]]:
    """Rebuild visual lines with column spacing and compute mean word confidence."""
    texts = data.get("text") or []
    confs = data.get("conf") or []
    block_nums = data.get("block_num") or []
    par_nums = data.get("par_num") or []
    line_nums = data.get("line_num") or []
    lefts = data.get("left") or []
    widths = data.get("width") or []
    heights = data.get("height") or []
    tops = data.get("top") or []

    grouped: Dict[Tuple[int, int, int], List[Tuple[int, int, int, int, str]]] = {}
    valid_confs: List[float] = []
    row_tops: Dict[Tuple[int, int, int], int] = {}

    for idx in range(len(texts)):
        word = str(texts[idx] or "").strip()
        if not word:
            continue
        try:
            conf_val = float(confs[idx])
        except (TypeError, ValueError, IndexError):
            conf_val = -1.0
        if conf_val >= 0:
            valid_confs.append(conf_val)

        key = (
            int(block_nums[idx]) if idx < len(block_nums) else 0,
            int(par_nums[idx]) if idx < len(par_nums) else 0,
            int(line_nums[idx]) if idx < len(line_nums) else 0,
        )
        left = int(lefts[idx]) if idx < len(lefts) else 0
        width = int(widths[idx]) if idx < len(widths) else 0
        height = int(heights[idx]) if idx < len(heights) else 20
        top = int(tops[idx]) if idx < len(tops) else 0
        grouped.setdefault(key, []).append((left, width, height, top, word))
        row_tops[key] = min(row_tops.get(key, top), top)

    ordered_keys = sorted(grouped, key=lambda k: (row_tops.get(k, 0), k))
    lines: List[str] = []
    for key in ordered_keys:
        words = sorted(grouped[key], key=lambda item: item[0])
        line_height = max((item[2] for item in words), default=20)
        col_gap_threshold = max(36, int(line_height * 1.6))
        parts: List[str] = []
        prev_right: Optional[int] = None
        for left, width, _, _, word in words:
            if prev_right is not None:
                gap = left - prev_right
                parts.append("  " if gap >= col_gap_threshold else " ")
            parts.append(word)
            prev_right = left + width
        line_text = "".join(parts).strip()
        if line_text:
            lines.append(line_text)

    mean_conf = (
        round(sum(valid_confs) / (len(valid_confs) * 100.0), 2)
        if valid_confs
        else None
    )
    return "\n".join(lines), mean_conf


def run_tesseract_on_image(
    image: Image.Image,
    page_number: int,
    config: str = "--psm 6",
    error_cls: type[Exception] = ValueError,
    ocr_module=None,
) -> Tuple[str, Optional[float]]:
    """Execute pytesseract image_to_data and return (text, confidence_0_to_1)."""
    tess = ocr_module if ocr_module is not None else pytesseract
    if tess is None:
        raise error_cls(ocr_installation_message())
    try:
        data = tess.image_to_data(
            image,
            lang="eng",
            config=config,
            output_type=tess.Output.DICT,
        )
    except Exception as exc:
        exc_name = type(exc).__name__.lower()
        message = str(exc).lower()
        if (
            "tesseractnotfound" in exc_name
            or "tesseract" in message
            or "tessdata" in message
            or "not found" in message
            or isinstance(exc, FileNotFoundError)
        ):
            raise error_cls(ocr_installation_message()) from exc
        raise error_cls(
            f"OCR could not process PDF page {page_number}. "
            "Try a clearer, upright scan or enter marks manually."
        ) from exc

    return reconstruct_ocr_lines(data)


def ocr_page_image(
    image: Image.Image,
    page_number: int,
    subject_counter: Callable[[str], int],
    run_ocr_fn: Optional[Callable[[Image.Image, int, str], Tuple[str, Optional[float]]]] = None,
    preprocess_fn: Optional[Callable[[Image.Image, bool], Image.Image]] = None,
) -> Tuple[str, Optional[float]]:
    """Run OCR on a rendered PDF page with adaptive enhancement for blurry scans."""
    prep = preprocess_fn or preprocess_image_for_ocr
    runner = run_ocr_fn or (lambda img, pg, cfg: run_tesseract_on_image(img, pg, config=cfg))

    primary_img = prep(image, False)
    text_primary, conf_primary = runner(primary_img, page_number, "--psm 6")
    subjects_primary = subject_counter(text_primary)
    if subjects_primary == 3 and (conf_primary is None or conf_primary >= 0.70):
        return text_primary, conf_primary

    enhanced_img = prep(image, True)
    text_alt, conf_alt = runner(enhanced_img, page_number, "--psm 4")
    subjects_alt = subject_counter(text_alt)

    def _score(txt: str, conf: Optional[float], subj_count: int) -> float:
        readable_len = len(re.sub(r"\W", "", txt))
        return (subj_count * 100.0) + (readable_len * (conf if conf is not None else 0.5))

    if _score(text_alt, conf_alt, subjects_alt) > _score(text_primary, conf_primary, subjects_primary):
        return text_alt, conf_alt
    return text_primary, conf_primary
