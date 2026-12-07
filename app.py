"""Root Streamlit entry point delegating to frontend.app."""

from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

import streamlit as st

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _ensure_error_page_config() -> None:
    """Safely configure Streamlit page at most once before rendering startup errors."""
    try:
        st.set_page_config(
            page_title="Saathi | TNEA Counselling Companion",
            page_icon=":material/school:",
            layout="wide",
            initial_sidebar_state="auto",
        )
    except Exception:
        pass


def _render_startup_error(exc: Exception) -> None:
    """Display full startup traceback in the Streamlit UI and log it."""
    logger.exception("Saathi startup error: %s", exc, exc_info=exc)
    _ensure_error_page_config()
    st.error("Saathi Startup Error")
    st.exception(exc)
    st.code(traceback.format_exc(), language="python")


_IMPORT_ERROR: Exception | None = None

try:
    from frontend.app import (  # noqa: E402
        init_session_state,
        main as _frontend_main,
        reset_conversation,
        sync_user_profile,
    )
except Exception as exc:  # pragma: no cover - defensive startup boundary
    _IMPORT_ERROR = exc

    def init_session_state() -> None:
        return None

    def reset_conversation() -> None:
        return None

    def sync_user_profile() -> None:
        return None

    def _frontend_main() -> None:
        _render_startup_error(exc)


def main() -> None:
    """Run the Streamlit application with an explicit startup error boundary."""
    if _IMPORT_ERROR is not None:
        _render_startup_error(_IMPORT_ERROR)
        return
    try:
        _frontend_main()
    except Exception as exc:  # pragma: no cover - defensive startup boundary
        _render_startup_error(exc)


__all__ = [
    "init_session_state",
    "main",
    "reset_conversation",
    "sync_user_profile",
]

if __name__ == "__main__":
    main()
