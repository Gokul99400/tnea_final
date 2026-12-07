"""Primary Streamlit UI entry point for Saathi TNEA Counselling Companion."""

from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

import streamlit as st

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

_PAGE_CONFIG_DONE = False


def _ensure_page_config() -> None:
    """Configure Streamlit page at most once without failing after error widgets."""
    global _PAGE_CONFIG_DONE
    if _PAGE_CONFIG_DONE:
        return
    try:
        st.set_page_config(
            page_title="Saathi | TNEA Counselling Companion",
            page_icon=":material/school:",
            layout="wide",
            initial_sidebar_state="auto",
        )
    except Exception:
        pass
    _PAGE_CONFIG_DONE = True


def _render_startup_error(exc: Exception) -> None:
    """Log and surface exact startup tracebacks on-screen in Streamlit."""
    logger.exception("Saathi frontend startup error: %s", exc, exc_info=exc)
    _ensure_page_config()
    st.error("Saathi Startup Error")
    st.exception(exc)
    st.code(traceback.format_exc(), language="python")


_IMPORT_ERROR: Exception | None = None

try:
    from core.chatbot import new_state, new_user_profile  # noqa: E402
    from core.counselling_flow import CounsellingFlowService, new_counselling_state  # noqa: E402
    from frontend.components.chat_interface import (  # noqa: E402
        render_active_turn,
        render_chat_history,
        render_quick_reply_controls,
        render_welcome_screen,
    )
    from frontend.components.college_cards import (  # noqa: E402
        render_college_comparison,
        render_recommendation_cards,
    )
    from frontend.components.marksheet_upload import clear_marksheet_session  # noqa: E402
    from frontend.components.sidebar import render_sidebar  # noqa: E402
except Exception as exc:  # pragma: no cover - defensive startup boundary
    _IMPORT_ERROR = exc


def init_session_state() -> None:
    """Ensure all required Streamlit session state keys exist."""
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "chatbot_state" not in st.session_state:
        st.session_state.chatbot_state = new_state()
    if "user_profile" not in st.session_state:
        st.session_state.user_profile = new_user_profile()
    if "counselling_state" not in st.session_state:
        st.session_state.counselling_state = new_counselling_state()
    if "counselling_active" not in st.session_state:
        st.session_state.counselling_active = False
    if "pending_prompt" not in st.session_state:
        st.session_state.pending_prompt = None
    if "processed_upload_sig" not in st.session_state:
        st.session_state.processed_upload_sig = None
    if "marksheet_result" not in st.session_state:
        st.session_state.marksheet_result = None
    if "marksheet_error" not in st.session_state:
        st.session_state.marksheet_error = None
    if "marksheet_upload_version" not in st.session_state:
        st.session_state.marksheet_upload_version = 0
    if "marksheet_edit_mode" not in st.session_state:
        st.session_state.marksheet_edit_mode = False


def sync_user_profile() -> None:
    """Keep user_profile synced with active counselling/chatbot state."""
    c_state = st.session_state.counselling_state
    b_state = st.session_state.chatbot_state
    if st.session_state.counselling_active:
        marks = c_state.get("marks") or {}
        cutoff_val = (
            c_state.get("official_normalized_cutoff")
            if c_state.get("official_normalized_cutoff") is not None
            else c_state.get("cutoff")
        )
        st.session_state.user_profile.update({
            "maths": marks.get("maths"),
            "physics": marks.get("physics"),
            "chemistry": marks.get("chemistry"),
            "cutoff": cutoff_val,
            "board": c_state.get("board"),
            "stream": c_state.get("stream"),
            "preliminary_unnormalized_score": c_state.get("preliminary_unnormalized_score"),
            "official_normalized_cutoff": c_state.get("official_normalized_cutoff"),
            "cutoff_status": c_state.get("cutoff_status"),
        })
    else:
        cutoff_val = (
            b_state.get("official_normalized_cutoff")
            if b_state.get("official_normalized_cutoff") is not None
            else b_state.get("cutoff")
        )
        st.session_state.user_profile.update({
            "maths": b_state.get("maths"),
            "physics": b_state.get("physics"),
            "chemistry": b_state.get("chemistry"),
            "cutoff": cutoff_val,
            "board": b_state.get("board"),
            "stream": b_state.get("stream"),
            "preliminary_unnormalized_score": b_state.get("preliminary_unnormalized_score"),
            "official_normalized_cutoff": b_state.get("official_normalized_cutoff"),
            "cutoff_status": b_state.get("cutoff_status"),
        })


