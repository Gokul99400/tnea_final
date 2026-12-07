"""Question-first counselling flow backed by the local TNEA dataset."""

import re
from typing import Dict, List, Optional, Sequence, Tuple

from core import chatbot
from core.eligibility_engine import answer_eligibility_query, is_brochure_eligibility_query
from services.college_data_service import (
    DNA,
    _format_fee_summary,
    _format_hostel_summary,
    _format_placement_summary,
    get_nearby_districts,
    verified_college_metadata,
    verified_college_page,
    verified_official_website,
)
from utils.helpers import verified_or_dna as _verified_or_dna


QUESTIONS = {
    "cutoff": "What is your TNEA cutoff mark?",
    "board": "Which board did you study under?",
    "cbse_cutoff_choice": "Do you know your official normalized TNEA cutoff mark?",
    "official_cutoff": "Please enter your official normalized TNEA cutoff mark out of 200 (for example, 175.5).",
    "cutoff_mismatch_choice": "Would you like me to calculate your preliminary unnormalized score from these marks, or would you like to enter your official normalized cutoff out of 200?",
    "category": "Which community category do you belong to? (OC, BC, BCM, MBC, SC, SCA, ST)",
    "district": "Which district would you prefer? You can name a district, choose nearby districts, or say Any.",
    "branch": (
        "Which engineering branch(es) are you interested in? "
        "For example: CSE, IT, AI & DS, AI & ML, ECE, EEE, Mechanical, multiple like CSE and ECE, or Any branch."
    ),
    "college_type": "What type of college would you prefer? (Government, Government Aided, Private, Autonomous, Non-Autonomous, Any)",
    "preferences": (
        "What matters most when selecting a college? You can choose multiple: "
        "placement, affordable fees, infrastructure, faculty, hostel, reputation, distance, "
        "or no specific preference. Type Skip if you prefer."
    ),
}

MARK_FIELDS = ("maths", "physics", "chemistry")
MARK_LABELS = {"maths": "Mathematics", "physics": "Physics", "chemistry": "Chemistry"}
MARK_STATUS = {
    "maths": "awaiting_mathematics",
    "physics": "awaiting_physics",
    "chemistry": "awaiting_chemistry",
}

OPTIONS = {
    "cutoff": ["I already know my cutoff", "I don't know", "Help me calculate", "Skip"],
    "board": ["Tamil Nadu State Board", "CBSE", "ICSE", "Other recognized board"],
    "cbse_cutoff_choice": [
        "Yes, I know my official normalized cutoff.",
        "No, calculate my preliminary score using my raw marks.",
        "Skip the cutoff calculation and continue counselling.",
    ],
    "official_cutoff": ["Skip cutoff calculation"],
    "cutoff_mismatch_choice": [
        "Calculate preliminary score.",
        "Enter official normalized cutoff.",
        "Skip cutoff and continue counselling.",
    ],
    "category": ["OC", "BC", "BCM", "MBC/DNC", "SC", "SCA", "ST"],
    "district": ["Chennai", "Coimbatore", "Any district", "Nearby districts"],
    "branch": ["CSE", "Information Technology", "AI & DS", "AI & ML", "ECE", "EEE", "Any branch"],
    "college_type": ["Government", "Government Aided", "Autonomous", "Non-Autonomous", "Private", "Any"],
    "preferences": [
        "Placement opportunities",
        "Affordable fees",
        "Good infrastructure",
        "Good faculty",
        "Hostel facilities",
        "College reputation",
        "Short distance from home",
        "No specific preference",
        "Done",
    ],
    "confirmation": ["Confirm and Find Colleges", "Edit Preferences", "Start Again"],
}

PREFERENCE_PATTERNS = {
    "Placement opportunities": r"\bplacements?\b|\brecruiters?\b|\bjob opportunities\b",
    "Affordable fees": r"\bfees?\b|\baffordable\b|\blow[- ]cost\b",
    "Good infrastructure": r"\binfrastructure\b|\blabs?\b",
    "Good faculty": r"\bfaculty\b|\bteaching\b",
    "Hostel facilities": r"\bhostels?\b|\baccommodation\b",
    "College reputation": r"\breputation\b|\bprestige\b",
    "Short distance from home": r"\bdistance\b|\bnearby\b|\bclose to home\b",
}


def new_counselling_state() -> Dict:
    return {
        "started": False,
        "cutoff": None,
        "marks": {"maths": None, "physics": None, "chemistry": None},
        "original_marks": {"maths": None, "physics": None, "chemistry": None},
        "preliminary_unnormalized_score": None,
        "official_normalized_cutoff": None,
        "cutoff_source": None,
        "cutoff_status": "not_provided",
        "current_question": None,
        "board": None,
        "stream": None,
        "category": None,
        "community": None,
        "district": None,
        "nearby_base_district": None,
        "nearby_districts": [],
        "branch": None,
        "preferred_branches": [],
        "college_type": None,
        "preferences": None,
        "selected_college": None,
        "recommendations": [],
        "recommendation_offset": 0,
        "awaiting": None,
        "complete": False,
        "nearby_note": False,
        "last_input": None,
        "last_response": None,
    }


def _reset_cutoff_data(state: Dict) -> None:
    """Clear cutoff and marks calculation fields when switching boards."""
    state["cutoff"] = None
    state["marks"] = {"maths": None, "physics": None, "chemistry": None}
    state["original_marks"] = {"maths": None, "physics": None, "chemistry": None}
    state["preliminary_unnormalized_score"] = None
    state["official_normalized_cutoff"] = None
    state["cutoff_source"] = None
    state["cutoff_status"] = "not_provided"
    state["recommendations"] = []
    state["recommendation_offset"] = 0
    state["selected_college"] = None


def _cutoff_step_done(state: Dict) -> bool:
    return (
        state.get("cutoff") is not None
        or state.get("official_normalized_cutoff") is not None
        or state.get("cutoff_status") in {"preliminary_calculated", "official_cutoff_provided", "skipped"}
    )


def _next_unanswered_field(state: Dict) -> Optional[str]:
    if not _cutoff_step_done(state):
        return "cutoff"
    for field in ("category", "district", "branch", "college_type", "preferences"):
        if state.get(field) is None:
            return field
    return None


def _set_awaiting(state: Dict, awaiting: Optional[str], current_question: Optional[str] = None) -> None:
    state["awaiting"] = awaiting
    state["current_question"] = current_question or awaiting


def _apply_mark_updates(state: Dict, updates: Dict[str, Tuple[float, float]]) -> Optional[str]:
    """Validate and apply (obtained, max_marks) subject updates without mutating on error."""
    for field, (obtained, max_marks) in updates.items():
        ok, err = chatbot.validate_subject_mark(MARK_LABELS[field], obtained, max_marks)
        if not ok:
            return err

    marks = state.setdefault("marks", {"maths": None, "physics": None, "chemistry": None})
    orig = state.setdefault("original_marks", {"maths": None, "physics": None, "chemistry": None})
    for field, (obtained, max_marks) in updates.items():
        orig[field] = {"obtained": float(obtained), "max": float(max_marks)}
        marks[field] = round((float(obtained) / float(max_marks)) * 100.0, 6)
    return None


def _finalize_marks_score(state: Dict) -> str:
    """Compute preliminary CBSE score or TN State Board cutoff once all three marks exist."""
    marks = state["marks"]
    m, p, c = marks["maths"], marks["physics"], marks["chemistry"]
    board = state.get("board")

    if board == "CBSE" or (board in {"ICSE", "Other recognized board"} and state.get("cutoff_status") != "official_cutoff_provided"):
        prelim = chatbot.calculate_preliminary_score(m, p, c)
        state["preliminary_unnormalized_score"] = prelim
        if state.get("official_normalized_cutoff") is None:
            state["cutoff"] = None
            state["cutoff_source"] = "preliminary_unnormalized"
            state["cutoff_status"] = "preliminary_calculated"
        state["awaiting"] = None
        return chatbot.format_preliminary_score_message(prelim, m, p, c, board=board)

    co = chatbot.calculate_tnea_cutoff(m, p, c)
    state["cutoff"] = co
    state["cutoff_source"] = "calculated"
    state["cutoff_status"] = "official_cutoff_provided"
    state["awaiting"] = None
    return (
        f"Your calculated cutoff is **{co:g}/200**.\n\n"
        f"Mathematics {m:g} + Physics {p:g}/2 + "
        f"Chemistry {c:g}/2 = **{co:g}/200**."
    )


def _extract_board_choice(text: str) -> Optional[str]:
    lower = text.lower().strip()
    num_map = {
        "1": "Tamil Nadu State Board",
        "2": "CBSE",
        "3": "ICSE",
        "4": "Other recognized board",
    }
    if lower in num_map:
        return num_map[lower]
    if re.search(r"\b(?:cbse|central\s+board)\b", lower):
        return "CBSE"
    if re.search(r"\b(?:icse|isc|isce)\b", lower):
        return "ICSE"
    if re.search(r"\b(?:tamil\s*nadu|tn)\b.*\b(?:state\s*)?board\b|\bstate\s*board\b", lower):
        return "Tamil Nadu State Board"
    if re.search(r"\bother\b|\brecognis?ed\b", lower):
        return "Other recognized board"
    return None


