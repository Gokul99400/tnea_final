import hashlib
import os
import re
import time
import uuid
from typing import Dict, List, Optional, Tuple

import streamlit as st

from chatbot import (
    CANONICAL_COMMUNITIES,
    COLLEGE_INFO,
    DISTRICTS,
    PRIORITY_OPTIONS,
    _short_name,
    calculate_tnea_cutoff,
    calculate_vocational_cutoff,
    compute_counselling_progress,
    format_score_display,
    new_state,
    new_user_profile,
    process_message,
    reset_state,
)
from counselling import (
    OPTIONS,
    CounsellingFlowService,
    new_counselling_state,
    progress,
    start_request,
)
from college_data_service import (
    verified_college_metadata,
    verified_college_page,
    verified_official_website,
)
from pdf_marksheet_service import PDFMarksheetsError, PDFMarksheetsService

DEBUG_PANEL = os.getenv("TNEA_DEBUG", "").strip().lower() in {"1", "true", "yes"}
marksheet_service = PDFMarksheetsService()

st.set_page_config(
    page_title="Saathi | TNEA Counselling Companion",
    page_icon=":material/school:",
    layout="wide",
    initial_sidebar_state="auto",
)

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


def _format_cutoff_snapshot(state: Dict) -> Optional[str]:
    if state.get("official_normalized_cutoff") is not None:
        return f"{state['official_normalized_cutoff']:g}/200 (Official normalized)"
    if state.get("cutoff") is not None:
        return f"{state['cutoff']:g}/200"
    if state.get("preliminary_unnormalized_score") is not None:
        return f"Preliminary {format_score_display(state['preliminary_unnormalized_score'])}/200 (Unnormalized)"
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
            "Cutoff": _format_cutoff_snapshot(profile),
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
        "Cutoff": _format_cutoff_snapshot(b),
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


def _is_dna_value(val: object) -> bool:
    return val is None or str(val).strip().lower() in {"", "none", "null", "n/a", "na", "unavailable", "data not available"}


def _toggle_compare_selection(key: str, label: str, max_items: int = 4) -> None:
    """Safely toggle a college label inside a multiselect comparison list."""
    current = list(st.session_state.get(key) or [])
    if label in current:
        current.remove(label)
    elif len(current) < max_items:
        current.append(label)
    else:
        current = current[-(max_items - 1):] + [label]
    st.session_state[key] = current


def _enrich_display_record(record: Dict, active_profile: Dict, orig_index: int) -> Dict:
    """Normalize recommendation records from either flow with verified COLLEGE_INFO metadata."""
    code = str(record.get("code") or "")
    info = (COLLEGE_INFO or {}).get(code, {}) if code else {}
    full_name = str(record.get("name") or "")
    short_name = _short_name(full_name) if full_name else "College name unavailable"
    raw_address = full_name.split(",", 1)[1].strip() if "," in full_name else ""
    address = info.get("address") if not _is_dna_value(info.get("address")) else (raw_address or "Data not available")

    hist_cutoff = record.get("historical_cutoff")
    if hist_cutoff is None:
        hist_cutoff = record.get("cutoff")

    student_cutoff = record.get("student_cutoff")
    if student_cutoff is None:
        student_cutoff = (
            active_profile.get("official_normalized_cutoff")
            if active_profile.get("official_normalized_cutoff") is not None
            else active_profile.get("cutoff")
        )

    diff = record.get("difference")
    if diff is None and isinstance(student_cutoff, (int, float)) and isinstance(hist_cutoff, (int, float)):
        diff = round(float(student_cutoff) - float(hist_cutoff), 2)

    ownership_raw = verified_college_metadata(info, "ownership")
    ownership = str(ownership_raw) if not _is_dna_value(ownership_raw) else "Data not available"

    auto_raw = info.get("autonomous_status")
    verified_auto = verified_college_metadata(info, "autonomous_status")
    if verified_auto:
        autonomous_label = str(auto_raw)
    else:
        autonomous_label = "Data not available"

    official_website = verified_official_website(info)
    website_verified = official_website is not None
    admission_website = verified_college_page(info, "admission_website")
    contact_page = verified_college_page(info, "contact_page")

    branch = record.get("dataset_branch") or record.get("requested_branch") or record.get("branch") or "Unavailable"
    community = record.get("community") or active_profile.get("category") or "OC"
    admission_year = str(record.get("admission_year") or record.get("year") or "2025")

    return {
        "orig_index": orig_index,
        "code": code or "Unavailable",
        "name": short_name,
        "full_name": full_name or short_name,
        "district": record.get("district") or "Unavailable",
        "address": address,
        "branch": branch,
        "requested_branch": record.get("requested_branch") or branch,
        "community": community,
        "admission_year": admission_year,
        "historical_cutoff": hist_cutoff,
        "student_cutoff": student_cutoff,
        "difference": diff,
        "ownership": ownership,
        "autonomous_label": autonomous_label,
        "official_website": official_website,
        "admission_website": admission_website,
        "contact_page": contact_page,
        "website_verified": website_verified,
        "provenance_status": record.get("provenance_status") or ("VERIFIED" if info.get("verification_status") == "VERIFIED" else "TNEA_2025_LOCAL"),
    }


