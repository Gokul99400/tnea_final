"""Chat turn processing, welcome screen, transcript rendering, and quick replies."""

from __future__ import annotations

import re
import time
import uuid
from typing import Callable, Dict, List, Optional

import streamlit as st

from config.settings import is_debug_enabled
from core.chatbot import new_user_profile, process_message, reset_state
from core.counselling_flow import OPTIONS, CounsellingFlowService, start_request
from frontend.components.college_cards import compact_college_results
from frontend.components.marksheet_upload import (
    clear_marksheet_session,
    confirm_marksheet,
    format_marksheet_review,
)
from frontend.components.sidebar import get_counselling_snapshot


def submit_turn(
    user_text: str,
    flow_service: CounsellingFlowService,
    on_sync_profile: Callable[[], None],
) -> str:
    """Process one user turn without duplicate message appending or state loss."""
    clean = user_text.strip()
    if not clean:
        return ""
    if clean.lower() in {
        "restart", "reset", "restart chat", "new chat", "restart counselling",
        "restart counseling", "start over", "start again", "reset counselling",
        "reset counseling",
    }:
        reset_state(st.session_state.chatbot_state)
        st.session_state.user_profile = new_user_profile()
        clear_marksheet_session()

    if re.search(r"\b(?:check|read|extract|review)\b.*\b(?:uploaded\s+)?(?:pdf|marksheet)\b", clean, re.I):
        result = st.session_state.marksheet_result
        if result is None:
            error = st.session_state.marksheet_error
            raw_response = (
                f"I couldn't extract the uploaded marksheet: {error} "
                "You can upload an unlocked PDF or enter your marks manually."
                if error
                else "I don't have a marksheet in this session yet. Please upload a PDF, TXT, or CSV marksheet in the sidebar."
            )
        else:
            raw_response = format_marksheet_review(
                result,
                st.session_state.get("marksheet_board_choice"),
                st.session_state.get("marksheet_stream_choice"),
            )
        request_id = str(uuid.uuid4())
        st.session_state.messages.extend([
            {"id": f"{request_id}:user", "role": "user", "content": clean, "local_private": True},
            {"id": f"{request_id}:assistant", "role": "assistant", "content": raw_response, "local_private": True},
        ])
        return raw_response

    if clean.lower().strip() in {"confirm marks", "confirm marksheet"}:
        raw_response = confirm_marksheet(flow_service, on_sync_profile)
        request_id = str(uuid.uuid4())
        st.session_state.messages.extend([
            {"id": f"{request_id}:user", "role": "user", "content": clean, "local_private": True},
            {"id": f"{request_id}:assistant", "role": "assistant", "content": raw_response, "local_private": True},
        ])
        return raw_response

    b_state = st.session_state.chatbot_state
    in_chatbot_guided = bool(b_state.get("_guided_mode") or b_state.get("_awaiting_field") is not None)
    if not st.session_state.counselling_active and not in_chatbot_guided and start_request(clean):
        st.session_state.counselling_active = True
        c_state = st.session_state.counselling_state
        if not c_state.get("started"):
            c_state["started"] = True
        if c_state.get("cutoff") is None and b_state.get("_cutoff_from_marksheet") and b_state.get("cutoff") is not None:
            c_state["board"] = b_state.get("board")
            c_state["stream"] = b_state.get("stream")
            c_state["marks"] = {
                "maths": b_state.get("maths"),
                "physics": b_state.get("physics"),
                "chemistry": b_state.get("chemistry"),
            }
            c_state["original_marks"] = dict(b_state.get("original_marks") or {})
            c_state["cutoff"] = b_state.get("cutoff")
            c_state["cutoff_status"] = b_state.get("cutoff_status")
            c_state["cutoff_source"] = "confirmed_marksheet"

    try:
        if st.session_state.counselling_active:
            raw_response = flow_service.handle(clean, st.session_state.counselling_state)
            elig_evidence = st.session_state.counselling_state.pop("_last_rag_evidence", None)
            request_id = str(uuid.uuid4())
            assistant_msg = {"id": f"{request_id}:assistant", "role": "assistant", "content": raw_response}
            if elig_evidence:
                assistant_msg["rag_evidence"] = elig_evidence
            st.session_state.messages.extend([
                {"id": f"{request_id}:user", "role": "user", "content": clean},
                assistant_msg,
            ])
        else:
            raw_response, updated_history = process_message(
                user_message=clean,
                state=st.session_state.chatbot_state,
                chat_history=st.session_state.messages,
            )
            st.session_state.messages = updated_history
    except Exception as exc:
        if is_debug_enabled():
            st.session_state.chatbot_state.setdefault("_debug_info", {})["last_ui_error"] = str(exc)
        raw_response = "I had trouble processing that request. Please try again or simplify your message."
        request_id = str(uuid.uuid4())
        st.session_state.messages.extend([
            {"id": f"{request_id}:user", "role": "user", "content": clean},
            {"id": f"{request_id}:assistant", "role": "assistant", "content": raw_response},
        ])
    on_sync_profile()
    return raw_response