def _board_selection_prompt(state: Dict, board_name: str) -> str:
    if board_name == "Tamil Nadu State Board":
        _set_awaiting(state, "maths", "mathematics")
        state["cutoff_status"] = "awaiting_mathematics"
        return "What is your Class 12 Mathematics mark out of 100?"
    if board_name == "CBSE":
        _set_awaiting(state, "cbse_cutoff_choice", "cbse_cutoff_choice")
        state["cutoff_status"] = "not_provided"
        return (
            "CBSE students may need to follow the applicable TNEA normalization procedure. "
            "Your raw CBSE marks cannot automatically be treated as the official normalized TNEA cutoff.\n\n"
            "This app does not have the required official maxima for your admission year, so it cannot calculate an official normalized score.\n\n"
            "Do you know your official normalized TNEA cutoff mark?\n\n"
            "1. Yes, I know my official normalized cutoff.\n"
            "2. No, calculate my preliminary score using my raw marks.\n"
            "3. Skip the cutoff calculation and continue counselling."
        )
    _set_awaiting(state, "official_cutoff", "official_cutoff")
    state["cutoff_status"] = "awaiting_official_cutoff"
    return (
        f"For {board_name} candidates, TNEA applies board normalization using the applicable admission-year rules and relevant subject maxima. "
        "This app does not have verified calculation rules or the required official maxima, so it cannot calculate an official normalized score.\n\n"
        "Please enter your official normalized TNEA cutoff out of 200, or type **Skip** to continue counselling."
    )


def _extract_explicit_cutoff_value(text: str) -> Optional[float]:
    match = re.search(
        r"\b(?:official(?:\s+normalized)?\s+)?(?:cut[\s-]?off|cutoff)\s*(?:is|to|=|:)?\s*(-?\d+(?:\.\d+)?)",
        text,
        re.IGNORECASE,
    )
    if match:
        return float(match.group(1))
    return None


class ContextManager:
    """Extract and preserve only explicitly supplied counselling preferences."""

    @staticmethod
    def update(state: Dict, text: str, awaiting: Optional[str] = None) -> Optional[str]:
        lower = text.lower().strip()
        if awaiting == "board":
            detected_stream = chatbot.extract_stream(text)
            if detected_stream:
                state["stream"] = detected_stream
            board_choice = _extract_board_choice(text)
            if not board_choice:
                if detected_stream == "Vocational":
                    return (
                        "Vocational is an educational stream rather than an examination board. "
                        "Which board did you study under? Please choose Tamil Nadu State Board, CBSE, ICSE, or Other recognized board."
                    )
                return "Please choose 1. Tamil Nadu State Board, 2. CBSE, 3. ICSE, or 4. Other recognized board."
            if state.get("board") and state.get("board") != board_choice:
                _reset_cutoff_data(state)
            state["board"] = board_choice
            return _board_selection_prompt(state, board_choice)

        if awaiting == "cbse_cutoff_choice":
            if lower in {"1", "yes"} or "yes" in lower or "know my official" in lower:
                _set_awaiting(state, "official_cutoff", "official_cutoff")
                state["cutoff_status"] = "awaiting_official_cutoff"
                return QUESTIONS["official_cutoff"]
            if lower in {"2", "no"} or "preliminary" in lower or "raw" in lower or "calculate" in lower:
                _set_awaiting(state, "maths", "mathematics")
                state["cutoff_status"] = "awaiting_mathematics"
                return "Enter your Mathematics mark out of 100 (for example, 85)."
            if lower in {"3", "skip"} or "skip" in lower or "continue counselling" in lower or "continue counseling" in lower:
                state["cutoff"] = None
                state["official_normalized_cutoff"] = None
                state["preliminary_unnormalized_score"] = None
                state["cutoff_source"] = "skipped"
                state["cutoff_status"] = "skipped"
                _set_awaiting(state, None)
                return None
            return (
                "Please choose:\n"
                "1. Yes, I know my official normalized cutoff.\n"
                "2. No, calculate my preliminary score using my raw marks.\n"
                "3. Skip the cutoff calculation and continue counselling."
            )

        if awaiting == "official_cutoff":
            if lower in {"skip", "skip cutoff calculation", "skip calculation"}:
                state["cutoff"] = None
                state["official_normalized_cutoff"] = None
                state["cutoff_source"] = "skipped"
                state["cutoff_status"] = "skipped"
                _set_awaiting(state, None)
                return None

            pcm_pairs = chatbot.extract_pcm_marks_with_max(text, allow_single_letter_space=True)
            named_updates = {k: v for k, v in pcm_pairs.items() if v is not None}
            if named_updates:
                err = _apply_mark_updates(state, named_updates)
                if err:
                    return err
                if all(state["marks"].get(f) is not None for f in MARK_FIELDS):
                    _set_awaiting(state, "cutoff_mismatch_choice", "cutoff_mismatch_choice")
                    return chatbot.format_cutoff_mismatch_prompt(state["marks"])
                missing_lbls = [
                    MARK_LABELS[f] for f in MARK_FIELDS if state["marks"].get(f) is None
                ]
                saved_lbls = ", ".join(
                    f"{MARK_LABELS[f]}: {state['marks'][f]:g}/100"
                    for f in MARK_FIELDS if state["marks"].get(f) is not None
                )
                return (
                    f"I saved your subject marks ({saved_lbls}).\n\n"
                    "These are raw subject marks, not your official normalized TNEA cutoff.\n\n"
                    f"Enter your remaining subject mark(s) ({', '.join(missing_lbls)}) to calculate a preliminary score, "
                    "or enter your official normalized cutoff out of 200."
                )

            parsed = chatbot.extract_single_mark_with_max(text)
            if parsed is None:
                cutoff = _extract_cutoff_value(text)
                if cutoff is None:
                    return "Please enter a valid official normalized TNEA cutoff between 0 and 200, or type Skip."
                val, max_v = cutoff, 200.0
            else:
                val, max_v = parsed
                if max_v not in {100.0, 200.0}:
                    return "Please enter your official normalized TNEA cutoff out of 200 (between 0 and 200)."
            if not 0 <= val <= 200:
                return "Please enter a valid official normalized TNEA cutoff between 0 and 200."
            state["official_normalized_cutoff"] = val
            state["cutoff"] = val
            state["cutoff_source"] = "official_normalized"
            state["cutoff_status"] = "official_cutoff_provided"
            _set_awaiting(state, None)
            return None

        if awaiting == "cutoff_mismatch_choice":
            if lower in {"1", "yes"} or "preliminary" in lower or "calculate" in lower:
                return _finalize_marks_score(state)
            if lower == "2" or "official" in lower or "enter official" in lower:
                _set_awaiting(state, "official_cutoff", "official_cutoff")
                state["cutoff_status"] = "awaiting_official_cutoff"
                return QUESTIONS["official_cutoff"]
            if lower in {"3", "skip"} or "skip" in lower or "continue" in lower:
                state["cutoff"] = None
                state["official_normalized_cutoff"] = None
                state["cutoff_source"] = "skipped"
                state["cutoff_status"] = "skipped"
                _set_awaiting(state, None)
                return None
            # Allow correcting one of the detected marks right here
            pcm_pairs = chatbot.extract_pcm_marks_with_max(text, allow_single_letter_space=True)
            named_updates = {k: v for k, v in pcm_pairs.items() if v is not None}
            if named_updates:
                err = _apply_mark_updates(state, named_updates)
                if err:
                    return err
                if all(state["marks"].get(f) is not None for f in MARK_FIELDS):
                    return chatbot.format_cutoff_mismatch_prompt(state["marks"])
            return (
                "Please choose:\n"
                "1. Calculate preliminary score.\n"
                "2. Enter official normalized cutoff.\n"
                "3. Skip cutoff and continue counselling."
            )

        if awaiting in MARK_FIELDS:
            supplied_pairs = chatbot.extract_pcm_marks_with_max(text, allow_single_letter_space=True)
            named_updates = {k: v for k, v in supplied_pairs.items() if v is not None}
            if named_updates:
                err = _apply_mark_updates(state, named_updates)
                if err:
                    return err
            else:
                single = chatbot.extract_single_mark_with_max(text)
                if single is None:
                    return f"Please enter a valid number for {MARK_LABELS[awaiting]} (0 to 100)."
                err = _apply_mark_updates(state, {awaiting: single})
                if err:
                    return err

            missing = next((field for field in MARK_FIELDS if state["marks"].get(field) is None), None)
            if missing:
                _set_awaiting(state, missing, MARK_LABELS[missing].lower())
                state["cutoff_status"] = MARK_STATUS[missing]
                if len(named_updates) >= 2:
                    entered = ", ".join(f"{MARK_LABELS[k]} = {state['marks'][k]:g}" for k in MARK_FIELDS if state["marks"].get(k) is not None)
                    return f"Saved {entered}. Enter your {MARK_LABELS[missing]} mark out of 100."
                if awaiting not in named_updates and named_updates:
                    updated_lbl = ", ".join(f"{MARK_LABELS[k]} = {state['marks'][k]:g}" for k in named_updates)
                    return f"Updated {updated_lbl}. Enter your {MARK_LABELS[missing]} mark out of 100."
                return f"Enter your {MARK_LABELS[missing]} mark out of 100."

            return _finalize_marks_score(state)

        explicit_cutoff = _extract_explicit_cutoff_value(text)
        if awaiting == "cutoff":
            if lower == "skip":
                state["cutoff"] = None
                state["official_normalized_cutoff"] = None
                state["preliminary_unnormalized_score"] = None
                state["cutoff_source"] = "skipped"
                state["cutoff_status"] = "skipped"
                return None
            cutoff = explicit_cutoff if explicit_cutoff is not None else _extract_cutoff_value(text)
            if cutoff is not None:
                if not 0 <= cutoff <= 200:
                    return "Please enter a valid TNEA cutoff between 0 and 200."
                state["cutoff"] = cutoff
                state["official_normalized_cutoff"] = cutoff
                state["cutoff_source"] = "manual"
                state["cutoff_status"] = "official_cutoff_provided"
            elif re.fullmatch(r"-?\d+(?:\.\d+)?", lower):
                return "Please enter a valid TNEA cutoff between 0 and 200."
            else:
                return "Please enter a valid TNEA cutoff mark between 0 and 200, or say **I don't know**."
        elif explicit_cutoff is not None:
            if not 0 <= explicit_cutoff <= 200:
                return "Please enter a valid TNEA cutoff between 0 and 200."
            state["cutoff"] = explicit_cutoff
            state["official_normalized_cutoff"] = explicit_cutoff
            state["cutoff_source"] = "official_normalized"
            state["cutoff_status"] = "official_cutoff_provided"

        category = chatbot.extract_category(text)
        if category:
            state["category"] = category
            state["community"] = category
        elif awaiting == "category" and lower not in {"skip", "any", "any category"}:
            return "I couldn't identify that category. Please choose OC, BC, BCM, MBC/DNC, SC, SCA, or ST."

        if awaiting == "nearby_district":
            base = chatbot.extract_district(text)
            if base and base != "Any":
                nearby = get_nearby_districts(base)
                state["nearby_base_district"] = base
                state["nearby_districts"] = nearby
                state["district"] = f"Nearby {base}"
                state["nearby_note"] = False
                state["awaiting"] = None
                return None
            return "Please name a valid Tamil Nadu district (for example: Chennai, Coimbatore, Madurai, Salem, or Tiruchirappalli)."

        district = chatbot.extract_district(text)
        nearby_req = bool(re.search(r"\bnearby\s*(?:districts?|to)?\b|\bnear me\b", lower))
        if nearby_req:
            base = (
                district if (district and district != "Any")
                else state.get("nearby_base_district")
                or (state.get("district") if state.get("district") not in (None, "Any") and not str(state.get("district")).startswith("Nearby ") else None)
            )
            if base:
                nearby = get_nearby_districts(base)
                state["nearby_base_district"] = base
                state["nearby_districts"] = nearby
                state["district"] = f"Nearby {base}"
                state["nearby_note"] = False
            else:
                state["awaiting"] = "nearby_district"
                return "Which Tamil Nadu district would you like nearby districts around? (For example: Chennai, Coimbatore, Madurai, Salem, or Tiruchirappalli)"
        elif district and district != "Any":
            state["district"] = district
            state["nearby_base_district"] = None
            state["nearby_districts"] = []
            state["nearby_note"] = False
        elif re.search(r"\b(?:any|all|no)\s+districts?\b", lower):
            state["district"] = "Any"
            state["nearby_base_district"] = None
            state["nearby_districts"] = []
            state["nearby_note"] = False

        branches = chatbot.extract_branches(text)
        if branches:
            state["preferred_branches"] = branches
            state["branch"] = ", ".join(branches) if len(branches) > 1 else branches[0]
        elif re.search(r"\b(?:any|all|no)\s+branches?\b", lower):
            state["preferred_branches"] = []
            state["branch"] = "Any"

        ownership = chatbot.extract_ownership(text)
        autonomous = chatbot.extract_autonomous(text)
        if ownership:
            state["college_type"] = ownership
        elif autonomous is True:
            state["college_type"] = "Autonomous"
        elif autonomous is False:
            state["college_type"] = "Non-Autonomous"
        elif re.search(r"\bany\s+(?:college\s+)?type\b|\bno preference\b", lower):
            state["college_type"] = "Any"

        preference_prompt = awaiting == "preferences" or bool(
            re.search(r"\b(?:prefer|preference|priority|priorities|most important|care about)\b", lower)
        )
        found_preferences = [
            label
            for label, pattern in PREFERENCE_PATTERNS.items()
            if preference_prompt and re.search(pattern, lower)
        ]
        if found_preferences:
            current = state.get("preferences") or []
            state["preferences"] = list(dict.fromkeys(current + found_preferences))
        elif "no specific preference" in lower or lower == "skip":
            state["preferences"] = []
        elif awaiting == "preferences" and lower in {"done", "that's all", "thats all", "no more"}:
            state["preferences"] = state.get("preferences") or []

        if awaiting == "district" and state.get("district") is None and lower not in {"skip", "any"}:
            return "Please name a Tamil Nadu district, choose Nearby districts, or say Any."
        if awaiting == "branch" and state.get("branch") is None and lower not in {"skip", "any"}:
            unsupported = chatbot.extract_unsupported_branch_request(text)
            if unsupported:
                return (
                    f"**{unsupported}** is not available in the TNEA dataset. "
                    "Please choose a listed branch or say Any branch."
                )
            return (
                "That branch isn't recognized or is not available in the TNEA dataset. "
                "Please use a listed branch name/abbreviation or say Any branch."
            )
        if awaiting == "college_type" and state.get("college_type") is None and lower not in {"skip", "any"}:
            return "Please choose Government, Government Aided, Private, Autonomous, Non-Autonomous, or Any."

        if lower in {"skip", "any"}:
            if awaiting == "district":
                state["district"] = "Any"
            elif awaiting == "branch":
                state["preferred_branches"] = []
                state["branch"] = "Any"
            elif awaiting == "college_type":
                state["college_type"] = "Any"
            elif awaiting == "preferences":
                state["preferences"] = []

        return None