def render_student_search_summary(active_profile: Dict) -> None:
    """Render structured Student Search Summary metrics."""
    student_cutoff = (
        active_profile.get("official_normalized_cutoff")
        if active_profile.get("official_normalized_cutoff") is not None
        else active_profile.get("cutoff")
    )
    cutoff_display = f"{student_cutoff:g}/200" if isinstance(student_cutoff, (int, float)) else "Not set"
    community_display = active_profile.get("category") or "Not set"
    districts = active_profile.get("districts") or []
    district_display = ", ".join(districts) if districts else (active_profile.get("district") or "Any")
    branches = active_profile.get("branches") or []
    branch_display = ", ".join(branches) if branches else (active_profile.get("branch") or "Any")

    with st.container(border=True):
        st.markdown("#### Student search summary")
        cols = st.columns(5)
        cols[0].metric("Cutoff", cutoff_display)
        cols[1].metric("Community", community_display)
        cols[2].metric("District", district_display)
        cols[3].metric("Branch", branch_display)
        cols[4].metric("Dataset year", "2025")


def render_recommendation_cards(records: List[Dict], key_prefix: str, active_profile: Optional[Dict] = None) -> List[Dict]:
    """Render structured College Recommendation cards with search, filter, sort, and website links."""
    if not records:
        return []

    profile = active_profile or {}
    enriched = [_enrich_display_record(rec, profile, idx + 1) for idx, rec in enumerate(records)]

    st.subheader("College recommendations", divider="blue")
    render_student_search_summary(profile)
    st.caption(
        "UNVERIFIED HISTORICAL DATASET (TNEA 2025): cutoff records are references only; "
        "no admission probability or guarantee is implied. "
        "College website links appear only when official-site evidence is recorded."
    )

    # Interactive search, filter, and sort controls over current matches
    all_districts = sorted({r["district"] for r in enriched if r["district"] != "Unavailable"})
    all_branches = sorted({r["branch"] for r in enriched if r["branch"] != "Unavailable"})
    numeric_cutoffs = [float(r["historical_cutoff"]) for r in enriched if isinstance(r["historical_cutoff"], (int, float))]

    with st.expander("Search, filter & sort results", expanded=False):
        f1, f2, f3 = st.columns([2, 1, 1])
        search_query = f1.text_input(
            "Search colleges by name or code",
            key=f"{key_prefix}-filter-name",
            placeholder="Type college name or TNEA code...",
        ).strip().lower()
        selected_district = f2.selectbox(
            "Filter by district",
            ["All districts"] + all_districts,
            key=f"{key_prefix}-filter-district",
        )
        selected_branch = f3.selectbox(
            "Filter by branch",
            ["All branches"] + all_branches,
            key=f"{key_prefix}-filter-branch",
        )
        f4, f5 = st.columns([2, 1])
        if numeric_cutoffs and min(numeric_cutoffs) < max(numeric_cutoffs):
            min_c, max_c = float(min(numeric_cutoffs)), float(max(numeric_cutoffs))
            cutoff_range = f4.slider(
                "Filter by historical cutoff range",
                min_value=min_c,
                max_value=max_c,
                value=(min_c, max_c),
                step=0.5,
                key=f"{key_prefix}-filter-cutoff-range",
            )
        else:
            cutoff_range = None
            f4.caption("Cutoff range filter applies when multiple cutoffs are returned.")
        sort_option = f5.selectbox(
            "Sort by historical cutoff",
            ["Default match order", "Historical cutoff: high to low", "Historical cutoff: low to high"],
            key=f"{key_prefix}-sort-cutoff",
        )

    filtered = list(enriched)
    if search_query:
        filtered = [
            r for r in filtered
            if search_query in r["full_name"].lower() or search_query in r["name"].lower() or search_query in r["code"].lower()
        ]
    if selected_district != "All districts":
        filtered = [r for r in filtered if r["district"] == selected_district]
    if selected_branch != "All branches":
        filtered = [r for r in filtered if r["branch"] == selected_branch]
    if cutoff_range is not None:
        lo, hi = cutoff_range
        filtered = [
            r for r in filtered
            if r["historical_cutoff"] is None or (lo <= float(r["historical_cutoff"]) <= hi)
        ]

    if sort_option == "Historical cutoff: high to low":
        filtered.sort(key=lambda r: (r["historical_cutoff"] is not None, float(r["historical_cutoff"] or 0.0)), reverse=True)
    elif sort_option == "Historical cutoff: low to high":
        filtered.sort(key=lambda r: (r["historical_cutoff"] is None, float(r["historical_cutoff"] or 0.0)))

    # Reset pagination when underlying result list changes
    result_sig = (len(enriched), enriched[0]["code"] if enriched else "", search_query, selected_district, selected_branch, sort_option)
    limit_key = f"{key_prefix}-cards-limit"
    sig_key = f"{key_prefix}-cards-sig"
    if st.session_state.get(sig_key) != result_sig:
        st.session_state[sig_key] = result_sig
        st.session_state[limit_key] = 6

    if not filtered:
        st.info("No matching colleges meet your current card filter criteria. Clear filters above to view all recommendations.")
        return enriched

    show_limit = int(st.session_state.get(limit_key, 6))
    shown_cards = filtered[:show_limit]
    st.caption(f"Showing {len(shown_cards)} of {len(filtered)} matching results")

    compare_key = f"{key_prefix}-compare-selection"
    selected_compare = set(st.session_state.get(compare_key) or [])

    cols = st.columns(2)
    for card_pos, record in enumerate(shown_cards):
        orig_idx = record["orig_index"]
        code = record["code"]
        hist_str = f"{record['historical_cutoff']:g}" if isinstance(record["historical_cutoff"], (int, float)) else "Unavailable"
        stud_str = f"{record['student_cutoff']:g}" if isinstance(record["student_cutoff"], (int, float)) else "Not provided"
        diff_str = f"{record['difference']:+g}" if isinstance(record["difference"], (int, float)) else "Unavailable"
        compare_label = f"{code} — {record['name']}"

        with cols[card_pos % 2]:
            with st.container(border=True, height="stretch"):
                st.markdown(f"**College {orig_idx} – {record['name']}**")
                st.caption(
                    f"TNEA Code: `{code}` · {record['district']} · "
                    f"{record['ownership']} · {record['autonomous_label']}"
                )
                st.markdown(f"**Address:** {record['address']}")
                st.table(
                    {
                        "Branch": record["branch"],
                        "Community": record["community"],
                        "Admission year": record["admission_year"],
                        f"Historical {record['community']} cutoff": hist_str,
                        "Student cutoff": stud_str,
                        "Cutoff difference": diff_str,
                    },
                    border="horizontal",
                    width="stretch",
                    alt=f"Details for {record['name']} (TNEA code {code})",
                )
                if record["official_website"]:
                    links_md = f"[Visit Official Website]({record['official_website']})"
                    if record["admission_website"]:
                        links_md += f" · [Admissions]({record['admission_website']})"
                    if record["contact_page"]:
                        links_md += f" · [Contact]({record['contact_page']})"
                    st.markdown(f"**Official website:** {links_md}")
                else:
                    st.markdown("**Official website:** Official website not verified")

                act_cols = st.columns(2 if not record["official_website"] else 3)
                if act_cols[0].button(
                    "View details",
                    icon=":material/visibility:",
                    key=f"{key_prefix}-detail-{code}-{orig_idx}-{card_pos}",
                    width="stretch",
                ):
                    st.session_state.pending_prompt = f"college {orig_idx}"
                    st.rerun()

                in_compare = compare_label in selected_compare
                act_cols[1].button(
                    "Remove compare" if in_compare else "Compare",
                    icon=":material/check:" if in_compare else ":material/compare_arrows:",
                    key=f"{key_prefix}-compare-btn-{code}-{orig_idx}-{card_pos}",
                    width="stretch",
                    on_click=_toggle_compare_selection,
                    args=(compare_key, compare_label, 4),
                )

                if record["official_website"]:
                    act_cols[2].link_button(
                        "Visit website",
                        record["official_website"],
                        icon=":material/open_in_new:",
                        width="stretch",
                    )

    if len(filtered) > show_limit:
        if st.button(
            f"Load more colleges ({len(filtered) - show_limit} remaining)",
            icon=":material/expand_more:",
            key=f"{key_prefix}-load-more-cards",
            width="content",
        ):
            st.session_state[limit_key] = show_limit + 6
            st.rerun()

    return enriched


