"""Sidebar profile tracker, marksheet uploader, and preference editor UI."""

from __future__ import annotations

import uuid
from typing import Callable, Dict, List, Optional, Tuple

import streamlit as st

from core.chatbot import (
    DISTRICTS,
    PRIORITY_OPTIONS,
    compute_counselling_progress,
    extract_branch,
    new_state,
    new_user_profile,
)
from core.counselling_flow import progress
from frontend.components.marksheet_upload import (
    clear_marksheet_session,
    render_marksheet_sidebar_section,
)
from services.college_data_service import get_nearby_districts


def format_cutoff_snapshot(state: Dict) -> Optional[str]:
    """Return human-readable cutoff display string from state."""
    if state.get("official_normalized_cutoff") is not None:
        return f"{state['official_normalized_cutoff']:g}/200 (Official normalized)"
    if state.get("cutoff") is not None:
        return f"{state['cutoff']:g}/200"
    if state.get("preliminary_unnormalized_score") is not None:
        return f"{round(float(state['preliminary_unnormalized_score']), 2):g}/200 (Preliminary)"
    if state.get("cutoff_status") == "skipped":
        return "Skipped"
    return None


def get_counselling_snapshot() -> Tuple[int, int, Dict[str, Optional[str]], List[str], List[str]]:
    """Return progress count, total (6), parameter values map, completed keys, and pending keys."""
    if st.session_state.counselling_active:
        profile = st.session_state.counselling_state
        completed_count, total_count = progress(profile)
        priorities_val = (
            None
            if profile.get("preferences") is None
            else (", ".join(profile.get("preferences") or []) or "No specific preference")
        )
        param_map = {
            "Cutoff": format_cutoff_snapshot(profile),
            "Category": profile.get("category"),
            "District": profile.get("district"),
            "Branch": profile.get("branch"),
            "College type": profile.get("college_type"),
            "Priorities": priorities_val,
        }
        completed_fields = [k for k, v in param_map.items() if v not in (None, "")]
        pending_fields = [k for k, v in param_map.items() if v in (None, "")]
        return completed_count, total_count, param_map, completed_fields, pending_fields

    summary = compute_counselling_progress(st.session_state.chatbot_state)
    b = st.session_state.chatbot_state
    priorities_val = (
        "No specific preference"
        if "priorities" in summary["completed"] and not b.get("priorities")
        else (", ".join(b.get("priorities") or []) or None)
    )
    college_type_val = None
    if b.get("ownership") or b.get("college_type") or b.get("autonomous") is not None:
        parts = [p for p in (b.get("ownership"), b.get("college_type")) if p]
        if b.get("autonomous") is True:
            parts.append("Autonomous")
        elif b.get("autonomous") is False:
            parts.append("Non-Autonomous")
        college_type_val = " · ".join(parts) if parts else "Any"
    param_map = {
        "Cutoff": format_cutoff_snapshot(b),
        "Category": b.get("category"),
        "District": (
            f"Nearby {b['district']}"
            if b.get("nearby_districts") and b.get("district")
            else b.get("district")
        ),
        "Branch": b.get("branch"),
        "College type": college_type_val,
        "Priorities": priorities_val,
    }
    completed_fields = [k for k, v in param_map.items() if v not in (None, "")]
    pending_fields = [k for k, v in param_map.items() if v in (None, "")]
    return summary["completed_count"], summary["total_count"], param_map, completed_fields, pending_fields


