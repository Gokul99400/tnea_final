"""Safe follow-up and reference resolution using prior conversation context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import re

from entity_extractor import extract_entities


@dataclass
class FollowUpResolution:
    kind: str
    updates: Dict
    clarification: Optional[str] = None
    message: Optional[str] = None


ORDINALS = {
    "first": 1, "1st": 1, "second": 2, "2nd": 2,
    "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "two": 2,
}


def resolve_follow_up(text: str, state: Dict) -> FollowUpResolution:
    low = re.sub(r"\s+", " ", (text or "").lower().strip())
    extraction = extract_entities(text)
    entities = extraction.entities

    if re.fullmatch(r"(?:more|show more|next|show next|next page)", low):
        if not state.get("last_recommendations") and not state.get("recommendations"):
            return FollowUpResolution(
                "clarification", {}, "No previous recommendation list is available. Which college search should I run?"
            )
        return FollowUpResolution("more_results", {})

    if re.search(r"\b(?:compare|comparison)\b", low):
        indices: List[int] = []
        for ordinal, index in ORDINALS.items():
            if re.search(r"\b" + re.escape(ordinal) + r"\b", low):
                indices.append(index)
        indices.extend(
            int(value)
            for value in re.findall(r"\b([1-9]|1[0-9]|20)\b", low)
            if int(value) not in indices
        )
        if indices:
            return FollowUpResolution("compare_indices", {"indices": indices[:3]})
        if not state.get("last_recommendations"):
            return FollowUpResolution(
                "clarification", {}, "No previous recommendation list is available. Name or code the colleges you want to compare."
            )
        return FollowUpResolution("compare_request", {})

    for ordinal, index in ORDINALS.items():
        if re.search(r"\b(?:explain|what about|tell me about)\b.*\b" + re.escape(ordinal) + r"\b", low):
            if not state.get("last_recommendations"):
                return FollowUpResolution(
                    "clarification", {}, "No previous recommendation list is available. Name or code the college you mean."
                )
            if 1 <= index <= len(state["last_recommendations"]):
                code = state["last_recommendations"][index - 1].get("code")
                return FollowUpResolution("explain_college", {"college_code": code})

    if "district" in entities and re.search(
        r"\b(?:what about|how about|change|correct|not chennai|not coimbatore|actually|i meant)\b",
        low,
    ):
        district = entities["district"].value
        return FollowUpResolution(
            "district_change",
            {"district": district},
            message=f"Keeping your other preferences unchanged, I will change the district to {district}.",
        )

    if re.search(r"\b(?:what about|how about)\b", low):
        district_match = re.search(
            r"\b(?:what about|how about)\s+(?:in\s+)?([a-z][a-z\s]+)",
            low,
        )
        if district_match:
            candidate = district_match.group(1).strip().title()
            if "district" not in entities:
                return FollowUpResolution(
                    "clarification",
                    {},
                    f"I am not sure whether `{candidate}` is a district. Please name a Tamil Nadu district.",
                )

    if re.search(r"\b(?:change|use|i meant|correct)\b.*\b(?:community|mbc|bc|bcm|sc|sca|st|oc)\b", low):
        if "community" in entities:
            community = entities["community"].value
            return FollowUpResolution(
                "community_change",
                {"community": community},
                message=f"Keeping your other preferences unchanged, I will change the community to {community}.",
            )

    if re.search(r"\b(?:change|add|remove|i meant|prefer)\b.*\b(?:branch|cse|ece|eee|it|ai|mechanical)\b", low):
        if "branches" in entities:
            return FollowUpResolution(
                "branch_change",
                {"branches": entities["branches"].value},
                message="Keeping your other preferences unchanged, I will update the branch preference.",
            )

    if re.search(r"\b(?:actually|i meant|change|correct)\b.*\b(?:cutoff|marks)\b", low):
        if "cutoff" in entities:
            return FollowUpResolution(
                "cutoff_change",
                {"cutoff": entities["cutoff"].value},
                message="Keeping your other preferences unchanged, I will update the cutoff.",
            )

    if re.search(r"\b(?:go back|previous)\b", low):
        if not state.get("_conversation_metadata", {}).get("undo"):
            return FollowUpResolution(
                "clarification", {}, "No previous preference change is available to undo."
            )
        return FollowUpResolution("undo_change", {})

    if re.search(r"\b(?:only|show)\b.*\bgovernment\b", low):
        return FollowUpResolution("ownership_change", {"ownership": "Government"})
    if re.search(r"\b(?:only|show)\b.*\bnon[- ]?autonomous\b", low):
        return FollowUpResolution("autonomous_change", {"autonomous": False})
    if re.search(r"\b(?:only|show)\b.*\bautonomous\b", low):
        return FollowUpResolution("autonomous_change", {"autonomous": True})

    return FollowUpResolution("unresolved", {})
