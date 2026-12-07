"""Reusable numeric and mark validation helpers for TNEA workflows."""

from __future__ import annotations

from typing import Optional, Tuple

from utils.helpers import to_finite_float


def validate_tnea_marks(
    maths: Optional[float],
    physics: Optional[float],
    chemistry: Optional[float],
) -> Tuple[bool, str]:
    """Validate PCM subject marks (0..100) and return (is_valid, error_message)."""
    errors = []
    if maths is None or isinstance(maths, bool) or not (0 <= float(maths) <= 100):
        errors.append(f"Mathematics mark ({maths}) must be between 0 and 100.")
    if physics is None or isinstance(physics, bool) or not (0 <= float(physics) <= 100):
        errors.append(f"Physics mark ({physics}) must be between 0 and 100.")
    if chemistry is None or isinstance(chemistry, bool) or not (0 <= float(chemistry) <= 100):
        errors.append(f"Chemistry mark ({chemistry}) must be between 0 and 100.")
    if errors:
        return False, " ".join(errors)
    return True, ""


def validate_subject_mark(
    subject_label: str,
    obtained: Optional[float],
    max_marks: float = 100.0,
) -> Tuple[bool, str]:
    """Validate a single subject mark against its declared maximum."""
    m_max = to_finite_float(max_marks)
    if m_max is None or m_max <= 0:
        return False, f"Invalid maximum marks ({max_marks}) for {subject_label}. Maximum must be greater than 0."
    val = to_finite_float(obtained)
    if val is None:
        return False, f"Please enter a valid number for {subject_label} (0 to {m_max:g})."
    if not (0 <= val <= m_max):
        return False, f"{subject_label} mark ({val:g}) must be between 0 and {m_max:g}."
    return True, ""
