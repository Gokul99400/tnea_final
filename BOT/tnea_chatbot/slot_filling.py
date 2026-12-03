"""Dynamic slot-filling priorities for Stage 4."""

from __future__ import annotations

from typing import Dict, List, Optional


QUESTIONS = {
    "cutoff": "What is your official normalized TNEA cutoff mark? You may say `skip` if unavailable.",
    "community": "Which community category do you belong to: OC, BC, BCM, MBC, SC, SCA, or ST?",
    "branch": "Which engineering branch or branches are you interested in?",
    "district": "Which district would you prefer, or say Any district?",
    "admission_year": "Which admission-year reference would you like: only 2025 is currently available.",
}


def missing_slots(intent: str, state: Dict) -> List[str]:
    if intent in {
        "GENERAL_TNEA_QUESTION", "COUNSELLING_PROCEDURE_QUERY",
        "DOCUMENT_REQUIREMENT_QUERY", "HELP_REQUEST", "GOODBYE",
    }:
        return []
    if intent not in {
        "ELIGIBILITY_QUERY", "COLLEGE_SEARCH", "BRANCH_SEARCH",
        "DISTRICT_SEARCH", "CUTOFF_QUERY",
    }:
        return []

    missing: List[str] = []
    cutoff = state.get("official_normalized_cutoff")
    if cutoff is None:
        cutoff = state.get("cutoff")
    status = str(state.get("cutoff_status") or "")
    if cutoff is None and status not in {"skipped", "preliminary_calculated"}:
        missing.append("cutoff")

    community = state.get("category") or state.get("community")
    if not community:
        missing.append("community")
    branches = state.get("branches") or ([state["branch"]] if state.get("branch") else [])
    if not branches:
        missing.append("branch")
    if intent in {"DISTRICT_SEARCH"} and not state.get("district") and not state.get("districts"):
        missing.append("district")
    return missing


def next_slot(intent: str, state: Dict) -> Optional[str]:
    missing = missing_slots(intent, state)
    return missing[0] if missing else None


def question_for_slot(slot: str) -> str:
    return QUESTIONS.get(slot, f"Please provide {slot}.")
