"""Root Streamlit entry point delegating to frontend.app."""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from frontend.app import (  # noqa: E402
    init_session_state,
    main,
    reset_conversation,
    sync_user_profile,
)

__all__ = [
    "init_session_state",
    "main",
    "reset_conversation",
    "sync_user_profile",
]

if __name__ == "__main__":
    main()