def _website_markdown(info: Dict, short: bool = False) -> str:
    """Return a clickable official website only when explicit source evidence matches."""
    url = verified_official_website(info)
    if url:
        if short:
            from urllib.parse import urlparse
            host = (urlparse(url).netloc or url).replace("www.", "")
            return f"[{host}]({url})"
        return f"[Visit Official Website ({url})]({url})"
    return "Official website not verified"


class CollegeRecommendationService:
    """Filter local historical cutoffs and enrich with verified college data."""

    @staticmethod
    def _parse_college_type_filters(college_type: Optional[str]) -> Tuple[Optional[str], Optional[bool]]:
        if not college_type or college_type == "Any":
            return None, None
        lower = college_type.lower()
        ownership = None
        if "government aided" in lower or "aided" in lower:
            ownership = "Government Aided"
        elif "government" in lower:
            ownership = "Government"
        elif "private" in lower or "self-financing" in lower:
            ownership = "Private"
        autonomous = None
        if "non-autonomous" in lower or "non autonomous" in lower:
            autonomous = False
        elif "autonomous" in lower:
            autonomous = True
        return ownership, autonomous

    @staticmethod
    def find(state: Dict) -> List[Dict]:
        nearby_list = list(state.get("nearby_districts") or [])
        district_val = state.get("district")
        if nearby_list or (isinstance(district_val, str) and district_val.startswith("Nearby ")):
            district_filter = None
        else:
            district_filter = None if district_val in {None, "Any"} else district_val

        ownership, autonomous = CollegeRecommendationService._parse_college_type_filters(
            state.get("college_type")
        )
        compatible_cutoff = chatbot.has_compatible_cutoff(state)
        cutoff_val = (
            (state.get("official_normalized_cutoff") if state.get("official_normalized_cutoff") is not None else state.get("cutoff"))
            if compatible_cutoff
            else None
        )
        pref_branches = list(state.get("preferred_branches") or [])
        branch_val = state.get("branch")
        search_state = {
            "cutoff": cutoff_val,
            "official_normalized_cutoff": state.get("official_normalized_cutoff"),
            "cutoff_status": state.get("cutoff_status"),
            "cutoff_source": state.get("cutoff_source"),
            "category": state.get("category"),
            "district": district_filter,
            "districts": nearby_list,
            "branch": None if branch_val in {None, "Any"} or len(pref_branches) > 1 else branch_val,
            "branches": pref_branches,
            "ownership": ownership,
            "college_type": None,
            "autonomous": autonomous,
            "priorities": list(state.get("preferences") or []),
        }
        matches = chatbot.filter_and_rank(search_state, limit=9999, with_reach=True)
        by_college: Dict[str, Dict] = {}
        for record in matches:
            code = str(record.get("code", ""))
            if code and code not in by_college:
                by_college[code] = record
        return list(by_college.values())

    @staticmethod
    def render(state: Dict, offset: int = 0, limit: int = 3) -> str:
        all_results = CollegeRecommendationService.find(state)
        state["recommendations"] = all_results
        shown = all_results[offset:offset + limit]
        state["recommendation_offset"] = offset + len(shown)
        if not shown:
            if offset:
                return "There are no more matching colleges. You can change a preference to search again."
            return (
                "I couldn't find colleges matching all selected preferences in the TNEA 2025 records "
                "(including verified ownership/autonomous filters where requested). "
                "Try changing the district, branch, college type (or set College Type to Any), or cutoff."
            )

        compatible_cutoff = chatbot.has_compatible_cutoff(state)
        student_cutoff = (
            (state.get("official_normalized_cutoff") if state.get("official_normalized_cutoff") is not None else state.get("cutoff"))
            if compatible_cutoff
            else None
        )
        lines = [
            "## 🎓 College recommendations",
            f"**Cutoff:** {chatbot.format_score_display(student_cutoff) + '/200' if student_cutoff is not None else 'Not provided'} | "
            f"**Community:** {state.get('category', 'Not set')} | "
            f"**District:** {state.get('district', 'Any')} | "
            f"**Branch:** {state.get('branch', 'Any')} | "
            f"**Dataset year:** 2025",
            f"Based on TNEA 2025 {state['category']} closing cutoffs. Showing {len(shown)} of {len(all_results)} matches.",
        ]
        if not compatible_cutoff:
            prelim = state.get("preliminary_unnormalized_score")
            if prelim is not None:
                lines.extend([
                    "",
                    f"> ⚠️ **Recommendations based on cutoff eligibility cannot yet be reliably calculated:** "
                    f"Your score (**{chatbot.format_score_display(prelim)}/200**) is a **preliminary unnormalized CBSE score** and cannot be directly compared against normalized TNEA 2025 historical closing cutoffs. "
                    "The colleges below are filtered only by your community, district, and branch preferences for reference. You can enter your **official normalized cutoff** anytime (e.g., `my official cutoff is 175`).",
                ])
            else:
                lines.extend([
                    "",
                    "> ℹ️ **Recommendations based on cutoff eligibility cannot yet be reliably calculated:** "
                    "No compatible official TNEA cutoff was provided. The colleges below are filtered only by your preferences for reference. You can enter your **official normalized cutoff** anytime (e.g., `my official cutoff is 175`).",
                ])
        lines.append("")
        college_info_db = getattr(chatbot, "COLLEGE_INFO", {}) or {}
        selected_priorities = set(state.get("preferences") or [])
        for index, record in enumerate(shown, offset + 1):
            code = str(record.get("code", ""))
            info = college_info_db.get(code, {})
            cutoff = record.get("cutoff")
            ownership = _verified_or_dna(verified_college_metadata(info, "ownership"))
            auto_status = _verified_or_dna(verified_college_metadata(info, "autonomous_status"))
            tuition = _verified_or_dna(
                _format_fee_summary(verified_college_metadata(info, "tuition_fees"))
            )
            full_name = record.get("name", "")
            raw_address = full_name.split(",", 1)[1].strip() if "," in full_name else "Data not available"
            address = _verified_or_dna(info.get("address"))
            if address == "Data not available":
                address = raw_address
            website_md = _website_markdown(info)
            admission_url = verified_college_page(info, "admission_website")
            contact_url = verified_college_page(info, "contact_page")
            extra_links = []
            if admission_url:
                extra_links.append(f"[Admissions]({admission_url})")
            if contact_url:
                extra_links.append(f"[Contact]({contact_url})")
            lines.extend([
                f"### {index}. {chatbot._short_name(record.get('name', 'Unknown'))}",
                f"- **College code:** `{code or 'Data not available'}`",
                f"- **District:** {record.get('district', 'Data not available')}",
                f"- **Address:** {address}",
                f"- **Branch:** {record.get('branch', 'Data not available')}",
                f"- **Ownership:** {ownership} | **Autonomous:** {auto_status}",
                f"- **Official website:** {website_md}" + (f" ({' · '.join(extra_links)})" if extra_links else ""),
                f"- **Annual tuition fee:** {tuition}",
                f"- **Historical closing cutoff ({state['category']}):** {cutoff:g}" if cutoff is not None else "- **Historical closing cutoff:** Data not available",
            ])
            if compatible_cutoff and student_cutoff is not None:
                gap = cutoff - student_cutoff if cutoff is not None else None
                gap_text = f"{gap:+.1f}" if gap is not None else "Data not available"
                chance = chatbot.chance_label(student_cutoff, cutoff)
                lines.extend([
                    f"- **Closing cutoff − your cutoff:** {gap_text}",
                    f"- **Historical estimate:** {chance}",
                ])
            else:
                lines.append("- **Cutoff eligibility comparison:** Not available (official normalized cutoff required)")
            placement = verified_college_metadata(info, "placement_statistics")
            pct_s, avg_s, high_s, rec_s, yr_s = _format_placement_summary(placement)
            if selected_priorities:
                notes = []
                if "Placement opportunities" in selected_priorities or "College reputation" in selected_priorities:
                    avg_v = _verified_or_dna(avg_s)
                    pct_v = _verified_or_dna(pct_s)
                    yr_v = _verified_or_dna(yr_s)
                    if avg_v != "Data not available" or pct_v != "Data not available":
                        notes.append(f"Placements ({yr_v}): {pct_v}, {avg_v}")
                if "Hostel facilities" in selected_priorities:
                    hostel = _verified_or_dna(
                        _format_hostel_summary(verified_college_metadata(info, "hostel_availability"))
                    )
                    if hostel != "Data not available":
                        notes.append(f"Hostel: {hostel}")
                if "Affordable fees" in selected_priorities and tuition != "Data not available":
                    notes.append(f"Fee: {tuition}")
                if notes:
                    lines.append(f"- **Priority highlights:** {' | '.join(notes)}")
            lines.append("")

        if state.get("nearby_districts"):
            lines.append(
                f"_Nearby district search ({state.get('nearby_base_district')}) included: "
                f"{', '.join(state['nearby_districts'])}._"
            )
        if state.get("preferences"):
            lines.extend([
                "",
                "Verified placement/fee/hostel details are shown above for verified colleges; "
                "unverified colleges are marked **Data not available** and are never guessed.",
            ])
        lines.extend([
            "",
            "Which college would you like to know more about? Choose a number, name, or code.",
        ])
        if state["recommendation_offset"] < len(all_results):
            lines.append("You can also ask to **show more colleges**.")
        lines.append(
            "_Historical cutoffs are estimates only; they do not guarantee admission._"
        )
        return "\n".join(lines)