def render_evidence_expander(evidence: Optional[List[Dict]]) -> None:
    """Render retrieved RAG document citations when attached to a message."""
    if not evidence:
        return
    with st.expander("Retrieved evidence", expanded=False):
        for item in evidence:
            page_label = (
                f"page {item['page_start']}"
                if item["page_start"] == item["page_end"]
                else f"pages {item['page_start']}-{item['page_end']}"
            )
            title = item["document_title"]
            if item.get("source_url"):
                title = f"[{title}]({item['source_url']})"
            st.markdown(
                f"- {title} — {item['publisher']}; "
                f"Admission Year {item['admission_year']}; {page_label}; "
                f"Section: {item['section_title']}; "
                f"Status: {item['verification_status']} "
                f"({'Historical' if item['active_status'] != 'active' else 'Active'})"
            )


def render_welcome_screen(flow_service: CounsellingFlowService) -> Optional[str]:
    """Render welcome hero, Start button, and starter suggestion pills."""
    welcome = st.container(horizontal_alignment="center")
    with welcome:
        st.header("Plan your TNEA counselling", divider="blue")
        st.markdown(
            "Calculate your cutoff, compare local college records, and ask about "
            "eligibility or counselling procedures."
        )
    start_counselling_clicked = st.button(
        "Start college counselling",
        icon=":material/start:",
        type="primary",
    )
    suggestions = {
        "What is TNEA counselling?": "What is TNEA counselling?",
        "Calculate my cutoff": "Help me calculate my cutoff",
        "Find CSE colleges in Chennai": "Find CSE colleges in Chennai",
        "Explain the counselling procedure": "Explain the TNEA counselling procedure",
        "What certificates are required?": "What certificates are required for TNEA counselling?",
    }
    selected_suggestion = st.pills(
        "Suggested questions",
        list(suggestions),
        selection_mode="single",
        key="stage6-welcome-suggestions",
        label_visibility="collapsed",
    )

    if start_counselling_clicked:
        reset_state(st.session_state.chatbot_state)
        st.session_state.user_profile = new_user_profile()
        clear_marksheet_session()
        st.session_state.counselling_active = True
        opening = flow_service.start(st.session_state.counselling_state)
        st.session_state.messages.append({
            "id": str(uuid.uuid4()),
            "role": "assistant",
            "content": opening,
        })
        st.rerun()

    if selected_suggestion:
        return suggestions[selected_suggestion]
    return None


def render_chat_history() -> None:
    """Render all prior chat turns with retrieved RAG evidence."""
    for message in st.session_state.messages:
        avatar = ":material/robot:" if message["role"] == "assistant" else ":material/person:"
        with st.chat_message(message["role"], avatar=avatar):
            st.markdown(compact_college_results(message["content"]))
            if message["role"] == "assistant":
                render_evidence_expander(message.get("rag_evidence"))


def render_active_turn(
    active_prompt: str,
    flow_service: CounsellingFlowService,
    on_sync_profile: Callable[[], None],
) -> None:
    """Render the active prompt and stream/display the assistant response."""
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(active_prompt)
    with st.chat_message("assistant", avatar=":material/robot:"):
        message_placeholder = st.empty()
        raw_response = submit_turn(active_prompt, flow_service, on_sync_profile)
        full_response = ""
        display_response = compact_college_results(raw_response)
        words = display_response.split(" ")
        if len(words) <= 120:
            for chunk in words:
                full_response += chunk + " "
                time.sleep(0.004)
                message_placeholder.markdown(full_response + "▍")
        message_placeholder.markdown(display_response)

        if st.session_state.messages:
            latest = st.session_state.messages[-1]
            if latest.get("role") == "assistant":
                render_evidence_expander(latest.get("rag_evidence"))

        if is_debug_enabled() and st.session_state.chatbot_state.get("_debug_info"):
            with st.expander("Developer Debug", expanded=False):
                for label, value in st.session_state.chatbot_state["_debug_info"].items():
                    st.write(f"{label}:", value)