def reset_conversation() -> None:
    """Reset chat history, chatbot state, counselling state, and marksheet upload state."""
    st.session_state.messages = []
    st.session_state.chatbot_state = new_state()
    st.session_state.counselling_state = new_counselling_state()
    st.session_state.counselling_active = False
    st.session_state.pending_prompt = None
    clear_marksheet_session()
    st.session_state.user_profile = new_user_profile()


def main() -> None:
    """Render the Streamlit Saathi application."""
    if _IMPORT_ERROR is not None:
        _render_startup_error(_IMPORT_ERROR)
        return

    _ensure_page_config()
    try:
        _run_app()
    except Exception as exc:  # pragma: no cover - defensive runtime boundary
        _render_startup_error(exc)


def _run_app() -> None:
    """Execute the primary Streamlit UI body inside the startup error guard."""
    css_path = _PROJECT_ROOT / "frontend" / "styles" / "custom.css"
    if css_path.exists():
        st.html(f"<style>{css_path.read_text(encoding='utf-8')}</style>")

    init_session_state()
    sync_user_profile()
    flow_service = CounsellingFlowService()

    header_left, header_right = st.columns([4, 1], vertical_alignment="center")
    with header_left:
        st.title("Saathi", icon=":material/school:")
        st.caption("TNEA Engineering College Counselling Assistant")
    with header_right:
        st.badge(
            "Counselling session" if st.session_state.counselling_active else "Conversation",
            icon=":material/forum:",
            color="blue",
        )

    render_sidebar(flow_service, on_reset=reset_conversation, on_sync_profile=sync_user_profile)

    followup_slot = st.bottom.empty()
    chat_prompt = st.chat_input(
        "Ask Saathi about TNEA counselling, colleges or cutoff",
        submit_mode="disable",
    )

    if not st.session_state.messages and not chat_prompt and not st.session_state.pending_prompt:
        starter_prompt = render_welcome_screen(flow_service)
        if starter_prompt:
            chat_prompt = starter_prompt

    render_chat_history()

    if not chat_prompt and not st.session_state.pending_prompt and st.session_state.messages:
        latest_message = st.session_state.messages[-1]
        if latest_message.get("role") == "assistant":
            followups = {
                "Explain this": "Explain this in more detail",
                "Show more": "Show more colleges",
                "Change preferences": "Change preferences",
                "Check documents": "What documents are required for TNEA?",
            }
            with followup_slot.container():
                selected_followup = st.pills(
                    "Follow up",
                    list(followups),
                    selection_mode="single",
                    key=f"followup-{latest_message.get('id', 'latest')}",
                    label_visibility="collapsed",
                    wrap=False,
                )
            if selected_followup:
                chat_prompt = followups[selected_followup]

    active_prompt = chat_prompt or st.session_state.pending_prompt
    st.session_state.pending_prompt = None
    if active_prompt:
        render_active_turn(active_prompt, flow_service, sync_user_profile)

    active_profile = (
        st.session_state.counselling_state
        if st.session_state.counselling_active
        else st.session_state.chatbot_state
    )
    visible_records = (
        active_profile.get("recommendations")
        if st.session_state.counselling_active
        else active_profile.get("last_recommendations")
    ) or []
    if visible_records:
        enriched_records = render_recommendation_cards(visible_records, "stage6", active_profile)
        render_college_comparison(enriched_records, "stage6")

    render_quick_reply_controls()


if __name__ == "__main__":
    main()
