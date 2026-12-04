"""Deterministic Stage 3 TNEA recommendation engine."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence
from college_data_service import (
    verified_college_metadata,
    verified_college_page,
    verified_official_website,
)


COMMUNITIES = ("OC", "BC", "BCM", "MBC", "SC", "SCA", "ST")
PROVENANCE_2025 = "UNVERIFIED HISTORICAL DATASET - ADMISSION YEAR 2025"
COMMUNITY_DISPLAY = {
    "OC": "Open Category (OC)",
    "BC": "Backward Class (BC)",
    "BCM": "Backward Class Muslim (BCM)",
    "MBC": "Most Backward Class (MBC)",
    "SC": "Scheduled Caste (SC)",
    "SCA": "SC Arunthathiyar (SCA)",
    "ST": "Scheduled Tribe (ST)",
}


def validate_student_profile(profile: Dict) -> Dict:
    errors: List[str] = []
    community = str(profile.get("community") or "").strip().upper()
    if community not in COMMUNITIES:
        errors.append("Community is required and must be one of OC, BC, BCM, MBC, SC, SCA, or ST.")

    cutoff_type = str(profile.get("cutoff_type") or "").strip()
    cutoff = profile.get("cutoff")
    try:
        cutoff_value = float(cutoff) if cutoff is not None else None
    except (TypeError, ValueError):
        cutoff_value = None
        errors.append("Cutoff must be numeric.")
    if cutoff_value is not None and not 0 <= cutoff_value <= 200:
        errors.append("Cutoff must be between 0 and 200.")

    if cutoff_type not in {
        "official_normalized",
        "preliminary",
        "historical_reference",
        "unavailable",
        "skipped",
    }:
        cutoff_type = "unavailable"

    if cutoff_type in {"preliminary", "historical_reference", "unavailable", "skipped"}:
        cutoff_value = None

    return {
        "valid": not errors,
        "errors": errors,
        "community": community or None,
        "cutoff": cutoff_value,
        "cutoff_type": cutoff_type,
    }


def infer_cutoff_type(profile: Dict) -> str:
    if profile.get("official_normalized_cutoff") is not None:
        return "official_normalized"
    status = str(profile.get("cutoff_status") or "").strip().lower()
    if status in {"official_cutoff_provided", "official_normalized"}:
        if profile.get("cutoff") is not None:
            return "official_normalized"
    if status in {"preliminary_calculated", "awaiting_official_cutoff"}:
        return "preliminary"
    if profile.get("preliminary_unnormalized_score") is not None:
        return "preliminary"
    if status == "skipped":
        return "skipped"
    if profile.get("cutoff") is None:
        return "unavailable"
    return "official_normalized"


def resolve_branch_preferences(
    branches: Sequence[str],
    branch_matches: Callable[[str, str], bool],
    records: Iterable[Dict],
) -> Dict:
    records = list(records)
    resolved: List[str] = []
    unsupported: List[str] = []
    for branch in branches:
        branch = str(branch).strip()
        if not branch:
            continue
        if any(
            branch_matches(str(record.get("branch", "")), branch)
            for record in records
        ):
            resolved.append(branch)
        else:
            unsupported.append(branch)
    return {
        "resolved": resolved,
        "unsupported": unsupported,
        "valid": not unsupported,
    }


def filter_by_community(records: Iterable[Dict], community: Optional[str]) -> List[Dict]:
    if not community:
        return []
    community = str(community).upper()
    return [
        record for record in records
        if str(record.get("community", "")).upper() == community
    ]


def filter_by_district(
    records: Iterable[Dict],
    districts: Sequence[str],
    district_matches: Callable[[str, str], bool],
) -> List[Dict]:
    active = [str(value).strip() for value in districts if str(value).strip()]
    if not active:
        return list(records)
    return [
        record for record in records
        if any(
            district_matches(str(record.get("district", "")), district)
            for district in active
        )
    ]


def filter_by_branch(
    records: Iterable[Dict],
    branches: Sequence[str],
    branch_matches: Callable[[str, str], bool],
) -> List[Dict]:
    active = [str(value).strip() for value in branches if str(value).strip()]
    if not active:
        return list(records)
    return [
        record for record in records
        if any(
            branch_matches(str(record.get("branch", "")), branch)
            for branch in active
        )
    ]


def filter_by_admission_year(records: Iterable[Dict], admission_year: Optional[str]) -> List[Dict]:
    if not admission_year:
        return list(records)
    year = str(admission_year).strip()
    return [
        record for record in records
        if str(record.get("year", "")).strip() == year
    ]


def filter_by_verified_metadata(
    records: Iterable[Dict],
    college_info: Dict[str, Dict],
    ownership: Optional[str] = None,
    autonomous: Optional[bool] = None,
) -> Dict:
    candidates = list(records)
    unavailable_ownership = False
    unavailable_autonomous = False
    filtered = []

    for record in candidates:
        code = str(record.get("code", "")).strip()
        entry = college_info.get(code, {})
        verified_ownership = verified_college_metadata(entry, "ownership")
        autonomous_status = verified_college_metadata(entry, "autonomous_status")
        verified_autonomous = (
            autonomous_status == "Autonomous"
            if autonomous_status in {"Autonomous", "Non-Autonomous"}
            else None
        )

        include = True
        if ownership:
            normalized = "Private" if str(ownership).lower() in {"private", "self financing"} else str(ownership)
            if verified_ownership is None:
                include = False
                unavailable_ownership = True
            elif verified_ownership.lower() != normalized.lower():
                include = False
        if autonomous is not None:
            if verified_autonomous is None:
                include = False
                unavailable_autonomous = True
            elif verified_autonomous is not autonomous:
                include = False
        if include:
            filtered.append(record)

    return {
        "records": filtered,
        "unavailable_ownership": unavailable_ownership,
        "unavailable_autonomous": unavailable_autonomous,
    }


def calculate_cutoff_difference(student_cutoff: Optional[float], historical_cutoff: Optional[float]) -> Optional[float]:
    if student_cutoff is None or historical_cutoff is None:
        return None
    if not math.isfinite(float(student_cutoff)) or not math.isfinite(float(historical_cutoff)):
        return None
    return round(float(student_cutoff) - float(historical_cutoff), 2)


def rank_colleges(
    records: Iterable[Dict],
    profile: Dict,
    college_info: Dict[str, Dict],
    branch_preferences: Sequence[str],
    district_preferences: Sequence[str],
    branch_matches: Optional[Callable[[str, str], bool]] = None,
) -> List[Dict]:
    validation = validate_student_profile(profile)
    cutoff = validation["cutoff"] if validation["cutoff_type"] == "official_normalized" else None
    ownership = profile.get("ownership")
    autonomous = profile.get("autonomous")

    ranked = []
    seen_records = set()
    for record in records:
        code = str(record.get("code", "")).strip()
        if not code:
            continue

        branch = str(record.get("branch", "")).strip()
        district = str(record.get("district", "")).strip()
        historical = record.get("cutoff")
        difference = calculate_cutoff_difference(cutoff, historical)
        record_key = (
            code,
            branch.casefold(),
            str(profile.get("community") or record.get("community", "")).upper(),
            str(record.get("year", "")).strip(),
            historical,
        )
        if record_key in seen_records:
            continue
        seen_records.add(record_key)

        branch_rank = len(branch_preferences)
        for index, preference in enumerate(branch_preferences):
            if branch_matches:
                matches = branch_matches(branch, str(preference))
            else:
                matches = str(preference).strip().casefold() == branch.casefold()
            if matches:
                branch_rank = index
                break

        district_rank = len(district_preferences)
        for index, preference in enumerate(district_preferences):
            if str(preference).strip().casefold() == district.casefold():
                district_rank = index
                break

        score = 0
        reasons = []
        if branch_rank < len(branch_preferences):
            score += 100 - branch_rank
            reasons.append("matches a preferred branch")
        if district_rank < len(district_preferences):
            score += 50 - district_rank
            reasons.append("matches a preferred district")
        if difference is not None:
            score += max(0, 20 - abs(difference) / 5)
            reasons.append("includes a compatible historical cutoff comparison")

        entry = college_info.get(code, {})
        verified_ownership = verified_college_metadata(entry, "ownership")
        autonomous_status = verified_college_metadata(entry, "autonomous_status")
        verified_autonomous = (
            autonomous_status == "Autonomous"
            if autonomous_status in {"Autonomous", "Non-Autonomous"}
            else None
        )

        if ownership and verified_ownership:
            normalized = "Private" if str(ownership).lower() in {"private", "self financing"} else str(ownership)
            if verified_ownership.lower() == normalized.lower():
                score += 15
                reasons.append("matches verified ownership")
        if autonomous is not None and verified_autonomous is not None:
            if verified_autonomous is autonomous:
                score += 15
                reasons.append("matches verified autonomous status")

        verified_website = verified_official_website(entry)
        admission_website = verified_college_page(entry, "admission_website")
        contact_page = verified_college_page(entry, "contact_page")

        autonomous_display = None
        if entry.get("autonomous_status") in {"Autonomous", "Non-Autonomous"} and (
            entry.get("autonomous_status_verified") is True
        ):
            autonomous_display = str(entry["autonomous_status"])

        ranked.append({
            "rank": 0,
            "code": code,
            "name": str(record.get("name", "")),
            "address": str(entry.get("address") or record.get("name", "")),
            "district": district,
            "branch": branch,
            "cutoff": historical if historical is not None else None,
            "requested_branch": branch_preferences[branch_rank] if branch_rank < len(branch_preferences) else branch,
            "dataset_branch": branch,
            "community": validation["community"],
            "admission_year": str(record.get("year", "")),
            "year": str(record.get("year", "")),
            "student_cutoff": cutoff,
            "cutoff_type": validation["cutoff_type"],
            "historical_cutoff": historical if historical is not None else None,
            "difference": difference,
            "provenance_status": PROVENANCE_2025,
            "ownership": verified_ownership,
            "autonomous": verified_autonomous,
            "autonomous_status": autonomous_display,
            "official_website": verified_website,
            "admission_website": admission_website,
            "contact_page": contact_page,
            "website_verified": bool(verified_website),
            "explanation": "; ".join(reasons) if reasons else "matches the supported mandatory filters",
            "_score": score,
        })

    ranked.sort(
        key=lambda row: (
            -row["_score"],
            abs(row["difference"]) if row["difference"] is not None else float("inf"),
            str(row["district"]).casefold(),
            str(row["code"]).zfill(10),
            str(row["dataset_branch"]).casefold(),
        )
    )
    for index, row in enumerate(ranked, 1):
        row["rank"] = index
        row.pop("_score", None)
    return ranked


def generate_recommendation_explanation(row: Dict) -> str:
    difference = row.get("difference")
    if difference is None:
        return (
            f"{row['explanation']}. "
            "A numerical historical cutoff comparison is unavailable for this score type."
        )
    points = f"{abs(difference):g}"
    direction = "above" if difference > 0 else ("below" if difference < 0 else "equal to")
    if difference == 0:
        comparison = "Your student cutoff is equal to the historical closing cutoff."
    else:
        comparison = f"Your score is {points} points {direction} the historical closing cutoff."
    return (
        f"{comparison} "
        "This comparison is a local historical dataset reference only. "
        f"{PROVENANCE_2025}; the source has not been independently verified and does not guarantee admission."
    )


def build_recommendation_response(
    profile: Dict,
    recommendations: Sequence[Dict],
    limit: Optional[int] = None,
) -> str:
    validation = validate_student_profile(profile)
    if not validation["valid"]:
        return "## No Recommendations\n\n" + "\n".join(f"- {error}" for error in validation["errors"])

    branch_display_map = {
        "PETROLEUM": "Petroleum Engineering",
        "CHEMICAL": "Chemical Engineering",
        "BIOTECH": "Biotechnology",
        "BIOMED": "Biomedical Engineering",
        "INDUSTRIAL_BIOTECH": "Industrial Biotechnology",
        "BIOTECH_BIOCHEM": "Biotechnology and Biochemical Engineering",
    }

    def _fmt_branch(b: str) -> str:
        return branch_display_map.get(str(b).strip().upper(), str(b))

    rows = list(recommendations)
    if limit is not None:
        rows = rows[:limit]
    if not rows:
        districts = ", ".join(profile.get("district_preferences") or profile.get("districts") or []) or "Any"
        raw_branches = profile.get("branch_preferences") or profile.get("branches") or []
        branches = ", ".join(_fmt_branch(branch) for branch in raw_branches) or "Any"
        return (
            "## No Exact Matches Found\n\n"
            f"**Category:** {COMMUNITY_DISPLAY.get(validation['community'], validation['community'])} | "
            f"**District:** {districts} | **Branch:** {branches}\n\n"
            "No college record matched the selected mandatory branch, community, district, and admission-year filters "
            "using verified metadata. Remove or broaden only optional preferences to continue "
            "(for example, reply `any district` or `any branch`)."
        )

    cutoff_text = (
        f"{validation['cutoff']:g}/200" if validation["cutoff_type"] == "official_normalized" and validation["cutoff"] is not None
        else "Not compatible for historical comparison"
    )
    branch_summary = ", ".join(
        _fmt_branch(b) for b in (profile.get("branch_preferences") or profile.get("branches") or [])
    ) or "Any"
    lines = [
        "## College Recommendations",
        "",
        f"**Cutoff:** {cutoff_text} | **Category:** {COMMUNITY_DISPLAY.get(validation['community'], validation['community'])} ({validation['community']})",
        f"**District:** {', '.join(profile.get('district_preferences') or profile.get('districts') or []) or 'Any'} | "
        f"**Branch:** {branch_summary} | **Dataset Year:** 2025",
        "",
        "| # | Code | College | District | Branch | Cutoff (2025) | Diff | Official Website |",
        "|--:|:----:|:--------|:---------|:-------|--------------:|-----:|:-----------------|",
    ]
    for row in rows:
        student_diff = "N/A" if row["difference"] is None else f"{row['difference']:+g}"
        historical = "N/A" if row["historical_cutoff"] is None else f"{row['historical_cutoff']:g}"
        short_name = str(row["name"]).split(",", 1)[0].strip()
        web_url = row.get("official_website")
        web_cell = f"[Visit]({web_url})" if row.get("website_verified") and web_url else "Not verified"
        lines.append(
            f"| {row['rank']} | `{row['code']}` | {short_name} | {row['district']} | "
            f"{row['dataset_branch']} | {historical} | {student_diff} | {web_cell} |"
        )
    lines.extend([
        "",
        "> Historical cutoff comparisons use the local 2025 dataset only. "
        "UNVERIFIED HISTORICAL DATASET - ADMISSION YEAR 2025. "
        "No admission probability or admission guarantee is implied.",
        "",
        "Type **`college 1`** (or **`college 2`**) for complete details, **`more`** for additional colleges, or use the interactive cards below.",
    ])
    return "\n".join(lines)


def file_fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    for candidate in (path, path.with_name("college_info.json")):
        if candidate.exists():
            stat = candidate.stat()
            digest.update(str(candidate).encode("utf-8"))
            digest.update(str(stat.st_size).encode("utf-8"))
            digest.update(str(stat.st_mtime_ns).encode("utf-8"))
    return digest.hexdigest()