def render_college_comparison(records: List[Dict], key_prefix: str) -> None:
    """Display an interactive 2-to-4 college comparison table with verified website links."""
    if len(records) < 2:
        return
    labels = {
        f"{record.get('code') or 'N/A'} — {record.get('name') or 'College'}": record
        for record in records
    }
    compare_key = f"{key_prefix}-compare-selection"
    if compare_key in st.session_state:
        st.session_state[compare_key] = [
            lbl for lbl in (st.session_state.get(compare_key) or []) if lbl in labels
        ][:min(4, len(labels))]
    selected = st.multiselect(
        "Select 2 to 4 colleges to compare",
        list(labels),
        key=compare_key,
        max_selections=min(4, len(labels)),
    )
    if len(selected) >= 2:
        rows = []
        for label in selected:
            record = labels[label]
            rows.append({
                "College": record.get("name") or "Unavailable",
                "TNEA code": record.get("code") or "Unavailable",
                "District": record.get("district") or "Unavailable",
                "Branch": record.get("branch") or record.get("requested_branch") or "Unavailable",
                "Community": record.get("community") or "Unavailable",
                "Admission year": record.get("admission_year") or "2025",
                "Historical cutoff": (
                    f"{record['historical_cutoff']:g}"
                    if isinstance(record.get("historical_cutoff"), (int, float))
                    else "Unavailable"
                ),
                "Ownership": record.get("ownership") or "Data not available",
                "Autonomous": record.get("autonomous_label") or "Data not available",
                "Official website": record.get("official_website") or "Official website not verified",
            })
        import pandas as pd

        st.markdown("#### College comparison")
        st.dataframe(
            pd.DataFrame(rows),
            hide_index=True,
            width="stretch",
            column_config={
                "Official website": st.column_config.LinkColumn(
                    "Official website",
                    display_text="Visit official website",
                ),
            },
            alt="Comparison of selected TNEA colleges including historical cutoffs and official website links",
        )


def _compact_college_results(message: str) -> str:
    """Keep markdown recommendation tables out of the chat transcript; cards show the rows."""
    has_college_table = "| # | Code |" in message
    has_recommendation_heading = bool(
        re.search(r"^## .*(?:College Recommendations|Top Colleges)", message, re.IGNORECASE | re.MULTILINE)
    )
    if has_college_table or has_recommendation_heading:
        return (
            "Matching colleges are shown in the structured cards below. "
            "Use the result filters, load more colleges, or open a card for full details."
        )
    return message


