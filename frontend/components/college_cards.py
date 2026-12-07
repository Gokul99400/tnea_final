"""College recommendation cards, student search summary, and comparison table UI."""

from __future__ import annotations

import re
from typing import Dict, List, Optional

import pandas as pd
import streamlit as st

from core.chatbot import COLLEGE_INFO
from services.college_data_service import (
    _format_fee_summary,
    _format_hostel_summary,
    get_verified_autonomous_bool,
    verified_college_metadata,
    verified_college_page,
    verified_official_website,
)
from utils.helpers import is_dna_value, short_name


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
    college_short = short_name(full_name) if full_name else "College name unavailable"
    raw_address = full_name.split(",", 1)[1].strip() if "," in full_name else ""
    address = info.get("address") if not is_dna_value(info.get("address")) else (raw_address or "Data not available")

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

    ownership_raw = (
        verified_college_metadata(info, "ownership_type")
        or verified_college_metadata(info, "ownership")
    )
    ownership = str(ownership_raw) if not is_dna_value(ownership_raw) else "Data not available"

    auto_bool = get_verified_autonomous_bool(info)
    if auto_bool is True:
        autonomous_label = "Autonomous"
    elif auto_bool is False:
        autonomous_label = "Non-Autonomous"
    else:
        auto_raw = info.get("autonomous_status")
        verified_auto = verified_college_metadata(info, "autonomous_status")
        autonomous_label = str(auto_raw) if verified_auto else "Data not available"

    official_website = verified_official_website(info)
    website_verified = official_website is not None
    admission_website = verified_college_page(info, "admission_website")
    contact_page = verified_college_page(info, "contact_page")
    contact_info = str(verified_college_metadata(info, "contact_details") or "Data Not Available")
    tuition_fees = _format_fee_summary(verified_college_metadata(info, "tuition_fees"))
    hostel = _format_hostel_summary(verified_college_metadata(info, "hostel_availability"))

    branch = record.get("dataset_branch") or record.get("requested_branch") or record.get("branch") or "Unavailable"
    community = record.get("community") or active_profile.get("category") or "OC"
    admission_year = str(record.get("admission_year") or record.get("year") or "2025")

    return {
        "orig_index": orig_index,
        "code": code or "Unavailable",
        "name": college_short,
        "full_name": full_name or college_short,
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
        "contact_info": contact_info,
        "tuition_fees": tuition_fees,
        "hostel": hostel,
        "website_verified": website_verified,
        "provenance_status": record.get("provenance_status")
        or ("VERIFIED" if info.get("verification_status") == "VERIFIED" else "TNEA_2025_LOCAL"),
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


def render_recommendation_cards(
    records: List[Dict],
    key_prefix: str,
    active_profile: Optional[Dict] = None,
) -> List[Dict]:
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

    all_districts = sorted({r["district"] for r in enriched if r["district"] != "Unavailable"})
    all_branches = sorted({r["branch"] for r in enriched if r["branch"] != "Unavailable"})
    numeric_cutoffs = [
        float(r["historical_cutoff"])
        for r in enriched
        if isinstance(r["historical_cutoff"], (int, float))
    ]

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
            if search_query in r["full_name"].lower()
            or search_query in r["name"].lower()
            or search_query in r["code"].lower()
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
        filtered.sort(
            key=lambda r: (r["historical_cutoff"] is not None, float(r["historical_cutoff"] or 0.0)),
            reverse=True,
        )
    elif sort_option == "Historical cutoff: low to high":
        filtered.sort(key=lambda r: (r["historical_cutoff"] is None, float(r["historical_cutoff"] or 0.0)))

    result_sig = (
        len(enriched),
        enriched[0]["code"] if enriched else "",
        search_query,
        selected_district,
        selected_branch,
        sort_option,
    )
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
        hist_str = (
            f"{record['historical_cutoff']:g}"
            if isinstance(record["historical_cutoff"], (int, float))
            else "Unavailable"
        )
        stud_str = (
            f"{record['student_cutoff']:g}"
            if isinstance(record["student_cutoff"], (int, float))
            else "Not provided"
        )
        diff_str = (
            f"{record['difference']:+g}"
            if isinstance(record["difference"], (int, float))
            else "Unavailable"
        )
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

                st.caption(
                    f"Contact: {record['contact_info']} · "
                    f"Tuition fees: {record['tuition_fees']} · "
                    f"Hostel: {record['hostel']}"
                )

                st.caption(
                    f"**Contact:** {record['contact_info']} · "
                    f"**Fees:** {record['tuition_fees']} · "
                    f"**Hostel:** {record['hostel']}"
                )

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


def compact_college_results(message: str) -> str:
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