class CollegeDetailsService:
    """Render college profile and admission facts backed by verified data and TNEA cutoffs."""

    @staticmethod
    def render(code: str, state: Dict) -> str:
        records = chatbot.find_by_code(code)
        if not records:
            return f"I couldn't find college code `{code}` in the TNEA data."

        first = records[0]
        college_info_db = getattr(chatbot, "COLLEGE_INFO", {}) or {}
        info = college_info_db.get(str(code), {})
        placement_value = verified_college_metadata(info, "placement_statistics")
        placement = placement_value if isinstance(placement_value, dict) else {}
        hostel_value = verified_college_metadata(info, "hostel_availability")
        hostel_obj = hostel_value if isinstance(hostel_value, dict) else {}

        name = chatbot._short_name(first.get("name", "Unknown"))
        full_name = first.get("name", "")
        raw_address = full_name.split(",", 1)[1].strip() if "," in full_name else "Data not available"
        address = _verified_or_dna(info.get("address"))
        if address == "Data not available":
            address = raw_address
        branches = sorted({row.get("branch") for row in records if row.get("branch")})
        relevant = [row for row in records if row.get("branch") in branches]

        website_md = _website_markdown(info)
        admission_url = verified_college_page(info, "admission_website")
        contact_url = verified_college_page(info, "contact_page")
        lines = [
            f"## 🏫 {name}",
            "",
            "### College profile",
            f"- **College code:** `{code}`",
            f"- **Location / district:** {first.get('district', 'Data not available')}",
            f"- **Ownership type:** {_verified_or_dna(verified_college_metadata(info, 'ownership'))}",
            f"- **Autonomous status:** {_verified_or_dna(verified_college_metadata(info, 'autonomous_status'))}",
            f"- **Address:** {address}",
            f"- **Official website:** {website_md}",
            f"- **Admissions page:** {f'[Visit Admissions Page ({admission_url})]({admission_url})' if admission_url else 'Data not available'}",
            f"- **Contact page:** {f'[Visit Contact Page ({contact_url})]({contact_url})' if contact_url else 'Data not available'}",
            f"- **Contact information:** {_verified_or_dna(verified_college_metadata(info, 'contact_details'))}",
            f"- **Tuition fees (annual):** {_verified_or_dna(_format_fee_summary(verified_college_metadata(info, 'tuition_fees')))}",
            f"- **Hostel fees:** {_verified_or_dna(hostel_obj.get('annual_hostel_fee'))}",
            "",
            "### Admission information",
        ]
        if branches:
            lines.append(f"- **Available branches:** {', '.join(branches)}")
            lines.append(f"- **Courses represented in TNEA records:** {', '.join(branches)}")
        else:
            lines.append("- **Available branches:** Data not available")
            lines.append("- **Courses represented in TNEA records:** Data not available")
        lines.extend([
            "",
            "| Branch | Community | Historical closing cutoff | Your cutoff difference | Chance estimate |",
            "|:--|:--|--:|--:|:--|",
        ])
        student_cutoff = (
            (state.get("official_normalized_cutoff") if state.get("official_normalized_cutoff") is not None else state.get("cutoff"))
            if chatbot.has_compatible_cutoff(state)
            else None
        )
        for row in sorted(relevant, key=lambda item: (item.get("branch", ""), item.get("community", ""))):
            cutoff = row.get("cutoff")
            is_student_category = row.get("community") == state.get("category")
            diff = student_cutoff - cutoff if student_cutoff is not None and cutoff is not None and is_student_category else None
            diff_text = f"{diff:+.1f}" if diff is not None else "Data not available"
            chance = chatbot.chance_label(student_cutoff, cutoff) if is_student_category else "Data not available"
            lines.append(
                f"| {row.get('branch', 'Data not available')} | "
                f"{row.get('community', 'Data not available')} | "
                f"{cutoff:g} | {diff_text} | {chance} |"
                if cutoff is not None
                else f"| {row.get('branch', 'Data not available')} | {row.get('community', 'Data not available')} | Data not available | {diff_text} | {chance} |"
            )

        recruiters_raw = placement.get("recruiters")
        recruiters_str = (
            ", ".join(recruiters_raw)
            if isinstance(recruiters_raw, list) and recruiters_raw
            else _verified_or_dna(recruiters_raw)
        )
        academic_year = _verified_or_dna(placement.get("academic_year"))
        placement_fields = [
            ("Placement year", academic_year),
            ("Placement percentage", _verified_or_dna(placement.get("placement_percentage"))),
            ("Highest salary package", _verified_or_dna(placement.get("highest_package"))),
            ("Average salary package", _verified_or_dna(placement.get("average_package"))),
            ("Median salary package", _verified_or_dna(placement.get("median_package"))),
            ("Recruiters", recruiters_str),
            ("Internship opportunities", _verified_or_dna(placement.get("internship_info"))),
            ("Laboratory facilities", "Data not available"),
            ("Library", "Data not available"),
            ("Hostel availability", _verified_or_dna(_format_hostel_summary(hostel_value))),
            ("Transport facilities", "Data not available"),
            ("Campus facilities", "Data not available"),
        ]
        for label, val in placement_fields:
            lines.append(f"- **{label}:** {val}")
        website_sources = info.get("website_verification_sources") or []
        website_verification_date = info.get("website_verification_date")
        if verified_official_website(info) and website_sources:
            verified_on = f" (checked {website_verification_date})" if website_verification_date else ""
            lines.append(
                f"- **Official website evidence{verified_on}:** {', '.join(website_sources)}"
            )
        if info.get("data_quality_note"):
            lines.append(f"- **Data quality note:** {info['data_quality_note']}")
        lines.extend([
            "",
            f"_Admission records are from TNEA {first.get('year', '2025')}. Historical cutoffs are not a guarantee._",
            "Ask about branches, a specific placement/facility field, or compare this college with another.",
        ])
        return "\n".join(lines)