def render_quick_reply_controls() -> None:
    """Render live counselling progress and contextual quick-reply option buttons."""
    if st.session_state.counselling_active or st.session_state.messages:
        completed_n, total_n, _, completed_list, pending_list = get_counselling_snapshot()
        if st.session_state.counselling_active or completed_n > 0:
            st.progress(completed_n / total_n, text=f"Counselling progress: {completed_n} of {total_n}")
            st.caption(
                "Completed: " + (", ".join(completed_list) or "None")
                + " · Pending: " + (", ".join(pending_list) or "None")
            )

    if st.session_state.counselling_active:
        profile = st.session_state.counselling_state
        awaiting = profile.get("awaiting")
        options = OPTIONS.get(awaiting, [])
        if options:
            if any(len(opt) > 28 for opt in options):
                for index, option in enumerate(options):
                    if st.button(option, key=f"counselling-option-{awaiting}-{index}", width="stretch"):
                        st.session_state.pending_prompt = option
                        st.rerun()
            else:
                option_columns = st.columns(min(len(options), 4))
                for index, option in enumerate(options):
                    with option_columns[index % len(option_columns)]:
                        if st.button(option, key=f"counselling-option-{awaiting}-{index}", width="stretch"):
                            st.session_state.pending_prompt = option
                            st.rerun()

        recommendations = profile.get("recommendations", [])
        if recommendations:
            visible_end = min(profile.get("recommendation_offset", 0), len(recommendations))
            visible_start = max(0, visible_end - 3)
            if visible_end > visible_start:
                st.markdown("**Select a recommended college or view more**")
                detail_columns = st.columns(min(4, (visible_end - visible_start) + 1))
                for index in range(visible_start, visible_end):
                    record = recommendations[index]
                    with detail_columns[index - visible_start]:
                        if st.button(
                            f"View details · {index + 1}",
                            key=f"counselling-detail-{record.get('code')}-{index}",
                        ):
                            st.session_state.pending_prompt = f"college {index + 1}"
                            st.rerun()
                if visible_end < len(recommendations):
                    with detail_columns[min(3, visible_end - visible_start)]:
                        if st.button("Show more colleges", key="counselling-show-more"):
                            st.session_state.pending_prompt = "show more colleges"
                            st.rerun()
        can_enter_official = (
            profile.get("cutoff_status") in {"preliminary_calculated", "skipped"}
            and profile.get("official_normalized_cutoff") is None
            and (profile.get("complete") or awaiting == "confirmation")
        )
        if profile.get("complete") or can_enter_official:
            with st.container(horizontal=True):
                if profile.get("complete") and st.button("Change preferences", key="counselling-change-preferences"):
                    st.session_state.pending_prompt = "change preferences"
                    st.rerun()
                if can_enter_official and st.button(
                    "Enter official normalized cutoff",
                    key="counselling-enter-official-cutoff",
                ):
                    st.session_state.pending_prompt = "enter official cutoff"
                    st.rerun()
    elif st.session_state.chatbot_state.get("_awaiting_field"):
        awaiting_b = st.session_state.chatbot_state.get("_awaiting_field")
        option_key = {"priorities": "preferences", "confirm": "confirmation"}.get(awaiting_b, awaiting_b)
        b_options = OPTIONS.get(option_key, [])
        if b_options:
            if any(len(opt) > 28 for opt in b_options):
                for index, option in enumerate(b_options):
                    if st.button(option, key=f"chatbot-option-{awaiting_b}-{index}", width="stretch"):
                        st.session_state.pending_prompt = option
                        st.rerun()
            else:
                option_columns = st.columns(min(len(b_options), 4))
                for index, option in enumerate(b_options):
                    with option_columns[index % len(option_columns)]:
                        if st.button(option, key=f"chatbot-option-{awaiting_b}-{index}", width="stretch"):
                            st.session_state.pending_prompt = option
                            st.rerun()
