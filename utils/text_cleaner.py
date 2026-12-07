"""Shared text normalization and cleaning helpers."""

from __future__ import annotations

import re
from typing import Any


def collapse_whitespace(text: Any) -> str:
    """Collapse internal whitespace runs and strip leading/trailing spaces."""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def normalize_casefold(text: Any) -> str:
    """Return whitespace-collapsed casefolded text for case-insensitive matching."""
    return collapse_whitespace(text).casefold()