class CollegeComparisonService:
    """Compare two or three colleges using verified data and TNEA cutoff records."""

    @staticmethod
    def render(codes: Sequence[str], state: Dict) -> str:
        unique_codes = list(dict.fromkeys(codes))[:4]
        if len(unique_codes) < 2:
            return "Choose two to four colleges to compare, for example: `compare college 1 and college 2`."
        records_by_code = {code: chatbot.find_by_code(code) for code in unique_codes}
        missing = [code for code, rows in records_by_code.items() if not rows]
        if missing:
            return "I couldn't find college code(s) " + ", ".join(f"`{code}`" for code in missing) + " in the TNEA data."

        college_info_db = getattr(chatbot, "COLLEGE_INFO", {}) or {}
        infos = {code: college_info_db.get(str(code), {}) for code in unique_codes}

        branch_preference = state.get("branch")
        category = state.get("category")
        lines = [
            "## 🔍 College comparison",
            "",
            "| Parameter | " + " | ".join(
                chatbot._short_name(records_by_code[code][0].get("name", code))
                for code in unique_codes
            ) + " |",
            "|:--|" + "|".join(":--" for _ in unique_codes) + "|",
        ]
        values: List[Tuple[str, List[str]]] = [
            ("College code", unique_codes),
            ("District", [
                records_by_code[code][0].get("district", "Data not available")
                for code in unique_codes
            ]),
            ("Ownership type", [_verified_or_dna(verified_college_metadata(infos[c], "ownership")) for c in unique_codes]),
            ("Autonomous status", [_verified_or_dna(verified_college_metadata(infos[c], "autonomous_status")) for c in unique_codes]),
            ("Annual tuition fee", [_verified_or_dna(_format_fee_summary(infos[c].get("tuition_fees"))) for c in unique_codes]),
        ]

        branch_sets = []
        for code in unique_codes:
            available = sorted({row.get("branch") for row in records_by_code[code] if row.get("branch")})
            if branch_preference and branch_preference != "Any":
                available = [branch for branch in available if chatbot.branch_matches(branch, branch_preference)]
            branch_sets.append(available)
        values.append(("Branch", [
            ", ".join(branches[:6]) + (f" (+{len(branches)-6} more)" if len(branches) > 6 else "")
            if branches else "Data not available"
            for branches in branch_sets
        ]))
        cutoff_values = []
        for code in unique_codes:
            applicable = [
                row for row in records_by_code[code]
                if (not branch_preference or branch_preference == "Any" or chatbot.branch_matches(row.get("branch"), branch_preference))
                and (not category or row.get("community") == category)
            ]
            cutoff_values.append(
                "; ".join(
                    f"{row.get('branch')}: {row['cutoff']:g}" for row in applicable[:4] if row.get("cutoff") is not None
                ) or "Data not available"
            )
        values.append((f"Historical closing cutoff ({category or 'category not selected'})", cutoff_values))
        values.extend([
            ("Placement percentage", [_verified_or_dna(_format_placement_summary(infos[c].get("placement_statistics"))[0]) for c in unique_codes]),
            ("Average placement", [_verified_or_dna(_format_placement_summary(infos[c].get("placement_statistics"))[1]) for c in unique_codes]),
            ("Highest package", [_verified_or_dna(_format_placement_summary(infos[c].get("placement_statistics"))[2]) for c in unique_codes]),
            ("Hostel", [_verified_or_dna(_format_hostel_summary(infos[c].get("hostel_availability"))) for c in unique_codes]),
            ("Official website", [_website_markdown(infos[c], short=True) for c in unique_codes]),
        ])
        for label, row_values in values:
            lines.append(f"| **{label}** | " + " | ".join(row_values) + " |")
        lines.extend([
            "",
            "_TNEA 2025 closing cutoffs and verified institutional data are shown where available; unverified fields are marked Data not available._",
        ])
        return "\n".join(lines)


class QueryRouter:
    """Resolve follow-ups, selection, comparison, and field edits deterministically."""

    @staticmethod
    def recommendation_index(text: str, state: Dict) -> Optional[int]:
        recs = state.get("recommendations", [])
        if not recs:
            return None
        idx = chatbot._extract_displayed_college_index(text)
        if idx is not None and 1 <= idx <= len(recs):
            return idx
        return None

    @staticmethod
    def resolve_codes(text: str, state: Dict) -> List[str]:
        codes: List[str] = []
        for match in re.finditer(r"\b(\d{3,6})\b", text):
            code = match.group(1)
            if code in chatbot.COLLEGE_CODE_NAME_MAP:
                codes.append(code)

        recs = state.get("recommendations", [])
        for match in re.finditer(r"\b(?:college|option)\s+(?:number\s+)?([1-9]\d?)\b", text.lower()):
            index = int(match.group(1))
            if 1 <= index <= len(recs):
                codes.append(str(recs[index - 1].get("code")))
        if re.search(r"\bcompare\b", text, re.IGNORECASE) and recs:
            for match in re.finditer(r"\b([1-9]\d?)\b", text.lower()):
                index = int(match.group(1))
                if 1 <= index <= len(recs):
                    codes.append(str(recs[index - 1].get("code")))

        selected = state.get("selected_college")
        if selected and re.search(r"\b(?:it|this college|that college|with it)\b", text, re.IGNORECASE):
            codes.append(str(selected))

        if re.search(r"\b(?:and|versus|vs|compare|with)\b", text, re.IGNORECASE):
            targets = chatbot._parse_comparison_targets(text)
            for target in targets:
                resolved = chatbot.find_by_name_fuzzy(target) if target else None
                if resolved:
                    codes.append(str(resolved))
        return list(dict.fromkeys(codes))


