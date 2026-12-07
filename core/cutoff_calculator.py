"""TNEA engineering cutoff calculation, board normalization, and mark validation."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from utils.helpers import to_finite_float
from utils.validators import validate_subject_mark, validate_tnea_marks


BOARD_OPTIONS: Dict[str, str] = {
    "TN_STATE": "Tamil Nadu State Board",
    "CBSE": "CBSE",
    "ICSE": "ICSE",
    "OTHER": "Other recognized board",
}

CBSE_PRELIMINARY_LIMITATIONS = (
    "Your preliminary score is calculated from your raw Mathematics, Physics, and Chemistry marks "
    "using the TNEA-style weighted formula.\n\n"
    "However, this is NOT your official normalized TNEA cutoff.\n\n"
    "For CBSE students, the applicable normalization process and official subject-wise maximum marks "
    "must be verified against the relevant TNEA admission-year rules.\n\n"
    "Therefore:\n\n"
    "- This score is only a preliminary estimate.\n"
    "- It must not be represented as an official normalized cutoff.\n"
    "- It cannot reliably establish your eligibility against normalized historical college closing cutoffs.\n"
    "- It does not guarantee admission to any college or branch.\n"
    "- Official eligibility and counselling decisions must follow the applicable year's TNEA information brochure and official instructions."
)


def calculate_tnea_cutoff(maths: float, physics: float, chemistry: float) -> float:
    """Authoritative TNEA engineering cutoff: Maths + (Physics / 2) + (Chemistry / 2)."""
    if maths is None or isinstance(maths, bool) or not (0 <= float(maths) <= 100):
        raise ValueError(f"Invalid Mathematics mark: {maths}. Must be between 0 and 100.")
    if physics is None or isinstance(physics, bool) or not (0 <= float(physics) <= 100):
        raise ValueError(f"Invalid Physics mark: {physics}. Must be between 0 and 100.")
    if chemistry is None or isinstance(chemistry, bool) or not (0 <= float(chemistry) <= 100):
        raise ValueError(f"Invalid Chemistry mark: {chemistry}. Must be between 0 and 100.")

    return round(float(maths) + (float(physics) / 2.0) + (float(chemistry) / 2.0), 2)


def calculate_preliminary_score(
    maths: float,
    physics: float,
    chemistry: float,
    maths_max: float = 100.0,
    physics_max: float = 100.0,
    chemistry_max: float = 100.0,
) -> float:
    """Calculate a preliminary unnormalized TNEA-style score out of 200."""
    scaled: List[float] = []
    for label, raw_val, raw_max in (
        ("Mathematics", maths, maths_max),
        ("Physics", physics, physics_max),
        ("Chemistry", chemistry, chemistry_max),
    ):
        ok, err = validate_subject_mark(label, raw_val, raw_max)
        if not ok:
            raise ValueError(err)
        scaled.append((float(raw_val) / float(raw_max)) * 100.0)

    m_100, p_100, c_100 = scaled
    return round(m_100 + (p_100 / 2.0) + (c_100 / 2.0), 6)


def format_score_display(score: float) -> str:
    """Round score only for clean display."""
    return f"{round(float(score), 2):g}"


def format_cutoff_mismatch_prompt(marks: Dict[str, float]) -> str:
    """Prompt asking whether to use detected PCM marks as preliminary or enter official cutoff."""
    return (
        "I detected your subject marks:\n\n"
        f"- Mathematics: {marks['maths']:g}/100\n"
        f"- Physics: {marks['physics']:g}/100\n"
        f"- Chemistry: {marks['chemistry']:g}/100\n\n"
        "These are raw subject marks, not your official normalized TNEA cutoff.\n\n"
        "Would you like me to calculate your preliminary unnormalized score from these marks, "
        "or would you like to enter your official normalized cutoff out of 200?\n\n"
        "1. Calculate preliminary score.\n"
        "2. Enter official normalized cutoff.\n"
        "3. Skip cutoff and continue counselling."
    )


def format_preliminary_score_message(
    score: float,
    maths: float,
    physics: float,
    chemistry: float,
    board: Optional[str] = None,
) -> str:
    """Render preliminary unnormalized score and clear limitation notice."""
    disp = format_score_display(score)
    lines = [
        f"Your preliminary unnormalized score is **{disp}/200** (**{disp} / 200**).",
        "",
        f"Calculation: `{maths:g} + ({physics:g} / 2) + ({chemistry:g} / 2) = {disp} / 200`",
        "",
        "This is calculated from your raw subject marks. It is not your official normalized TNEA cutoff "
        "and must not be directly compared with normalized historical closing cutoffs.",
    ]
    if board == "CBSE":
        lines.extend(["", CBSE_PRELIMINARY_LIMITATIONS])
    return "\n".join(lines)


def has_compatible_cutoff(state: Dict) -> bool:
    """True only when a verified/compatible TNEA cutoff is available for dataset comparison."""
    if state.get("official_normalized_cutoff") is not None:
        return True
    if state.get("cutoff") is None:
        return False
    if state.get("cutoff_status") in {"preliminary_calculated", "skipped"}:
        return False
    if state.get("cutoff_source") == "preliminary_unnormalized":
        return False
    if state.get("_provisional_cutoff"):
        return False
    return True


def calculate_board_normalized_cutoff(
    maths: float,
    physics: float,
    chemistry: float,
    maths_topper: float,
    physics_topper: float,
    chemistry_topper: float,
) -> Tuple[float, Dict[str, float]]:
    """Official TNEA inter-board normalization using board topper marks."""
    ok, msg = validate_tnea_marks(maths, physics, chemistry)
    if not ok:
        raise ValueError(msg)
    for label, val, top in (
        ("Mathematics", maths, maths_topper),
        ("Physics", physics, physics_topper),
        ("Chemistry", chemistry, chemistry_topper),
    ):
        if top is None or isinstance(top, bool) or not (0 < float(top) <= 100):
            raise ValueError(f"Invalid {label} board topper mark: {top}. Must be between 1 and 100.")
        if float(val) > float(top):
            raise ValueError(f"{label} mark ({val}) cannot exceed board topper mark ({top}).")

    nm = round((float(maths) / float(maths_topper)) * 100.0, 2)
    np_ = round((float(physics) / float(physics_topper)) * 100.0, 2)
    nc = round((float(chemistry) / float(chemistry_topper)) * 100.0, 2)
    cutoff = round(nm + (np_ / 2.0) + (nc / 2.0), 2)
    return cutoff, {"maths": nm, "physics": np_, "chemistry": nc}


def calculate_vocational_cutoff(related_subject: float, vocational_score: float) -> float:
    """Vocational stream cutoff on 200-mark scale."""
    if related_subject is None or isinstance(related_subject, bool) or not (0 <= float(related_subject) <= 100):
        raise ValueError(f"Invalid engineering-related subject mark: {related_subject}. Must be between 0 and 100.")
    if vocational_score is None or isinstance(vocational_score, bool) or not (0 <= float(vocational_score) <= 100):
        raise ValueError(f"Invalid vocational theory+practical score: {vocational_score}. Must be scaled between 0 and 100.")
    return round(float(related_subject) + float(vocational_score), 2)


__all__ = [
    "BOARD_OPTIONS",
    "CBSE_PRELIMINARY_LIMITATIONS",
    "calculate_board_normalized_cutoff",
    "calculate_preliminary_score",
    "calculate_tnea_cutoff",
    "calculate_vocational_cutoff",
    "format_cutoff_mismatch_prompt",
    "format_preliminary_score_message",
    "format_score_display",
    "has_compatible_cutoff",
    "to_finite_float",
    "validate_subject_mark",
    "validate_tnea_marks",
]