def submit_turn(user_text: str, flow_service: CounsellingFlowService) -> str:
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
            raw_response = _format_marksheet_review(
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
        raw_response = _confirm_marksheet()
        request_id = str(uuid.uuid4())
        st.session_state.messages.extend([
            {"id": f"{request_id}:user", "role": "user", "content": clean, "local_private": True},
            {"id": f"{request_id}:assistant", "role": "assistant", "content": raw_response, "local_private": True},
        ])
        return raw_response

    if start_request(clean):
        st.session_state.counselling_active = True
        c_state = st.session_state.counselling_state
        b_state = st.session_state.chatbot_state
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
            request_id = str(uuid.uuid4())
            st.session_state.messages.extend([
                {"id": f"{request_id}:user", "role": "user", "content": clean},
                {"id": f"{request_id}:assistant", "role": "assistant", "content": raw_response},
            ])
        else:
            raw_response, updated_history = process_message(
                user_message=clean,
                state=st.session_state.chatbot_state,
                chat_history=st.session_state.messages,
            )
            st.session_state.messages = updated_history
    except Exception as exc:
        if DEBUG_PANEL:
            st.session_state.chatbot_state.setdefault("_debug_info", {})["last_ui_error"] = str(exc)
        raw_response = "I had trouble processing that request. Please try again or simplify your message."
        request_id = str(uuid.uuid4())
        st.session_state.messages.extend([
            {"id": f"{request_id}:user", "role": "user", "content": clean},
            {"id": f"{request_id}:assistant", "role": "assistant", "content": raw_response},
        ])
    sync_user_profile()
    return raw_response


def clear_marksheet_session() -> None:
    """Clear extracted document data and upload deduplication state."""
    st.session_state.processed_upload_sig = None
    st.session_state.marksheet_result = None
    st.session_state.marksheet_error = None
    st.session_state.marksheet_edit_mode = False
    for key in (
        "marksheet_board_choice",
        "marksheet_stream_choice",
        "marksheet-edit-mathematics",
        "marksheet-edit-physics",
        "marksheet-edit-chemistry",
    ):
        st.session_state.pop(key, None)
    st.session_state.marksheet_upload_version += 1


def start_manual_marksheet_entry() -> None:
    """Open editable PCM marksheet fields without requiring a PDF upload."""
    clear_marksheet_session()
    st.session_state.marksheet_result = {
        "board": "Tamil Nadu State Board",
        "stream": "Academic",
        "academic_year": "unavailable",
        "student_name": None,
        "registration_number": None,
        "subjects": {
            key: {
                "obtained_marks": None,
                "maximum_marks": 100,
                "page": None,
                "confidence": None,
                "conflicting_values": [],
                "invalid_values": [],
            }
            for key in ("mathematics", "physics", "chemistry")
        },
        "extraction_method": "manual",
        "ocr_confidence": None,
        "warnings": [],
        "needs_manual_confirmation": True,
        "validation_errors": ["Enter your Mathematics, Physics, and Chemistry marks below."],
        "is_valid": False,
        "confidence": None,
    }
    st.session_state.marksheet_edit_mode = True


def reset_conversation() -> None:
    st.session_state.messages = []
    st.session_state.chatbot_state = new_state()
    st.session_state.counselling_state = new_counselling_state()
    st.session_state.counselling_active = False
    st.session_state.pending_prompt = None
    clear_marksheet_session()
    st.session_state.user_profile = new_user_profile()


def _format_marksheet_review(
    result: Dict,
    board_override: Optional[str] = None,
    stream_override: Optional[str] = None,
) -> str:
    board = board_override or result.get("board", "Unknown")
    stream = stream_override or result.get("stream", "Academic")
    labels = {
        "mathematics": "Mathematics",
        "physics": "Physics",
        "chemistry": "Chemistry",
    }
    lines = [
        "### Marksheet Successfully Processed",
        f"Board: **{board}**",
        f"Stream: **{stream}**",
    ]
    if result.get("student_name"):
        lines.append(f"Student: **{result['student_name']}**")
    if result.get("registration_number"):
        lines.append(f"Register no.: **{result['registration_number']}**")
    lines.extend([
        "",
        "| Subject | Extracted marks |",
        "|---|---:|",
    ])
    for key, label in labels.items():
        record = result["subjects"][key]
        value = record.get("obtained_marks")
        if value is None:
            invalid_vals = record.get("invalid_values") or []
            conflicts = record.get("conflicting_values") or []
            if invalid_vals:
                display = f"Invalid ({', '.join(f'{v:g}' for v in invalid_vals)})"
            elif conflicts:
                display = f"Needs confirmation ({', '.join(str(v) for v in conflicts)})"
            else:
                display = "Not found"
        else:
            display = f"{value:g}/{record.get('maximum_marks', 100):g}"
        lines.append(f"| {label} | {display} |")
    if result.get("extraction_method") == "OCR":
        ocr_conf = result.get("ocr_confidence")
        method = f"OCR (confidence: {ocr_conf:.0%})" if isinstance(ocr_conf, (int, float)) else "OCR"
    elif result.get("extraction_method") == "manual":
        method = "Manual entry"
    elif result.get("source_format") == "text":
        method = "TXT/CSV text extraction"
    else:
        method = "Native PDF text extraction"
    lines.extend(["", f"Extraction method: **{method}**"])
    standard_pcm_maxima = all(
        result["subjects"][key].get("maximum_marks") == 100
        for key in ("mathematics", "physics", "chemistry")
    )
    if stream == "Vocational":
        vocational_marks = result.get("vocational_marks")
        if vocational_marks:
            lines.extend([
                "",
                "Vocational cutoff calculation (not saved until you confirm):",
                f"{vocational_marks['related_subject']:g} + {vocational_marks['vocational_score']:g} = "
                f"**{result['vocational_cutoff_preview']:g}/200**",
            ])
        else:
            lines.extend(["", "Vocational candidates use a separate TNEA calculation. Enter the related engineering subject and vocational theory/practical marks below."])
    elif result.get("is_valid") and board == "Tamil Nadu State Board" and standard_pcm_maxima:
        maths, physics, chemistry = (
            result["subjects"][key]["obtained_marks"]
            for key in ("mathematics", "physics", "chemistry")
        )
        cutoff = calculate_tnea_cutoff(maths, physics, chemistry)
        lines.extend([
            "",
            "Cutoff calculation (not saved until you confirm):",
            f"{maths:g} + ({physics:g}/2) + ({chemistry:g}/2) = **{cutoff:g}/200**",
        ])
    elif result.get("is_valid"):
        lines.extend(["", "For this board, enter your official normalized TNEA cutoff; raw marks are not treated as a final cutoff."])
    elif result.get("validation_errors"):
        lines.extend(["", "Please review the missing, invalid, or conflicting marks before confirming."])
    lines.extend(["", "**Are these marks correct?** Use the confirmation controls below."])
    return "\n".join(lines)


def handle_marksheet_upload(uploaded_file) -> Optional[str]:
    """Extract uploaded marks locally and defer cutoff changes until confirmation."""
    if uploaded_file is None:
        return None

    if uploaded_file.size > marksheet_service.max_pdf_bytes:
        signature = hashlib.sha256(
            f"{uploaded_file.name.lower()}:{uploaded_file.size}".encode("utf-8")
        ).hexdigest()
        if signature == st.session_state.processed_upload_sig:
            return None
        st.session_state.processed_upload_sig = signature
        st.session_state.marksheet_result = None
        st.session_state.marksheet_error = "The uploaded file exceeds the 15 MB upload limit."
        st.session_state.pop("marksheet_board_choice", None)
        st.session_state.pop("marksheet_stream_choice", None)
        return f"Could not process the uploaded marksheet: {st.session_state.marksheet_error}"

    raw_bytes = uploaded_file.getvalue()
    signature = hashlib.sha256(uploaded_file.name.lower().encode("utf-8") + raw_bytes).hexdigest()
    if signature == st.session_state.processed_upload_sig:
        return None

    st.session_state.processed_upload_sig = signature
    st.session_state.marksheet_result = None
    st.session_state.marksheet_error = None
    st.session_state.marksheet_edit_mode = False
    for key in (
        "marksheet_board_choice",
        "marksheet_stream_choice",
        "marksheet-edit-mathematics",
        "marksheet-edit-physics",
        "marksheet-edit-chemistry",
    ):
        st.session_state.pop(key, None)
    filename = uploaded_file.name.lower()

    try:
        with st.spinner("Processing uploaded marksheet..."):
            if filename.endswith(".pdf"):
                result = marksheet_service.extract_marksheet(raw_bytes)
            elif filename.endswith((".txt", ".csv")):
                if len(raw_bytes) > marksheet_service.max_pdf_bytes:
                    raise PDFMarksheetsError("The uploaded file exceeds the 15 MB upload limit.")
                result = marksheet_service.extract_from_text(raw_bytes.decode("utf-8-sig"))
                result["source_format"] = "text"
            else:
                raise PDFMarksheetsError("Unsupported file type. Upload a PDF, TXT, or CSV marksheet.")
    except UnicodeDecodeError:
        st.session_state.marksheet_error = "The TXT or CSV file is not valid UTF-8 text."
        return f"Could not read the marksheet: {st.session_state.marksheet_error} Please enter your marks manually."
    except PDFMarksheetsError as exc:
        st.session_state.marksheet_error = str(exc)
        return f"Could not process the uploaded marksheet: {exc} You can upload another file or enter your marks manually."

    st.session_state.marksheet_result = result
    if not result.get("is_valid") or result.get("extraction_method") == "OCR":
        st.session_state.marksheet_edit_mode = True
    return _format_marksheet_review(result)


def _confirm_marksheet() -> str:
    """Save confirmed marks and only calculate a cutoff when the rules are known."""
    result = st.session_state.marksheet_result
    if not result:
        return "Upload and process a marksheet before confirming marks."

    board = st.session_state.get("marksheet_board_choice", result.get("board", "Unknown"))
    stream = st.session_state.get("marksheet_stream_choice", result.get("stream", "Academic"))
    if board in {"", "Select board", "Unknown"}:
        return "Please select your examination board before confirming the marks."
    if stream != "Vocational" and not result.get("is_valid"):
        return "The marksheet has missing, invalid, or conflicting marks. Edit the values or enter your cutoff manually before confirming."

    subjects = result["subjects"]
    marks = {
        "maths": subjects["mathematics"]["obtained_marks"],
        "physics": subjects["physics"]["obtained_marks"],
        "chemistry": subjects["chemistry"]["obtained_marks"],
    }
    if any(value is None for value in marks.values()) and stream != "Vocational":
        return "The marksheet has missing PCM marks. Edit the values or enter your cutoff manually before confirming."
    marks = {key: float(value) if value is not None else None for key, value in marks.items()}
    board_codes = {
        "Tamil Nadu State Board": "TN_STATE",
        "CBSE": "CBSE",
        "ICSE": "ICSE",
        "Other recognized board": "OTHER",
    }
    board_code = board_codes.get(board)
    if board_code is None:
        return "Please select a recognized examination board before confirming the marks."
    vocational_marks = result.get("vocational_marks")
    if stream == "Vocational":
        if not vocational_marks:
            return "Enter the related engineering subject and vocational theory/practical marks before confirming."
        related = float(vocational_marks["related_subject"])
        vocational_score = float(vocational_marks["vocational_score"])
        if not (0 <= related <= 100 and 0 <= vocational_score <= 100):
            return "Both vocational marks must be between 0 and 100."

    standard_pcm_maxima = all(
        subjects[key].get("maximum_marks") == 100
        for key in ("mathematics", "physics", "chemistry")
    )
    c_state = st.session_state.counselling_state
    b_state = st.session_state.chatbot_state
    if st.session_state.counselling_active:
        c_state["board"] = board_code
        c_state["stream"] = stream
        c_state["marks"] = dict(marks)
        c_state["original_marks"] = dict(marks)
        c_state["cutoff"] = None
        c_state["official_normalized_cutoff"] = None
        c_state["preliminary_unnormalized_score"] = None
        c_state["cutoff_source"] = "confirmed_marksheet"
    b_state.update({
        "board": board_code,
        "stream": stream,
        "maths": marks["maths"],
        "physics": marks["physics"],
        "chemistry": marks["chemistry"],
        "original_marks": dict(marks),
        "cutoff": None,
        "official_normalized_cutoff": None,
        "preliminary_unnormalized_score": None,
        "_cutoff_from_marksheet": True,
        "_provisional_cutoff": stream == "Academic" and board_code != "TN_STATE",
    })

    if stream == "Vocational":
        cutoff = calculate_vocational_cutoff(related, vocational_score)
        if st.session_state.counselling_active:
            c_state["vocational_marks"] = dict(vocational_marks)
            c_state["cutoff"] = cutoff
            c_state["cutoff_status"] = "official_cutoff_provided"
            c_state["cutoff_source"] = "confirmed_vocational_marksheet"
            if c_state.get("awaiting") in {"cutoff", "board", "maths", "physics", "chemistry"}:
                c_state["awaiting"] = "cutoff"
                follow_up = flow_service.handle(f"{cutoff:g}", c_state)
                c_state["cutoff_source"] = "confirmed_vocational_marksheet"
                response = (
                    f"Vocational marks confirmed. **TNEA cutoff: "
                    f"{related:g} + {vocational_score:g} = {cutoff:g}/200.**\n\n{follow_up}"
                )
            else:
                response = (
                    f"Vocational marks confirmed. **TNEA cutoff: "
                    f"{related:g} + {vocational_score:g} = {cutoff:g}/200.** "
                    "Counselling will continue with your current preference question."
                )
        else:
            response = (
                f"Vocational marks confirmed. **TNEA cutoff: "
                f"{related:g} + {vocational_score:g} = {cutoff:g}/200.**"
            )
        b_state["vocational_marks"] = dict(vocational_marks)
        b_state["cutoff"] = cutoff
        b_state["cutoff_status"] = "official_cutoff_provided"
    elif board_code == "TN_STATE" and standard_pcm_maxima:
        cutoff = calculate_tnea_cutoff(marks["maths"], marks["physics"], marks["chemistry"])
        if st.session_state.counselling_active:
            c_state["cutoff"] = cutoff
            c_state["cutoff_status"] = "official_cutoff_provided"
            c_state["cutoff_source"] = "confirmed_marksheet"
            if c_state.get("awaiting") in {"cutoff", "board", "maths", "physics", "chemistry"}:
                c_state["awaiting"] = "cutoff"
                follow_up = flow_service.handle(f"{cutoff:g}", c_state)
                c_state["cutoff_source"] = "confirmed_marksheet"
                response = f"Marks confirmed. **TNEA cutoff: {cutoff:g}/200.**\n\n{follow_up}"
            else:
                response = f"Marks confirmed. **TNEA cutoff: {cutoff:g}/200.** Counselling will continue with your current preference question."
        else:
            response = f"Marks confirmed. **TNEA cutoff: {cutoff:g}/200.**"
        b_state["cutoff"] = cutoff
        b_state["cutoff_status"] = "official_cutoff_provided"
    else:
        status = "awaiting_official_cutoff"
        b_state["cutoff_status"] = status
        if st.session_state.counselling_active:
            c_state["cutoff_status"] = status
            c_state["awaiting"] = "official_cutoff"
            c_state["current_question"] = "official_cutoff"
        if board_code == "TN_STATE":
            response = "Marks confirmed, but the subject maximums are not all 100. I cannot apply the standard Tamil Nadu cutoff formula safely. Please enter the official TNEA cutoff out of 200."
        else:
            response = "Marks confirmed. This board's raw marks cannot be treated as an official normalized TNEA cutoff. Please enter your official TNEA cutoff out of 200 to continue."

    st.session_state.marksheet_result["confirmed"] = True
    st.session_state.marksheet_edit_mode = False
    sync_user_profile()
    return response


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

# Sidebar: Progress tracker, Preference editor, and Marksheet upload
if st.sidebar.button(
    "New conversation",
    icon=":material/add_comment:",
    key="stage6-new-conversation",
    width="stretch",
):
    reset_conversation()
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

    st.markdown("#### Upload marksheet")
    uploaded = st.file_uploader(
        "Upload Class 12 marksheet",
        type=["pdf", "txt", "csv"],
        key=f"marksheet_uploader_{st.session_state.marksheet_upload_version}",
    )
    upload_feedback = handle_marksheet_upload(uploaded)
    if upload_feedback:
        req_id = str(uuid.uuid4())
        st.session_state.messages.append({
            "id": f"{req_id}:assistant",
            "role": "assistant",
            "content": upload_feedback,
            "local_private": True,
        })

    if st.session_state.marksheet_error:
        st.error(st.session_state.marksheet_error)
        if st.button(
            "Enter marks manually",
            key="marksheet-error-manual-entry",
            icon=":material/edit_note:",
            width="stretch",
        ):
            start_manual_marksheet_entry()
            st.rerun()

    result = st.session_state.marksheet_result
    if not result and not st.session_state.marksheet_error:
        if st.button(
            "Enter marks manually",
            key="marksheet-manual-entry",
            icon=":material/edit_note:",
            width="stretch",
        ):
            start_manual_marksheet_entry()
            st.rerun()

    if result:
        board_options = [
            "Select board",
            "Tamil Nadu State Board",
            "CBSE",
            "ICSE",
            "Other recognized board",
        ]
        detected_board = result.get("board", "Unknown")
        default_board = detected_board if detected_board in board_options else "Select board"
        selected_board = st.selectbox(
            "Confirm examination board",
            board_options,
            index=board_options.index(default_board),
            key="marksheet_board_choice",
        )
        stream_options = ["Academic", "Vocational"]
        detected_stream = result.get("stream", "Academic")
        selected_stream = st.selectbox(
            "Examination stream",
            stream_options,
            index=stream_options.index(detected_stream),
            key="marksheet_stream_choice",
        )
        if result.get("confirmed"):
            confirmed_cutoff = (
                st.session_state.counselling_state.get("cutoff")
                if st.session_state.counselling_active
                else st.session_state.chatbot_state.get("cutoff")
            )
            if confirmed_cutoff is not None:
                st.success(f"Confirmed TNEA cutoff: {confirmed_cutoff:g}/200")
            else:
                st.success("Marks confirmed. Enter your official normalized TNEA cutoff to continue.")
        else:
            for warn_msg in result.get("warnings") or []:
                st.warning(warn_msg)
            if not result.get("is_valid") and result.get("validation_errors"):
                st.warning(" ".join(result["validation_errors"]))
            elif result.get("extraction_method") == "OCR":
                st.info("Scanned PDF processed via OCR. Verify or edit the extracted marks, then confirm.")
            elif result.get("is_valid"):
                st.success("Marks extracted from PDF. Verify and confirm below.")

        st.markdown(_format_marksheet_review(result, selected_board, selected_stream))
        if selected_stream == "Vocational" and not result.get("confirmed"):
            with st.form("marksheet_vocational_form"):
                related_subject = st.text_input(
                    "Related engineering subject mark (/100)",
                    value=str((result.get("vocational_marks") or {}).get("related_subject", "")),
                    key="marksheet-related-subject",
                )
                vocational_score = st.text_input(
                    "Vocational theory and practical mark (/100)",
                    value=str((result.get("vocational_marks") or {}).get("vocational_score", "")),
                    key="marksheet-vocational-score",
                )
                calculate_vocational = st.form_submit_button("Calculate vocational cutoff")
            if calculate_vocational:
                try:
                    related_value = float(related_subject)
                    vocational_value = float(vocational_score)
                    preview = calculate_vocational_cutoff(related_value, vocational_value)
                except ValueError as exc:
                    st.error(f"Enter valid vocational marks from 0 to 100: {exc}")
                else:
                    result["vocational_marks"] = {
                        "related_subject": related_value,
                        "vocational_score": vocational_value,
                    }
                    result["vocational_cutoff_preview"] = preview
                    st.rerun()
        if st.session_state.marksheet_edit_mode and not result.get("confirmed"):
            with st.form("marksheet_edit_form"):
                edit_values = {}
                for key, label in (
                    ("mathematics", "Mathematics"),
                    ("physics", "Physics"),
                    ("chemistry", "Chemistry"),
                ):
                    record = result["subjects"][key]
                    default_value = "" if record.get("obtained_marks") is None else str(record["obtained_marks"])
                    edit_values[key] = st.text_input(
                        f"{label} marks",
                        value=default_value,
                        placeholder=f"0 to {record.get('maximum_marks', 100)}",
                        key=f"marksheet-edit-{key}",
                    )
                apply_marks = st.form_submit_button("Apply edited marks")
            if apply_marks:
                try:
                    edited = {}
                    for key, value in edit_values.items():
                        parsed_value = float(value)
                        maximum = float(result["subjects"][key].get("maximum_marks", 100))
                        if not 0 <= parsed_value <= maximum:
                            raise ValueError(f"{key.title()} must be between 0 and {maximum:g}.")
                        edited[key] = parsed_value
                except ValueError as exc:
                    st.error(f"Please enter valid marks for all three subjects: {exc}")
                else:
                    for key, value in edited.items():
                        result["subjects"][key].update({
                            "obtained_marks": value,
                            "page": None,
                            "confidence": 1.0,
                            "conflicting_values": [],
                            "invalid_values": [],
                        })
                    result["is_valid"] = True
                    result["validation_errors"] = []
                    result["warnings"] = []
                    result["needs_manual_confirmation"] = True
                    result["confirmed"] = False
                    result["student_edited"] = True
                    st.session_state.marksheet_edit_mode = False
                    st.rerun()

        if not result.get("confirmed"):
            action_columns = st.columns(2)
            valid_marks = (
                bool(result.get("vocational_marks"))
                if selected_stream == "Vocational"
                else bool(result.get("is_valid"))
            )
            valid_to_confirm = valid_marks and selected_board != "Select board"
            if action_columns[0].button("Confirm Marks", key="marksheet-confirm", disabled=not valid_to_confirm):
                response = _confirm_marksheet()
                req_id = str(uuid.uuid4())
                st.session_state.messages.append({
                    "id": f"{req_id}:assistant",
                    "role": "assistant",
                    "content": response,
                    "local_private": True,
                })
                st.rerun()
            if action_columns[1].button("Edit Marks", key="marksheet-edit"):
                st.session_state.marksheet_edit_mode = True
                st.rerun()
            action_columns = st.columns(2)
            if action_columns[0].button("Upload Another Marksheet", key="marksheet-another"):
                clear_marksheet_session()
                st.rerun()
            if action_columns[1].button("Enter Cutoff Manually", key="marksheet-manual-cutoff"):
                st.session_state.pending_prompt = (
                    "enter official cutoff"
                    if st.session_state.counselling_active
                    else "I already know my cutoff"
                )
                st.rerun()
        else:
            if not st.session_state.counselling_active and st.button(
                "Find matching colleges",
                key="marksheet-find-colleges",
                icon=":material/search:",
                type="primary",
                width="stretch",
            ):
                st.session_state.pending_prompt = "Start counselling"
                st.rerun()
            action_columns = st.columns(2)
            if action_columns[0].button("Upload Another Marksheet", key="marksheet-another"):
                clear_marksheet_session()
                st.rerun()
            if st.session_state.get("marksheet_board_choice") != "Tamil Nadu State Board" and action_columns[1].button(
                "Enter Cutoff Manually",
                key="marksheet-confirmed-manual-cutoff",
            ):
                st.session_state.pending_prompt = (
                    "enter official cutoff"
                    if st.session_state.counselling_active
                    else "I already know my cutoff"
                )
                st.rerun()

    st.divider()
    st.markdown("#### ⚙️ Quick Edit Preferences")
    with st.form("quick_edit_preferences", clear_on_submit=False):
        cutoff_input = st.text_input(
            "Cutoff (0–200)",
            value=str(
                st.session_state.counselling_state.get("cutoff")
                if st.session_state.counselling_active
                else (st.session_state.chatbot_state.get("cutoff") or "")
            ) if (st.session_state.counselling_state.get("cutoff") if st.session_state.counselling_active else st.session_state.chatbot_state.get("cutoff")) is not None else "",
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
                from college_data_service import get_nearby_districts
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
            from chatbot import extract_branch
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
        sync_user_profile()
        st.rerun()

    if st.button("Restart Counselling", key="sidebar-restart"):
        st.session_state.counselling_active = True
        opening = flow_service.start(st.session_state.counselling_state)
        st.session_state.chatbot_state = new_state()
        st.session_state.user_profile = new_user_profile()
        clear_marksheet_session()
        st.session_state.messages = [{"id": str(uuid.uuid4()), "role": "assistant", "content": opening}]
        sync_user_profile()
        st.rerun()

# Chat input
followup_slot = st.bottom.empty()
chat_prompt = st.chat_input(
    "Ask Saathi about TNEA counselling, colleges or cutoff",
    submit_mode="disable",
)

# Welcome screen when conversation has not started yet
start_counselling_clicked = False
if not st.session_state.messages and not chat_prompt and not st.session_state.pending_prompt:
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
    if selected_suggestion:
        chat_prompt = suggestions[selected_suggestion]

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

# Render existing conversation history
for message in st.session_state.messages:
    avatar = ":material/robot:" if message["role"] == "assistant" else ":material/person:"
    with st.chat_message(message["role"], avatar=avatar):
        st.markdown(_compact_college_results(message["content"]))
        evidence = message.get("rag_evidence") if message["role"] == "assistant" else None
        if evidence:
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

# Process any newly submitted chat input OR queued quick-reply prompt
active_prompt = chat_prompt or st.session_state.pending_prompt
st.session_state.pending_prompt = None
if active_prompt:
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(active_prompt)
    with st.chat_message("assistant", avatar=":material/robot:"):
        message_placeholder = st.empty()
        raw_response = submit_turn(active_prompt, flow_service)
        full_response = ""
        display_response = _compact_college_results(raw_response)
        words = display_response.split(" ")
        if len(words) <= 120:
            for chunk in words:
                full_response += chunk + " "
                time.sleep(0.004)
                message_placeholder.markdown(full_response + "▍")
        message_placeholder.markdown(display_response)

        if st.session_state.messages:
            latest = st.session_state.messages[-1]
            evidence = latest.get("rag_evidence") if latest.get("role") == "assistant" else None
            if evidence:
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

        if DEBUG_PANEL and st.session_state.chatbot_state.get("_debug_info"):
            with st.expander("Developer Debug", expanded=False):
                for label, value in st.session_state.chatbot_state["_debug_info"].items():
                    st.write(f"{label}:", value)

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

# Live Progress & Contextual Quick-Reply Buttons BELOW the latest assistant message
if st.session_state.counselling_active or st.session_state.messages:
    completed_n, total_n, param_map, completed_list, pending_list = get_counselling_snapshot()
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
            if can_enter_official and st.button("Enter official normalized cutoff", key="counselling-enter-official-cutoff"):
                st.session_state.pending_prompt = "enter official cutoff"
                st.rerun()
elif st.session_state.chatbot_state.get("_awaiting_field"):
    awaiting_b = st.session_state.chatbot_state.get("_awaiting_field")
    b_options = OPTIONS.get(awaiting_b, [])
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
