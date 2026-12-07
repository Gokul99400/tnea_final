"""
test_harness.py  â€”  TNEA Chatbot Filter Pipeline Test Suite
============================================================
Tests the REAL extract + filter pipeline from chatbot.py
against the 1,200-question dataset.

PIPELINE UNDER TEST:
  User Question
       â†“
  extract_cutoff / extract_category / extract_district /
  extract_branch / extract_college_type          (chatbot.py)
       â†“
  filter_and_rank / get_general_colleges         (chatbot.py)
       â†“
  Result count + PASS / FAIL

RUN:
  cd tnea_chatbot
  python test_harness.py

  # Flags:
  python test_harness.py --csv questions.csv    # custom dataset file
  python test_harness.py --limit 100            # only first N questions
  python test_harness.py --verbose              # print every row
  python test_harness.py --fail-only            # print only failures
  python test_harness.py --out results.csv      # output file (default: test_results.csv)
"""

import argparse
import csv
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# â”€â”€ Make chatbot.py importable from any working directory â”€â”€â”€â”€â”€â”€â”€â”€â”€
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.chatbot import (
    ALL_RECORDS,
    COLLEGE_INFO,
    DEFAULT_DATA_ADMISSION_YEAR,
    BRANCH_MAP,
    COMMUNITY_DISPLAY,
    DISTRICT_ALIASES,
    VALID_CATEGORIES,
    branch_matches,
    district_matches,
    extract_branch,
    extract_category,
    extract_college_type,
    extract_ownership,
    extract_autonomous,
    extract_cutoff,
    extract_district,
    filter_and_rank,
    get_general_colleges,
    is_any,
    new_state,
    normalize_district,
    college_type_matches,
    build_tiered_response,
    build_general_recommendation_response,
)
from services.college_data_service import CollegeRecommendationService

# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# CONSTANTS
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

DEFAULT_DATASET = Path(__file__).resolve().parent / "data" / "tnea_questions_dataset.csv"

# Also try a sibling path relative to this file
SIBLING_DATASET = DEFAULT_DATASET

RESULTS_FILE = Path(__file__).resolve().parent / "data" / "test_results.csv"

REACH_BAND = 5  # matches chatbot.py


def classify_metadata_availability(district, branch, ownership, autonomous, category, cutoff) -> str:
    """Measure verified classification coverage among candidates matching other filters."""
    wants_ownership = bool(ownership and not is_any(ownership) and ownership != "Autonomous")
    wants_autonomous = autonomous is not None or ownership == "Autonomous"
    if not wants_ownership and not wants_autonomous:
        return "NOT_REQUESTED"

    candidates = ALL_RECORDS
    if DEFAULT_DATA_ADMISSION_YEAR:
        candidates = [r for r in candidates if str(r.get("year", "")) == str(DEFAULT_DATA_ADMISSION_YEAR)]
    if district and not is_any(district):
        candidates = [r for r in candidates if district_matches(r.get("district"), district)]
    if branch and not is_any(branch):
        candidates = [r for r in candidates if branch_matches(r.get("branch"), branch)]
    if category and not is_any(category):
        candidates = [r for r in candidates if str(r.get("community", "")).upper() == str(category).upper()]
    if cutoff is not None:
        candidates = [r for r in candidates if r.get("cutoff") is not None and r["cutoff"] <= cutoff + REACH_BAND]

    codes = sorted({str(r.get("code", "")) for r in candidates if r.get("code")})
    if not codes:
        return "NO_BASE_CANDIDATES"

    available = 0
    for code in codes:
        ownership_available = (
            CollegeRecommendationService.get_verified_ownership(code, COLLEGE_INFO) is not None
            if wants_ownership else True
        )
        autonomous_available = (
            CollegeRecommendationService.get_verified_autonomous(code, COLLEGE_INFO) is not None
            if wants_autonomous else True
        )
        available += int(ownership_available and autonomous_available)
    if available == 0:
        return "UNAVAILABLE"
    if available < len(codes):
        return "PARTIAL"
    return "AVAILABLE"


# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# CONDITION PARSER  (parses the "Conditions" column from the CSV)
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def parse_conditions(cond_str: str) -> Dict[str, List[str]]:
    """
    Parse the Conditions column into a dict.
    e.g. "cutoff=180, branch=CSE, district=Coimbatore"
    -> {"cutoff": ["180"], "branch": ["CSE"], "district": ["Coimbatore"]}

    Multi-value keys (branch=X, branch=Y) are collected into lists.
    """
    result: Dict[str, List[str]] = {}
    for part in cond_str.split(","):
        part = part.strip()
        if "=" not in part:
            continue
        key, _, val = part.partition("=")
        key = key.strip().lower()
        val = val.strip()
        result.setdefault(key, []).append(val)
    return result


# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# QUESTION RUNNER  â€” core test logic
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class TestResult:
    __slots__ = (
        "q_id", "category", "question",
        "expected_conditions",
        "extracted_cutoff", "extracted_category",
        "extracted_district", "extracted_branch",
        "extracted_ownership", "extracted_autonomous",
        "extracted_college_type",
        "total_matches", "strict_matches", "reach_matches",
        "expected_zero",  # True when 0 results is CORRECT (data has no match)
        "pass_cutoff", "pass_category", "pass_district",
        "pass_branch", "pass_college_type",
        "overall_pass", "fail_reasons",
        "elapsed_ms",
        "outcome_classification", "actual_response", "metadata_availability",
    )

    def __init__(self):
        for s in self.__slots__:
            setattr(self, s, None)
        self.fail_reasons = []
        self.expected_zero = False
        self.outcome_classification = "UNEXPECTED_ZERO_RESULTS"
        self.actual_response = ""
        self.metadata_availability = "NOT_REQUESTED"


def data_supports(district, branch, ownership, autonomous, category, cutoff) -> bool:
    """
    Return True if the verified dataset contains ANY record that can satisfy the
    requested district + branch + college-type(+autonomous) + community + cutoff.

    This mirrors the pipeline's hard filters to decide whether a ZERO result is a
    genuine defect (data exists but not surfaced) or the CORRECT honest answer
    (the dataset simply has no such college). It intentionally returns False when
    the data genuinely lacks a matching college for the exact combination requested.
    """
    cands = ALL_RECORDS

    if district and not is_any(district):
        cands = [r for r in cands if district_matches(r.get("district"), district)]
    if branch and not is_any(branch):
        cands = [r for r in cands if branch_matches(r.get("branch"), branch)]

    if ownership and not is_any(ownership) and ownership != "Autonomous":
        cands = [r for r in cands if college_type_matches(r.get("name"), ownership)]

    if autonomous is True or ownership == "Autonomous":
        cands = [r for r in cands if "autonomous" in r.get("name", "").lower()]
    elif autonomous is False:
        cands = [r for r in cands if "autonomous" not in r.get("name", "").lower()]

    # Pipeline falls back to OC community when category is not supplied.
    target_cat = (category and category.upper()) or "OC"
    cands = [r for r in cands if r.get("community", "") == target_cat]

    if cutoff is not None:
        cands = [
            r for r in cands
            if r.get("cutoff") is not None and r.get("cutoff") <= cutoff + REACH_BAND
        ]

    return len(cands) > 0


