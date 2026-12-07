"""General-purpose helpers shared across core, services, and frontend modules."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Optional

from config.constants import DNA


def is_any(value) -> bool:
    """True when value means 'no preference / no filter'."""
    if value is None:
        return True
    return str(value).strip().lower() in {"", "any", "all", "no preference"}


def is_dna_value(val: object) -> bool:
    """True when a metadata field value represents missing or unavailable data."""
    return val is None or str(val).strip().lower() in {
        "",
        "none",
        "null",
        "n/a",
        "na",
        "unavailable",
        "data not available",
    }


def verified_or_dna(value: object) -> str:
    """Return a verified string value or 'Data not available' when unverified."""
    if value is None:
        return "Data not available"
    text = str(value).strip()
    if not text or text == DNA or text.lower() == "data not available":
        return "Data not available"
    return text


def short_name(full_name: str) -> str:
    """College name without trailing address."""
    return full_name.split(",")[0].strip()


def to_finite_float(val) -> Optional[float]:
    """Convert numeric value to finite float, rejecting booleans and NaN/Inf."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def file_fingerprint(path: Path) -> str:
    """Return a fast fingerprint combining size, mtime, and content hash."""
    if not path.exists():
        return ""
    stat = path.stat()
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()[:16]
    return f"{stat.st_size}:{stat.st_mtime_ns}:{digest}"