class CounsellingFlowService:
    """Coordinate preferences, question progression, recommendation, and details."""

    def start(self, state: Dict) -> str:
        state.update(new_counselling_state())
        state["started"] = True
        _set_awaiting(state, "cutoff", "cutoff")
        return (
            "Welcome! Let's find the right engineering college for you.\n\n"
            + QUESTIONS["cutoff"]
            + "\n\nIf you don't know it, say **I don't know** and I can help collect your marks and calculate a preliminary score where appropriate."
        )

    def _advance_next_prompt(self, state: Dict, prefix: Optional[str] = None) -> str:
        next_field = _next_unanswered_field(state)
        if next_field:
            _set_awaiting(state, next_field, "community" if next_field == "category" else next_field)
            state["complete"] = False
            q_text = QUESTIONS[next_field]
            if next_field == "cutoff":
                q_text += "\n\nSay **I don't know** to calculate it from your subject marks."
            if prefix:
                return f"{prefix}\n\nNow let's continue with your counselling preferences.\n\n{q_text}"
            return q_text
        _set_awaiting(state, "confirmation", "confirmation")
        state["complete"] = False
        summary = self._confirmation_summary(state)
        return f"{prefix}\n\n{summary}" if prefix else summary

    def handle(self, text: str, state: Dict) -> str:
        clean = text.strip()
        if (
            clean
            and clean == state.get("last_input")
            and state.get("last_response")
            and state.get("awaiting") not in MARK_FIELDS
            and state.get("awaiting") not in {"board", "cbse_cutoff_choice", "official_cutoff", "cutoff_mismatch_choice"}
        ):
            return state["last_response"]

        lower = clean.lower()
        if not clean:
            pending = state.get("awaiting")
            if pending in MARK_FIELDS:
                response = f"Please enter a valid number between 0 and 100 for {MARK_LABELS[pending]}."
            elif pending == "official_cutoff":
                response = "Please enter a valid official normalized TNEA cutoff between 0 and 200, or type **Skip**."
            elif pending and pending in QUESTIONS:
                response = QUESTIONS[pending]
            else:
                response = "Please enter a response to continue counselling."
            state["last_input"], state["last_response"] = clean, response
            return response

        if lower in {"skip this question", "skip this", "no preference", "no specific preference"}:
            lower = "skip"
            clean = "Skip"

        if lower in {
            "i don't know", "i dont know", "don't know", "dont know",
            "i don't know my cutoff", "i dont know my cutoff",
            "help me calculate", "calculate my cutoff", "how do i calculate it",
            "i don't know how to calculate it",
        } and state.get("awaiting") == "cutoff":
            _set_awaiting(state, "board", "board_selection")
            state["cutoff_status"] = "awaiting_board"
            response = (
                "No problem! I can help collect your relevant marks and calculate a preliminary score where appropriate.\n\n"
                "**Formula:** Mathematics + (Physics / 2) + (Chemistry / 2) = 200 "
                "(Example: 85 + 78/2 + 92/2 = **170/200**).\n\n"
                "Which board did you study under?\n\n"
                "1. Tamil Nadu State Board\n"
                "2. CBSE\n"
                "3. ICSE\n"
                "4. Other recognized board"
            )
            state["last_input"], state["last_response"] = clean, response
            return response

        if lower in {"i already know my cutoff", "i know my cutoff", "enter cutoff manually"} and state.get("awaiting") == "cutoff":
            response = "Please enter your TNEA cutoff out of 200 (for example, 170 or 126.5). If your score is from CBSE, ICSE, or another board, enter the official normalized TNEA cutoff."
            state["last_input"], state["last_response"] = clean, response
            return response

        if lower in {"i need help understanding the calculation", "explain cutoff", "explain the calculation"}:
            response = "TNEA-style academic formula = Mathematics + (Physics / 2) + (Chemistry / 2), out of 200. For CBSE and other boards, official normalization also applies and needs official admission-year rules and subject-wise maxima."
            state["last_input"], state["last_response"] = clean, response
            return response

        if state.get("awaiting") not in MARK_FIELDS and is_brochure_eligibility_query(clean, state):
            elig_text, elig_evidence = answer_eligibility_query(clean, state)
            state["_last_rag_evidence"] = elig_evidence
            state["last_input"], state["last_response"] = clean, elig_text
            return elig_text

        if lower in {
            "restart", "reset", "restart chat", "new chat", "restart counselling",
            "restart counseling", "start over", "start again", "reset counselling",
            "reset counseling",
        }:
            response = self.start(state)
            state["last_input"], state["last_response"] = clean, response
            return response

        if lower in {"change preferences", "change my preferences"}:
            _set_awaiting(state, "preferences_edit", "preferences_edit")
            response = "Which preference would you like to change: cutoff, board, category, district, branch, college type, or priorities?"
            state["last_input"], state["last_response"] = clean, response
            return response

        if lower in {
            "enter official cutoff", "enter official normalized cutoff",
            "add official cutoff", "i got my official cutoff",
            "i know my official cutoff", "i know my official normalized cutoff",
        }:
            state["_return_to_recommendations"] = bool(state.get("complete"))
            _set_awaiting(state, "official_cutoff", "official_cutoff")
            state["cutoff_status"] = "awaiting_official_cutoff"
            state["complete"] = False
            response = QUESTIONS["official_cutoff"]
            state["last_input"], state["last_response"] = clean, response
            return response

        if re.fullmatch(r"(?:change|switch|edit|update)\s+(?:my\s+)?board", lower):
            _set_awaiting(state, "board", "board_selection")
            state["cutoff_status"] = "awaiting_board"
            state["complete"] = False
            response = (
                "Which board did you study under?\n\n"
                "1. Tamil Nadu State Board\n2. CBSE\n3. ICSE\n4. Other recognized board"
            )
            state["last_input"], state["last_response"] = clean, response
            return response

        # Allow correcting previously entered subject marks at any stage (except when resolving official_cutoff or mismatch)
        if state.get("awaiting") not in {*MARK_FIELDS, "official_cutoff", "cutoff_mismatch_choice"}:
            named_pairs = chatbot.extract_pcm_marks_with_max(clean, allow_single_letter_space=False)
            named_updates = {k: v for k, v in named_pairs.items() if v is not None}
            if named_updates and re.search(r"\b(?:change|edit|update|correct|maths?|mathematics|physics|chemistry)\b", lower):
                err = _apply_mark_updates(state, named_updates)
                if err:
                    state["last_input"], state["last_response"] = clean, err
                    return err
                state["recommendation_offset"] = 0
                state["recommendations"] = []
                state["selected_college"] = None
                if all(state["marks"].get(f) is not None for f in MARK_FIELDS):
                    score_msg = _finalize_marks_score(state)
                    if state.get("complete"):
                        state["complete"] = True
                        response = score_msg + "\n\n" + CollegeRecommendationService.render(state)
                    else:
                        response = self._advance_next_prompt(state, prefix=score_msg)
                    state["last_input"], state["last_response"] = clean, response
                    return response
                missing = next((f for f in MARK_FIELDS if state["marks"].get(f) is None), None)
                if missing:
                    _set_awaiting(state, missing, MARK_LABELS[missing].lower())
                    state["cutoff_status"] = MARK_STATUS[missing]
                    response = f"Updated marks. Enter your {MARK_LABELS[missing]} mark out of 100."
                    state["last_input"], state["last_response"] = clean, response
                    return response

        if state.get("awaiting") == "confirmation":
            if lower in {"confirm and find colleges", "confirm", "yes", "find colleges"}:
                _set_awaiting(state, None)
                state["complete"] = True
                response = CollegeRecommendationService.render(state)
            elif lower in {"edit preferences", "edit"}:
                _set_awaiting(state, "preferences_edit", "preferences_edit")
                response = "Which preference would you like to change: cutoff, board, category, district, branch, college type, or priorities?"
            elif lower in {"start again", "restart", "reset"}:
                response = self.start(state)
            else:
                direct_edits = {
                    "cutoff": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:official\s+(?:normalized\s+)?)?cut[\s-]?off\b",
                    "category": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:community|category)\b",
                    "district": r"\b(?:change|edit|update)\s+(?:my\s+)?district\b",
                    "branch": r"\b(?:change|edit|update)\s+(?:my\s+)?branch\b",
                    "college_type": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:college\s+)?type\b",
                    "preferences": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:priorities|preferences)\b",
                }
                field = next((name for name, pattern in direct_edits.items() if re.search(pattern, lower)), None)
                if field:
                    explicit_val = _extract_explicit_cutoff_value(clean) if field == "cutoff" else None
                    if field == "cutoff" and explicit_val is not None:
                        err = ContextManager.update(state, clean, None)
                        if err:
                            response = err
                        else:
                            response = self._advance_next_prompt(state, prefix=f"Updated official cutoff to **{explicit_val:g} / 200**.")
                    else:
                        if field == "cutoff":
                            _reset_cutoff_data(state)
                        else:
                            state[field] = None
                        state["complete"] = False
                        _set_awaiting(state, field, field)
                        response = QUESTIONS[field]
                else:
                    response = "Please choose Confirm and Find Colleges, Edit Preferences, or Start Again."
            state["last_input"], state["last_response"] = clean, response
            return response

        direct_edits = {
            "cutoff": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:official\s+(?:normalized\s+)?)?cut[\s-]?off\b",
            "category": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:community|category)\b",
            "district": r"\b(?:change|edit|update)\s+(?:my\s+)?district\b",
            "branch": r"\b(?:change|edit|update)\s+(?:my\s+)?branch\b",
            "college_type": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:college\s+)?type\b",
            "preferences": r"\b(?:change|edit|update)\s+(?:my\s+)?(?:priorities|preferences)\b",
        }
        if state.get("complete") or state.get("awaiting") == "confirmation":
            direct_field = None
            if lower != "edit preferences":
                direct_field = next(
                    (field for field, pattern in direct_edits.items() if re.search(pattern, lower)),
                    None,
                )
            if direct_field:
                if direct_field == "cutoff" and _extract_explicit_cutoff_value(clean) is None:
                    _reset_cutoff_data(state)
                    state["complete"] = False
                    _set_awaiting(state, "cutoff", "cutoff")
                elif direct_field != "cutoff":
                    state[direct_field] = None
                    state["complete"] = False
                    _set_awaiting(state, direct_field, direct_field)
        if not state.get("started"):
            state["started"] = True

        if state.get("awaiting") == "preferences_edit":
            edit_fields = {
                "board": r"\bboard\b",
                "cutoff": r"\bcut[\s-]?off\b",
                "category": r"\b(?:category|community)\b",
                "district": r"\bdistrict\b",
                "branch": r"\bbranch\b",
                "college_type": r"\b(?:college\s+)?type\b",
                "preferences": r"\b(?:priorit|preference)\w*\b",
            }
            edit_field = next(
                (field for field, pattern in edit_fields.items() if re.search(pattern, lower)),
                None,
            )
            if edit_field:
                if edit_field == "preferences":
                    state["preferences"] = None
                elif edit_field == "cutoff":
                    _reset_cutoff_data(state)
                elif edit_field == "board":
                    state["cutoff_status"] = "awaiting_board"
                else:
                    state[edit_field] = None
                _set_awaiting(state, edit_field, "board_selection" if edit_field == "board" else edit_field)
                response = QUESTIONS[edit_field]
                state["last_input"], state["last_response"] = clean, response
                return response
            response = "Please choose cutoff, board, category, district, branch, college type, or priorities."
            state["last_input"], state["last_response"] = clean, response
            return response

        before = {
            field: list(state.get(field) or []) if field == "preferences" else state.get(field)
            for field in ("cutoff", "official_normalized_cutoff", "preliminary_unnormalized_score", "cutoff_status", "category", "district", "branch", "college_type", "preferences")
        }
        pending_field = state.get("awaiting")
        if pending_field and clean:
            # Allow answering with an explicit late official cutoff even while another preference is pending
            explicit_late_cutoff = (
                _extract_explicit_cutoff_value(clean)
                if pending_field not in {"cutoff", "official_cutoff", "cbse_cutoff_choice", "board", *MARK_FIELDS}
                else None
            )
            if explicit_late_cutoff is not None:
                err = ContextManager.update(state, clean, None)
                if err:
                    state["last_input"], state["last_response"] = clean, err
                    return err
                state["recommendation_offset"] = 0
                state["recommendations"] = []
                state["selected_college"] = None
                response = f"Saved your official normalized TNEA cutoff: **{explicit_late_cutoff:g} / 200**.\n\n{QUESTIONS[pending_field]}"
                state["last_input"], state["last_response"] = clean, response
                return response

            error = ContextManager.update(state, clean, pending_field)
            if error and pending_field not in {*MARK_FIELDS, "cutoff_mismatch_choice"}:
                state["last_input"], state["last_response"] = clean, error
                return error
            if pending_field in MARK_FIELDS:
                if state.get("awaiting") is None:
                    response = self._advance_next_prompt(state, prefix=error)
                else:
                    response = error
                state["last_input"], state["last_response"] = clean, response
                return response
            if pending_field == "board":
                state["last_input"], state["last_response"] = clean, error
                return error
            if pending_field == "cbse_cutoff_choice":
                if state.get("awaiting") is None:
                    response = self._advance_next_prompt(state, prefix="Skipped cutoff calculation.")
                    state["last_input"], state["last_response"] = clean, response
                    return response
                state["last_input"], state["last_response"] = clean, error
                return error
            if pending_field == "official_cutoff":
                if state.get("awaiting") == "cutoff_mismatch_choice":
                    state["last_input"], state["last_response"] = clean, error
                    return error
                return_to_recs = bool(state.pop("_return_to_recommendations", False))
                if state.get("cutoff_status") == "skipped":
                    prefix = "Skipped cutoff calculation."
                else:
                    prefix = f"Saved your official normalized TNEA cutoff: **{state['official_normalized_cutoff']:g} / 200**."
                if return_to_recs and state.get("category") and state.get("district") and state.get("branch") and state.get("college_type") and state.get("preferences") is not None:
                    state["complete"] = True
                    _set_awaiting(state, None)
                    response = f"{prefix}\n\n{CollegeRecommendationService.render(state)}"
                else:
                    response = self._advance_next_prompt(state, prefix=prefix)
                state["last_input"], state["last_response"] = clean, response
                return response
            if pending_field == "cutoff_mismatch_choice":
                if state.get("awaiting") is None:
                    if state.get("cutoff_status") == "skipped":
                        prefix = "Skipped cutoff calculation."
                    else:
                        prefix = error
                    return_to_recs = bool(state.pop("_return_to_recommendations", False))
                    if return_to_recs and state.get("category") and state.get("district") and state.get("branch") and state.get("college_type") and state.get("preferences") is not None:
                        state["complete"] = True
                        response = f"{prefix}\n\n{CollegeRecommendationService.render(state)}"
                    else:
                        response = self._advance_next_prompt(state, prefix=prefix)
                else:
                    response = error
                state["last_input"], state["last_response"] = clean, response
                return response
            if pending_field == "preferences" and lower not in {
                "done", "that's all", "thats all", "no more", "skip", "no specific preference",
            }:
                _set_awaiting(state, "preferences", "preferences")
                response = (
                    "Saved. Any other priorities? Select more than one, or type **Done** "
                    "to see recommendations."
                )
                state["last_input"], state["last_response"] = clean, response
                return response
            _set_awaiting(state, None)
        elif clean:
            err = ContextManager.update(state, clean)
            if err:
                state["last_input"], state["last_response"] = clean, err
                return err

        changed_fields = [
            field for field, old_value in before.items()
            if old_value != (list(state.get(field) or []) if field == "preferences" else state.get(field))
        ]
        if state.get("selected_college") and changed_fields:
            state["selected_college"] = None

        # A category or cutoff change invalidates all prior shortlist positions but not other preferences.
        if changed_fields:
            state["recommendation_offset"] = 0
            state["recommendations"] = []

        if state.get("selected_college"):
            follow_up = self._selected_college_follow_up(clean, state)
            if follow_up:
                state["last_input"], state["last_response"] = clean, follow_up
                return follow_up

        comparison_requested = bool(re.search(r"\bcompare\b|\bversus\b|\bvs\.?\b", lower))
        if comparison_requested:
            codes = QueryRouter.resolve_codes(clean, state)
            if len(codes) >= 2:
                response = CollegeComparisonService.render(codes, state)
                state["last_input"], state["last_response"] = clean, response
                return response
            response = "Which two or three colleges would you like to compare? Use their names, codes, or recommendation numbers."
            state["last_input"], state["last_response"] = clean, response
            return response

        if re.search(r"\b(?:show|list|get)\s+more\s+colleges?\b|\bmore colleges?\b", lower) or lower in {"more", "next"}:
            response = CollegeRecommendationService.render(state, state.get("recommendation_offset", 0))
            state["last_input"], state["last_response"] = clean, response
            return response

        if state.get("recommendations"):
            selection = QueryRouter.recommendation_index(clean, state)
            if selection is not None:
                code = str(state["recommendations"][selection - 1].get("code"))
                state["selected_college"] = code
                response = CollegeDetailsService.render(code, state)
                state["last_input"], state["last_response"] = clean, response
                return response
            explicit_code = chatbot.extract_college_code(clean)
            target = chatbot.extract_target_college_query(clean)
            code = explicit_code or (chatbot.find_by_name_fuzzy(target) if target else None)
            if code:
                state["selected_college"] = str(code)
                response = CollegeDetailsService.render(str(code), state)
                state["last_input"], state["last_response"] = clean, response
                return response

        if state.get("selected_college"):
            codes = QueryRouter.resolve_codes(clean, state)
            if codes and (comparison_requested or re.search(r"\bcompare\b", lower)):
                response = CollegeComparisonService.render(codes, state)
                state["last_input"], state["last_response"] = clean, response
                return response

        if state.get("complete") and any(f in changed_fields for f in ("cutoff", "official_normalized_cutoff", "category", "district", "branch", "college_type")):
            response = CollegeRecommendationService.render(state)
            state["last_input"], state["last_response"] = clean, response
            return response

        next_field = _next_unanswered_field(state)
        if next_field:
            _set_awaiting(state, next_field, "community" if next_field == "category" else next_field)
            state["complete"] = False
            response = QUESTIONS[next_field]
            if next_field == "cutoff":
                response += "\n\nSay **I don't know** to calculate it from your subject marks."
            state["last_input"], state["last_response"] = clean, response
            return response

        if state.get("awaiting") != "confirmation":
            _set_awaiting(state, "confirmation", "confirmation")
            state["complete"] = False
            response = self._confirmation_summary(state)
        elif lower in {"confirm and find colleges", "confirm", "yes", "find colleges"}:
            _set_awaiting(state, None)
            state["complete"] = True
            response = CollegeRecommendationService.render(state)
        elif lower in {"edit preferences", "edit", "change preferences"}:
            _set_awaiting(state, "preferences_edit", "preferences_edit")
            response = "Which preference would you like to change: cutoff, board, category, district, branch, college type, or priorities?"
        else:
            response = "Please choose **Confirm and Find Colleges**, **Edit Preferences**, or **Start Again**."
        state["last_input"], state["last_response"] = clean, response
        return response

    @staticmethod
    def _confirmation_summary(state: Dict) -> str:
        priorities = state.get("preferences") or []
        priorities_text = ", ".join(priorities) if priorities else "No specific preference"
        if state.get("official_normalized_cutoff") is not None:
            cutoff_text = f"{state['official_normalized_cutoff']:g}/200 (Official normalized cutoff)"
        elif state.get("cutoff") is not None:
            cutoff_text = f"{state['cutoff']:g}/200"
        elif state.get("preliminary_unnormalized_score") is not None:
            disp = chatbot.format_score_display(state["preliminary_unnormalized_score"])
            cutoff_text = f"Preliminary unnormalized score: {disp}/200 (Not an official normalized cutoff)"
        elif state.get("cutoff_status") == "skipped":
            cutoff_text = "Skipped (No official cutoff provided)"
        else:
            cutoff_text = "Not provided"
        stream_line = f"- **Stream:** {state['stream']}\n" if state.get("stream") else ""
        return (
            "## Your Counselling Profile\n\n"
            f"- **Cutoff:** {cutoff_text}\n"
            f"- **Community:** {state.get('category')}\n"
            f"- **Qualifying board:** {state.get('board') or 'Not provided'}\n"
            f"{stream_line}"
            f"- **District:** {state.get('district')}\n"
            f"- **Branch:** {state.get('branch')}\n"
            f"- **College Type:** {state.get('college_type')}\n"
            f"- **Priorities:** {priorities_text}\n\n"
            "Are these preferences correct? Choose **Confirm and Find Colleges**, **Edit Preferences**, or **Start Again**."
        )

    @staticmethod
    def _selected_college_follow_up(text: str, state: Dict) -> Optional[str]:
        lower = text.lower()
        if any(word in lower for word in ("placement", "package", "salary", "hostel", "recruiter", "internship", "infrastructure", "faculty", "website", "contact", "fee", "fees")):
            code = str(state.get("selected_college") or "")
            info = (getattr(chatbot, "COLLEGE_INFO", {}) or {}).get(code, {})
            placement_value = verified_college_metadata(info, "placement_statistics")
            placement = placement_value if isinstance(placement_value, dict) else {}
            if "placement" in lower or "package" in lower or "salary" in lower:
                pct, avg, high, _, yr = _format_placement_summary(placement)
                med = _verified_or_dna(placement.get("median_package"))
                if any(_verified_or_dna(v) != "Data not available" for v in (pct, avg, high, med)):
                    return (
                        f"**Placement details ({_verified_or_dna(yr)}):**\n"
                        f"- Placement percentage: {_verified_or_dna(pct)}\n"
                        f"- Average/Median package: {_verified_or_dna(avg)}\n"
                        f"- Highest package: {_verified_or_dna(high)}"
                    )
            if "recruiter" in lower:
                recs = placement.get("recruiters")
                if isinstance(recs, list) and recs:
                    return f"**Recruiters ({_verified_or_dna(placement.get('academic_year'))}):** {', '.join(recs)}"
            if "internship" in lower:
                intern = _verified_or_dna(placement.get("internship_info"))
                if intern != "Data not available":
                    return f"**Internship information:** {intern}"
            if "hostel" in lower:
                hostel = _verified_or_dna(
                    _format_hostel_summary(verified_college_metadata(info, "hostel_availability"))
                )
                if hostel != "Data not available":
                    return f"**Hostel availability:** {hostel}"
            if "fee" in lower:
                tfee = _verified_or_dna(
                    _format_fee_summary(verified_college_metadata(info, "tuition_fees"))
                )
                if tfee != "Data not available":
                    return f"**Tuition fee (annual):** {tfee}"
            if "website" in lower:
                web = verified_official_website(info)
                if web:
                    return f"**Official website:** [{web}]({web})"
            if "contact" in lower:
                contact = _verified_or_dna(verified_college_metadata(info, "contact_details"))
                if contact != "Data not available":
                    return f"**Contact information:** {contact}"
            labels = {
                "placement": "Placement information",
                "package": "Salary package information",
                "salary": "Salary package information",
                "hostel": "Hostel availability",
                "recruiter": "Recruiters",
                "internship": "Internship opportunities",
                "infrastructure": "Infrastructure facilities",
                "faculty": "Faculty information",
                "website": "Official website",
                "contact": "Contact information",
                "fee": "Tuition fee information",
            }
            label = next((value for key, value in labels.items() if key in lower), "Requested information")
            return f"**{label}:** Data not available in the TNEA dataset."
        if re.search(r"\bwhy\b|\bchoose\b", lower):
            record = next(
                (row for row in chatbot.find_by_code(state["selected_college"])),
                None,
            )
            if not record:
                return f"I couldn't find college code `{state['selected_college']}` in the TNEA data."
            branch = state.get("branch")
            matching_branch = branch and branch != "Any" and chatbot.branch_matches(record.get("branch"), branch)
            reasons = [
                f"it has a historical TNEA record for **{record.get('branch')}**",
                f"it is in **{record.get('district')}**",
            ]
            if matching_branch:
                reasons.append("it matches your preferred branch")
            if state.get("district") == record.get("district"):
                reasons.append("it matches your preferred district")
            return (
                f"From the available data, {chatbot._short_name(record.get('name', 'this college'))} "
                f"may fit because {', '.join(reasons)}. The dataset does not verify teaching quality, "
                "placement outcomes, facilities, or reputation, so I can't assess those."
            )
        if re.search(r"\bbranches?\b|\bcourses?\b", lower):
            return CollegeDetailsService.render(state["selected_college"], state)
        return None


def _extract_cutoff_value(text: str) -> Optional[float]:
    match = re.search(r"\b(?:cut[\s-]?off|cutoff)\s*(?:is|=|:)?\s*(-?\d+(?:\.\d+)?)", text, re.IGNORECASE)
    if match:
        return float(match.group(1))
    if re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", text):
        return float(text.strip())
    return chatbot.extract_cutoff(text)


def _extract_single_mark(text: str) -> Optional[float]:
    matches = re.findall(r"-?\d+(?:\.\d+)?", text)
    if len(matches) != 1:
        return None
    try:
        return float(matches[0])
    except ValueError:
        return None


def start_request(text: str) -> bool:
    """Return whether a first message clearly asks to start personalized counselling."""
    normalized = text.lower()
    return bool(
        re.search(r"\b(?:recommend(?:ations)?|suggestions?)\b", normalized)
        and re.search(r"\b(?:engineering\s+)?colleges?\b", normalized)
    ) or bool(re.search(r"\bstart\s+(?:counselling|counseling)\b", normalized))


def progress(state: Dict) -> Tuple[int, int]:
    completed = _cutoff_step_done(state) + sum(
        state.get(field) is not None
        for field in ("category", "district", "branch", "college_type", "preferences")
    )
    return completed, 6