def run_question(q_id: int, category: str, question: str,
                 conditions_str: str) -> TestResult:
    """
    Run a single question through the extract â†’ filter pipeline.
    Returns a TestResult with extraction accuracy and match counts.
    """
    r = TestResult()
    r.q_id = q_id
    r.category = category
    r.question = question
    r.expected_conditions = parse_conditions(conditions_str)

    t0 = time.perf_counter()

    # â”€â”€ 1. EXTRACTION â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    r.extracted_cutoff       = extract_cutoff(question)
    r.extracted_category     = extract_category(question)
    r.extracted_district     = extract_district(question)
    r.extracted_branch       = extract_branch(question)
    r.extracted_ownership    = extract_ownership(question)
    r.extracted_autonomous   = extract_autonomous(question)
    r.extracted_college_type = extract_college_type(question)
    r.metadata_availability = classify_metadata_availability(
        r.extracted_district, r.extracted_branch, r.extracted_ownership,
        r.extracted_autonomous, r.extracted_category, r.extracted_cutoff,
    )

    # â”€â”€ 2. BUILD STATE â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    state = new_state()
    state["cutoff"]       = r.extracted_cutoff
    state["category"]     = r.extracted_category or "OC"  # default
    state["district"]     = r.extracted_district
    state["branch"]       = r.extracted_branch
    state["ownership"]    = r.extracted_ownership
    state["autonomous"]   = r.extracted_autonomous
    state["college_type"] = r.extracted_ownership

    # â”€â”€ 3. FILTER â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if r.extracted_cutoff is not None and r.extracted_category is not None:
        # Personalized: strict + reach
        strict_recs = filter_and_rank(state, limit=9999, with_reach=False)
        reach_recs  = filter_and_rank(state, limit=9999, with_reach=True)
        r.strict_matches = len(strict_recs)
        r.reach_matches  = len(reach_recs) - len(strict_recs)
        r.total_matches  = len(reach_recs)
    else:
        # General: use OC proxy
        general_recs = get_general_colleges(
            district=r.extracted_district,
            branch=r.extracted_branch,
            ownership=r.extracted_ownership,
            autonomous=r.extracted_autonomous,
            limit=9999,
        )
        r.strict_matches = len(general_recs)
        r.reach_matches  = 0
        r.total_matches  = len(general_recs)

    r.elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

    # â”€â”€ 4. PASS/FAIL PER FIELD â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    exp = r.expected_conditions

    # CUTOFF
    exp_cutoffs = exp.get("cutoff", [])
    if not exp_cutoffs or exp_cutoffs == ["general"]:
        r.pass_cutoff = True  # not required by this question
    else:
        try:
            exp_co = float(exp_cutoffs[0])
            r.pass_cutoff = (r.extracted_cutoff is not None and
                             abs(r.extracted_cutoff - exp_co) < 0.6)
        except ValueError:
            r.pass_cutoff = True

    # CATEGORY / COMMUNITY
    exp_cats = exp.get("community", [])
    if not exp_cats:
        r.pass_category = True
    else:
        # Map expected community label â†’ canonical form using VALID_CATEGORIES
        exp_canon = VALID_CATEGORIES.get(exp_cats[0].lower())
        r.pass_category = (r.extracted_category == exp_canon) if exp_canon else True

    # DISTRICT (accept if extracted matches ANY expected district)
    exp_dists = exp.get("district", [])
    if not exp_dists or exp_dists == ["general"]:
        r.pass_district = True
    else:
        ext_d = normalize_district(r.extracted_district)
        matched_any_d = False
        for exp_d_raw in exp_dists:
            exp_d = normalize_district(exp_d_raw)
            if ext_d and exp_d and ext_d.lower() == exp_d.lower():
                matched_any_d = True
                break
        r.pass_district = matched_any_d

    # BRANCH  (accept if ANY expected branch was extracted)
    exp_branches = exp.get("branch", [])
    if not exp_branches or exp_branches == ["general"]:
        r.pass_branch = True
    else:
        # Map dataset branch labels to BRANCH_MAP keys
        _LABEL_TO_KEY = {
            "CSE": "CSE", "Information Technology": "IT", "ECE": "ECE",
            "EEE": "EEE", "Mechanical Engineering": "MECH",
            "Civil Engineering": "CIVIL", "Chemical Engineering": "CHEMICAL",
            "Petrochemical Engineering": "PETROCHEMICAL",
            "Petroleum Engineering": "PETROLEUM",
            "Biotechnology": "BIOTECH", "Biomedical Engineering": "BIOMED",
            "AI & Data Science": "AI_DS", "AI & ML": "CSE_AIML",
            "Automobile Engineering": "AUTOMOBILE",
            "Mechanical Engineering (Automobile)": "MECH_AUTOMOBILE",
            "Mechanical Engineering (Manufacturing)": "MECH_MANUFACTURING",
            "Environmental Engineering": "ENV",
            "Environmental Science & Technology": "ENV_SCIENCE_TECH",
            "Aeronautical Engineering": "AERONAUTICAL",
            "Aerospace Engineering": "AEROSPACE",
            "Mechatronics": "MECHATRONICS",
            "Food Technology": "FOOD_TECH",
            "Industrial Engineering": "INDUSTRIAL",
            "Robotics and Automation": "ROBOTICS_AUTOMATION",
            "Marine Engineering": "MARINE",
            "Agriculture Engineering": "AGRICULTURAL",
            "CSBS": "CSBS",
            "Industrial Biotechnology": "INDUSTRIAL_BIOTECH",
            "Biotechnology and Biochemical Engineering": "BIOTECH_BIOCHEM",
            "Chemical and Electrochemical Engineering": "CHEM_ELECTROCHEM",
            "Industrial Engineering and Management": "INDUSTRIAL_MANAGEMENT",
            "Civil and Structural Engineering": "CIVIL_STRUCTURAL",
            "Petroleum Engineering and Technology": "PETROLEUM_TECH",
            "CSE (IoT, Cyber Security & Blockchain)": "CSE_IOT_CYBER",
            "Artificial Intelligence and Machine Learning": "AIML_STANDALONE",
            "Cyber Security": "CYBER_STANDALONE",
            "Cloud Computing": "IT",
            "Electronics and Instrumentation": "EIE",
            "Software Engineering": "CSE",
            "Printing Technology": "PRINTING_PACKAGING",
            "Textile Technology": "TEXTILE",
        }
        matched_any = False
        for eb in exp_branches:
            key = _LABEL_TO_KEY.get(eb)
            if key and r.extracted_branch == key:
                matched_any = True
                break
            # Loose: if extracted branch name appears in expected
            if r.extracted_branch and r.extracted_branch.lower() in eb.lower():
                matched_any = True
                break
        r.pass_branch = matched_any

    # COLLEGE TYPE (OWNERSHIP + AUTONOMOUS)
    exp_ownership = exp.get("ownership", [])
    exp_auto      = exp.get("autonomous", [])

    if not exp_ownership or exp_ownership == ["general"]:
        pass_ow = True
    else:
        _OW_MAP = {
            "Government": "Government",
            "Government Aided": "Government Aided",
            "Private": "Self Financing",
            "Self-Financing": "Self Financing",
        }
        expected_types = [_OW_MAP.get(v, v) for v in exp_ownership]
        pass_ow = (r.extracted_ownership in expected_types) if r.extracted_ownership else False

    if not exp_auto or exp_auto == ["comparison"] or exp_auto == ["general"]:
        pass_auto = True
    else:
        if "yes" in [v.lower() for v in exp_auto]:
            pass_auto = (r.extracted_autonomous is True)
        elif "no" in [v.lower() for v in exp_auto]:
            pass_auto = (r.extracted_autonomous is False)
        else:
            pass_auto = True

    r.pass_college_type = pass_ow and pass_auto

    # â”€â”€ OVERALL â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    field_passes = [r.pass_cutoff, r.pass_category, r.pass_district,
                    r.pass_branch, r.pass_college_type]
    r.fail_reasons = []

    # Presence checks: question requires results
    needs_results = (r.extracted_cutoff is not None or
                     r.extracted_district is not None or
                     r.extracted_branch is not None)
    if needs_results and r.total_matches == 0:
        # Distinguish a real filter defect from a CORRECT empty answer.
        # If the verified dataset has a college matching district+branch+type
        # +community+cutoff yet the pipeline found none â†’ ZERO_RESULTS (bug).
        # If no such college exists in the data â†’ EXPECTED_ZERO (honest no-data
        # answer, aligned with the app's "never fabricate" principle).
        if data_supports(
            r.extracted_district, r.extracted_branch,
            r.extracted_ownership, r.extracted_autonomous,
            r.extracted_category, r.extracted_cutoff,
        ):
            r.fail_reasons.append("ZERO_RESULTS")
        else:
            r.expected_zero = True

    if not r.pass_cutoff:    r.fail_reasons.append("CUTOFF_MISMATCH")
    if not r.pass_category:  r.fail_reasons.append("CATEGORY_MISMATCH")
    if not r.pass_district:  r.fail_reasons.append("DISTRICT_NOT_EXTRACTED")
    if not r.pass_branch:    r.fail_reasons.append("BRANCH_NOT_EXTRACTED")
    if not r.pass_college_type: r.fail_reasons.append("TYPE_NOT_EXTRACTED")

    if r.total_matches > 0:
        r.outcome_classification = "PASS_WITH_VERIFIED_RESULTS"
    elif r.expected_zero:
        r.outcome_classification = "PASS_WITH_VALID_NO_RESULTS"
        if r.extracted_ownership is not None or r.extracted_autonomous is not None:
            response_state = new_state()
            response_state["cutoff"] = r.extracted_cutoff
            response_state["category"] = r.extracted_category or "OC"
            response_state["district"] = r.extracted_district
            response_state["branch"] = r.extracted_branch
            response_state["ownership"] = r.extracted_ownership
            response_state["autonomous"] = r.extracted_autonomous
            if response_state.get("cutoff") is not None and response_state.get("category"):
                r.actual_response, _ = build_tiered_response(response_state)
            else:
                recs = get_general_colleges(
                    district=response_state.get("district"),
                    branch=response_state.get("branch"),
                    college_type=response_state.get("college_type"),
                    ownership=response_state.get("ownership"),
                    autonomous=response_state.get("autonomous"),
                    limit=10,
                )
                r.actual_response = build_general_recommendation_response(recs, response_state)
            lower = r.actual_response.lower()
            if "verified" in lower and ("unavailable" in lower or "cannot reliably" in lower or "limitation" in lower):
                r.outcome_classification = "PASS_WITH_UNAVAILABLE_METADATA_EXPLANATION"
    elif "BRANCH_NOT_EXTRACTED" in r.fail_reasons:
        r.outcome_classification = "BRANCH_EXTRACTION_FAILURE"
    elif "ZERO_RESULTS" in r.fail_reasons:
        r.outcome_classification = "UNEXPECTED_ZERO_RESULTS"
        if r.extracted_ownership is not None or r.extracted_autonomous is not None:
            response_state = new_state()
            response_state["cutoff"] = r.extracted_cutoff
            response_state["category"] = r.extracted_category or "OC"
            response_state["district"] = r.extracted_district
            response_state["branch"] = r.extracted_branch
            response_state["ownership"] = r.extracted_ownership
            response_state["autonomous"] = r.extracted_autonomous
            if response_state.get("cutoff") is not None and response_state.get("category"):
                r.actual_response, _ = build_tiered_response(response_state)
            else:
                recs = get_general_colleges(
                    district=response_state.get("district"),
                    branch=response_state.get("branch"),
                    college_type=response_state.get("college_type"),
                    ownership=response_state.get("ownership"),
                    autonomous=response_state.get("autonomous"),
                    limit=10,
                )
                r.actual_response = build_general_recommendation_response(recs, response_state)
            lower = r.actual_response.lower()
            if "verified" in lower and ("unavailable" in lower or "cannot reliably" in lower or "limitation" in lower):
                r.outcome_classification = "PASS_WITH_UNAVAILABLE_METADATA_EXPLANATION"
                r.expected_zero = True
                r.fail_reasons = [reason for reason in r.fail_reasons if reason != "ZERO_RESULTS"]
    if r.fail_reasons:
        incorrect_reasons = {"CUTOFF_MISMATCH", "CATEGORY_MISMATCH", "DISTRICT_NOT_EXTRACTED",
                             "TYPE_NOT_EXTRACTED"}
        if any(reason in r.fail_reasons for reason in incorrect_reasons):
            r.outcome_classification = "INCORRECT_RESULTS"

    r.overall_pass = len(r.fail_reasons) == 0
    return r


# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# DATASET LOADER
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def load_questions(path: Path, limit: Optional[int] = None) -> List[dict]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            if limit and i >= limit:
                break
            rows.append(row)
    return rows


# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# REPORT WRITER
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

RESULT_HEADERS = [
    "ID", "Category", "Question",
    "Expected_Conditions",
    "Extracted_Cutoff", "Extracted_Category", "Extracted_District",
    "Extracted_Branch", "Extracted_Type",
    "Total_Matches", "Strict_Matches", "Reach_Matches",
    "Expected_Zero",
    "Pass_Cutoff", "Pass_Category", "Pass_District",
    "Pass_Branch", "Pass_Type",
    "Overall_Pass", "Fail_Reasons", "Elapsed_ms",
    "Outcome_Classification", "Actual_Response", "Metadata_Availability",
]


def write_results(results: List[TestResult], out_path: Path) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=RESULT_HEADERS)
        w.writeheader()
        for r in results:
            w.writerow({
                "ID":                   r.q_id,
                "Category":             r.category,
                "Question":             r.question,
                "Expected_Conditions":  r.expected_conditions,
                "Extracted_Cutoff":     r.extracted_cutoff,
                "Extracted_Category":   r.extracted_category,
                "Extracted_District":   r.extracted_district,
                "Extracted_Branch":     r.extracted_branch,
                "Extracted_Type":       r.extracted_college_type,
                "Total_Matches":        r.total_matches,
                "Strict_Matches":       r.strict_matches,
                "Reach_Matches":        r.reach_matches,
                "Expected_Zero":        "âœ“" if r.expected_zero else "",
                "Pass_Cutoff":          "âœ“" if r.pass_cutoff else "âœ—",
                "Pass_Category":        "âœ“" if r.pass_category else "âœ—",
                "Pass_District":        "âœ“" if r.pass_district else "âœ—",
                "Pass_Branch":          "âœ“" if r.pass_branch else "âœ—",
                "Pass_Type":            "âœ“" if r.pass_college_type else "âœ—",
                "Overall_Pass":         "PASS" if r.overall_pass else "FAIL",
                "Fail_Reasons":         "; ".join(r.fail_reasons),
                "Elapsed_ms":           r.elapsed_ms,
                "Outcome_Classification": r.outcome_classification,
                "Actual_Response":      r.actual_response,
                "Metadata_Availability": r.metadata_availability,
            })


# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# SUMMARY PRINTER
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def print_summary(results: List[TestResult]) -> None:
    total   = len(results)
    passed  = sum(1 for r in results if r.overall_pass)
    failed  = total - passed
    expzero = sum(1 for r in results if r.expected_zero)

    # Per-category stats
    by_cat: Dict[str, List[bool]] = {}
    for r in results:
        by_cat.setdefault(r.category, []).append(r.overall_pass)

    # Failure breakdown
    fail_counts: Dict[str, int] = {}
    for r in results:
        for reason in r.fail_reasons:
            fail_counts[reason] = fail_counts.get(reason, 0) + 1

    avg_ms = sum(r.elapsed_ms for r in results) / total if total else 0

    print("\n" + "=" * 65)
    print("  TNEA CHATBOT FILTER PIPELINE â€” TEST RESULTS")
    print("=" * 65)
    print(f"  Total Questions : {total:>6}")
    print(f"  PASSED          : {passed:>6}  ({100*passed/total:.1f}%)")
    print(f"  FAILED          : {failed:>6}  ({100*failed/total:.1f}%)")
    print(f"  Expected zero   : {expzero:>6}  (correct empty answers, no data match)")
    print(f"  Avg time/q      : {avg_ms:>6.2f} ms")
    print(f"  Data records    : {len(ALL_RECORDS):>6,}")
    print("-" * 65)
    print("  PASS RATE BY CATEGORY")
    print("-" * 65)
    for cat, outcomes in sorted(by_cat.items()):
        p = sum(outcomes)
        t = len(outcomes)
        filled = int(p / t * 20)
        bar = "#" * filled + "." * (20 - filled)
        print(f"  {cat:<35} [{bar}]  {p}/{t} ({100*p/t:.0f}%)")
    print("-" * 65)
    print("  FAILURE BREAKDOWN")
    print("-" * 65)
    for reason, count in sorted(fail_counts.items(), key=lambda x: -x[1]):
        print(f"  {reason:<35} {count:>4} failures")
    print("=" * 65)


# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# MAIN
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def main() -> None:
    parser = argparse.ArgumentParser(
        description="TNEA Chatbot Filter Pipeline Test Harness"
    )
    parser.add_argument(
        "--csv", type=Path, default=None,
        help="Path to question dataset CSV (default: auto-detected)",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Max questions to test (default: all)",
    )
    parser.add_argument(
        "--out", type=Path, default=RESULTS_FILE,
        help="Output CSV path (default: test_results.csv)",
    )
    parser.add_argument(
        "--verbose", action="store_true",
        help="Print every question result",
    )
    parser.add_argument(
        "--fail-only", action="store_true",
        help="Print only failed questions",
    )
    args = parser.parse_args()

    # â”€â”€ Locate dataset â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    dataset_path = args.csv
    if dataset_path is None:
        # Try sibling first (copy dataset beside this script)
        if SIBLING_DATASET.exists():
            dataset_path = SIBLING_DATASET
        else:
            # Walk up to find the artifact
            home = Path.home()
            candidates = [
                home / ".gemini" / "antigravity" / "brain" /
                "f892446d-30d1-43fa-9770-83a9775bd1b6" /
                "tnea_questions_dataset.csv",
                Path(__file__).resolve().parent / "tnea_questions_dataset.csv",
            ]
            for c in candidates:
                if c.exists():
                    dataset_path = c
                    break

    if dataset_path is None or not dataset_path.exists():
        print(
            "âŒ  Cannot find tnea_questions_dataset.csv.\n"
            "    Either:\n"
            "      a) Copy it beside test_harness.py, or\n"
            "      b) Run:  python test_harness.py --csv /path/to/dataset.csv\n"
        )
        sys.exit(1)

    print(f"\n[Dataset]  : {dataset_path}")
    print(f"[Records]  : {len(ALL_RECORDS):,} loaded from data.txt")
    print(f"[Output]   : {args.out}")

    # â”€â”€ Load questions â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    questions = load_questions(dataset_path, limit=args.limit)
    print(f"[Running]  : {len(questions)} questions\n")

    # â”€â”€ Run tests â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    results: List[TestResult] = []
    for i, row in enumerate(questions, 1):
        q_id      = int(row.get("ID", i))
        category  = row.get("Category", "").strip()
        question  = row.get("Question", "").strip()
        conditions = row.get("Conditions", "").strip()

        result = run_question(q_id, category, question, conditions)
        results.append(result)

        # â”€â”€ Console output â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        if args.verbose or (args.fail_only and not result.overall_pass):
            status = "[PASS]" if result.overall_pass else "[FAIL]"
            print(f"  [{q_id:>4}] {status}  ({result.elapsed_ms:5.1f}ms)  {result.total_matches:>4} results")
            print(f"         Q: {question[:80]}")
            if not result.overall_pass:
                print(f"         Fail: {'; '.join(result.fail_reasons)}")
                print(f"         Extracted: cutoff={result.extracted_cutoff} "
                      f"cat={result.extracted_category} "
                      f"dist={result.extracted_district} "
                      f"branch={result.extracted_branch} "
                      f"ownership={result.extracted_ownership} "
                      f"auto={result.extracted_autonomous}")
            print()

        elif i % 100 == 0:
            passed_so_far = sum(1 for r in results if r.overall_pass)
            print(f"  Progress: {i:>4}/{len(questions)}  |  "
                  f"Pass rate so far: {100*passed_so_far/i:.1f}%")

    # â”€â”€ Write CSV â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    write_results(results, args.out)
    print(f"\n[DONE] Results written to: {args.out}")

    # â”€â”€ Print summary â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    print_summary(results)

    # â”€â”€ Exit code â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    total  = len(results)
    passed = sum(1 for r in results if r.overall_pass)
    rate   = passed / total if total else 0
    sys.exit(0 if rate >= 0.70 else 1)  # fail CI if pass rate < 70%


if __name__ == "__main__":
    main()