def render_sidebar(
    flow_service,
    on_reset: Callable[[], None],
    on_sync_profile: Callable[[], None],
) -> None:
    """Render the full Saathi sidebar."""
    if st.sidebar.button(
        "New conversation",
        icon=":material/add_comment:",
        key="stage6-new-conversation",
        width="stretch",
    ):
        on_reset()
        st.rerun()

    with st.sidebar:
        st.markdown("### Saathi")
        st.caption("TNEA counselling assistant")

        st.markdown("#### Student profile")
        completed_n, total_n, param_map, completed_list, pending_list = get_counselling_snapshot()
        if st.session_state.counselling_active or completed_n > 0:
            st.progress(completed_n / total_n, text=f"Counselling progress: {completed_n} / {total_n}")
            st.caption(
                f"Completed: {', '.join(completed_list) or 'None'}\n\n"
                f"Pending: {', '.join(pending_list) or 'None'}"
            )
        st.table(
            {
                label: (value if value not in (None, "") else "Not provided")
                for label, value in param_map.items()
            },
            border="horizontal",
            width="stretch",
        )

        render_marksheet_sidebar_section(flow_service, on_sync_profile)

        st.divider()
        st.markdown("#### ⚙️ Quick Edit Preferences")
        with st.form("quick_edit_preferences", clear_on_submit=False):
            current_cutoff = (
                st.session_state.counselling_state.get("cutoff")
                if st.session_state.counselling_active
                else st.session_state.chatbot_state.get("cutoff")
            )
            cutoff_input = st.text_input(
                "Cutoff (0–200)",
                value=str(current_cutoff) if current_cutoff is not None else "",
                placeholder="e.g. 170 or leave blank",
            )
            cat_choices = ["Keep current", "OC", "BC", "BCM", "MBC/DNC", "SC", "SCA", "ST"]
            cat_input = st.selectbox("Community Category", cat_choices)
            dist_choices = ["Keep current", "Any"] + sorted(DISTRICTS)
            dist_input = st.selectbox("Preferred District", dist_choices)
            nearby_only = st.checkbox("Include nearby districts (using selected district)")
            branch_input = st.text_input("Preferred Branch", placeholder="e.g. CSE, ECE, AI & DS, Any")
            type_choices = ["Keep current", "Any", "Government", "Government Aided", "Private", "Autonomous", "Non-Autonomous"]
            type_input = st.selectbox("College Type", type_choices)
            pri_input = st.multiselect("Priorities", PRIORITY_OPTIONS)
            apply_edits = st.form_submit_button("Apply Preferences")

        if apply_edits:
            target_c = st.session_state.counselling_state
            target_b = st.session_state.chatbot_state
            if cutoff_input.strip():
                try:
                    val = float(cutoff_input.strip())
                    if 0 <= val <= 200:
                        rounded_val = round(val, 2)
                        target_c["cutoff"] = rounded_val
                        target_c["official_normalized_cutoff"] = rounded_val
                        target_c["cutoff_source"] = "official_normalized"
                        target_c["cutoff_status"] = "official_cutoff_provided"
                        target_b["cutoff"] = rounded_val
                        target_b["official_normalized_cutoff"] = rounded_val
                        target_b["cutoff_status"] = "official_cutoff_provided"
                    else:
                        st.warning("Cutoff must be between 0 and 200.")
                except ValueError:
                    st.warning("Cutoff must be numeric.")
            if cat_input != "Keep current":
                mapped_cat = "MBC" if cat_input == "MBC/DNC" else cat_input
                target_c["category"] = mapped_cat
                target_b["category"] = mapped_cat
            if dist_input != "Keep current":
                if nearby_only and dist_input != "Any":
                    nb = get_nearby_districts(dist_input)
                    target_c["nearby_base_district"] = dist_input
                    target_c["nearby_districts"] = nb
                    target_c["district"] = f"Nearby {dist_input}"
                    target_b["district"] = dist_input
                    target_b["nearby_districts"] = nb
                else:
                    target_c["district"] = dist_input
                    target_c["nearby_districts"] = []
                    target_c["nearby_base_district"] = None
                    target_b["district"] = None if dist_input == "Any" else dist_input
                    target_b["nearby_districts"] = []
            if branch_input.strip():
                resolved_branch = "Any" if branch_input.strip().lower() in {"any", "any branch"} else extract_branch(branch_input)
                if resolved_branch:
                    target_c["branch"] = resolved_branch
                    target_b["branch"] = None if resolved_branch == "Any" else resolved_branch
            if type_input != "Keep current":
                target_c["college_type"] = type_input
                if type_input in {"Government", "Government Aided", "Private"}:
                    target_b["ownership"] = type_input
                elif type_input == "Autonomous":
                    target_b["autonomous"] = True
                elif type_input == "Non-Autonomous":
                    target_b["autonomous"] = False
                elif type_input == "Any":
                    target_b["ownership"] = None
                    target_b["autonomous"] = None
            if pri_input:
                target_c["preferences"] = list(pri_input)
                target_b["priorities"] = list(pri_input)
            target_c["recommendations"] = []
            target_c["recommendation_offset"] = 0
            on_sync_profile()
            st.rerun()

        if st.button("Restart Counselling", key="sidebar-restart"):
            st.session_state.counselling_active = True
            opening = flow_service.start(st.session_state.counselling_state)
            st.session_state.chatbot_state = new_state()
            st.session_state.user_profile = new_user_profile()
            clear_marksheet_session()
            st.session_state.messages = [{"id": str(uuid.uuid4()), "role": "assistant", "content": opening}]
            on_sync_profile()
            st.rerun()
