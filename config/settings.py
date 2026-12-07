"""Centralized paths and environment-backed settings for Saathi TNEA."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Optional

from dotenv import load_dotenv


def get_setting(key: str, default: str = "") -> str:
    """Read a config value from environment variables or optional Streamlit secrets."""
    val = os.getenv(key)
    if val:
        return val
    if "streamlit" in sys.modules:
        try:
            import streamlit as st

            secret_val = st.secrets.get(key)
            if secret_val is not None and str(secret_val).strip():
                return str(secret_val).strip()
        except Exception:
            pass
    return default


PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR: Path = PROJECT_ROOT / "data"
RAW_DATA_DIR: Path = DATA_DIR / "raw"
PROCESSED_DATA_DIR: Path = DATA_DIR / "processed"
AUDITS_DATA_DIR: Path = PROCESSED_DATA_DIR / "audits"
DATABASE_DIR: Path = DATA_DIR / "database"
KNOWLEDGE_BASE_DIR: Path = DATA_DIR / "knowledge_base"
LOGS_DIR: Path = PROJECT_ROOT / "logs"

DEFAULT_RAW_DATA_FILE: Path = RAW_DATA_DIR / "data.txt"
DEFAULT_CLEANED_DATA_FILE: Path = PROCESSED_DATA_DIR / "data_cleaned.txt"
COLLEGE_INFO_PATH: Path = PROCESSED_DATA_DIR / "college_info.json"
COLLEGE_MASTER_PATH: Path = PROCESSED_DATA_DIR / "college_master.csv"
COLLEGE_BRANCH_MAPPING_PATH: Path = PROCESSED_DATA_DIR / "college_branch_mapping.csv"

BROCHURE_2026_PATH: Path = (
    KNOWLEDGE_BASE_DIR / "official_documents" / "tnea" / "2_Information_Brochure_2026.pdf"
)
SCHEDULE_2026_PATH: Path = (
    KNOWLEDGE_BASE_DIR / "official_documents" / "tnea" / "TNEA_Tentative_Schedule_2026.pdf"
)

OPENROUTER_API_KEY: str = get_setting("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL: str = get_setting("OPENROUTER_MODEL", "openai/gpt-4o-mini")
DATA_FILE_ENV: str = get_setting("TNEA_DATA_FILE", "")
MAX_HISTORY: int = 20
REACH_BAND: int = 5
OPENROUTER_TIMEOUT: float = 15.0
OPENROUTER_MAX_RETRIES: int = 0
MAX_USER_QUERY_CHARS: int = 2000


def is_debug_enabled() -> bool:
    """Return True when TNEA_DEBUG enables developer diagnostics."""
    return os.getenv("TNEA_DEBUG", "").strip().lower() in {"1", "true", "yes"}


def resolve_data_file(data_file_env: Optional[str] = None) -> Optional[Path]:
    """Locate the primary structured TNEA cutoff dataset independent of CWD."""
    configured = (data_file_env if data_file_env is not None else os.getenv("TNEA_DATA_FILE", "")).strip()
    if configured:
        candidate = Path(configured)
        if candidate.is_absolute():
            if candidate.exists():
                return candidate
        else:
            for base in (PROJECT_ROOT, RAW_DATA_DIR, PROCESSED_DATA_DIR, KNOWLEDGE_BASE_DIR):
                resolved = base / candidate
                if resolved.exists():
                    return resolved

    for candidate in (
        DEFAULT_CLEANED_DATA_FILE,
        DEFAULT_RAW_DATA_FILE,
        PROJECT_ROOT / "data_cleaned.txt",
        PROJECT_ROOT / "data.txt",
    ):
        if candidate.exists():
            return candidate

    for search_dir in (PROCESSED_DATA_DIR, RAW_DATA_DIR, PROJECT_ROOT):
        if not search_dir.exists():
            continue
        others = [
            f for f in search_dir.glob("*.txt")
            if f.name.lower() not in {"requirements.txt", "packages.txt"}
        ]
        if others:
            return others[0]
    return None
