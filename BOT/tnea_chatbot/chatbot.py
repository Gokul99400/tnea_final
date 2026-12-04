"""
chatbot.py  —  TNEA Engineering College Counselling Chatbot  (Phase 1 + Phase 2)

ARCHITECTURE
  Python layer  : state management, parsing, filtering, ranking, tiers,
                  comparison, explanation, table generation, guided flow
  OpenRouter    : general TNEA questions, college explanations,
                  conversational responses

STRICT RULES
  - NEVER send full data.txt to OpenRouter
  - NEVER let LLM generate college recommendations
  - NEVER invent college names, codes, cutoffs, fees, placements, or seats
  - Category (community) is REQUIRED before personalized recommendations
  - is_any() MUST be used for every filter check — never bare `if value:`
  - filter_and_rank() is the ONLY source of college recommendations
  - Two filter modes: STRICT (cutoff <= student) and WITH_REACH (+5 band)
"""

import difflib
import math
import os
import re
import sys
import traceback
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from dotenv import load_dotenv
from openai import OpenAI

from college_data_service import (
    CollegeComparisonService,
    CollegeDataQualityService,
    CollegeDetailsService,
    CollegeRecommendationService,
    DNA,
    NEARBY_DISTRICTS,
    get_nearby_districts,
    load_college_info,
    verified_official_website,
)
from recommendation_engine import (
    build_recommendation_response,
    filter_by_admission_year,
    filter_by_branch,
    filter_by_community,
    filter_by_district,
    filter_by_verified_metadata,
    infer_cutoff_type,
    file_fingerprint,
    rank_colleges,
    resolve_branch_preferences,
    validate_student_profile,
)
from conversation_state import ConversationStateManager
from conversation_router import route_conversation
from entity_extractor import extract_entities
from followup_resolver import resolve_follow_up
from slot_filling import next_slot, question_for_slot


# ================================================================
# CONFIGURATION
# ================================================================

load_dotenv(Path(__file__).resolve().with_name(".env"))

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL   = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")
DATA_FILE_ENV      = os.getenv("TNEA_DATA_FILE", "")
MAX_HISTORY        = 20   # max conversation turns kept in LLM context
REACH_BAND         = 5    # marks above student cutoff included as "Reach"


OPENROUTER_TIMEOUT = 15.0 # seconds for external LLM calls
OPENROUTER_MAX_RETRIES = 0
MAX_USER_QUERY_CHARS = 2000

# ================================================================
# OPENROUTER CLIENT
# ================================================================

client = (
    OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
        timeout=OPENROUTER_TIMEOUT,
        max_retries=OPENROUTER_MAX_RETRIES,
    )
    if OPENROUTER_API_KEY
    else None
)


# ================================================================
# DATA FILE DISCOVERY
# ================================================================

def _find_data_file() -> Optional[Path]:
    base = Path(__file__).resolve().parent
    if DATA_FILE_ENV:
        p = Path(DATA_FILE_ENV)
        p = p if p.is_absolute() else base / p
        if p.exists():
            return p
    for name in ["data_cleaned.txt", "data.txt", "colleges.txt", "tnea_data.txt", "college_data.txt"]:
        p = base / name
        if p.exists():
            return p
    others = [f for f in base.glob("*.txt") if f.name.lower() != "requirements.txt"]
    return others[0] if others else None


DATA_FILE = _find_data_file()


# ================================================================
# COMMUNITY NORMALIZATION
# ================================================================

# Canonical tags that MUST match exactly what _norm_community() produces.
# data.txt stores: OC, BC, BCM, MBC, SC, SCA, ST
# "MBC/DNC" in data.txt → normalized to "MBC" by _norm_community().
# VALID_CATEGORIES must also map user input → "MBC" (not "MBC/DNC").
CANONICAL_COMMUNITIES = {"OC", "BC", "BCM", "MBC", "SC", "SCA", "ST"}

COMMUNITY_DISPLAY: Dict[str, str] = {
    "OC":  "Open Category (OC)",
    "BC":  "Backward Class (BC)",
    "BCM": "Backward Class Muslim (BCM)",
    "MBC": "Most Backward Class / MBC/DNC",
    "SC":  "Scheduled Caste (SC)",
    "SCA": "SC Arunthathiyar (SCA)",
    "ST":  "Scheduled Tribe (ST)",
}


def _norm_community(val: str) -> str:
    """Normalise a community value from data.txt to canonical form."""
    v = val.strip().upper()
    return {
        "MBC/DNC": "MBC",
        "MBCDNC":  "MBC",
        "MBC DNC": "MBC",
        "BCGM":    "BCM",
        "BCG":     "BC",
    }.get(v, v)


# ================================================================
# RECORD PARSING
# ================================================================

def parse_records(raw: str) -> List[Dict]:
    """
    Split raw text on '---' separators; parse each chunk into a dict.
    Returns exact-duplicate records only (keyed by code, branch, community, year, cutoff)
    that have at least: code, name, branch.
    """
    records: List[Dict] = []
    seen_keys: set = set()
    for chunk in re.split(r"\n-{3,}\n", raw):
        chunk = chunk.strip()
        if not chunk:
            continue
        # The header and first record share a delimiter block; only skip chunks
        # that do not contain a college record.
        if "College Code:" not in chunk:
            continue
        rec: Dict = {}
        for line in chunk.splitlines():
            if ":" not in line:
                continue
            key, _, val = line.partition(":")
            key, val = key.strip(), val.strip()
            if   key == "College Code":              rec["code"]      = val
            elif key == "College Name and Location": rec["name"]      = val
            elif key == "District":                  rec["district"]  = val
            elif key == "Branch":                    rec["branch"]    = val
            elif key == "Admission Year":            rec["year"]      = val
            elif key == "Community":                 rec["community"] = _norm_community(val)
            elif key == "Closing Cutoff Mark":
                rec["cutoff_raw"] = val
                try:    rec["cutoff"] = float(val)
                except (ValueError, TypeError): rec["cutoff"] = None
        if all(k in rec for k in ("code", "name", "branch")):
            dedup_key = (
                rec.get("code", ""),
                rec.get("branch", ""),
                rec.get("community", ""),
                rec.get("year", ""),
                rec.get("cutoff") if rec.get("cutoff") is not None else "INVALID:" + rec.get("cutoff_raw", ""),
            )
            if dedup_key not in seen_keys:
                seen_keys.add(dedup_key)
                records.append(rec)
    return records


RAW_RECORD_COUNT: int = 0


def _load_all() -> List[Dict]:
    global RAW_RECORD_COUNT
    if DATA_FILE is None:
        return []
    try:
        raw = DATA_FILE.read_text(encoding="utf-8", errors="ignore")
        raw_source = DATA_FILE.with_name("data.txt") if DATA_FILE.name == "data_cleaned.txt" else DATA_FILE
        count_source = raw_source.read_text(encoding="utf-8", errors="ignore") if raw_source.exists() else raw
        RAW_RECORD_COUNT = sum(
            1 for ch in re.split(r"\n-{3,}\n", count_source)
            if ch.strip() and "College Code:" in ch
        )
        return parse_records(raw)
    except Exception as exc:
        print(f"[chatbot] ERROR loading data: {exc}", file=sys.stderr)
        return []


# Loaded ONCE at module import — effectively cached for the lifetime of the process.
# NEVER sent wholesale to OpenRouter.
ALL_RECORDS: List[Dict] = _load_all()
COLLEGE_INFO: Dict[str, Dict] = load_college_info()
DATASET_ADMISSION_YEARS = sorted({str(r.get("year", "")).strip() for r in ALL_RECORDS if str(r.get("year", "")).strip()})
DEFAULT_DATA_ADMISSION_YEAR = max(DATASET_ADMISSION_YEARS) if DATASET_ADMISSION_YEARS else None
_DATA_SIGNATURE = file_fingerprint(DATA_FILE) if DATA_FILE is not None else ""


def refresh_data_if_changed() -> None:
    """Reload cached data only when the source or college metadata fingerprint changes."""
    global ALL_RECORDS, COLLEGE_INFO, DATASET_ADMISSION_YEARS, DEFAULT_DATA_ADMISSION_YEAR, _DATA_SIGNATURE
    signature = file_fingerprint(DATA_FILE) if DATA_FILE is not None else ""
    if signature == _DATA_SIGNATURE:
        return
    ALL_RECORDS = _load_all()
    COLLEGE_INFO = load_college_info()
    DATASET_ADMISSION_YEARS = sorted(
        {str(record.get("year", "")).strip() for record in ALL_RECORDS if str(record.get("year", "")).strip()}
    )
    DEFAULT_DATA_ADMISSION_YEAR = max(DATASET_ADMISSION_YEARS) if DATASET_ADMISSION_YEARS else None
    _DATA_SIGNATURE = signature


# ================================================================
# DATA VALIDATION  (run once at startup)
# ================================================================

def validate_data() -> str:
    """Return a Markdown-formatted field-level validation report."""
    if DATA_FILE is None:
        return "⚠️ **No data file found.** Place `data.txt` beside `app.py`."
    if not ALL_RECORDS:
        return f"⚠️ `{DATA_FILE.name}` found but **0 records** were parsed."

    total          = len(ALL_RECORDS)
    missing_code   = sum(1 for r in ALL_RECORDS if not r.get("code"))
    missing_name   = sum(1 for r in ALL_RECORDS if not r.get("name"))
    missing_dist   = sum(1 for r in ALL_RECORDS if not r.get("district"))
    missing_branch = sum(1 for r in ALL_RECORDS if not r.get("branch"))
    bad_cutoff     = sum(1 for r in ALL_RECORDS if r.get("cutoff") is None)
    bad_comm       = sum(1 for r in ALL_RECORDS if r.get("community") not in CANONICAL_COMMUNITIES)

    return (
        f"**Records loaded:** {total:,}\n"
        f"- Missing college codes: {missing_code}\n"
        f"- Missing college names: {missing_name}\n"
        f"- Missing districts: {missing_dist}\n"
        f"- Missing branches: {missing_branch}\n"
        f"- Invalid/missing cutoffs: {bad_cutoff}\n"
        f"- Unknown communities: {bad_comm}"
    )


def get_data_status() -> str:
    if DATA_FILE is None:
        return "No data file found. Place data.txt beside app.py."
    if not ALL_RECORDS:
        return f"File `{DATA_FILE.name}` found but 0 records were parsed."
    return f"Loaded **{len(ALL_RECORDS):,}** records from `{DATA_FILE.name}`."


# ================================================================
# ANY-VALUE HELPERS  — critical bug prevention
# ================================================================

def is_any(value) -> bool:
    """
    True when value means 'no preference / no filter'.
    Handles: None, '', 'any', 'all', 'no preference'.
    ALWAYS use this instead of bare `if value:` for filter checks.
    """
    if value is None:
        return True
    return str(value).strip().lower() in {"", "any", "all", "no preference"}


# ================================================================
# LOOKUP TABLES
# ================================================================

DISTRICT_ALIASES: Dict[str, str] = {
    "chennai": "Chennai", "chennai district": "Chennai", "madras": "Chennai",
    "kanchipuram": "Kancheepuram", "kancheepuram": "Kancheepuram", "kanchi": "Kancheepuram", "kancheepuram district": "Kancheepuram", "kanchipuram district": "Kancheepuram",
    "chengalpattu": "Chengalpattu", "chengalpet": "Chengalpattu", "chengalpattu district": "Chengalpattu", "chengalpat": "Chengalpattu",
    "coimbatore": "Coimbatore", "coimbatore district": "Coimbatore", "cbe": "Coimbatore", "kovai": "Coimbatore",
    "salem": "Salem", "salem district": "Salem",
    "madurai": "Madurai", "madurai district": "Madurai",
    "trichy": "Tiruchirappalli", "trichy district": "Tiruchirappalli", "tiruchi": "Tiruchirappalli", "tiruchi district": "Tiruchirappalli",
    "tiruchirappalli": "Tiruchirappalli", "tiruchirappalli district": "Tiruchirappalli", "tiruchirapalli": "Tiruchirappalli", "thiruchirappalli": "Tiruchirappalli",
    "tirunelveli": "Tirunelveli", "tirunelveli district": "Tirunelveli", "nellai": "Tirunelveli", "nellai district": "Tirunelveli", "thirunelveli": "Tirunelveli",
    "erode": "Erode", "erode district": "Erode",
    "vellore": "Vellore", "vellore district": "Vellore",
    "thanjavur": "Thanjavur", "thanjavur district": "Thanjavur", "tanjore": "Thanjavur",
    "tiruppur": "Tiruppur", "tiruppur district": "Tiruppur", "tirupur": "Tiruppur", "thiruppur": "Tiruppur", "thirupur": "Tiruppur",
    "dindigul": "Dindigul", "dindigul district": "Dindigul",
    "virudhunagar": "Virudhunagar", "virudhunagar district": "Virudhunagar",
    "thoothukudi": "Thoothukudi", "thoothukudi district": "Thoothukudi", "tuticorin": "Thoothukudi", "tuticorin district": "Thoothukudi",
    "sivaganga": "Sivagangai", "sivagangai": "Sivagangai", "sivaganga district": "Sivagangai", "sivagangai district": "Sivagangai",
    "namakkal": "Namakkal", "namakkal district": "Namakkal",
    "karur": "Karur", "karur district": "Karur",
    "cuddalore": "Cuddalore", "cuddalore district": "Cuddalore",
    "villupuram": "Viluppuram", "viluppuram": "Viluppuram", "villupuram district": "Viluppuram", "viluppuram district": "Viluppuram",
    "villpuram": "Viluppuram", "vilupuram": "Viluppuram", "villapuram": "Viluppuram", "vilapuram": "Viluppuram", "villupuram disrtict": "Viluppuram", "villpuram disrtict": "Viluppuram",
    "kallakurichi": "Kallakurichi", "kallakurichi district": "Kallakurichi",
    "dharmapuri": "Dharmapuri", "dharmapuri district": "Dharmapuri",
    "krishnagiri": "Krishnagiri", "krishnagiri district": "Krishnagiri",
    "thiruvallur": "Tiruvallur", "tiruvallur": "Tiruvallur", "tiruvallur district": "Tiruvallur", "thiruvallur district": "Tiruvallur",
    "tiruvannamalai": "Tiruvannamalai", "thiruvannamalai": "Tiruvannamalai", "tiruvannamalai district": "Tiruvannamalai",
    "nagapattinam": "Nagapattinam", "nagapattinam district": "Nagapattinam",
    "mayiladuthurai": "Mayiladuthurai", "mayiladuthurai district": "Mayiladuthurai", "mayavaram": "Mayiladuthurai",
    "perambalur": "Perambalur", "perambalur district": "Perambalur",
    "ariyalur": "Ariyalur", "ariyalur district": "Ariyalur",
    "pudukkottai": "Pudukkottai", "pudukkottai district": "Pudukkottai",
    "ramanathapuram": "Ramanathapuram", "ramanathapuram district": "Ramanathapuram", "ramnad": "Ramanathapuram",
    "the nilgiris": "The Nilgiris", "nilgiris": "The Nilgiris", "ooty": "The Nilgiris", "nilgiris district": "The Nilgiris",
    "tenkasi": "Tenkasi", "tenkasi district": "Tenkasi",
    "theni": "Theni", "theni district": "Theni",
    "ranipet": "Ranipet", "ranipet district": "Ranipet",
    "tirupathur": "Tirupathur", "tirupattur": "Tirupathur", "tirupathur district": "Tirupathur", "tirupattur district": "Tirupathur",
    "tiruvarur": "Tiruvarur", "thiruvarur": "Tiruvarur", "tiruvarur district": "Tiruvarur",
    "kanniyakumari": "Kanniyakumari", "kanyakumari": "Kanniyakumari", "kanniyakumari district": "Kanniyakumari",
}

DISTRICTS: List[str] = sorted(set(DISTRICT_ALIASES.values()))

# branch_display → {"user": [input aliases], "data": [data.txt keywords]}
# User branch phrase + canonical ID → exact verified raw branch names in data.txt
BRANCH_MAP: Dict[str, Dict[str, List[str]]] = {
    # ── Category 1: Computer Science & IT Streams ───────────────
    "CSE": {
        "user": [
            "computer science and engineering", "computer science engineering",
            "computer science & engineering", "computer science", "cse", "cs",
            "software engineering",
        ],
        "exact_raw": [
            "Computer Science And Engineering",
            "Computer Science And Engineering (Ss)",
        ],
        "data": ["computer science and engineering"],
    },
    "IT": {
        "user": ["information technology", "it", "cloud computing"],
        "exact_raw": [
            "Information Technology",
            "Information Technology (Ss)",
        ],
        "data": ["information technology"],
    },
    "AI_DS": {
        "user": [
            "artificial intelligence and data science",
            "artificial intelligence & data science",
            "ai and data science", "ai & data science", "ai data science",
            "ai and ds", "ai & ds", "ai&ds", "ai ds", "aids",
        ],
        "exact_raw": [
            "Artificial Intelligence And Data Science",
            "Artificial Intelligence And Data Science (Ss)",
        ],
        "data": ["artificial intelligence and data science"],
    },
    "CSE_AIML": {
        "user": [
            "computer science and engineering (artificial intelligence and machine learning)",
            "computer science and engineering (ai and machine learning)",
            "computer science and engineering (ai & ml)",
            "computer science and engineering ai and ml",
            "computer science & engineering (ai & ml)",
            "cse (artificial intelligence and machine learning)",
            "cse (ai and machine learning)",
            "cse (ai and ml)", "cse (ai & ml)", "cse ai & ml", "cse aiml",
            "ai and machine learning", "ai & machine learning",
            "ai and ml", "ai & ml", "ai&ml", "ai ml", "aiml",
        ],
        "exact_raw": [
            "Computer Science And Engineering (Artificial Intelligence And Machine Learning)",
            "Computer Science And Engineering (Artificial Intelligence And Machine Learning) (Ss)",
            "Computer Science And Engineering (Ai And Machine Learning)",
        ],
        "data": ["artificial intelligence and machine learning", "ai and machine learning"],
    },
    "CSE_CYBER": {
        "user": [
            "computer science and engineering (cyber security)",
            "computer science and engineering cyber security",
            "cse (cyber security)", "cse cyber security",
            "cyber security engineering", "cybersecurity",
        ],
        "exact_raw": [
            "Computer Science And Engineering (Cyber Security)",
        ],
        "data": ["cyber security"],
    },
    "CSE_IOT": {
        "user": [
            "computer science and engineering (internet of things)",
            "computer science and engineering iot",
            "cse (internet of things)", "cse (iot)", "cse iot", "cse-iot",
            "internet of things engineering", "internet of things", "iot",
        ],
        "exact_raw": [
            "Computer Science And Engineering (Internet Of Things)",
        ],
        "data": ["internet of things"],
    },
    "CSE_DS": {
        "user": [
            "computer science and engineering (data science)",
            "computer science and engineering data science",
            "cse (data science)", "cse data science", "cse ds", "cse-ds",
        ],
        "exact_raw": [
            "Computer Science And Engineering (Data Science)",
        ],
        "data": ["computer science and engineering (data science)"],
    },
    "CSBS": {
        "user": [
            "computer science and business systems", "computer science and business system",
            "computer science and bussiness system", "csbs",
        ],
        "exact_raw": [
            "Computer Science And Bussiness System",
            "Computer Science And Business System (Ss)",
        ],
        "data": ["computer science and business", "computer science and bussiness"],
    },
    "CCE": {
        "user": [
            "computer and communication engineering",
            "computer & communication engineering",
            "computer communication engineering", "cce",
        ],
        "exact_raw": [
            "Computer And Communication Engineering",
        ],
        "data": ["computer and communication engineering"],
    },

    # ── Category 2: Electronics, Electrical & Instrumentation Streams ─
    "ECE": {
        "user": [
            "electronics and communication engineering",
            "electronics and communication", "electronics & communication", "ece",
        ],
        "exact_raw": [
            "Electronics And Communication Engineering",
            "Electronics And Communication Engineering (Ss)",
        ],
        "data": ["electronics and communication engineering"],
    },
    "EEE": {
        "user": [
            "electrical and electronics engineering",
            "electrical and electronics", "electrical & electronics", "eee",
        ],
        "exact_raw": [
            "Electrical And Electronics Engineering",
            "Electrical And Electronics Engineering (Ss)",
        ],
        "data": ["electrical and electronics engineering"],
    },
    "EIE": {
        "user": [
            "electronics and instrumentation engineering",
            "electronics and instrumentation", "electronics & instrumentation", "eie",
        ],
        "exact_raw": [
            "Electronics And Instrumentation Engineering",
        ],
        "data": ["electronics and instrumentation engineering"],
    },
    "ICE": {
        "user": [
            "instrumentation and control engineering",
            "instrumentation and control", "instrumentation & control", "ice",
        ],
        "exact_raw": [
            "Instrumentation And Control Engineering",
            "Instrumentation And Control Engineering (Ss)",
        ],
        "data": ["instrumentation and control engineering"],
    },
    "VLSI": {
        "user": [
            "electronics engineering (vlsi design and technology)",
            "electronics engineering vlsi design and technology",
            "vlsi design and technology", "vlsi design", "vlsi",
        ],
        "exact_raw": [
            "Electronics Engineering (Vlsi Design And Technology)",
            "Electronics Engineering (Vlsi Design And Technology) (Ss)",
        ],
        "data": ["vlsi design and technology"],
    },
    "MED_ELECTRONICS": {
        "user": [
            "medical electronics engineering", "medical electronics", "med electronics",
        ],
        "exact_raw": [
            "Medical Electronics Engineering",
        ],
        "data": ["medical electronics engineering"],
    },

    # ── Category 3: Mechanical, Automobile & Aerospace Streams ──
    "MECH": {
        "user": ["mechanical engineering", "mechanical", "mech"],
        "exact_raw": [
            "Mechanical Engineering",
            "Mechanical Engineering (Ss)",
        ],
        "data": ["mechanical engineering"],
    },
    "MECHATRONICS": {
        "user": ["mechatronics engineering", "mechatronics", "mechat"],
        "exact_raw": [
            "Mechatronics Engineering",
            "Mechatronics (Ss)",
        ],
        "data": ["mechatronics"],
    },
    "ROBOTICS_AUTOMATION": {
        "user": ["robotics and automation", "robotics & automation", "robotics", "automation"],
        "exact_raw": [
            "Robotics And Automation",
            "Robotics And Automation (Ss)",
        ],
        "data": ["robotics and automation"],
    },
    "AUTOMOBILE": {
        "user": [
            "automobile engineering",
            "automobile", "auto",
        ],
        "exact_raw": [
            "Automobile Engineering",
            "Automobile Engineering (Ss)",
        ],
        "data": ["automobile"],
    },
    "AERONAUTICAL": {
        "user": ["aeronautical engineering", "aeronautical", "aero"],
        "exact_raw": [
            "Aeronautical Engineering",
        ],
        "data": ["aeronautical engineering"],
    },
    "AEROSPACE": {
        "user": ["aerospace engineering", "aerospace"],
        "exact_raw": [
            "Aerospace Engineering",
        ],
        "data": ["aerospace engineering"],
    },
    "PRODUCTION": {
        "user": ["production engineering", "production"],
        "exact_raw": [
            "Production Engineering",
            "Production Engineering (Ss)",
        ],
        "data": ["production engineering"],
    },
    "MANUFACTURING": {
        "user": [
            "manufacturing engineering",
        ],
        "exact_raw": [
            "Manufacturing Engineering",
        ],
        "data": ["manufacturing engineering", "mechanical engineering (manufacturing)"],
    },
    "INDUSTRIAL": {
        "user": [
            "industrial engineering",
            "industrial engg",
        ],
        "exact_raw": [
            "Industrial Engineering",
        ],
        "data": ["industrial engineering"],
    },
    "MARINE": {
        "user": ["marine engineering", "marine"],
        "exact_raw": [
            "Marine Engineering",
        ],
        "data": ["marine engineering"],
    },

    # ── Category 4: Civil & Architecture / Planning Streams ─────
    "CIVIL": {
        "user": [
            "civil engineering", "civil",
        ],
        "exact_raw": [
            "Civil Engineering",
            "Civil Engineering (Ss)",
        ],
        "data": ["civil engineering", "civil and structutural"],
    },
    "GEO_INFORMATICS": {
        "user": ["geo informatics", "geo-informatics", "geoinformatics"],
        "exact_raw": [
            "Geo Informatics",
        ],
        "data": ["geo informatics"],
    },
    "B.PLAN": {
        "user": ["b.plan", "b plan", "bplan", "bachelor of planning"],
        "exact_raw": [
            "B.Plan",
        ],
        "data": ["b.plan"],
    },

    # ── Category 5: Chemical, Bio & Textile Streams ─────────────
    "BIOTECH": {
        "user": [
            "biotechnology", "bio technology", "biotech", "bio tech", "bio",
        ],
        "exact_raw": [
            "Bio Technology",
            "Bio Technology (Ss)",
        ],
        "data": ["bio technology"],
    },
    "BIOMED": {
        "user": [
            "biomedical engineering", "bio medical engineering",
            "biomedical", "bio medical",
        ],
        "exact_raw": [
            "Bio Medical Engineering",
            "Bio Medical Engineering (Ss)",
        ],
        "data": ["bio medical engineering"],
    },
    "CHEMICAL": {
        "user": [
            "chemical engineering", "chemical", "chem", "chemical engineer",
            "chemical engg", "chemical eng.", "chemcical enginerring",
            "chemical enginerring", "chemcial engg", "chemcal engineering",
        ],
        "exact_raw": [
            "Chemical Engineering",
            "Chemical Engineering (Ss)",
        ],
        "data": ["chemical engineering", "chemical and electro chemical"],
    },
    "PHARMA": {
        "user": [
            "pharmaceutical technology", "pharmaceutical engineering",
            "pharma technology", "pharmaceutical",
        ],
        "exact_raw": [
            "Pharmaceutical Technology",
            "Pharmaceutical Technology (Ss)",
        ],
        "data": ["pharmaceutical technology"],
    },
    "FOOD_TECH": {
        "user": ["food technology", "food tech", "food processing"],
        "exact_raw": [
            "Food Technology",
            "Food Technology (Ss)",
        ],
        "data": ["food technology"],
    },
    "PETROLEUM": {
        "user": [
            "petroleum engineering", "petroleum",
        ],
        "exact_raw": [
            "Petroleum Engineering",
        ],
        "data": ["petroleum engineering"],
    },
    "PETROCHEMICAL": {
        "user": [
            "petrochemical technology", "petrochemical engineering",
            "petro chemical engineering", "petrochemical", "petro chem engineering",
            "petrochem", "petro chemical technology", "petro chemical",
        ],
        "exact_raw": [
            "Petro Chemical Technology",
        ],
        "data": ["petro chemical technology"],
    },
    "AGRICULTURAL": {
        "user": [
            "agricultural engineering", "agriculture engineering",
            "agricultural", "agriculture", "agri",
        ],
        "exact_raw": [
            "Agricultural Engineering",
            "Agriculture Engineering",
        ],
        "data": ["agricultural engineering", "agriculture engineering"],
    },
    "TEXTILE": {
        "user": ["textile technology", "textile engineering", "textile"],
        "exact_raw": [
            "Textile Technology",
            "Textile Technology (Ss)",
        ],
        "data": ["textile technology"],
    },
    "FASHION": {
        "user": ["fashion technology", "fashion"],
        "exact_raw": [
            "Fashion Technology",
            "Fashion Technology (Ss)",
        ],
        "data": ["fashion technology"],
    },
    "LEATHER": {
        "user": ["leather technology", "leather engineering", "leather"],
        "exact_raw": [
            "Leather Technology",
        ],
        "data": ["leather technology"],
    },
    "CERAMIC": {
        "user": ["ceramic technology", "ceramic engineering", "ceramic", "ceramics"],
        "exact_raw": [
            "Ceramic Technology (Ss)",
        ],
        "data": ["ceramic technology"],
    },
    "RUBBER_PLASTIC": {
        "user": ["rubber and plastic technology", "rubber technology", "rubber"],
        "exact_raw": [
            "Rubber And Plastic Technology",
        ],
        "data": ["rubber and plastic technology"],
    },
    "PRINTING_PACKAGING": {
        "user": [
            "printing and packaging technology", "printing and packing technology",
            "printing technology", "printing and packaging", "printing",
        ],
        "exact_raw": [
            "Printing Technology",
        ],
        "data": ["printing technology"],
    },
    "MATERIAL_SCIENCE": {
        "user": [
            "material science and engineering", "materials science and engineering",
            "material science", "materials science",
        ],
        "exact_raw": [
            "Material Science And Engineering (Ss)",
        ],
        "data": ["material science and engineering"],
    },
    "MINING": {
        "user": ["mining engineering", "mining"],
        "exact_raw": [
            "Mining Engineering",
        ],
        "data": ["mining engineering"],
    },
    "HANDLOOM_TEXTILE": {
        "user": ["handloom and textile technology", "handloom technology", "handloom"],
        "exact_raw": [
            "Handloom And Textile Technology",
        ],
        "data": ["handloom and textile technology"],
    },

    # ── Additional Distinct Dataset Specializations (zero collision) ─
    "CSD": {
        "user": ["computer science and design", "computer science & design"],
        "exact_raw": ["Computer Science And Design"],
        "data": ["computer science and design"],
    },
    "CST": {
        "user": ["computer science and technology", "computer science & technology"],
        "exact_raw": ["Computer Science And Technology"],
        "data": ["computer science and technology"],
    },
    "CSE_AI": {
        "user": ["computer science and engineering (artificial intelligence)", "computer science and engineering(artificial intelligence)"],
        "exact_raw": ["Computer Science And Engineering(Artificial Intelligence)"],
        "data": ["computer science and engineering(artificial intelligence)"],
    },
    "MTECH_CSE": {
        "user": [
            "m.tech. computer science and engineering (integrated 5 years)",
            "m.tech computer science and engineering",
            "integrated mtech cse",
        ],
        "exact_raw": ["M.Tech. Computer Science And Engineering (Integrated 5 Years)"],
        "data": ["m.tech. computer science and engineering"],
    },
    "ECE_ACT": {
        "user": [
            "electronics and communication (advanced communication technology)",
            "electronics and communication ( advanced communication technology)",
            "advanced communication technology",
        ],
        "exact_raw": [
            "Electronics And Communication (Advanced Communication Technology)",
            "Electronics And Communication ( Advanced Communication Technology)",
        ],
        "data": ["advanced communication technology"],
    },
    "ELCE": {
        "user": ["electronics and computer engineering"],
        "exact_raw": ["Electronics And Computer Engineering"],
        "data": ["electronics and computer engineering"],
    },
    "EECE": {
        "user": ["electrical and computer engineering"],
        "exact_raw": ["Electrical And Computer Engineering"],
        "data": ["electrical and computer engineering"],
    },
    "ROBOTICS_AI": {
        "user": ["robotics and artificial intelligence", "robotics and ai"],
        "exact_raw": ["Robotics And Artificial Intelligence"],
        "data": ["robotics and artificial intelligence"],
    },
    "MECH_AUTO_M": {
        "user": ["mechanical and automation engineering", "mechanical and automation"],
        "exact_raw": ["Mechanical And Automation Engineering"],
        "data": ["mechanical and automation engineering"],
    },
    "MECH_SMART": {
        "user": ["mechanical and smart manufacturing", "smart manufacturing"],
        "exact_raw": ["Mechanical And Smart Manufacturing"],
        "data": ["mechanical and smart manufacturing"],
    },
    "MECH_ADDITIVE": {
        "user": ["mechanical and mechatronics engineering (additive manufacturing)", "additive manufacturing"],
        "exact_raw": ["Mechanical And Mechatronics Engineering (Additive Manufacturing)"],
        "data": ["additive manufacturing"],
    },
    "CIVIL_ENV": {
        "user": ["civil engineering (environmental engineering)", "civil environmental engineering"],
        "exact_raw": ["Civil Engineering (Environmental Engineering)"],
        "data": ["civil engineering (environmental engineering)"],
    },
    "APPAREL": {
        "user": ["apparel technology"],
        "exact_raw": ["Apparel Technology (Ss)"],
        "data": ["apparel technology"],
    },
    "B.DES": {
        "user": ["b.des", "b des", "bdes", "bachelor of design"],
        "exact_raw": ["Bachelor Of Design"],
        "data": ["bachelor of design"],
    },
    "ENV": {
        "user": [
            "environmental engineering",
        ],
        "exact_raw": ["Environmental Engineering"],
        "data": ["environmental engineering"],
    },
    "INTERIOR": {
        "user": ["interior design"],
        "exact_raw": ["Interior Design", "Interior Design (Ss)"],
        "data": ["interior design"],
    },
    "METALLURGY": {
        "user": ["metallurgical engineering", "metallurgy engineering", "metallurgy", "metallurgical"],
        "exact_raw": ["Metallurgical Engineering", "Metallurgical Engineering (Ss)"],
        "data": ["metallurgical engineering"],
    },
    "PLASTIC": {
        "user": ["plastic technology", "plastics technology", "plastic engineering"],
        "exact_raw": ["Plastic Technology"],
        "data": ["plastic technology"],
    },
    "SAFETY": {
        "user": ["safety and fire engineering", "fire and safety engineering", "safety and fire", "fire and safety"],
        "exact_raw": ["Safety And Fire Engineering"],
        "data": ["safety and fire engineering"],
    },
    # Explicit identifiers for dataset titles that should not be collapsed
    # into a neighbouring programme without official equivalence evidence.
    "CSE_IOT_CYBER": {
        "user": [
            "computer science and engineering (internet of things and cyber security including block chain technology)",
            "cse (internet of things and cyber security including block chain technology)",
            "cse (iot and cyber security including blockchain)",
            "cse iot and cyber security including blockchain",
            "iot and cyber security including blockchain", "iot and cyber security",
        ],
        "exact_raw": ["Computer Science And Engineering (Internet Of Things And Cyber Security Including Block Chain Technology)"],
        "data": ["internet of things and cyber security including block chain"],
    },
    "AIML_STANDALONE": {
        "user": ["artificial intelligence and machine learning", "artificial intelligence & machine learning"],
        "exact_raw": ["Artificial Intelligence And Machine Learning"],
        "data": ["artificial intelligence and machine learning"],
    },
    "INDUSTRIAL_BIOTECH": {
        "user": ["industrial biotechnology", "industrial bio technology"],
        "exact_raw": ["Industrial Bio Technology", "Industrial Bio Technology (Ss)"],
        "data": ["industrial bio technology"],
    },
    "BIOTECH_BIOCHEM": {
        "user": ["biotechnology and biochemical engineering", "bio technology and bio chemical engineering"],
        "exact_raw": ["Bio Technology And Bio Chemical Engineering"],
        "data": ["bio technology and bio chemical engineering"],
    },
    "CHEM_ELECTROCHEM": {
        "user": ["chemical and electrochemical engineering", "chemical and electro chemical engineering", "chemical and electro chemical"],
        "exact_raw": ["Chemical And Electro Chemical Engineering (Ss)"],
        "data": ["chemical and electro chemical engineering"],
    },
    "INDUSTRIAL_MANAGEMENT": {
        "user": ["industrial engineering and management"],
        "exact_raw": ["Industrial Engineering And Management"],
        "data": ["industrial engineering and management"],
    },
    "CIVIL_STRUCTURAL": {
        "user": ["civil and structural engineering", "civil and structutural engineering", "civil and structutural"],
        "exact_raw": ["Civil And Structutural Engineering"],
        "data": ["civil and structutural engineering"],
    },
    "PETROLEUM_TECH": {
        "user": ["petroleum engineering and technology"],
        "exact_raw": ["Petroleum Engineering And Technology (Ss)"],
        "data": ["petroleum engineering and technology"],
    },
    "CYBER_STANDALONE": {
        "user": ["cyber security", "cybersecurity"],
        "exact_raw": ["Cyber Security"],
        "data": ["cyber security"],
    },
    "MECH_AUTOMOBILE": {
        "user": ["mechanical engineering (automobile)"],
        "exact_raw": ["Mechanical Engineering (Automobile)"],
        "data": ["mechanical engineering (automobile)"],
    },
    "MECH_MANUFACTURING": {
        "user": ["mechanical engineering (manufacturing)"],
        "exact_raw": ["Mechanical Engineering (Manufacturing)"],
        "data": ["mechanical engineering (manufacturing)"],
    },
    "MECH_TAMIL": {
        "user": ["mechanical engineering tamil medium", "mechanical engineering (tamil medium)"],
        "exact_raw": ["Mechanical Engineering (Tamil Medium)"],
        "data": ["mechanical engineering (tamil medium)"],
    },
    "MECH_SANDWICH": {
        "user": ["mechanical engineering sandwich", "mechanical engineering (sandwich)"],
        "exact_raw": ["Mechanical Engineering (Sandwich) (Ss)"],
        "data": ["mechanical engineering (sandwich)"],
    },
    "CIVIL_TAMIL": {
        "user": ["civil engineering tamil medium", "civil engineering (tamil medium)"],
        "exact_raw": ["Civil Engineering (Tamil Medium)"],
        "data": ["civil engineering (tamil medium)"],
    },
    "ENV_SCIENCE_TECH": {
        "user": ["environmental science and technology", "environmental science & technology", "environmental science"],
        "exact_raw": ["Environmental Science & Technology"],
        "data": ["environmental science and technology", "environmental science"],
    },
}

LEGACY_BRANCH_ALIASES: Dict[str, str] = {
    "AI & DS": "AI_DS",
    "AI & ML": "CSE_AIML",
    "AGRI": "AGRICULTURAL",
    "CHEM": "CHEMICAL",
    "PETROCHEM": "PETROCHEMICAL",
    "ROBOTICS": "ROBOTICS_AUTOMATION",
    "MECHAT": "MECHATRONICS",
    "FOOD": "FOOD_TECH",
    "INDENG": "INDUSTRIAL",
    "AUTO": "AUTOMOBILE",
    "AERO": "AERONAUTICAL",
    "PRINTING": "PRINTING_PACKAGING",
    "MATERIALS": "MATERIAL_SCIENCE",
    "GEOINF": "GEO_INFORMATICS",
    "RUBBER": "RUBBER_PLASTIC",
    "CYBER": "CSE_CYBER",
}

_RAW_BRANCH_TO_ID: Dict[str, str] = {}
for _bid, _binfo in BRANCH_MAP.items():
    for _raw_b in _binfo.get("exact_raw", []):
        _RAW_BRANCH_TO_ID[_raw_b.strip().lower()] = _bid

# Parent search options include teaching-mode/programme variants, while the
# variant IDs remain available for exact matching. Automobile and Manufacturing
# are intentionally excluded from the Mechanical parent.
BRANCH_PARENT_IDS = {
    "MECH": {"MECH_TAMIL", "MECH_SANDWICH"},
    "CIVIL": {"CIVIL_TAMIL"},
}


def normalize_branch_id(branch_id: Optional[str]) -> Optional[str]:
    if not branch_id:
        return None
    up = str(branch_id).strip().upper()
    return LEGACY_BRANCH_ALIASES.get(up, up)

# User input → canonical community
# IMPORTANT: must map to "MBC" not "MBC/DNC" — that is what _norm_community() produces.
VALID_CATEGORIES: Dict[str, str] = {
    "oc":          "OC",
    "bc":          "BC",
    "bcm":         "BCM",
    "mbc":         "MBC",
    "mbc/dnc":     "MBC",
    "mbc & dnc":   "MBC",
    "mbc and dnc": "MBC",
    "dnc":         "MBC",
    "sc":          "SC",
    "sca":         "SCA",
    "st":          "ST",
}

# Branch abbreviations used only to guard "vs" intent detection
_BRANCH_ABBREVS = frozenset(
    [b.lower() for b in BRANCH_MAP]
    + [a for info in BRANCH_MAP.values() for a in info["user"]]
)


# ================================================================
# NORMALIZATION HELPERS
# ================================================================

def normalize_district(value) -> Optional[str]:
    if not value:
        return None
    val_l = str(value).strip().lower()
    if val_l in {"any", "all", "all districts", "none", ""}:
        return None
    if val_l in DISTRICT_ALIASES:
        return DISTRICT_ALIASES[val_l]
    close = difflib.get_close_matches(val_l, DISTRICT_ALIASES, n=2, cutoff=0.72)
    if not close:
        return None
    best_canonical = DISTRICT_ALIASES[close[0]]
    best_score = difflib.SequenceMatcher(None, val_l, close[0]).ratio()
    if len(close) > 1:
        next_canonical = DISTRICT_ALIASES[close[1]]
        next_score = difflib.SequenceMatcher(None, val_l, close[1]).ratio()
        if next_canonical != best_canonical and best_score - next_score < 0.06:
            return None
    return best_canonical


def district_matches(record_district: Optional[str], requested: Optional[str]) -> bool:
    if not requested or is_any(requested):
        return True
    actual = normalize_district(record_district)
    want   = normalize_district(requested)
    if not want or not actual:
        return False
    return actual.lower() == want.lower()


def branch_matches(record_branch: Optional[str], requested: Optional[str]) -> bool:
    if not requested or is_any(requested):
        return True
    if not record_branch:
        return False
    rec_norm = " ".join(record_branch.strip().lower().split())
    req_norm = normalize_branch_id(requested)
    if rec_norm in _RAW_BRANCH_TO_ID:
        record_id = _RAW_BRANCH_TO_ID[rec_norm]
        return record_id == req_norm or record_id in BRANCH_PARENT_IDS.get(req_norm or "", set())
    entry = BRANCH_MAP.get(req_norm or "", {})
    exact_raw = entry.get("exact_raw")
    if exact_raw:
        return rec_norm in {" ".join(x.strip().lower().split()) for x in exact_raw}
    data_kws = entry.get("data", [str(requested).lower()])
    return any(kw in rec_norm for kw in data_kws)


def _display_branch(branch: Optional[str]) -> str:
    labels = {
        "CSE":                 "CSE",
        "IT":                  "IT",
        "AI_DS":               "AI & DS",
        "CSE_AIML":            "CSE (AI & ML)",
        "CSE_CYBER":           "CSE (Cyber Security)",
        "CSE_IOT":             "CSE (IoT)",
        "CSE_DS":              "CSE (Data Science)",
        "CSE_IOT_CYBER":       "CSE (IoT, Cyber Security & Blockchain)",
        "CYBER_STANDALONE":    "Cyber Security",
        "AIML_STANDALONE":     "Artificial Intelligence and Machine Learning",
        "CSBS":                "CSBS",
        "CCE":                 "CCE",
        "ECE":                 "ECE",
        "EEE":                 "EEE",
        "EIE":                 "EIE",
        "ICE":                 "ICE",
        "VLSI":                "VLSI Design & Technology",
        "MED_ELECTRONICS":     "Medical Electronics",
        "MECH":                "Mechanical Engineering",
        "MECH_TAMIL":          "Mechanical Engineering (Tamil Medium)",
        "MECH_SANDWICH":       "Mechanical Engineering (Sandwich)",
        "MECHATRONICS":        "Mechatronics Engineering",
        "ROBOTICS_AUTOMATION": "Robotics and Automation",
        "AUTOMOBILE":          "Automobile Engineering",
        "MECH_AUTOMOBILE":    "Mechanical Engineering (Automobile)",
        "AERONAUTICAL":        "Aeronautical Engineering",
        "AEROSPACE":           "Aerospace Engineering",
        "PRODUCTION":          "Production Engineering",
        "MANUFACTURING":       "Manufacturing Engineering",
        "MECH_MANUFACTURING": "Mechanical Engineering (Manufacturing)",
        "INDUSTRIAL":          "Industrial Engineering",
        "INDUSTRIAL_MANAGEMENT": "Industrial Engineering and Management",
        "MARINE":              "Marine Engineering",
        "CIVIL":               "Civil Engineering",
        "CIVIL_TAMIL":         "Civil Engineering (Tamil Medium)",
        "ENV_SCIENCE_TECH":   "Environmental Science & Technology",
        "CIVIL_STRUCTURAL":   "Civil and Structural Engineering",
        "GEO_INFORMATICS":     "Geo-Informatics",
        "B.PLAN":              "B.Plan",
        "BIOTECH":             "Biotechnology",
        "INDUSTRIAL_BIOTECH": "Industrial Biotechnology",
        "BIOTECH_BIOCHEM":    "Biotechnology and Biochemical Engineering",
        "BIOMED":              "Biomedical Engineering",
        "CHEMICAL":            "Chemical Engineering",
        "CHEM_ELECTROCHEM":   "Chemical and Electrochemical Engineering",
        "PHARMA":              "Pharmaceutical Technology",
        "FOOD_TECH":           "Food Technology",
        "PETROLEUM":           "Petroleum Engineering",
        "PETROLEUM_TECH":     "Petroleum Engineering and Technology",
        "PETROCHEMICAL":       "Petrochemical Technology",
        "AGRICULTURAL":        "Agricultural Engineering",
        "TEXTILE":             "Textile Technology",
        "FASHION":             "Fashion Technology",
        "LEATHER":             "Leather Technology",
        "CERAMIC":             "Ceramic Technology",
        "RUBBER_PLASTIC":      "Rubber and Plastic Technology",
        "PRINTING_PACKAGING":  "Printing and Packaging Technology",
        "MATERIAL_SCIENCE":    "Material Science and Engineering",
        "MINING":              "Mining Engineering",
        "HANDLOOM_TEXTILE":    "Handloom and Textile Technology",
        "CSD":                 "Computer Science and Design",
        "CST":                 "Computer Science and Technology",
        "CSE_AI":              "CSE (Artificial Intelligence)",
        "MTECH_CSE":           "M.Tech. CSE (Integrated 5 Years)",
        "ECE_ACT":             "ECE (Advanced Communication Technology)",
        "ELCE":                "Electronics and Computer Engineering",
        "EECE":                "Electrical and Computer Engineering",
        "ROBOTICS_AI":         "Robotics and Artificial Intelligence",
        "MECH_AUTO_M":         "Mechanical and Automation Engineering",
        "MECH_SMART":          "Mechanical and Smart Manufacturing",
        "MECH_ADDITIVE":       "Mechanical & Mechatronics (Additive Manufacturing)",
        "CIVIL_ENV":           "Civil Engineering (Environmental Engineering)",
        "APPAREL":             "Apparel Technology",
        "B.DES":               "Bachelor of Design",
        "ENV":                 "Environmental Engineering",
        "INTERIOR":            "Interior Design",
        "METALLURGY":          "Metallurgical Engineering",
        "PLASTIC":             "Plastic Technology",
        "SAFETY":              "Safety and Fire Engineering",
    }
    canon = normalize_branch_id(branch) if branch else None
    return labels.get(branch, labels.get(canon, branch)) or "Any"


def _display_branches(branches: Optional[List[str]], fallback_branch: Optional[str] = None) -> str:
    if branches:
        return ", ".join(_display_branch(b) for b in branches)
    return _display_branch(fallback_branch)


def college_type_matches(record_name: Optional[str], requested: Optional[str]) -> bool:
    if not requested or is_any(requested):
        return True
    if not record_name:
        return False
    if requested == "Autonomous":
        return "autonomous" in record_name.lower()
    return _type_from_name(record_name).lower() == requested.lower()


# ================================================================
# CUTOFF CALCULATOR (AUTHORITATIVE PYTHON SOURCE OF TRUTH)
# ================================================================

def calculate_tnea_cutoff(maths: float, physics: float, chemistry: float) -> float:
    """
    Authoritative TNEA engineering cutoff calculation function.
    
    Formula:
        TNEA Cutoff = Maths + (Physics / 2) + (Chemistry / 2)
    
    Scale:
        Mathematics = 100 marks
        Physics     = 50 marks (Physics / 2)
        Chemistry   = 50 marks (Chemistry / 2)
        Total       = 200 marks
        
    Validates:
        Maths: 0–100
        Physics: 0–100
        Chemistry: 0–100
    """
    if maths is None or isinstance(maths, bool) or not (0 <= float(maths) <= 100):
        raise ValueError(f"Invalid Mathematics mark: {maths}. Must be between 0 and 100.")
    if physics is None or isinstance(physics, bool) or not (0 <= float(physics) <= 100):
        raise ValueError(f"Invalid Physics mark: {physics}. Must be between 0 and 100.")
    if chemistry is None or isinstance(chemistry, bool) or not (0 <= float(chemistry) <= 100):
        raise ValueError(f"Invalid Chemistry mark: {chemistry}. Must be between 0 and 100.")

    m = float(maths)
    p = float(physics)
    c = float(chemistry)

    return round(m + (p / 2.0) + (c / 2.0), 2)


def validate_tnea_marks(maths: Optional[float], physics: Optional[float], chemistry: Optional[float]) -> Tuple[bool, str]:
    """Validate PCM subject marks and return (is_valid, error_message)."""
    errors = []
    if maths is None or isinstance(maths, bool) or not (0 <= float(maths) <= 100):
        errors.append(f"Mathematics mark ({maths}) must be between 0 and 100.")
    if physics is None or isinstance(physics, bool) or not (0 <= float(physics) <= 100):
        errors.append(f"Physics mark ({physics}) must be between 0 and 100.")
    if chemistry is None or isinstance(chemistry, bool) or not (0 <= float(chemistry) <= 100):
        errors.append(f"Chemistry mark ({chemistry}) must be between 0 and 100.")
    if errors:
        return False, " ".join(errors)
    return True, ""


# ================================================================
# BOARD NORMALIZATION, PRELIMINARY SCORING & PRIORITIES
# ================================================================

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


def _to_finite_float(val) -> Optional[float]:
    """Convert numeric value to finite float, rejecting booleans and NaN/Inf."""
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def validate_subject_mark(
    subject_label: str,
    obtained: Optional[float],
    max_marks: float = 100.0,
) -> Tuple[bool, str]:
    """Validate a single subject mark against its declared maximum."""
    m_max = _to_finite_float(max_marks)
    if m_max is None or m_max <= 0:
        return False, f"Invalid maximum marks ({max_marks}) for {subject_label}. Maximum must be greater than 0."
    val = _to_finite_float(obtained)
    if val is None:
        return False, f"Please enter a valid number for {subject_label} (0 to {m_max:g})."
    if not (0 <= val <= m_max):
        return False, f"{subject_label} mark ({val:g}) must be between 0 and {m_max:g}."
    return True, ""


def calculate_preliminary_score(
    maths: float,
    physics: float,
    chemistry: float,
    maths_max: float = 100.0,
    physics_max: float = 100.0,
    chemistry_max: float = 100.0,
) -> float:
    """
    Calculate a preliminary unnormalized TNEA-style score out of 200.

    Formula (after scaling each subject to 100 when a different valid maximum is provided):
        Preliminary Score = M + (P / 2) + (C / 2)
    """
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
    """Prompt asking the student whether to use detected PCM marks as preliminary or enter official cutoff."""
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


def extract_stream(text: str) -> Optional[str]:
    """Extract educational stream separately from examination board."""
    t = text.lower().strip()
    if re.search(r"\b(?:vocational|voc)\b", t):
        return "Vocational"
    if re.search(r"\bacademic(?:\s+stream)?\b", t):
        return "Academic"
    return None


PRIORITY_OPTIONS: List[str] = [
    "Placement opportunities",
    "Affordable fees",
    "Hostel facilities",
    "Infrastructure",
    "Faculty quality",
    "College reputation",
    "Transportation",
    "Distance from home",
    "Internship opportunities",
    "Research facilities",
    "No specific preference",
]

_PRIORITY_PATTERNS: List[Tuple[str, str]] = [
    ("Placement opportunities", r"\b(?:placement|placements|package|ctc|jobs?|recruiters?)\b"),
    ("Affordable fees", r"\b(?:affordable|low\s+fees?|fees?|tuition|budget|scholarship)\b"),
    ("Hostel facilities", r"\b(?:hostel|hostels|accommodation|boarding|mess)\b"),
    ("Infrastructure", r"\b(?:infrastructure|campus|labs?|facilities)\b"),
    ("Faculty quality", r"\b(?:faculty|teachers?|professors?|teaching)\b"),
    ("College reputation", r"\b(?:reputation|ranking|nirf|brand|prestige)\b"),
    ("Transportation", r"\b(?:transport|transportation|bus|commute)\b"),
    ("Distance from home", r"\b(?:distance|near\s+home|nearby|close\s+to\s+home)\b"),
    ("Internship opportunities", r"\b(?:internship|internships)\b"),
    ("Research facilities", r"\b(?:research|r&d|innovation)\b"),
    ("No specific preference", r"\b(?:no\s+specific\s+preference|no\s+preference|none)\b"),
]


def extract_board(text: str) -> Optional[str]:
    """Recognise qualifying examination board (kept separate from educational stream)."""
    t = text.lower().strip()
    if re.search(r"\b(?:tamil\s+nadu\s+state\s+board|tn\s+state\s+board|state\s+board|tn\s+board|tn\s+hsc)\b", t):
        return "TN_STATE"
    if re.search(r"\b(?:cbse|central\s+board(?:\s+of\s+secondary\s+education)?)\b", t):
        return "CBSE"
    if re.search(r"\b(?:icse|isc)\b", t):
        return "ICSE"
    if re.search(r"\b(?:other\s+recogni[sz]ed\s+board|other\s+board)\b", t):
        return "OTHER"
    return None


def calculate_board_normalized_cutoff(
    maths: float,
    physics: float,
    chemistry: float,
    maths_topper: float,
    physics_topper: float,
    chemistry_topper: float,
) -> Tuple[float, Dict[str, float]]:
    """
    Official TNEA inter-board normalization:
        Normalized Subject = (Candidate Mark / Board Topper Mark) * 100
        Cutoff = Norm_M + (Norm_P / 2) + (Norm_C / 2)
    """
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
    """
    Vocational stream cutoff on 200-mark scale:
        Engineering-related subject (100) + Vocational Theory & Practicals scaled to 100 = 200.
    """
    if related_subject is None or isinstance(related_subject, bool) or not (0 <= float(related_subject) <= 100):
        raise ValueError(f"Invalid engineering-related subject mark: {related_subject}. Must be between 0 and 100.")
    if vocational_score is None or isinstance(vocational_score, bool) or not (0 <= float(vocational_score) <= 100):
        raise ValueError(f"Invalid vocational theory+practical score: {vocational_score}. Must be scaled between 0 and 100.")
    return round(float(related_subject) + float(vocational_score), 2)


def extract_vocational_marks(text: str) -> Dict[str, Optional[float]]:
    """Extract vocational stream marks (related subject /100 and vocational theory+practical /100)."""
    t = text.lower()
    rel = None
    voc = None
    m_rel = re.search(r"\b(?:related(?:\s+subject)?|maths?|mathematics|physics|chemistry)\s*(?:is|=|:)?\s*(-?\d+(?:\.\d+)?)", t)
    m_voc = re.search(r"\b(?:vocational(?:\s+(?:theory|practical|marks?|score))?)\s*(?:is|=|:)?\s*(-?\d+(?:\.\d+)?)", t)
    if m_rel:
        try:
            rel = float(m_rel.group(1))
        except ValueError:
            pass
    if m_voc:
        try:
            voc = float(m_voc.group(1))
        except ValueError:
            pass
    return {"related_subject": rel, "vocational_score": voc}


def extract_priorities(text: str) -> List[str]:
    """Extract one or more student priorities from text."""
    t = text.lower()
    found: List[str] = []
    for label, pat in _PRIORITY_PATTERNS:
        if re.search(pat, t):
            found.append(label)
    if "No specific preference" in found and len(found) > 1:
        found = [p for p in found if p != "No specific preference"]
    return found


def format_cutoff_help_response() -> str:
    return (
        "No problem! I can help collect your Class 12 **Mathematics**, **Physics**, and **Chemistry** marks "
        "and calculate a preliminary or Tamil Nadu State Board score where appropriate.\n\n"
        "**Formula (200-mark scale):**\n"
        "`Score = Mathematics + (Physics / 2) + (Chemistry / 2)` (Maximum = **200**)\n\n"
        "**Example:**\n"
        "- Mathematics = `85`\n"
        "- Physics = `78` (78 ÷ 2 = 39)\n"
        "- Chemistry = `92` (92 ÷ 2 = 46)\n"
        "- Score = `85 + 39 + 46 = 170 / 200`\n\n"
        "**Which board did you study under?**\n"
        "1. `Tamil Nadu State Board`\n"
        "2. `CBSE`\n"
        "3. `ICSE`\n"
        "4. `Other recognized board`\n\n"
        "**Other options:**\n"
        "- **I already know my cutoff** (type e.g. `170`)\n"
        "- **Enter marks directly** (for Tamil Nadu State Board, e.g. `Maths=85, Physics=78, Chemistry=92`)"
    )


def format_all_districts_response() -> str:
    cols = ", ".join(f"`{d}`" for d in DISTRICTS)
    return (
        f"### 📍 All {len(DISTRICTS)} Tamil Nadu Districts in TNEA Dataset\n\n"
        f"{cols}\n\n"
        "Type any district name (or multiple districts like `Chennai and Coimbatore`, or `Any district`)."
    )


# ================================================================
# EXTRACTION FUNCTIONS
# ================================================================

def extract_pcm_marks_with_max(
    text: str,
    allow_single_letter_space: bool = False,
) -> Dict[str, Optional[Tuple[float, float]]]:
    """
    Extract individual marks and optional declared maximums for Mathematics, Physics, Chemistry.
    Returns dict mapping 'maths' | 'physics' | 'chemistry' -> (obtained, max_marks) or None.
    Default maximum is 100.0 when no explicit maximum (e.g. '/50', 'out of 50') is given.

    Single-letter abbreviations (m, p, c) are always matched with explicit assignment operators
    ('=', ':', 'is', 'mark is'), and space-separated single letters ('P 78', 'C 71') are matched
    when in an active mark/cutoff context or supported by other PCM subject context.
    """
    text_l = text.lower()
    max_suffix = r"(?:\s*(?:/|out\s+of)\s*(-?\d+(?:\.\d+)?))?"

    full_names = {
        "maths": r"(?:mathematics|maths|math|mat)",
        "physics": r"(?:physics|physic|phys|phy)",
        "chemistry": r"(?:chemistry|chem|che)",
    }
    short_letters = {"maths": "m", "physics": "p", "chemistry": "c"}

    res: Dict[str, Optional[Tuple[float, float]]] = {
        "maths": None,
        "physics": None,
        "chemistry": None,
    }
    space_candidates: Dict[str, Tuple[float, float]] = {}

    def _mask_span(buf: str, start: int, end: int) -> str:
        return buf[:start] + (" " * (end - start)) + buf[end:]

    def _is_guarded_non_mark(clause_str: str, match_obj: re.Match) -> bool:
        prefix = clause_str[:match_obj.start()]
        if re.search(r"\b(?:college\s+code|code|pin(?:code)?|phone)\s*$", prefix):
            return True
        return False

    clauses = re.split(r"[,;]|\band\b", text_l)
    for raw_clause in clauses:
        clause = raw_clause.strip()
        if not clause:
            continue
        # Guard against acronyms with dots (e.g. P.S.G., M.I.T., B.E.) or C++/C#
        work = re.sub(r"\b(?:[a-z]\.){2,}[a-z]?\.?", " ", clause)
        work = re.sub(r"\bc(?:\+\+|#)", " ", work)

        # 1. Reverse full-name patterns first ("67 in maths", "scored 78 marks in physics")
        for subj, names_pat in full_names.items():
            rev_pat = (
                r"(-?\d+(?:\.\d+)?)"
                + max_suffix
                + r"\s*(?:marks?\s+)?(?:in|for)\s+(?:the\s+)?\b"
                + names_pat
                + r"\b"
            )
            m = re.search(rev_pat, work)
            if m and not _is_guarded_non_mark(work, m):
                try:
                    val = float(m.group(1))
                    max_val = float(m.group(2)) if m.group(2) is not None else 100.0
                    if res[subj] is None:
                        res[subj] = (val, max_val)
                    work = _mask_span(work, m.start(), m.end())
                except ValueError:
                    pass

        # 2. Forward full-name patterns ("maths 67", "my maths is 67", "mathematics: 67")
        for subj, names_pat in full_names.items():
            fwd_pat = (
                r"\b"
                + names_pat
                + r"\b\s*(?:marks?\s+(?:is|are|was|to)|mark\s+(?:is|was|to)|score\s+(?:is|was|to)|is|are|was|to|[:=])?\s*[:=]?\s*(-?\d+(?:\.\d+)?)"
                + max_suffix
            )
            m = re.search(fwd_pat, work)
            if m and not _is_guarded_non_mark(work, m):
                try:
                    val = float(m.group(1))
                    max_val = float(m.group(2)) if m.group(2) is not None else 100.0
                    if res[subj] is None:
                        res[subj] = (val, max_val)
                    work = _mask_span(work, m.start(), m.end())
                except ValueError:
                    pass

        # 3. Unambiguous single-letter patterns ("m=67", "c is 71", "p: 78", "p mark is 78")
        for subj, letter in short_letters.items():
            unambig_pat = (
                r"(?<!\.)\b"
                + letter
                + r"\b(?!\.)\s*(?:[:=]|(?:marks?\s+)?(?:is|are|was)\b(?:\s*[:=])?)\s*(-?\d+(?:\.\d+)?)"
                + max_suffix
            )
            m = re.search(unambig_pat, work)
            if m and not _is_guarded_non_mark(work, m):
                try:
                    val = float(m.group(1))
                    max_val = float(m.group(2)) if m.group(2) is not None else 100.0
                    if res[subj] is None:
                        res[subj] = (val, max_val)
                    work = _mask_span(work, m.start(), m.end())
                except ValueError:
                    pass

        # 4. Space-separated single-letter candidates ("P 78", "C 71", "78 in p")
        for subj, letter in short_letters.items():
            if res[subj] is not None:
                continue
            sp_fwd = r"(?<!\.)\b" + letter + r"\b(?!\.)\s+(-?\d+(?:\.\d+)?)" + max_suffix
            sp_rev = r"(-?\d+(?:\.\d+)?)" + max_suffix + r"\s+(?:marks?\s+)?(?:in|for)\s+(?<!\.)\b" + letter + r"\b(?!\.)"
            for pat in (sp_fwd, sp_rev):
                m = re.search(pat, work)
                if m and not _is_guarded_non_mark(work, m):
                    try:
                        val = float(m.group(1))
                        max_val = float(m.group(2)) if m.group(2) is not None else 100.0
                        space_candidates[subj] = (val, max_val)
                        work = _mask_span(work, m.start(), m.end())
                        break
                    except ValueError:
                        pass

    if space_candidates:
        has_explicit_pcm = any(v is not None for v in res.values())
        multiple_pcm_letters = len(space_candidates) >= 2 and all(
            (v[1] != 100.0 or 0 <= v[0] <= 200) for v in space_candidates.values()
        )
        if allow_single_letter_space or has_explicit_pcm or multiple_pcm_letters:
            for subj, pair in space_candidates.items():
                if res[subj] is None:
                    res[subj] = pair

    if any(v is not None for v in res.values()):
        return res

    # Standalone sequential numbers: e.g. "My marks are 57 69 70" or "marks 57 69 70"
    cleaned = re.sub(r"[,;]", " ", text_l)
    m_seq = re.search(
        r"(?:marks?(?:\s+are)?|cutoff\s+for|pcm)?\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)",
        cleaned,
    )
    if m_seq and any(kw in cleaned for kw in ["mark", "cutoff", "pcm", "score"]):
        try:
            return {
                "maths": (float(m_seq.group(1)), 100.0),
                "physics": (float(m_seq.group(2)), 100.0),
                "chemistry": (float(m_seq.group(3)), 100.0),
            }
        except ValueError:
            pass

    return res


def extract_single_mark_with_max(text: str) -> Optional[Tuple[float, float]]:
    """
    Extract a single mark and optional maximum (e.g. '85', '85.5', '-5', '45/50', '45 out of 50').
    Returns None for empty, non-numeric, or ambiguous multi-number text.
    """
    clean = text.strip()
    if not clean:
        return None
    ratio_matches = re.findall(r"(-?\d+(?:\.\d+)?)\s*(?:/|out\s+of)\s*(-?\d+(?:\.\d+)?)", clean, re.IGNORECASE)
    if len(ratio_matches) == 1:
        remainder = re.sub(r"(-?\d+(?:\.\d+)?)\s*(?:/|out\s+of)\s*(-?\d+(?:\.\d+)?)", " ", clean, flags=re.IGNORECASE)
        if not re.search(r"-?\d+(?:\.\d+)?", remainder):
            try:
                return float(ratio_matches[0][0]), float(ratio_matches[0][1])
            except ValueError:
                return None
    matches = re.findall(r"-?\d+(?:\.\d+)?", clean)
    if len(matches) != 1:
        return None
    try:
        return float(matches[0]), 100.0
    except ValueError:
        return None


def extract_pcm_marks(text: str) -> Dict[str, Optional[float]]:
    """
    Extract individual marks for Mathematics, Physics, Chemistry.
    Returns dict: {'maths': float|None, 'physics': float|None, 'chemistry': float|None}
    """
    raw = extract_pcm_marks_with_max(text)
    return {
        k: (v[0] if v is not None else None)
        for k, v in raw.items()
    }


def extract_cutoff(text: str) -> Optional[float]:
    pcm = extract_pcm_marks(text)
    if pcm["maths"] is not None and pcm["physics"] is not None and pcm["chemistry"] is not None:
        try:
            return calculate_tnea_cutoff(pcm["maths"], pcm["physics"], pcm["chemistry"])
        except ValueError:
            return None
    if any(v is not None for v in pcm.values()):
        return None

    text_l = text.lower().strip()
    patterns = [
        r"cut[\s\-]?off\s*(?:is|=|:)?\s*(\d+(?:\.\d+)?)",
        r"(?:my\s+)?cutoff\s*(?:is|=|:)?\s*(\d+(?:\.\d+)?)",
        r"(?:i\s+(?:got|scored|have)|score(?:\s+is)?|mark(?:\s+is)?|got|scored|enaku)\s+(\d+(?:\.\d+)?)",
        r"(\d+(?:\.\d+)?)\s+(?:cutoff|marks?|score|ku)",
        r"(?:for|with)\s+(\d+(?:\.\d+)?)",
        r"(\d+(?:\.\d+)?)\s+(?:bc|oc|bcm|mbc|sc|sca|st)\b",
    ]
    for p in patterns:
        m = re.search(p, text_l)
        if m:
            try:
                v = float(m.group(1))
                if 50 <= v <= 200:
                    return v
            except ValueError:
                pass
    # Standalone 2–3 digit number in range 50–200
    for m in re.finditer(r"\b(\d{2,3}(?:\.\d+)?)\b", text_l):
        try:
            v = float(m.group(1))
            if 50 <= v <= 200:
                return v
        except ValueError:
            pass
    return None


def extract_admission_year(text: str) -> Optional[str]:
    """Extract a year only when it is attached to a TNEA/cutoff/year reference."""
    match = re.search(
        r"\b(?:tnea|admission\s+year|counselling\s+year|cutoff\s+year|cut[- ]?off\s+year|in|for|from)\s+(20\d{2})\b",
        text,
        re.IGNORECASE,
    )
    if match:
        return match.group(1)
    text_l = text.lower()
    if re.search(r"\b(?:tnea|cutoff|admission|counselling)\b", text_l):
        year_match = re.search(r"\b(20\d{2})\b", text)
        if year_match:
            return year_match.group(1)
    return None


def extract_category(text: str) -> Optional[str]:
    """
    Return canonical community if recognized, None if not present.
    Handles abbreviations and natural-language phrases.
    Does NOT guess — unknown input returns None (use suggest_category separately).
    """
    text_l = text.lower().strip()

    # Whole-message direct lookup
    if text_l in VALID_CATEGORIES:
        return VALID_CATEGORIES[text_l]

    # Token-level lookup with punctuation stripping
    for tok in re.split(r"[\s,;/?!\.\(\)\[\]]+", text_l):
        if tok in VALID_CATEGORIES:
            return VALID_CATEGORIES[tok]

    # Natural-language phrases (longest/most specific first)
    if "backward class muslim" in text_l or "bc muslim" in text_l:
        return "BCM"
    if "sc arunthathiyar" in text_l or "arunthathiyar" in text_l:
        return "SCA"
    if "most backward class" in text_l or "most backward" in text_l or "denotified" in text_l:
        return "MBC"
    if "backward class" in text_l:
        return "BC"
    if "scheduled caste" in text_l:
        return "SC"
    if "scheduled tribe" in text_l:
        return "ST"
    if "open category" in text_l or "open class" in text_l or "general category" in text_l:
        return "OC"

    return None


def suggest_category(raw: str) -> str:
    """Friendly error for an unrecognized category input."""
    raw_u = raw.strip().upper()
    return (
        f"I couldn't identify **`{raw_u}`** as a TNEA community/category.\n\n"
        "Please choose one of:\n\n"
        "| Code | Community |\n"
        "|:-----|:----------|\n"
        "| OC   | Open Category |\n"
        "| BC   | Backward Class |\n"
        "| BCM  | Backward Class Muslim |\n"
        "| MBC  | Most Backward Class / MBC/DNC |\n"
        "| SC   | Scheduled Caste |\n"
        "| SCA  | SC Arunthathiyar |\n"
        "| ST   | Scheduled Tribe |\n\n"
        "Just type the code — e.g. `BC` or `MBC`"
    )


def extract_districts(text: str) -> List[str]:
    """Return every requested canonical district in the order they appear in the query."""
    text_l = text.lower().strip()
    if re.search(r"\bany\s+districts?\b|\bno\s+district\b|\ball\s+districts?\b", text_l):
        return []

    found: List[Tuple[int, str]] = []
    sorted_aliases = sorted(DISTRICT_ALIASES.items(), key=lambda x: len(x[0]), reverse=True)
    occupied_spans: List[Tuple[int, int]] = []

    for alias, canonical in sorted_aliases:
        pattern = r"\b" + re.escape(alias) + r"\b"
        for match in re.finditer(pattern, text_l):
            start, end = match.span()
            if not any(s <= start < e or s < end <= e for s, e in occupied_spans):
                occupied_spans.append((start, end))
                found.append((start, canonical))

    if not found:
        # Fuzzy match individual words against district alias keys
        clean_words = [re.sub(r"[^\w]", "", w) for w in text_l.split() if len(w) >= 5]
        stop_dist = {
            "college", "colleges", "district", "disrtict", "engineering", "branch", "branches",
            "cutoff", "marks", "government", "private", "aided", "autonomous", "student", "students",
            "options", "chances", "courses", "details", "compare", "explain", "where", "which",
            "change", "update", "switch", "hostel", "hostels", "placement", "placements", "salary",
            "better", "technology", "science", "computer", "electronics", "electrical", "mechanical",
            "civil", "chemical", "petroleum", "petrochemical", "metallurgy", "metallurgical",
            "aerospace", "aeronautical", "nuclear", "tamil", "tamilnadu",
        }
        for w in clean_words:
            if w in stop_dist:
                continue
            close = difflib.get_close_matches(w, list(DISTRICT_ALIASES.keys()), n=1, cutoff=0.72)
            if close:
                found.append((0, DISTRICT_ALIASES[close[0]]))
                break

    found.sort(key=lambda x: x[0])
    return list(dict.fromkeys(canonical for _, canonical in found))


def extract_district(text: str) -> Optional[str]:
    text_l = text.lower().strip()
    if re.search(r"\bany\s+districts?\b|\bno\s+district\b", text_l):
        return "Any"
    dists = extract_districts(text)
    return dists[0] if dists else None


_NON_DISTRICT_TOKENS = frozenset({
    "tamil nadu", "tamilnadu", "tn", "india", "south india",
    "engineering", "college", "colleges", "tnea", "counselling", "counseling",
    "government", "govt", "private", "self financing", "aided", "government aided",
    "autonomous", "non autonomous", "all", "any", "this", "that", "my", "the",
    "branch", "branches", "cutoff", "category", "community", "general",
    "hostel", "hostels", "fees", "placement", "placements", "seats",
    "top", "best", "good", "low", "high", "2024", "2025", "2026",
})


def extract_unsupported_district_request(text: str) -> Optional[str]:
    """Return an explicitly requested location/district that is not in Tamil Nadu."""
    if extract_districts(text) or re.search(r"\bany\s+districts?\b|\ball\s+districts?\b|\bno\s+district\b", text, re.IGNORECASE):
        return None
    if extract_target_college_query(text) or extract_college_code(text):
        return None

    # Check if user explicitly named an alias of a college after "in"
    for alias in EXPLICIT_COLLEGE_ALIASES:
        if re.search(r"\b(?:in|at)\s+" + re.escape(alias) + r"\b", text, re.IGNORECASE):
            return None

    patterns = [
        r"\b(?:change|switch|update|set)\s+(?:my\s+)?district\s+(?:to|as)\s+(?P<loc>[a-z][a-z\s]{1,30}?)(?:\s+(?:for|with|and)|[?.!,]|$)",
        r"\bdistrict\s*(?:is|=|:|to)\s*(?P<loc>[a-z][a-z\s]{1,30}?)(?:\s+(?:for|with|and)|[?.!,]|$)",
        r"\bcolleges?\s+in\s+(?P<loc>[a-z][a-z\s]{2,30}?)(?:\s+(?:district|for|with|and|offering|having|that|which)|[?.!,]|$)",
        r"\bi\s+am\s+from\s+(?P<loc>[a-z][a-z\s]{2,30}?)(?:\s+(?:district|and|with)|[?.!,]|$)",
    ]
    for pat in patterns:
        m = re.search(pat, text.strip(), re.IGNORECASE)
        if not m:
            continue
        loc = re.sub(r"\s+district$", "", m.group("loc").strip(), flags=re.IGNORECASE).strip()
        loc_l = loc.lower()
        if not loc or len(loc_l) < 3 or loc_l in _NON_DISTRICT_TOKENS:
            continue
        if extract_branch(loc) is not None or extract_category(loc) is not None or extract_ownership(loc) is not None:
            continue
        if re.search(r"\b(?:engineering|technology|science|college|colleges|branch|cutoff|hostel|fees|placement)\b", loc_l):
            continue
        return loc
    return None


def _clean_for_branch_match(text: str) -> str:
    s = text.lower().strip()
    s = s.replace("-", " ").replace("(", " ").replace(")", " ")
    s = re.sub(r"[/&]", " & ", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_branch(text: str) -> Optional[str]:
    text_l = text.lower().strip()
    if re.search(r"\bany\s+branch(?:es)?\b|\ball\s+branch(?:es)?\b|\bno\s+branch\b", text_l):
        return "Any"

    # Avoid matching "it companies", "it sector", "it jobs", "it field", "it industry" as IT branch
    cleaned_for_it = re.sub(r"\b(?:in\s+)?it\s+(?:companies|company|industry|jobs?|sector|field|placement|placements)\b", " ", text, flags=re.IGNORECASE)
    cleaned_for_it_l = cleaned_for_it.lower()

    cleaned = _clean_for_branch_match(text_l)
    candidates: List[Tuple[int, str]] = []

    # IT check
    if re.search(r"\bIT\b", cleaned_for_it) or "information technology" in cleaned_for_it_l or "cloud computing" in cleaned_for_it_l or re.fullmatch(r"it", text_l):
        candidates.append((2, "IT"))

    for branch, info in BRANCH_MAP.items():
        if branch == "IT":
            continue
        if re.search(r"(?<!\w)" + re.escape(branch) + r"(?!\w)", text):
            candidates.append((max(len(branch), 4), branch))
        aliases = [*info["user"], *info.get("exact_raw", [])]
        if "_" in branch:
            aliases.append(branch.lower())
        for alias in sorted(set(aliases), key=len, reverse=True):
            if alias in {"it", "me", "in", "ai", "ds"}:
                continue
            if alias == "bio" and re.search(r"\bbio[\s-]?data\b", text_l):
                continue
            alias_clean = _clean_for_branch_match(alias)
            if not alias_clean:
                continue
            pat_clean = r"(?<!\w)" + re.escape(alias_clean) + r"(?!\w)"
            pat_raw = r"(?<!\w)" + re.escape(alias) + r"(?!\w)"
            if re.search(pat_clean, cleaned) or re.search(pat_raw, text_l):
                candidates.append((len(alias_clean), branch))
                break

    if candidates:
        candidates.sort(key=lambda item: (-item[0], 0 if item[1] != "CSE" else 1))
        return candidates[0][1]

    # Standalone "AI" → AI_DS when no longer AI specialization matched
    if re.search(r"\bai\b", text_l) and not re.search(
        r"\b(?:ai\s*[&+]\s*(?:ml|ds)|ai\s+and\s+(?:ml|ds)|ai\s+(?:ml|ds)\b|aiml|aids)\b",
        text_l,
    ):
        return "AI_DS"
    return None


def _is_branch_only_followup(text: str) -> bool:
    normalized = re.sub(r"[^a-z0-9& ]", " ", _clean_for_branch_match(text))
    normalized = re.sub(r"\s+", " ", normalized).strip()
    for branch, info in BRANCH_MAP.items():
        aliases = [branch, *info["user"], *info.get("exact_raw", [])]
        for alias in aliases:
            alias_normalized = re.sub(r"[^a-z0-9& ]", " ", _clean_for_branch_match(alias))
            alias_normalized = re.sub(r"\s+", " ", alias_normalized).strip()
            if normalized == alias_normalized:
                return True
    return False


_BRANCH_REQUEST_VERBS = (
    r"(?:show|list|find|search(?:\s+for)?|recommend|suggest|which|what|"
    r"give(?:\s+me)?|want|need|looking\s+for|change\s+(?:branch\s+)?to|switch\s+(?:branch\s+)?to|"
    r"can\s+(?:i|we)\s+get|am\s+i\s+eligible\s+for|eligible\s+for)"
)
_BRANCH_REQUEST_PATTERN = re.compile(
    r"\b" + _BRANCH_REQUEST_VERBS + r"\s+(?:me\s+)?"
    r"(?P<branch>[\w.&()+/ -]*?\b(?:engineering|technology|science|studies))\b",
    re.IGNORECASE,
)
_BRANCH_BEFORE_COLLEGES_PATTERN = re.compile(
    r"\b" + _BRANCH_REQUEST_VERBS + r"\s+(?:me\s+)?"
    r"(?:all\s+|the\s+|top\s+\d+\s+|best\s+|good\s+)?"
    r"(?P<branch>[A-Za-z0-9.&()+/ -]{2,50}?)\s+colleges?\b",
    re.IGNORECASE,
)
_BRANCH_FOR_COLLEGES_PATTERN = re.compile(
    r"\bcolleges?\s+(?:for|offering)\s+(?P<branch>[A-Za-z0-9.&()+/ -]{2,50}?)(?:\s+(?:in|with|under|at)\b|[?.!,]|$)",
    re.IGNORECASE,
)

_BRANCH_ALIAS_TO_CANON: Dict[str, str] = {}
for _b_key, _b_info in BRANCH_MAP.items():
    _BRANCH_ALIAS_TO_CANON[_b_key.lower()] = _b_key
    for _u_alias in _b_info["user"]:
        _BRANCH_ALIAS_TO_CANON.setdefault(_u_alias.lower(), _b_key)


def _strip_known_non_branch_tokens(phrase: str) -> str:
    """Strip districts, communities, ownership, cutoffs, and generic filler from a branch candidate."""
    s = phrase.strip()
    s = re.sub(r"\b(?:colleges?|options?|seats?|results?|branches?|branch|course|courses)\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:all|the|top\s+\d+|best|good|only|for|in|with|and|or|to|my|me|an?|of)\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:government|govt|aided|private|self[\s-]?financing|self[\s-]?finance|autonomous|non[\s-]?autonomous)\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:oc|bc|bcm|mbc|dnc|sc|sca|st|cutoff|marks?)\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d+(?:\.\d+)?\b", " ", s)
    for alias in sorted(DISTRICT_ALIASES.keys(), key=len, reverse=True):
        s = re.sub(r"\b" + re.escape(alias) + r"\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip(" .,-?!")
    return s


def _branch_stem(phrase: str) -> str:
    """Remove generic degree suffixes before fuzzy branch comparison."""
    s = re.sub(r"\b(?:engineering|technology|science|studies|engg|tech)\b", " ", phrase.lower())
    return re.sub(r"\s+", " ", s).strip(" .,-?!")


def suggest_branch_spelling(phrase: str) -> List[str]:
    """Return close canonical branch matches for a misspelled branch phrase."""
    if not phrase:
        return []
    q = phrase.lower().strip()
    q_stem = _branch_stem(q)
    if not q_stem or len(q_stem) < 3:
        return []
    # Direct substring/prefix ambiguity check first (e.g., "petrol" -> PETROLEUM & PETROCHEMICAL)
    if re.fullmatch(r"petrol(?:ium|eam|iam)?", q_stem):
        return ["PETROLEUM"]
    if q_stem == "petro":
        return ["PETROLEUM", "PETROCHEMICAL"]

    # Never suggest generic matches for known completely different degree types
    if re.fullmatch(r"b\.?\s*arch(?:itecture)?|mbbs|bds|llb|mba|mca|bca|b\.?\s*com|b\.?\s*sc|diploma|nuclear", q_stem):
        return []

    stem_to_canons: Dict[str, List[str]] = {}
    for alias, canon in _BRANCH_ALIAS_TO_CANON.items():
        st = _branch_stem(alias)
        if st and len(st) >= 3:
            stem_to_canons.setdefault(st, [])
            if canon not in stem_to_canons[st]:
                stem_to_canons[st].append(canon)

    close = difflib.get_close_matches(q_stem, list(stem_to_canons.keys()), n=5, cutoff=0.78)
    matched: List[str] = []
    for c in close:
        for canon in stem_to_canons[c]:
            if canon not in matched:
                matched.append(canon)
    return matched


def extract_ambiguous_branch_request(text: str) -> Optional[Tuple[str, List[str]]]:
    """Detect intentionally ambiguous short branch terms that require user confirmation."""
    t = text.strip()
    t_l = t.lower()
    # Bare Data Science can mean the standalone AI & DS programme or the
    # CSE (Data Science) specialization. Require clarification for searches;
    # comparison questions are handled separately as academic-field questions.
    if (
        re.search(r"\bdata\s+science\b", t_l)
        and re.search(r"\b(?:branch|branches|colleges?|engineering|course|courses)\b", t_l)
        and not re.search(r"\b(?:cse|computer\s+science\s+and\s+engineering|artificial\s+intelligence|ai\s*(?:&|and)\s*ds)\b", t_l)
    ):
        return ("Data Science", ["AI_DS", "CSE_DS"])
    # Standalone "AI" without DS / ML / Artificial Intelligence
    if re.search(r"\bai\b", t_l) and not re.search(
        r"\b(?:ai\s*[&+]\s*(?:ml|ds)|ai\s+and\s+(?:ml|ds)|ai\s+(?:ml|ds)\b|aiml|aids|artificial\s+intelligence|data\s+science|machine\s+learning)\b",
        t_l,
    ):
        return ("AI", ["AI_DS", "CSE_AIML"])
    # Ambiguous "petro" (without chemical/chem/petroleum)
    if re.search(r"\bpetro\b", t_l) and not re.search(r"\b(?:petroleum|petrochemical|petrochem|petro\s+chemical)\b", t_l):
        return ("petro", ["PETROLEUM", "PETROCHEMICAL"])
    return None


def extract_unsupported_branch_request(text: str) -> Optional[str]:
    """Return an explicitly requested branch phrase not recognized by the map."""
    if extract_branch(text) is not None:
        return None
    if re.search(r"\bany\s+branch(?:es)?\b|\ball\s+branch(?:es)?\b|\bno\s+branch\b", text, re.IGNORECASE):
        return None

    for pat in (_BRANCH_REQUEST_PATTERN, _BRANCH_FOR_COLLEGES_PATTERN, _BRANCH_BEFORE_COLLEGES_PATTERN):
        match = pat.search(text)
        if not match:
            continue
        raw_branch = match.group("branch").strip()
        cleaned = _strip_known_non_branch_tokens(raw_branch)
        if not cleaned or len(cleaned) < 2:
            continue
        if cleaned.lower() in {
            "engineering", "engineering science", "tamil nadu", "tn",
            "hostel", "hostels", "fees", "fee", "placement", "placements", "seats",
            "low fees", "good placements", "best placements", "hostel facilities",
        }:
            continue
        # Don't mistake a known district or college alias for an unsupported branch
        if normalize_district(cleaned) is not None or extract_unsupported_district_request(text) == cleaned:
            continue
        return cleaned

    # Check residual words in recommendation-like queries (e.g., "160 BC Computr Science Chennai")
    if (
        extract_cutoff(text) is not None
        or extract_category(text) is not None
        or extract_districts(text)
    ) and not re.match(r"^\s*(?:what|which|how|why|when|where|explain|tell\s+me\s+about|is|are|can\s+i\s+get)\b", text, re.IGNORECASE):
        residual = _strip_known_non_branch_tokens(text)
        if residual and len(residual) >= 3 and not re.search(r"\b(?:what|which|how|why|when|where|compare|versus|vs|hello|hi|help|more|next|reset|clear)\b", residual, re.IGNORECASE):
            if normalize_district(residual) is not None:
                return None
            if suggest_branch_spelling(residual):
                return residual
    return None


def _branch_has_data(branch: str) -> bool:
    return any(branch_matches(record.get("branch"), branch) for record in ALL_RECORDS)


def branch_districts(branch: str) -> List[str]:
    """Return the dataset districts containing a branch, preserving source names."""
    districts = {
        str(record.get("district", "")).strip()
        for record in ALL_RECORDS
        if branch_matches(record.get("branch"), branch) and record.get("district")
    }
    return sorted(districts, key=str.casefold)


def _is_explicit_branch_search(text: str) -> bool:
    if not re.search(r"\bcolleges?\b", text, re.IGNORECASE):
        return False
    if extract_unsupported_branch_request(text):
        return True
    if extract_branch(text) is None:
        return False
    if re.search(
        r"\b(?:show|list|find|search|recommend|suggest|give|want|need)\b",
        text,
        re.IGNORECASE,
    ):
        return True
    return bool(
        re.search(r"\b(?:which|what)\b.*\bcolleges?\b", text, re.IGNORECASE)
        and not re.search(
            r"\b(?:can i get|eligible|eligibility|chance|chances)\b",
            text,
            re.IGNORECASE,
        )
    )


def _is_branch_comparison_question(text: str) -> bool:
    if re.search(r"\bcolleges?\b", text, re.IGNORECASE):
        return False
    if (
        re.search(r"\bdata\s+science\b", text, re.IGNORECASE)
        and re.search(r"\bcse\b", text, re.IGNORECASE)
        and re.search(r"\b(?:vs|versus|better|worse|difference|choose|prefer|compared?)\b", text, re.IGNORECASE)
        and not re.search(r"\b(?:cse\s*\(\s*data\s+science\s*\)|cse\s+data\s+science)\b", text, re.IGNORECASE)
    ):
        return True
    return (
        len(extract_branches(text)) >= 2
        and bool(re.search(r"\b(?:vs|versus|better|worse|difference|choose|prefer|compared?)\b", text, re.IGNORECASE))
    )


def extract_ownership(text: str) -> Optional[str]:
    """Extract college ownership: Government, Government Aided, or Self Financing (Private).
    Returns None if the ownership keyword appears only in a negation phrase."""
    text_l = text.lower().replace("-", " ")

    # Negation guard: if ownership word is used in a "not/no/except/all" context, skip
    _NEGATION_OWNERSHIP = re.compile(
        r"\b(?:not\s+(?:just\s+)?|no\s+|except\s+|excluding\s+|remove\s+|clear\s+|all\s+)"
        r"(?:government|govt|self\s*financ|private|aided)\b"
        r"|"
        r"\b(?:government|govt|self\s*financ|private|aided)\b"
        r"(?:\s+filter|\s+restriction)?"
        r"\s+(?:cleared?|removed?|off)",
        re.IGNORECASE,
    )
    if _NEGATION_OWNERSHIP.search(text_l):
        return None

    if "self financing" in text_l or "private" in text_l or "self finance" in text_l:
        return "Self Financing"
    if "government aided" in text_l or "govt aided" in text_l or \
       ("aided" in text_l and "government" not in text_l and "govt" not in text_l):
        return "Government Aided"
    if "government" in text_l or "govt" in text_l:
        return "Government"
    return None



def extract_autonomous(text: str) -> Optional[bool]:
    """Extract whether autonomous status is requested (True/False/None)."""
    text_l = text.lower()
    if "non autonomous" in text_l or "non-autonomous" in text_l or "nonautonomous" in text_l:
        return False
    if "autonomous" in text_l:
        return True
    return None


def extract_college_type(text: str) -> Optional[str]:
    """
    Backwards-compatible college type extractor.
    Returns ownership if present, otherwise 'Autonomous' if autonomous requested.
    """
    ow = extract_ownership(text)
    if ow:
        return ow
    auto = extract_autonomous(text)
    if auto is True:
        return "Autonomous"
    return None


def extract_college_code(text: str) -> Optional[str]:
    """Extract a 4–6 digit college code from explicit mention patterns."""
    text_l = text.lower()
    for p in [
        r"college\s+code\s*[:#]?\s*(\d{4,6})",
        r"college\s+#?\s*(\d{4,6})\b",
        r"\bcode\s*[:#]?\s*(\d{4,6})\b",
        r"(?:about|details?|tell me about|info(?:rmation)?(?:\s+(?:about|on|for))?)\s+college\s+(\d{4,6})",
        r"(?:about|details?|tell me about)\s+(\d{4,6})\b",
    ]:
        m = re.search(p, text_l)
        if m and float(m.group(1)) > 200:
            return m.group(1)
    # Bare 4–6 digit number when "college" or "code" is in the message
    if any(kw in text_l for kw in ["college", "code", "about"]):
        m = re.search(r"\b(\d{4,6})\b", text_l)
        if m and float(m.group(1)) > 200:
            return m.group(1)
    return None


def extract_result_limit(text: str) -> Optional[int]:
    m = re.search(r"\btop\s+(\d+)\b", text.lower())
    if m:
        return max(1, min(int(m.group(1)), 50))
    m = re.search(r"\b(?:show|give|list|get)\s+(?:me\s+)?(\d+)\b", text.lower())
    if m:
        return max(1, min(int(m.group(1)), 50))
    return None


# ================================================================
# COLLEGE TYPE DETECTION FROM NAME
# ================================================================

_AIDED_KEYWORDS = [
    "psg college of technology", "coimbatore institute of technology",
    "thiagarajar college of engineering", "aided",
]

_GOV_KEYWORDS = [
    "government college of engineering", "government college of technology",
    "government engineering college", "university college of engineering",
    "college of engineering, anna", "college of engineering, guindy",
    "college of engineering guindy", "alagappa college of technology",
    "alagappa chettiar government college", "madras institute of technology",
    "government college", "govt college", "anna university regional campus",
    "anna university", "annamalai university", "university voc", "university v.o.c",
    " gce ", " gct ",
]


def _type_from_name(name: str) -> str:
    n = name.lower()
    if any(kw in n for kw in _AIDED_KEYWORDS):
        return "Government Aided"
    if any(kw in n for kw in _GOV_KEYWORDS):
        return "Government"
    return "Self Financing"


def _short_name(full_name: str) -> str:
    """College name without address."""
    return full_name.split(",")[0].strip()


# ================================================================
# STATE
# ================================================================

def new_state() -> Dict:
    """Return a fresh, fully initialised state dict."""
    return {
        "cutoff":                        None,
        "maths":                         None,
        "physics":                       None,
        "chemistry":                     None,
        "original_marks":                {"maths": None, "physics": None, "chemistry": None},
        "board":                         None,   # TN_STATE | CBSE | ICSE | OTHER
        "stream":                        None,   # Academic | Vocational | None
        "preliminary_unnormalized_score": None,
        "official_normalized_cutoff":    None,
        "cutoff_status":                 "not_provided",
        "admission_year":                DEFAULT_DATA_ADMISSION_YEAR,
        "board_toppers":                 None,   # {"maths": .., "physics": .., "chemistry": ..}
        "vocational_marks":              None,   # {"related_subject": .., "vocational_score": ..}
        "_provisional_cutoff":           False,  # True if non-TN board without official cutoff
        "category":                      None,
        "district":                      None,   # None = any (single or comma-joined display)
        "districts":                     [],     # list of active canonical districts
        "nearby_districts":              False,  # expand via verified NEARBY_DISTRICTS
        "branch":                        None,   # None = any (single or comma-joined display)
        "branches":                      [],     # list of active canonical branches
        "college_type":                  None,   # kept for backward compatibility
        "ownership":                     None,   # Government | Government Aided | Self Financing
        "autonomous":                    None,   # True | False | None
        "priorities":                    [],     # multi-select student priorities
        "limit":                         10,
        "recommendation_offset":         0,
        "selected_college":              None,
        "last_recommendations":          [],     # for "why this college?" and select-by-number
        "_shown_codes":                  set(),  # college codes already displayed (for "more")
        "_flow_step":                    0,      # 0=init 1=cat 2=dist 3=branch 4=type 5=done
        "_awaiting_field":               None,   # guided prompt state
        "_guided_mode":                  False,
        "_confirmed":                    False,
    }


def clear_filters(state: Dict) -> None:
    """Clear district/branch/ownership/autonomous/priorities/selected_college. Retain cutoff + category."""
    state["district"]              = None
    state["districts"]             = []
    state["nearby_districts"]      = False
    state["branch"]                = None
    state["branches"]              = []
    state["college_type"]          = None
    state["ownership"]             = None
    state["autonomous"]            = None
    state["priorities"]            = []
    state["selected_college"]      = None
    state["recommendation_offset"] = 0
    state["last_recommendations"]  = []
    state["_shown_codes"]          = set()
    state["_awaiting_field"]       = None
    state["_confirmed"]            = False
    # Reset guided flow to appropriate step
    if state.get("cutoff") is not None and state.get("category") is not None:
        state["_flow_step"] = 2
    elif state.get("cutoff") is not None:
        state["_flow_step"] = 1
    else:
        state["_flow_step"] = 0


def reset_state(state: Dict) -> None:
    """Clear ALL state."""
    state.clear()
    state.update(new_state())


# ================================================================
# PROFILE + PER-MESSAGE QUERY STATE
# ================================================================

def new_user_profile() -> Dict:
    """Persistent facts a student explicitly shares with Saarthi."""
    return {
        "maths":                         None,
        "physics":                       None,
        "chemistry":                     None,
        "cutoff":                        None,
        "board":                         None,
        "stream":                        None,
        "preliminary_unnormalized_score": None,
        "official_normalized_cutoff":    None,
        "cutoff_status":                 "not_provided",
        "category":                      None,
        "district":                      None,
        "branch":                        None,
        "college_type":                  None,
    }


def new_current_query() -> Dict:
    """Filters for one message only.  Never reuse this for the next message."""
    return {"intent": None, "college": None, "college_code": None,
            "district": None, "branches": [], "cutoff": None,
            "category": None, "college_type": None,
            "admission_year": DEFAULT_DATA_ADMISSION_YEAR}


def reset_current_query(current_query: Dict) -> None:
    current_query.clear()
    current_query.update(new_current_query())


def extract_branches(text: str) -> List[str]:
    """Return every requested canonical branch, preserving the user's order."""
    text_l = text.lower().strip()
    if re.search(r"\bany\s+branch(?:es)?\b|\ball\s+branch(?:es)?\b|\bno\s+branch\b", text_l):
        return []

    cleaned_for_it = re.sub(
        r"\b(?:in\s+)?it\s+(?:companies|company|industry|jobs?|sector|field|placement|placements)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    cleaned_for_it_l = cleaned_for_it.lower()

    cleaned = _clean_for_branch_match(text_l)
    candidates: List[Tuple[int, int, int, str]] = []

    for m_it in re.finditer(r"\bIT\b", cleaned_for_it):
        candidates.append((2, m_it.start(), m_it.end(), "IT"))
    if re.fullmatch(r"it", text_l):
        candidates.append((2, 0, len(text_l), "IT"))
    for it_phrase in ("information technology", "cloud computing"):
        m_ph = re.search(r"(?<!\w)" + re.escape(it_phrase) + r"(?!\w)", _clean_for_branch_match(cleaned_for_it_l))
        if m_ph:
            candidates.append((len(it_phrase), m_ph.start(), m_ph.end(), "IT"))

    for branch, info in BRANCH_MAP.items():
        if branch == "IT":
            continue
        for match_id in re.finditer(r"(?<!\w)" + re.escape(branch) + r"(?!\w)", text):
            candidates.append((max(len(branch), 4), match_id.start(), match_id.end(), branch))
        aliases = [*info["user"], *info.get("exact_raw", [])]
        if "_" in branch:
            aliases.append(branch.lower())
        for alias in sorted(set(aliases), key=len, reverse=True):
            if alias in {"it", "me", "in", "ai", "ds"}:
                continue
            if alias == "bio" and re.search(r"\bbio[\s-]?data\b", text_l):
                continue
            alias_clean = _clean_for_branch_match(alias)
            if not alias_clean:
                continue
            pattern = r"(?<!\w)" + re.escape(alias_clean) + r"(?!\w)"
            for match in re.finditer(pattern, cleaned):
                candidates.append((len(alias_clean), match.start(), match.end(), branch))

    candidates.sort(key=lambda item: (-item[0], item[1], 0 if item[3] != "CSE" else 1))
    occupied_spans: List[Tuple[int, int]] = []
    found: List[Tuple[int, str]] = []
    for _, start, end, branch in candidates:
        if not any(s <= start < e or s < end <= e for s, e in occupied_spans):
            occupied_spans.append((start, end))
            found.append((start, branch))

    found.sort(key=lambda item: item[0])
    return list(dict.fromkeys(branch for _, branch in found))


def classify_query_intent(text: str) -> str:
    """Intent classifier used before any CSV filtering in the modern router."""
    t = text.lower().strip()
    if extract_pcm_marks(text) and all(extract_pcm_marks(text).values()):
        return "cutoff_calculation"
    if _is_branch_comparison_question(text):
        return "engineering_general"
    if re.search(r"\b(compare|versus|vs)\b", t):
        return "college_comparison"
    if re.search(r"\b(bus|travel|route|transport)\b", t):
        return "travel_or_bus"
    if _is_branch_only_followup(text):
        return "branch_search"
    if re.match(r"^(what is|what are|how is|how does|why is|explain)\b", t):
        return "tnea_general" if "tnea" in t else "engineering_general"
    if t in {"aiml", "ai ml", "ai & ml", "cse", "ece", "it", "di"}:
        return "clarification"
    if re.search(r"\b(can i get|eligible|eligibility|chance|can i join|which colleges can i get)\b", t):
        return "college_eligibility"
    # Keep ordinary counselling language on the local data path.  Without this,
    # e.g. "my cutoff 145, I want college in Kanyakumari" becomes `unknown`
    # and is answered by the general LLM instead of the TNEA dataset.
    if re.search(
        r"\b(?:want|need|find|search(?:ing)? for|looking for|suggest|recommend)\b.*\bcolleges?\b"
        r"|\bcolleges?\b\s+(?:in|near|at|for)\b",
        t,
    ):
        return "list_colleges"
    if re.search(r"\b(show|list|any|what branches|which branches)\b", t):
        target = extract_target_college_query("can i get " + text) or extract_college_code(text)
        if target and ("branch" in t or "branches" in t):
            return "college_branch_search"
        return "branch_search" if extract_branches(text) else "list_colleges"
    if is_college_eligibility_query(text):
        return "college_eligibility"
    return "unknown"


def _active_filters(query: Dict) -> str:
    rows = []
    for label, key in (("College", "college"), ("District", "district"),
                       ("Branch", "branches"), ("Cutoff", "cutoff"),
                       ("Category", "category"), ("College type", "college_type"),
                       ("Admission year", "admission_year")):
        value = query.get(key)
        if value:
            rows.append(f"{label}: {', '.join(value) if isinstance(value, list) else value}")
    return "\n".join(rows) if rows else "None"


def _query_records(query: Dict, eligibility: bool = False) -> List[Dict]:
    """The single data access path for current-query listing/searches."""
    records = ALL_RECORDS[:]
    if query.get("college_code"):
        records = [r for r in records if r.get("code") == query["college_code"]]
    if query.get("district"):
        records = [r for r in records if district_matches(r.get("district"), query["district"])]
    admission_year = query.get("admission_year") or DEFAULT_DATA_ADMISSION_YEAR
    if admission_year:
        records = [r for r in records if str(r.get("year", "")).strip() == str(admission_year)]
    branches = query.get("branches") or []
    if branches:
        records = [r for r in records if any(branch_matches(r.get("branch"), branch) for branch in branches)]
    if query.get("college_type"):
        requested_type = query["college_type"]
        if requested_type == "Autonomous":
            records = [r for r in records if CollegeRecommendationService.get_verified_autonomous(r.get("code", ""), COLLEGE_INFO) is True]
        else:
            norm_type = "Private" if requested_type.lower() in {"private", "self financing"} else requested_type
            records = [
                r for r in records
                if (CollegeRecommendationService.get_verified_ownership(r.get("code", ""), COLLEGE_INFO) or "").lower() == norm_type.lower()
            ]
    category = query.get("category")
    if category and not is_any(category):
        records = [r for r in records if r.get("community") == category]
    if eligibility:
        if not category or is_any(category):
            return []
        cutoff = query.get("cutoff")
        if cutoff is not None:
            records = [r for r in records if r.get("cutoff") is not None and r["cutoff"] <= cutoff]
    return records


def _format_current_results(records: List[Dict], query: Dict, eligibility: bool = False) -> str:
    seen, rows = set(), []
    for record in sorted(records, key=lambda r: (r.get("name", ""), r.get("branch", ""))):
        key = (record.get("code"), record.get("branch"))
        if key not in seen:
            seen.add(key)
            rows.append(record)
    if not rows:
        return "No results found after checking the current query filters:\n\n" + _active_filters(query)
    lines = ["**Search filters (this question only):**", _active_filters(query), "",
             "| College | Code | District | Raw dataset branch | Community cutoff(s) | Admission year |",
             "|:---|:---:|:---|:---|:---|:---:|"]
    for r in rows[:50]:
        same = [x for x in records if x.get("code") == r.get("code") and x.get("branch") == r.get("branch")]
        community_cutoffs = "; ".join(
            f"{x.get('community')}: {x['cutoff']:g}" if x.get("cutoff") is not None else f"{x.get('community')}: unavailable"
            for x in sorted(same, key=lambda x: str(x.get("community", "")))
        )
        lines.append(f"| {_short_name(r.get('name', ''))} | {r.get('code', '')} | {r.get('district', '')} | {r.get('branch', '')} | {community_cutoffs or 'unavailable'} | {r.get('year', 'unavailable')} |")
    if len(rows) > 50:
        lines.append(f"\nShowing 50 of {len(rows)} matching branch records.")
    if eligibility:
        lines.append("\n> Historical cutoff estimate only; admission is not guaranteed.")
    return "\n".join(lines)


def process_current_query(user_message: str, profile: Dict, query: Dict, chat_history: List[Dict]) -> Tuple[str, List[Dict]]:
    """Modern router: profile facts and transient filters intentionally never share a dict."""
    raw_lower = user_message.lower().strip()
    if raw_lower in {"reset", "restart", "reset chat", "new chat"}:
        profile.clear()
        profile.update(new_user_profile())
        reset_current_query(query)
        return "Chat and profile reset. What is your TNEA cutoff?", []
    if "clear filter" in raw_lower or "clear search" in raw_lower:
        reset_current_query(query)
        return "Current search filters cleared. Your saved cutoff and category are unchanged.", chat_history

    reset_current_query(query)
    intent = classify_query_intent(user_message)
    query["intent"] = intent

    def done(answer: str) -> Tuple[str, List[Dict]]:
        return answer, chat_history + [{"role": "user", "content": user_message}, {"role": "assistant", "content": answer}]

    faq_answer = offline_tnea_faq_response(user_message)
    if faq_answer is not None:
        return done(faq_answer)
    if intent in {"tnea_general", "engineering_general"}:
        if user_message.lower().strip() == "what is di?":
            return done("`DI` can mean different things. Do you mean a TNEA branch, a subject, or something else?")
        return done(ask_openrouter(user_message, new_state(), "Answer this general question concisely. Do not search or invent TNEA college data.", chat_history))

    pcm = extract_pcm_marks(user_message)
    explicit_cutoff = extract_cutoff(user_message)
    explicit_category = extract_category(user_message)
    explicit_year = extract_admission_year(user_message)
    if explicit_year:
        if explicit_year not in DATASET_ADMISSION_YEARS:
            years = ", ".join(DATASET_ADMISSION_YEARS) or "none"
            return done(
                f"The local cutoff dataset contains {years} data only. It does not contain TNEA {explicit_year} closing cutoffs, "
                "so I cannot present historical data as that year's results. You can ask me to use the available historical year explicitly."
            )
        query["admission_year"] = explicit_year
    if explicit_cutoff is not None:
        profile["cutoff"] = explicit_cutoff
        query["cutoff"] = explicit_cutoff
    if explicit_category:
        profile["category"] = explicit_category
        query["category"] = explicit_category
    query["district"] = extract_district(user_message)
    query["branches"] = extract_branches(user_message)
    unsupported_branch = extract_unsupported_branch_request(user_message)
    if not query["branches"] and unsupported_branch and _branch_has_data(unsupported_branch):
        query["branches"] = [unsupported_branch]
    query["college_type"] = extract_ownership(user_message)

    # These are explicit preferences, so retain them for the profile card and
    # as defaults for a later, more specific query.
    if query["district"] and query["district"] != "Any":
        profile["district"] = query["district"]
    if query["branches"]:
        profile["branch"] = query["branches"][0]
    if query["college_type"] and query["college_type"] != "Any":
        profile["college_type"] = query["college_type"]
    if unsupported_branch and not query["branches"]:
        profile["branch"] = None
        return done(
            f"**{unsupported_branch.title()}** is not available in the TNEA dataset. "
            "I cleared the previous branch filter; your other filters remain in place."
        )

    if intent == "cutoff_calculation":
        m, p, c = pcm["maths"], pcm["physics"], pcm["chemistry"]
        try:
            cutoff = calculate_tnea_cutoff(m, p, c)
            profile["maths"] = m
            profile["physics"] = p
            profile["chemistry"] = c
            profile["cutoff"] = cutoff
            query["cutoff"] = cutoff
            return done(
                f"### 📐 TNEA Engineering Cutoff\n\n"
                f"**Mathematics:** {m:g}\n"
                f"**Physics:** {p:g}\n"
                f"**Chemistry:** {c:g}\n\n"
                f"**Cutoff:**\n"
                f"### **{cutoff:g} / 200**\n\n"
                f"*Calculation:*\n"
                f"`{m:g} + ({p:g} ÷ 2) + ({c:g} ÷ 2) = {cutoff:g}`"
            )
        except ValueError as err:
            return done(f"⚠️ **Invalid Marks:** {err}\n\nPlease enter marks between 0 and 100 for each subject.")
    if intent == "clarification":
        return done("What would you like to know about that branch or term? For example: `List AIML colleges in Chennai`.")
    if intent == "travel_or_bus":
        return done("I don't have verified live bus timing data for this route.")
    if intent == "college_comparison":
        return done(compare_colleges(user_message))

    target = extract_target_college_query(user_message) or extract_college_code(user_message)
    # List/detail wording does not use eligibility verbs. Prefer an explicit alias
    # found anywhere in the question when a parsed phrase cannot be resolved.
    target_codes = resolve_colleges(target)[0] if target else []
    if not target_codes:
        for alias in sorted(EXPLICIT_COLLEGE_ALIASES, key=len, reverse=True):
            if re.search(r"\b" + re.escape(alias) + r"\b", user_message, re.IGNORECASE):
                target = alias
                target_codes = resolve_colleges(alias)[0]
                break
    if target:
        codes = target_codes
        if codes:
            query["college_code"] = codes[0]
            query["college"] = _short_name(COLLEGE_CODE_NAME_MAP.get(codes[0], ""))

    if intent == "college_branch_search" and query.get("college_code"):
        return done(_format_current_results(_query_records(query), query))

    if intent == "college_eligibility" and query.get("college_code"):
        query["cutoff"] = query.get("cutoff") if query.get("cutoff") is not None else profile.get("cutoff")
        query["category"] = query.get("category") or profile.get("category")
        if query["cutoff"] is None:
            return done(f"Please share your cutoff to check **{query['college']}**.")
        if query["category"] is None:
            return done(f"Please share your community category to check **{query['college']}** against the correct historical cutoff.")
        all_college = _query_records(query)
        category_records = [r for r in all_college if r.get("community") == query["category"]]
        if not category_records:
            return done("No verified cutoff record is available for that college and category.")
        lowest = min(r["cutoff"] for r in category_records if r.get("cutoff") is not None)
        gap = lowest - query["cutoff"]
        verdict = "Reach" if gap <= 5 and gap > 0 else ("Possible" if gap <= 0 else "Unlikely")
        icon = "✅" if verdict == "Possible" else ("🎯" if verdict == "Reach" else "❌")
        return done(f"### {query['college']} (Code {query['college_code']})\n\nWith a **{query['cutoff']:g}** cutoff in **{query['category']}**, getting this college is **{verdict.lower()}** based on historical TNEA data.\n\nLowest listed closing cutoff: **{lowest:g}**. Gap: **{gap:.1f}** marks.\n\n**Verdict: {icon} {verdict}**\n\n> Historical estimate only; admission depends on the counselling year, competition and seat availability. Ask `Show all branches in {query['college']}` for the full branch table.")

    if intent in {"list_colleges", "branch_search", "college_eligibility"}:
        eligibility = intent == "college_eligibility"
        if eligibility:
            query["cutoff"] = query.get("cutoff") if query.get("cutoff") is not None else profile.get("cutoff")
            query["category"] = query.get("category") or profile.get("category")
            if query["cutoff"] is None:
                return done("Please share your TNEA cutoff (and category, if known) to check eligibility.")
        results = _format_current_results(_query_records(query, eligibility), query, eligibility)
        if not eligibility and query.get("cutoff") is not None and not (query.get("category") or profile.get("category")):
            results = (
                "Here are the available matching college records. Share your **category** "
                "(OC/BC/BCM/MBC/SC/SCA/ST) to check which options fit your **cutoff**.\n\n"
                + results
            )
        return done(results)

    # A recognised location, branch, or college type is enough to make this a
    # structured TNEA search.  This safety net prevents new wording or a minor
    # spelling variation from ever being sent to the general LLM when local
    # data can answer it.
    if query.get("district") or query.get("branches") or query.get("college_type"):
        results = _format_current_results(_query_records(query), query)
        if query.get("cutoff") is not None and not (query.get("category") or profile.get("category")):
            results = (
                "Here are the available matching college records. Share your **category** "
                "(OC/BC/BCM/MBC/SC/SCA/ST) to check which options fit your **cutoff**.\n\n"
                + results
            )
        return done(results)

    return done(ask_openrouter(user_message, new_state(), "Answer only the user's question. Never invent TNEA data.", chat_history))


# ================================================================
# FILTER AND RANK  —  pure Python, zero LLM
# ================================================================

def filter_and_rank(
    state: Dict,
    limit: int = 10,
    with_reach: bool = False,
) -> List[Dict]:
    """Stage 3 centralized deterministic filtering and ranking entry point."""
    refresh_data_if_changed()
    if not ALL_RECORDS:
        return []

    cutoff_type = infer_cutoff_type(state)
    community = state.get("category")
    profile = {
        "cutoff": state.get("official_normalized_cutoff")
        if state.get("official_normalized_cutoff") is not None
        else state.get("cutoff"),
        "cutoff_type": cutoff_type,
        "community": community,
        "admission_year": state.get("admission_year") or DEFAULT_DATA_ADMISSION_YEAR,
        "district_preferences": state.get("districts") or (
            [state["district"]] if state.get("district") and not is_any(state.get("district")) else []
        ),
        "branch_preferences": state.get("branches") or (
            [state["branch"]] if state.get("branch") and not is_any(state.get("branch")) else []
        ),
        "ownership": state.get("ownership") or (
            state.get("college_type") if state.get("college_type") not in {None, "Any", "Autonomous"} else None
        ),
        "autonomous": state.get("autonomous"),
    }

    validation = validate_student_profile(profile)
    if cutoff_type == "official_normalized" and not profile["community"]:
        return []
    if profile["community"] is not None and not validation["valid"]:
        return []

    candidates = filter_by_admission_year(
        ALL_RECORDS,
        profile["admission_year"],
    )
    candidates = filter_by_district(
        candidates,
        profile["district_preferences"],
        district_matches,
    )
    candidates = filter_by_branch(
        candidates,
        profile["branch_preferences"],
        branch_matches,
    )
    if profile["community"] and not is_any(profile["community"]):
        candidates = filter_by_community(candidates, profile["community"])

    ownership = profile["ownership"]
    autonomous = profile["autonomous"]
    if ownership or autonomous is not None:
        metadata = filter_by_verified_metadata(
            candidates,
            COLLEGE_INFO,
            ownership=ownership,
            autonomous=autonomous,
        )
        # Missing metadata is not a negative value. If the requested classification
        # cannot be verified, continue with all supported mandatory filters.
        if not metadata["unavailable_ownership"] and not metadata["unavailable_autonomous"]:
            candidates = metadata["records"]

    cutoff = validation["cutoff"]
    if cutoff is not None and validation["cutoff_type"] == "official_normalized":
        candidates = [
            record for record in candidates
            if record.get("cutoff") is not None and record["cutoff"] <= cutoff
        ]

    ranked = rank_colleges(
        candidates,
        profile,
        COLLEGE_INFO,
        profile["branch_preferences"],
        profile["district_preferences"],
        branch_matches=branch_matches,
    )
    deduped = []
    seen_codes = set()
    for row in ranked:
        code = str(row.get("code", "")).strip()
        key = (
            code,
            str(row.get("dataset_branch", row.get("branch", ""))).strip().casefold(),
            str(row.get("community", "")).strip().upper(),
            str(row.get("year", row.get("admission_year", ""))).strip(),
            row.get("historical_cutoff", row.get("cutoff")),
        )
        if code and key not in seen_codes:
            seen_codes.add(key)
            deduped.append(row)
    return deduped if limit >= 9999 else deduped[:limit]


# ================================================================
# COLLEGE ALIASES & ACRONYM RESOLUTION
# ================================================================

# Code -> Full College Name map
COLLEGE_CODE_NAME_MAP: Dict[str, str] = {}
for _r in ALL_RECORDS:
    _c = _r.get("code")
    if _c and _c not in COLLEGE_CODE_NAME_MAP:
        COLLEGE_CODE_NAME_MAP[_c] = _r.get("name", "")

# Explicit popular aliases & acronyms
EXPLICIT_COLLEGE_ALIASES: Dict[str, List[str]] = {
    "rit": ["1432"],
    "ramco": ["4678"],
    "ramco rit": ["4678"],
    "srit": ["2725"],
    "svce": ["1219"],
    "ssn": ["1315"],
    "rec": ["1211"],
    "cit": ["1399", "2007"],
    "psg": ["2006", "2377"],
    "psg tech": ["2006"],
    "psg itech": ["2377"],
    "ceg": ["1"],
    "mit": ["4"],
    "act": ["2"],
    "actech": ["2"],
    "kct": ["2712"],
    "skcet": ["2718"],
    "tce": ["5008"],
    "gct": ["2005"],
    "bit": ["2702"],
    "kec": ["2711"],
    "licet": ["1450"],
    "rmk": ["1113"],
    "rmd": ["1112"],
    "srm": ["1422", "3795", "5842"],
    "srm valliammai": ["1422"],
    "valliammai": ["1422"],
    "msec": ["1309"],
    "saveetha": ["1216"],
    "sec": ["1216"],
    "sjce": ["1317"],
    "sjit": ["1149"],
    "st joseph": ["1317", "1149"],
    "st. joseph": ["1317", "1149"],
    "st. joseph's": ["1317", "1149"],
    "loyola": ["1450", "1225", "4993"],
}

_COLLEGE_STOP_WORDS = {
    "of", "and", "the", "in", "for", "at", "campus", "autonomous",
    "post", "district", "taluk", "village", "road", "college",
    "engineering", "technology", "institute", "chennai", "coimbatore"
}


def _build_acronym_map() -> Dict[str, List[str]]:
    """Build dynamic acronym and alias lookup from ALL_RECORDS."""
    acr_map: Dict[str, List[str]] = {}
    for alias, codes in EXPLICIT_COLLEGE_ALIASES.items():
        for code in codes:
            if code in COLLEGE_CODE_NAME_MAP:
                acr_map.setdefault(alias.lower(), []).append(code)

    for code, full_name in COLLEGE_CODE_NAME_MAP.items():
        short = _short_name(full_name)
        cleaned = re.sub(r"[\(\)\,\.\-\#\d]", " ", short)
        words = [w for w in cleaned.split() if w.lower() not in {"of", "and", "the", "in", "for", "at", "autonomous"} and len(w) > 0]
        if len(words) >= 2:
            acr1 = "".join(w[0] for w in words).lower()
            if len(acr1) >= 2:
                if code not in acr_map.setdefault(acr1, []):
                    acr_map[acr1].append(code)
            if words[0].lower() in {"sri", "st", "sree", "dr", "er", "prof"}:
                acr2 = "".join(w[0] for w in words[1:]).lower()
                if len(acr2) >= 2:
                    if code not in acr_map.setdefault(acr2, []):
                        acr_map[acr2].append(code)
    return acr_map


DYNAMIC_ACRONYM_MAP = _build_acronym_map()


def resolve_colleges(target_str: Optional[str]) -> Tuple[List[str], str]:
    """
    Resolve a target query string to a list of matching college codes.
    Returns (list_of_codes, match_type).
    """
    if not target_str:
        return [], "none"
    q = target_str.strip().lower()
    if not q:
        return [], "none"

    # 1. Exact numeric code
    m_code = re.search(r"\b(\d{1,6})\b", q)
    if m_code and m_code.group(1) in COLLEGE_CODE_NAME_MAP:
        return [m_code.group(1)], "code"

    # 2. Acronym / explicit alias
    q_clean = re.sub(r"^(?:college\s+|the\s+)", "", q).strip()
    q_clean = re.sub(r"\s+college$", "", q_clean).strip()
    if q_clean in DYNAMIC_ACRONYM_MAP:
        return DYNAMIC_ACRONYM_MAP[q_clean], "alias"
    if q in DYNAMIC_ACRONYM_MAP:
        return DYNAMIC_ACRONYM_MAP[q], "alias"

    # 3. Direct substring match
    sub_matches = []
    for code, name in COLLEGE_CODE_NAME_MAP.items():
        if q_clean in name.lower() or q in name.lower():
            sub_matches.append(code)
    if sub_matches:
        return sub_matches[:3], "substring"

    # 4. Keyword token match
    toks = [w for w in q_clean.split() if len(w) > 2 and w not in _COLLEGE_STOP_WORDS]
    if toks:
        kw_matches = []
        for code, name in COLLEGE_CODE_NAME_MAP.items():
            name_l = name.lower()
            if all(t in name_l for t in toks):
                kw_matches.append(code)
        if kw_matches:
            return kw_matches[:3], "keywords"

    # 5. Fuzzy close matches
    q_no_generic = re.sub(r"\b(?:college|engineering|technology|institute|autonomous|campus)\b", "", q_clean, flags=re.IGNORECASE).strip()
    if q_no_generic and len(q_no_generic) >= 3:
        clean_names = {}
        for short_n, c in COLLEGE_CODE_NAME_MAP.items():
            sn_clean = re.sub(r"\b(?:college|engineering|technology|institute|autonomous|campus)\b", "", _short_name(short_n), flags=re.IGNORECASE).strip()
            if sn_clean:
                clean_names[sn_clean.lower()] = c
        close = difflib.get_close_matches(q_no_generic, clean_names.keys(), n=3, cutoff=0.6)
        if close:
            return [clean_names[k] for k in close], "fuzzy"

    return [], "none"


def find_by_code(code: str) -> List[Dict]:
    """Return ALL records for a given college code (all branches, communities)."""
    return [r for r in ALL_RECORDS if r.get("code") == code]


def find_by_name_fuzzy(name_query: str) -> Optional[str]:
    """
    Find a college code by fuzzy name match, acronym, or code.
    Returns the first matching college code, or None.
    """
    q = name_query.strip().lower()
    if not q:
        return None

    # First try resolve_colleges
    codes, mtype = resolve_colleges(q)
    if codes and mtype != "fuzzy":
        return codes[0]

    # Direct substring in ALL_RECORDS
    for rec in ALL_RECORDS:
        full = rec.get("name", "").lower()
        short = _short_name(rec.get("name", "")).lower()
        if q in full or q in short:
            return rec.get("code")

    # All words match
    words = [w for w in q.split() if len(w) > 2]
    if words:
        for rec in ALL_RECORDS:
            name = rec.get("name", "").lower()
            if all(w in name for w in words):
                return rec.get("code")

    if codes:
        return codes[0]

    return None


def extract_target_college_query(text: str) -> Optional[str]:
    """
    Extract the candidate college name/code from an explicit single-college eligibility question.
    Returns None if the question is a general search over a district, branch, or category.
    """
    t = text.strip()
    
    # Generic college search patterns over a district or branch -> return None
    if re.search(r"\bcolleges?\s+(?:in|near|at|around|for|offering)\b", t, re.IGNORECASE):
        return None
    if re.search(r"\b(?:which|what|list|show|find|suggest|recommend|give)\b.*?\bcolleges?\b", t, re.IGNORECASE):
        return None

    # If message contains an explicit college code (> 200), prefer code
    m_code = re.search(r"college\s+(?:code\s+)?(\d{3,6})\b", t, re.IGNORECASE)
    if m_code:
        return m_code.group(1)

    patterns = [
        r"^(?:can\s+(?:i\s+|we\s+)?(?:get\s+admission\s+in|get\s+into|get\s+in|get|join|enter|admit\s+to|have))\s+(.+)$",
        r"^(?:will\s+(?:i\s+|we\s+)?(?:get\s+admission\s+in|get\s+into|get\s+in|get|join|enter))\s+(.+)$",
        r"^(?:is\s+(?:getting\s+into\s+|admission\s+in\s+)?)\s*(.+)$",
        r"^(?:what\s+are\s+(?:my|our)\s+chances\s+(?:of|for)\s+(?:getting\s+into\s+|getting\s+in\s+|getting\s+)?)\s*(.+)$",
        r"^(?:chances?\s+(?:of|for)\s+(?:getting\s+into\s+|getting\s+)?)\s*(.+)$",
        r"^(?:am\s+i\s+eligible\s+for|are\s+we\s+eligible\s+for|eligibility\s+(?:for|in))\s+(.+)$",
        r"^(?:is\s+it\s+possible\s+to\s+get(?:\s+into)?)\s+(.+)$",
        r"^(?:chance\s+of\s+getting)\s+(.+)$",
    ]

    target_part = None
    for p in patterns:
        m = re.search(p, t, re.IGNORECASE)
        if m:
            target_part = m.group(1).strip()
            break

    if not target_part:
        m_poss = re.search(r"^(.*?)\s+is\s+possible(?:\s+for\s+me|\s+with|\s+for|\s*\?|$)", t, re.IGNORECASE)
        if m_poss:
            target_part = m_poss.group(1).strip()

    if not target_part:
        m_gen = re.search(r"(?:can\s+(?:i\s+|we\s+)?get|will\s+(?:i\s+|we\s+)?get)\s+(.+?)(?:\s+(?:with|for|at)\s+\d+|\s*\?|$)", t, re.IGNORECASE)
        if m_gen:
            target_part = m_gen.group(1).strip()

    if not target_part:
        m_in = re.search(r"\b(?:branches?|courses?|departments?|details?|info|cutoff|code)\s+(?:in|of|for|at)\s+(.+)$", t, re.IGNORECASE)
        if m_in:
            target_part = m_in.group(1).strip()

    if not target_part:
        m_about = re.search(r"^(?:tell\s+me\s+(?:more\s+)?about|details?\s+(?:about|on|for)|info(?:rmation)?\s+(?:about|on|for))\s+(.+)$", t, re.IGNORECASE)
        if m_about:
            cand = m_about.group(1).strip().rstrip("?.!")
            cand_l = cand.lower()
            if not any(kw in cand_l for kw in (
                "tnea", "yourself", "counselling", "counseling", "cutoff",
                "recommendation", "choice filling", "seat allotment", "engineering",
            )) and not extract_branches(cand):
                codes, mtype = resolve_colleges(cand)
                if codes and mtype != "fuzzy":
                    target_part = cand

    if not target_part:
        return None

    cleaned = target_part
    cleaned = re.sub(r"\s+possible(?:\s+for\s+me)?\s*", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+(?:with|for|at)\s+(?:my\s+cutoff|\d+(?:\.\d+)?\s*(?:bc|oc|bcm|mbc|sc|sca|st|cutoff|marks?)|my\s+cutoff|\d+(?:\.\d+)?).*$", "", cleaned, flags=re.IGNORECASE)

    # Strip any district mentioned in the query
    dist = extract_district(t)
    if dist:
        cleaned = re.sub(r"\b(?:in|at|near|around|for)\s+" + re.escape(dist.lower()) + r"\b", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\b" + re.escape(dist.lower()) + r"\b", "", cleaned, flags=re.IGNORECASE)

    # Strip branch names
    for b in BRANCH_MAP:
        cleaned = re.sub(r"\b" + re.escape(b.lower()) + r"\b", "", cleaned, flags=re.IGNORECASE)

    cleaned = re.sub(r"[\?\.\!]", "", cleaned).strip()
    cleaned = re.sub(r"^(?:admission\s+(?:in|into|to)\s+|getting\s+into\s+|it\s+to\s+get\s+into\s+)", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^(?:colleges?|engineering\s+colleges?|options?)\s*", "", cleaned, flags=re.IGNORECASE).strip()

    if not cleaned or normalize_district(cleaned) is not None:
        return None

    return cleaned


def is_college_eligibility_query(text: str) -> bool:
    """Detect if message is inquiring about getting admission into a specific college."""
    t = text.lower().strip()
    if t in {"reset", "restart", "clear filters", "more", "help", "hi", "hello"}:
        return False
    if t.startswith("what is") or t.startswith("how is") or t.startswith("compare ") or " vs " in t:
        return False

    if re.search(r"\b(?:what|which|list|show|find|suggest|recommend|give)\b.*?\bcolleges?\b", t):
        return False
    if re.search(r"\bcolleges?\s+(?:in|near|at|around|for|offering)\b", t):
        return False

    # Check if a valid target college can be extracted
    target = extract_target_college_query(text)
    if not target:
        return False

    patterns = [
        r"\b(?:can\s+(?:i\s+|we\s+)?(?:get|join|enter|have|admit))\b",
        r"\b(?:will\s+(?:i\s+|we\s+)?(?:get|join|enter|admit))\b",
        r"\b(?:is\s+.+?\s+possible(?:\s+for\s+me|\s+with|\s+for|\s*\?|$))\b",
        r"\b(?:possible\s+to\s+get(?:\s+into)?)\b",
        r"\b(?:chances?\s+(?:of|for)\s+(?:getting\s+)?)\b",
        r"\b(?:am\s+i\s+eligible\s+for|are\s+we\s+eligible\s+for|eligibility\s+(?:for|in))\b",
        r"\b(?:chance\s+of\s+getting)\b",
        r"\b(?:can\s+(?:i\s+|we\s+)?get\s+into|get\s+admission\s+in)\b",
    ]
    return any(re.search(p, t) for p in patterns)


def check_college_eligibility(user_message: str, state: Dict) -> Tuple[str, Optional[str]]:
    """
    Evaluate student's admission eligibility for a specific college.
    Returns (response_markdown, matched_college_code).
    """
    student_cutoff = state.get("cutoff")
    student_category = state.get("category")
    student_branch = state.get("branch")

    target_str = extract_target_college_query(user_message)
    if not target_str:
        code_m = extract_college_code(user_message)
        if code_m:
            target_str = code_m
        else:
            return "Please specify which college you'd like to check eligibility for.", None

    codes, match_type = resolve_colleges(target_str)

    if not codes or match_type == "none":
        all_names = list({_short_name(n) for n in COLLEGE_CODE_NAME_MAP.values()})
        close = difflib.get_close_matches(target_str, all_names, n=3, cutoff=0.3)
        if close:
            sugg_text = "\n".join([f"- **{c}**" for c in close])
            return f"❌ I couldn't find **{target_str}** in the current TNEA dataset.\n\nDid you mean:\n{sugg_text}", None
        return f"❌ I couldn't find **{target_str}** in the current TNEA dataset. Please check the college name or use a college code (e.g. `1413`).", None

    primary_code = codes[0]
    c_name = _short_name(COLLEGE_CODE_NAME_MAP.get(primary_code, f"College {primary_code}"))

    # If student community is not yet set, ask for it instead of silently assuming OC.
    if not student_category or is_any(student_category):
        ref_records = [r for r in ALL_RECORDS if r.get("code") == primary_code and r.get("community") == "OC"]
        if student_branch and not is_any(student_branch):
            ref_records = [r for r in ref_records if branch_matches(r.get("branch"), student_branch)]
        lines = [
            f"### 🎓 {c_name} (Code: `{primary_code}`) — Community Needed",
            "",
        ]
        if student_cutoff is not None:
            lines.append(
                f"To evaluate your **{student_cutoff:g}** cutoff accurately for **{c_name}**, "
                "please share your **community category** (`OC`, `BC`, `BCM`, `MBC`, `SC`, `SCA`, or `ST`)."
            )
        else:
            lines.append(
                f"To check your eligibility for **{c_name}**, please share your **TNEA cutoff** and **community category** "
                "(e.g. `160 BC`)."
            )
        if ref_records:
            lines += [
                "",
                "*For general reference only, OC closing cutoffs (TNEA 2025):*",
                "",
                "| Branch | OC Closing Cutoff |",
                "|:---|---:|",
            ]
            for r in sorted(ref_records, key=lambda x: -(x.get("cutoff") or 0))[:10]:
                co = r.get("cutoff")
                lines.append(f"| {r.get('branch', 'Unknown')} | {f'{co:g}' if co is not None else 'N/A'} |")
        return "\n".join(lines), primary_code

    # If student cutoff is not yet set:
    if student_cutoff is None:
        records = [r for r in ALL_RECORDS if r.get("code") == primary_code and r.get("community") == student_category]
        if not records:
            return (
                f"No TNEA 2025 cutoff records found for **{c_name}** under **{student_category}** community.\n\n"
                "Please share your **TNEA cutoff** or check another community/college.",
                primary_code,
            )

        lines = [
            f"### 🎓 {c_name} (Code: `{primary_code}`) — Eligibility Check",
            "",
            f"To calculate your exact eligibility and chance for **{c_name}**, please tell me your **TNEA Cutoff Mark**.",
            "",
            f"*Closing cutoffs for {student_category} category (TNEA 2025):*",
            "",
            "| Branch | Closing Cutoff |",
            "|:---|---:|",
        ]
        for r in sorted(records, key=lambda x: -(x.get("cutoff") or 0)):
            co = r.get("cutoff")
            lines.append(f"| {r.get('branch', 'Unknown')} | {f'{co:g}' if co is not None else 'N/A'} |")
        lines += [
            "",
            f"👉 *Reply with your cutoff (e.g. `160`) to check your chances for {student_category}!*",
        ]
        return "\n".join(lines), primary_code

    # Both student cutoff and community are available
    records = [r for r in ALL_RECORDS if r.get("code") == primary_code and r.get("community") == student_category]
    active_cat = student_category
    if not records:
        return (
            f"No TNEA 2025 cutoff records found for **{c_name}** under **{student_category}** community.",
            primary_code,
        )

    if student_branch and student_branch != "Any":
        records = [r for r in records if branch_matches(r.get("branch"), student_branch)]

    if not records:
        return f"No branch records found for **{c_name}** matching branch `{_display_branch(student_branch)}`.", primary_code

    cat_disp = COMMUNITY_DISPLAY.get(active_cat, active_cat)
    branch_disp = student_branch or "Any"

    branch_rows = []
    for r in records:
        co = r.get("cutoff")
        if co is None:
            continue
        gap = student_cutoff - co
        chance = "Historical reference"
        tier_order = 1

        gap_str = f"+{gap:.1f}" if gap > 0 else (f"{gap:.1f}" if gap < 0 else "0.0")
        branch_rows.append({
            "branch": r.get("branch", "Unknown"),
            "cutoff": co,
            "gap": gap,
            "gap_str": gap_str,
            "chance": chance,
            "tier_order": tier_order,
        })

    branch_rows.sort(key=lambda x: (x["tier_order"], -x["gap"]))

    lines = [
        f"### 🎓 {c_name} (Code: `{primary_code}`)",
        "",
        f"**Your Cutoff:** {student_cutoff:g} | **Category:** {cat_disp} | **Branch:** {branch_disp}",
        "",
        f"| Branch | {active_cat} Closing Cutoff | Gap | Reference |",
        "|:---|---:|---:|:---|",
    ]
    for row in branch_rows:
        lines.append(f"| {row['branch']} | {row['cutoff']:g} | {row['gap_str']} | {row['chance']} |")

    lines.append("")

    if branch_rows:
        min_co_row = min(branch_rows, key=lambda x: x["cutoff"])
        min_co = min_co_row["cutoff"]
        min_gap = min_co - student_cutoff

        lines.append(
            f"**Historical comparison:** The lowest listed closing cutoff for the available branches is "
            f"**{min_co:g}** ({min_co_row['branch']}), with a difference of **{min_gap:+.1f}** marks "
            "from your cutoff."
        )

    lines += [
        "",
        "> ⚠️ *Historical TNEA 2025 cutoff-based estimate. Cutoffs can change each year depending on competition, seat availability, and counselling rounds.*",
    ]

    return "\n".join(lines), primary_code


def get_general_colleges(
    district: Optional[str] = None,
    branch: Optional[str] = None,
    college_type: Optional[str] = None,
    ownership: Optional[str] = None,
    autonomous: Optional[bool] = None,
    limit: int = 10,
    districts: Optional[List[str]] = None,
    branches: Optional[List[str]] = None,
) -> List[Dict]:
    """
    Top colleges for general (non-personalised) queries.
    Uses OC community as ranking proxy (highest OC closing cutoff first).
    """
    candidates = ALL_RECORDS.copy()

    active_districts = [d for d in (districts or ([district] if district else [])) if d and not is_any(d)]
    active_branches = [b for b in (branches or ([branch] if branch else [])) if b and not is_any(b)]

    if active_districts:
        candidates = [
            r for r in candidates
            if any(district_matches(r.get("district"), d) for d in active_districts)
        ]
    if active_branches:
        candidates = [
            r for r in candidates
            if any(branch_matches(r.get("branch"), b) for b in active_branches)
        ]

    target_ownership = ownership or college_type
    if target_ownership and not is_any(target_ownership) and target_ownership != "Autonomous":
        norm_ow = "Private" if target_ownership.lower() in {"self financing", "private"} else target_ownership
        def _gow_ok(rec: Dict) -> bool:
            v_ow = CollegeRecommendationService.get_verified_ownership(rec.get("code", ""), COLLEGE_INFO)
            if v_ow is not None:
                return v_ow.lower() == norm_ow.lower()
            return False
        candidates = [r for r in candidates if _gow_ok(r)]

    want_auto = True if (autonomous is True or target_ownership == "Autonomous") else (False if autonomous is False else None)
    if want_auto is not None:
        def _gauto_ok(rec: Dict) -> bool:
            v_auto = CollegeRecommendationService.get_verified_autonomous(rec.get("code", ""), COLLEGE_INFO)
            if v_auto is not None:
                return v_auto is want_auto
            return False
        candidates = [r for r in candidates if _gauto_ok(r)]

    candidates = [r for r in candidates if r.get("community") == "OC"]
    candidates.sort(key=lambda r: -(r.get("cutoff") or 0))

    seen_keys: set = set()
    deduped: List[Dict] = []
    for rec in candidates:
        code = rec.get("code")
        if len(active_branches) > 1:
            matched_group = next((b for b in active_branches if branch_matches(rec.get("branch"), b)), rec.get("branch"))
            dedup_key = (code, matched_group)
        else:
            dedup_key = code
        if dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            deduped.append(rec)

    if active_districts:
        deduped = [
            r for r in deduped
            if any(district_matches(r.get("district"), d) for d in active_districts)
        ]

    return deduped if limit >= 9999 else deduped[:limit]


# ================================================================
# CHANCE LABEL
# ================================================================

def chance_label(student_cutoff: Optional[float], rec_cutoff: Optional[float]) -> str:
    """Return a non-probabilistic local historical reference label."""
    if student_cutoff is None or rec_cutoff is None:
        return "—"
    return "Historical reference"


def _recommendation_no_match_diagnosis(profile: Dict) -> str:
    """Explain which preserved filters exclude otherwise relevant 2025 records."""
    records = filter_by_admission_year(ALL_RECORDS, profile.get("admission_year"))
    records = filter_by_community(records, profile.get("community"))
    branches = profile.get("branch_preferences") or []
    if branches:
        records = filter_by_branch(records, branches, branch_matches)

    branch_records = records
    districts = profile.get("district_preferences") or []
    if districts:
        records = filter_by_district(records, districts, district_matches)
        if not records and branch_records:
            branch_label = _display_branches(branches) if branches else "the selected branch"
            district_label = ", ".join(districts)
            return (
                f"I recognized **{branch_label}** and kept your community filter, but the "
                f"{profile.get('admission_year') or '2025'} dataset has no matching records in "
                f"**{district_label}**. Broaden the district search (for example, `any district`) "
                "or choose another branch; your cutoff and community will remain unchanged."
            )

    if records and profile.get("cutoff") is not None:
        historical_cutoffs = sorted(
            float(record["cutoff"])
            for record in records
            if record.get("cutoff") is not None
        )
        if historical_cutoffs and not any(
            float(record["cutoff"]) <= float(profile["cutoff"])
            for record in records
            if record.get("cutoff") is not None
        ):
            branch_label = _display_branches(branches) if branches else "all branches"
            district_label = ", ".join(districts) if districts else "all districts"
            low, high = historical_cutoffs[0], historical_cutoffs[-1]
            return (
                f"I recognized **{branch_label}** in **{district_label}** for community "
                f"**{profile.get('community')}**, but the historical closing cutoffs in the matching "
                f"records range from **{low:g} to {high:g}**. They are all above your "
                f"**{float(profile['cutoff']):g}** cutoff. These 2025 values are historical references, "
                "not admission guarantees. Check your cutoff or broaden only the district or branch filter."
            )
    return ""


# ================================================================
# FORMAT: TIERED RECOMMENDATION  (the main personalized response)
# ================================================================

def build_tiered_response(state: Dict) -> Tuple[str, List[Dict]]:
    """
    Build the tiered recommendation view and return (markdown_text, top_records).

    Tier separation is STRICT — Reach colleges are NEVER mixed with eligible ones.

    🎯 Reach     — college cutoff is ABOVE student cutoff (up to +REACH_BAND)
    🟢 Good Chance — eligible, diff < 10 marks
    🔵 Safe Options — eligible, diff >= 10 marks

    Returns (response_str, top_eligible_records) so process_message can store
    last_recommendations for the "why this college?" feature.
    """
    cutoff_type = infer_cutoff_type(state)
    profile = {
        "cutoff": state.get("official_normalized_cutoff") if state.get("official_normalized_cutoff") is not None else state.get("cutoff"),
        "cutoff_type": cutoff_type,
        "community": state.get("category"),
        "district_preferences": state.get("districts") or ([state["district"]] if state.get("district") and not is_any(state.get("district")) else []),
        "branch_preferences": state.get("branches") or ([state["branch"]] if state.get("branch") and not is_any(state.get("branch")) else []),
        "ownership": state.get("ownership"),
        "autonomous": state.get("autonomous"),
        "admission_year": state.get("admission_year") or DEFAULT_DATA_ADMISSION_YEAR,
    }
    recommendations = filter_and_rank(state, limit=9999)
    ownership = state.get("ownership") or state.get("college_type")
    if ownership not in {None, "Any"} or state.get("autonomous") is not None:
        metadata_state = filter_by_verified_metadata(
            recommendations,
            COLLEGE_INFO,
            ownership=ownership if ownership not in {None, "Any"} else None,
            autonomous=state.get("autonomous"),
        )
        if metadata_state["unavailable_ownership"] or metadata_state["unavailable_autonomous"]:
            requested = []
            if metadata_state["unavailable_ownership"]:
                requested.append(f"ownership: {ownership}")
            if metadata_state["unavailable_autonomous"]:
                requested.append("autonomous status")
            dist_text = ", ".join(profile["district_preferences"]) if profile["district_preferences"] else "Any"
            branch_text = ", ".join(profile["branch_preferences"]) if profile["branch_preferences"] else "Any"
            branch_text = "Petroleum Engineering" if branch_text == "PETROLEUM" else branch_text
            if branch_text == "ECE":
                branch_text = "ECE (Electronics And Communication Engineering)"
            category_text = COMMUNITY_DISPLAY.get(profile["community"], profile["community"] or "Any")
            return (
                "## No Exact Matches Found\n\n"
                f"**Category:** {category_text} | **District:** {dist_text} | **Branch:** {branch_text}\n\n"
                "**Verified metadata limitation:** "
                + "I cannot reliably apply " + " and ".join(requested)
                + " because verified college metadata is unavailable. "
                "You can remove the ownership/autonomous filter and continue with the supported preferences. "
                "Supported branch, district, community, and historical 2025 filters remain unchanged. "
                "Reply `any type` to continue without this unsupported classification filter.",
                [],
            )
    if cutoff_type == "preliminary":
        return (
            "## Historical Comparison Unavailable\n\n"
            "Your CBSE score is preliminary and unnormalized. "
            "It cannot be compared directly with normalized historical closing cutoffs.",
            [],
        )
    if cutoff_type in {"unavailable", "skipped"}:
        return (
            "## Cutoff Not Provided\n\n"
            "No official normalized cutoff was provided or the cutoff was skipped. "
            "A historical cutoff comparison cannot be calculated.",
            recommendations,
        )
    if not profile["community"]:
        return _no_results_msg(state), recommendations
    response = build_recommendation_response(profile, recommendations, limit=state.get("limit", 10))
    if not recommendations:
        diagnosis = _recommendation_no_match_diagnosis(profile)
        if diagnosis:
            response += "\n\n" + diagnosis
    state["_shown_codes"] = {row.get("code") for row in recommendations[:state.get("limit", 10)]}
    return response, recommendations[:state.get("limit", 10)]

    sc  = state.get("cutoff")
    cat = state.get("category")

    if sc is None or cat is None:
        return _no_results_msg(state), []

    # Fetch all with reach, already ranked descending by college cutoff
    all_recs = filter_and_rank(state, limit=9999, with_reach=True)

    # ── STRICT split ─────────────────────────────────────────────
    reach_recs    = [r for r in all_recs if (r.get("cutoff") or 0) > sc]
    eligible_recs = [r for r in all_recs if (r.get("cutoff") or 0) <= sc]

    # Within eligible: Good vs Safe
    good_recs = [r for r in eligible_recs if sc - (r.get("cutoff") or 0) < 10]
    safe_recs = [r for r in eligible_recs if sc - (r.get("cutoff") or 0) >= 10]

    # Per-tier display limits
    reach_limit = 3
    good_limit  = min(7, max(3, state.get("limit", 10)))
    safe_limit  = min(12, max(3, state.get("limit", 10)))

    cat_disp   = COMMUNITY_DISPLAY.get(cat, cat)
    dist_d     = ", ".join(state["districts"]) if state.get("districts") else (state.get("district") or "Any")
    branch_d   = _display_branches(state.get("branches"), state.get("branch"))
    type_d     = state.get("college_type") or "Any"

    lines = [
        "## 🎯 College Recommendations",
        "",
        f"**Cutoff:** {sc:g} | **Category:** {cat_disp} | "
        f"**District:** {dist_d} | **Branch:** {branch_d} | **Type:** {type_d}",
        "",
    ]

    # ── REACH tier ───────────────────────────────────────────────
    if reach_recs:
        lines += [
            "### 🎯 Reach",
            "*Closing cutoff is slightly above your score. Possible but not guaranteed — "
            "competition and seat availability determine actual chances.*",
            "",
            "| # | College | District | Branch | Cutoff | Gap |",
            "|--:|:--------|:---------|:-------|-------:|:----|",
        ]
        for i, rec in enumerate(reach_recs[:reach_limit], 1):
            co  = rec.get("cutoff")
            gap = f"+{co - sc:.1f}" if co is not None else "N/A"
            co_s = f"{co:g}" if co is not None else "N/A"
            lines.append(
                f"| {i} | {_short_name(rec.get('name', '?'))} | "
                f"{rec.get('district', '?')} | {rec.get('branch', '?')} | "
                f"{co_s} | {gap} |"
            )
        lines.append("")

    # ── GOOD CHANCE tier ─────────────────────────────────────────
    if good_recs:
        lines += [
            "### 🟢 Good Chance",
            "*Closing cutoff is at or just below your score.*",
            "",
            "| # | College | District | Branch | Cutoff | Chance |",
            "|--:|:--------|:---------|:-------|-------:|:-------|",
        ]
        for i, rec in enumerate(good_recs[:good_limit], 1):
            co = rec.get("cutoff")
            lines.append(
                f"| {i} | {_short_name(rec.get('name', '?'))} | "
                f"{rec.get('district', '?')} | {rec.get('branch', '?')} | "
                f"{f'{co:g}' if co is not None else 'N/A'} | {chance_label(sc, co)} |"
            )
        lines.append("")

    # ── SAFE OPTIONS tier ────────────────────────────────────────
    if safe_recs:
        lines += [
            "### 🔵 Safe Options",
            "*Closing cutoff is significantly below your score.*",
            "",
            "| # | College | District | Branch | Cutoff | Chance |",
            "|--:|:--------|:---------|:-------|-------:|:-------|",
        ]
        for i, rec in enumerate(safe_recs[:safe_limit], 1):
            co = rec.get("cutoff")
            lines.append(
                f"| {i} | {_short_name(rec.get('name', '?'))} | "
                f"{rec.get('district', '?')} | {rec.get('branch', '?')} | "
                f"{f'{co:g}' if co is not None else 'N/A'} | {chance_label(sc, co)} |"
            )
        lines.append("")

    if not reach_recs and not good_recs and not safe_recs:
        return _no_results_msg(state), []

    # Priority matching summary (only when verified data supports the priority)
    priorities = state.get("priorities") or []
    if priorities and "No specific preference" not in priorities:
        shown_list = (reach_recs[:reach_limit] + good_recs[:good_limit] + safe_recs[:safe_limit])
        verified_notes = []
        for rec in shown_list[:5]:
            notes = CollegeRecommendationService.priority_match_notes(rec.get("code", ""), priorities, COLLEGE_INFO)
            if notes:
                verified_notes.append(f"- **{_short_name(rec.get('name', '?'))}** (`{rec.get('code')}`): " + "; ".join(notes))
        if verified_notes:
            lines += ["### ✅ Verified Priority Matches", *verified_notes, ""]
        else:
            lines.append(
                f"> ℹ️ *Priority Note: Requested priorities ({', '.join(priorities)}) are not verified for these colleges in the local database — results are ranked by historical cutoff only.*\n"
            )

    if state.get("_provisional_cutoff"):
        lines.append(
            f"> ⚠️ *Provisional Cutoff Note: Your cutoff ({sc:g}) is an unnormalized raw estimate for "
            f"{BOARD_OPTIONS.get(state.get('board'), 'your board')}; final TNEA rank depends on official board topper normalization.*\n"
        )

    lines += [
        "> ⚠️ *Based on historical TNEA 2025 closing cutoffs. "
        "Actual admission depends on counselling round, seat availability, "
        "and competition. This is **not** an admission guarantee.*",
        "",
        "Type **`more`** for additional colleges  |  "
        "Type a college number (e.g. **`1`**) or code for full details  |  "
        "Type **`why this college?`** to understand the top result.",
    ]

    # Remember exactly which eligible colleges were displayed so that "more"
    # continues from the right place (tier limits differ from the page size).
    state["_shown_codes"] = {
        r.get("code") for r in good_recs[:good_limit] + safe_recs[:safe_limit]
    }

    top_eligible = eligible_recs[:state.get("limit", 10)]
    return "\n".join(lines), top_eligible


def build_guided_recommendations(state: Dict, initial_limit: int = 3) -> Tuple[str, List[Dict]]:
    """
    Stage 6 guided recommendation view: returns at most 3 initial recommendations
    with Reach / Good Chance / Safe labels, verified priority notes, and pagination.
    """
    cutoff_type = infer_cutoff_type(state)
    profile = {
        "cutoff": state.get("official_normalized_cutoff") if state.get("official_normalized_cutoff") is not None else state.get("cutoff"),
        "cutoff_type": cutoff_type,
        "community": state.get("category"),
        "district_preferences": state.get("districts") or ([state["district"]] if state.get("district") and not is_any(state.get("district")) else []),
        "branch_preferences": state.get("branches") or ([state["branch"]] if state.get("branch") and not is_any(state.get("branch")) else []),
        "ownership": state.get("ownership"),
        "autonomous": state.get("autonomous"),
    }
    recommendations = filter_and_rank(state, limit=9999)
    if cutoff_type == "preliminary":
        return (
            "## Matching Colleges\n\n"
            "The student score is preliminary and unnormalized, so it cannot be compared with local historical cutoffs.",
            [],
        )
    if cutoff_type in {"unavailable", "skipped"}:
        return (
            "## Cutoff Not Provided\n\n"
            "No official normalized cutoff was provided. A cutoff comparison cannot be calculated.",
            recommendations[:initial_limit],
        )
    response = build_recommendation_response(profile, recommendations, limit=initial_limit)
    state["_shown_codes"] = {row.get("code") for row in recommendations[:initial_limit]}
    state["recommendation_offset"] = min(initial_limit, len(recommendations))
    return response, recommendations[:initial_limit]

    sc = state.get("cutoff") if has_compatible_cutoff(state) else None
    cat = state.get("category")
    if cat is None:
        return _no_results_msg(state), []

    all_recs = filter_and_rank(state, limit=9999, with_reach=True)
    if not all_recs:
        return _no_results_msg(state), []

    if sc is None:
        picked: List[Dict] = []
        for r in all_recs:
            if len(picked) >= initial_limit:
                break
            if r.get("code") not in {p.get("code") for p in picked}:
                picked.append(r)
        prelim = state.get("preliminary_unnormalized_score")
        reason = (
            f"Your score (**{format_score_display(prelim)}/200**) is a **preliminary unnormalized CBSE score** "
            "and cannot be compared directly against normalized TNEA 2025 historical closing cutoffs."
            if prelim is not None
            else "No official TNEA cutoff was provided."
        )
        cat_disp = COMMUNITY_DISPLAY.get(cat, cat)
        dist_d = ", ".join(state["districts"]) if state.get("districts") else (state.get("district") or "Any")
        branch_d = _display_branches(state.get("branches"), state.get("branch"))
        lines = [
            f"## 🏛️ Matching Colleges ({len(picked)} shown for your preferences)",
            "",
            f"> ⚠️ **Cutoff eligibility cannot yet be reliably calculated:** {reason} "
            "These results are filtered by your community, district, and branch for reference only.",
            "",
            f"**Category:** {cat_disp} | **District:** {dist_d} | **Branch:** {branch_d}",
            "",
            "| # | Code | College | District | Branch | 2025 Closing Cutoff | Eligibility |",
            "|--:|:----:|:--------|:---------|:-------|--------------------:|:------------|",
        ]
        for idx, rec in enumerate(picked, 1):
            co = rec.get("cutoff")
            code = str(rec.get("code", ""))
            lines.append(
                f"| {idx} | `{code}` | {_short_name(rec.get('name', '?'))} | "
                f"{rec.get('district', '?')} | {rec.get('branch', '?')} | "
                f"{f'{co:g}' if co is not None else 'N/A'} | Official cutoff required |"
            )
        lines += [
            "",
            "You can enter your **official normalized cutoff** anytime (e.g. `my official cutoff is 175`) to check eligibility.",
        ]
        state["_shown_codes"] = {r.get("code") for r in picked}
        state["recommendation_offset"] = len(picked)
        return "\n".join(lines), picked

    reach_recs = [r for r in all_recs if (r.get("cutoff") or 0) > sc]
    eligible_recs = [r for r in all_recs if (r.get("cutoff") or 0) <= sc]
    # Pick up to 3 initial diverse recommendations (preferring 1 Reach if any + top Eligible)
    picked: List[Dict] = []
    if reach_recs:
        picked.append(reach_recs[0])
    for r in eligible_recs:
        if len(picked) >= initial_limit:
            break
        if r.get("code") not in {p.get("code") for p in picked}:
            picked.append(r)
    for r in reach_recs[1:]:
        if len(picked) >= initial_limit:
            break
        if r.get("code") not in {p.get("code") for p in picked}:
            picked.append(r)

    cat_disp = COMMUNITY_DISPLAY.get(cat, cat)
    dist_d = ", ".join(state["districts"]) if state.get("districts") else (state.get("district") or "Any")
    if state.get("nearby_districts") and dist_d != "Any":
        dist_d += " (+ nearby districts)"
    branch_d = _display_branches(state.get("branches"), state.get("branch"))
    ow_d = state.get("ownership") or "Any"
    auto_d = "Autonomous" if state.get("autonomous") is True else ("Non-Autonomous" if state.get("autonomous") is False else "Any")
    prio_d = ", ".join(state.get("priorities") or []) or "No specific preference"

    lines = [
        f"## 🎯 Top {len(picked)} College Recommendations (TNEA 2025 Historical Estimate)",
        "",
        f"**Cutoff:** {sc:g}/200 | **Category:** {cat_disp} | **District:** {dist_d} | "
        f"**Branch:** {branch_d} | **Ownership:** {ow_d} | **Autonomous:** {auto_d} | **Priorities:** {prio_d}",
        "",
        "| # | Code | College | District | Branch | 2025 Cutoff | Chance | Verified Highlights |",
        "|--:|:----:|:--------|:---------|:-------|------------:|:-------|:--------------------|",
    ]
    priorities = state.get("priorities") or []
    for idx, rec in enumerate(picked, 1):
        co = rec.get("cutoff")
        code = str(rec.get("code", ""))
        notes = CollegeRecommendationService.priority_match_notes(code, priorities, COLLEGE_INFO)
        note_str = "; ".join(notes) if notes else "Cutoffs verified (2025)"
        lines.append(
            f"| {idx} | `{code}` | {_short_name(rec.get('name', '?'))} | "
            f"{rec.get('district', '?')} | {rec.get('branch', '?')} | "
            f"{f'{co:g}' if co is not None else 'N/A'} | {chance_label(sc, co)} | {note_str} |"
        )

    lines += [
        "",
        "> ⚠️ *Based on historical TNEA 2025 closing cutoffs. These are estimates, **not** admission guarantees.*",
        "",
        "Reply **`1`**, **`2`**, or **`3`** for full college details, **`more`** for additional colleges, or **`compare 1 and 2`**.",
    ]
    state["_shown_codes"] = {r.get("code") for r in picked}
    state["recommendation_offset"] = len(picked)
    return "\n".join(lines), picked


# ================================================================
# FORMAT: FLAT TABLE (used for "more" pagination)
# ================================================================

def generate_recommendation_table(
    records: List[Dict],
    state: Dict,
    start_offset: int = 0,
) -> str:
    """Flat Markdown table — used for pagination after the initial tiered view."""
    if not records:
        return _no_results_msg(state)

    sc       = state.get("cutoff")
    cat      = state.get("category")
    dist_d   = ", ".join(state["districts"]) if state.get("districts") else (state.get("district") or "Any")
    branch_d = _display_branches(state.get("branches"), state.get("branch"))
    cat_str  = COMMUNITY_DISPLAY.get(cat, cat) if cat else "Not set"

    lines = [
        f"**Cutoff:** {f'{sc:g}' if sc else 'N/A'} | **Category:** {cat_str} | "
        f"**District:** {dist_d} | **Branch:** {branch_d}",
        "",
        "| # | Code | College | District | Branch | Cutoff | Chance | Official Website |",
        "|--:|:-----|:--------|:---------|:-------|-------:|:-------|:-----------------|",
    ]
    for i, rec in enumerate(records, start_offset + 1):
        co = rec.get("cutoff")
        code = str(rec.get("code") or "N/A")
        info = COLLEGE_INFO.get(code, {}) if code != "N/A" else {}
        url = verified_official_website(info)
        site_cell = (
            f"[Visit Website]({url})"
            if url
            else "Official website not verified"
        )
        lines.append(
            f"| {i} | `{code}` | {_short_name(rec.get('name', '?'))} | "
            f"{rec.get('district', '?')} | {rec.get('branch', '?')} | "
            f"{f'{co:g}' if co is not None else 'N/A'} | {chance_label(sc, co)} | {site_cell} |"
        )
    lines += [
        "",
        "> ⚠️ *Historical TNEA 2025 data. Not an admission guarantee.*",
        "",
        "Type `college 1`, `college 2`, or a college code for full details, or type **`more`** for the next batch.",
    ]
    return "\n".join(lines)


# ================================================================
# FORMAT: GENERAL (no cutoff) RECOMMENDATION TABLE
# ================================================================

def build_general_recommendation_response(
    records: List[Dict],
    state: Dict,
    start_offset: int = 0,
) -> str:
    active_districts = state.get("districts") or (
        [normalize_district(state["district"])] if state.get("district") and normalize_district(state["district"]) else []
    )
    active_branches = state.get("branches") or ([state["branch"]] if state.get("branch") else [])

    if not records:
        if state.get("ownership") or state.get("college_type") or state.get("autonomous") is not None:
            ownership_label = state.get("ownership") or state.get("college_type")
            requested_filters = []
            if ownership_label and not is_any(ownership_label):
                requested_filters.append(f"ownership: {ownership_label}")
            if state.get("autonomous") is not None:
                requested_filters.append(
                    "autonomous colleges" if state["autonomous"] else "non-autonomous colleges"
                )
            limitation = ", ".join(requested_filters) if requested_filters else "college classification"
            base = (
                f"No colleges can be listed with the requested {limitation} filter because "
                "verified ownership/autonomous data is unavailable for all matching colleges "
                "in the current metadata. "
            )
            if active_districts:
                base += f"The district **{', '.join(active_districts)}** and other supported filters are preserved.\n\n"
            base += "**Try:** `any type` or remove the ownership/autonomous filter to continue with verified cutoff and branch/district data."
            return base
        if active_districts:
            d_str = ", ".join(active_districts)
            return (
                f"No colleges found in the TNEA data for **{d_str}**.\n\n"
                "**Try:**\n"
                "- Another district — e.g. `Chennai`, `Coimbatore`, `Salem`\n"
                "- All districts — type `any district`\n"
                "- Provide your cutoff and community for personalised results"
            )
        return _no_results_msg(state)

    dist_display   = ", ".join(active_districts) if active_districts else "Tamil Nadu"
    branch_display = f" · Branch: {_display_branches(active_branches)}" if active_branches else ""
    type_display   = f" · Type: {state['college_type']}" if state.get("college_type") else ""

    lines = [
        f"## 🏛️ Top Colleges — {dist_display}{branch_display}{type_display}",
        "",
        "*General browse list ranked by historical OC closing cutoff mark (TNEA 2025) — not a placement/facility ranking or admission guarantee.*",
        "",
        "| # | Code | College | District | Branch | OC Cutoff | Official Website |",
        "|--:|:-----|:--------|:---------|:-------|----------:|:-----------------|",
    ]
    for i, rec in enumerate(records, start_offset + 1):
        co = rec.get("cutoff")
        code = str(rec.get("code") or "N/A")
        info = COLLEGE_INFO.get(code, {}) if code != "N/A" else {}
        url = verified_official_website(info)
        site_cell = (
            f"[Visit Website]({url})"
            if url
            else "Official website not verified"
        )
        lines.append(
            f"| {i} | `{code}` | {_short_name(rec.get('name', '?'))} | "
            f"{rec.get('district', '?')} | {rec.get('branch', '?')} | "
            f"{f'{co:g}' if co is not None else 'N/A'} | {site_cell} |"
        )
    lines += [
        "",
        "> ⚠️ *Historical TNEA 2025 OC closing cutoffs for general browsing only. Actual admission depends on your community, rank, and seat availability.*",
        "",
        "Type `college 1`, `college 2`, or a college code to view full details (including address & official website).",
        "For personalised chances, tell me your cutoff and community category (e.g. `160 BC CSE Chennai`).",
        "",
        "Type **`more`** for the next batch.",
    ]
    return "\n".join(lines)


def _no_results_msg(state: Dict) -> str:
    sc = state.get("cutoff")
    active_districts = state.get("districts") or ([state["district"]] if state.get("district") and not is_any(state.get("district")) else [])
    active_branches = state.get("branches") or ([state["branch"]] if state.get("branch") and not is_any(state.get("branch")) else [])
    dist_d = ", ".join(active_districts) if active_districts else None
    branch_d = _display_branches(active_branches) if active_branches else None

    lines = ["## 🔍 No Exact Matches Found", "", "**Active filters:**"]
    if sc is not None:
        lines.append(f"- **Cutoff:** {sc:g}")
    if state.get("category"):
        lines.append(f"- **Category:** {state['category']}")
    if dist_d:
        lines.append(f"- **District:** {dist_d}")
    if branch_d:
        lines.append(f"- **Branch:** {branch_d}")
    if not is_any(state.get("ownership")):
        lines.append(f"- **Ownership:** {state['ownership']}")
    elif not is_any(state.get("college_type")):
        lines.append(f"- **College Type:** {state['college_type']}")
    if state.get("autonomous") is not None:
        lines.append(f"- **Autonomous:** {'Yes' if state['autonomous'] else 'No'}")

    lines.append("")

    if state.get("ownership") or state.get("college_type") or state.get("autonomous") is not None:
        if active_branches:
            canonical_names = [
                (BRANCH_MAP.get(branch, {}).get("exact_raw") or [])[0]
                for branch in active_branches
                if BRANCH_MAP.get(branch, {}).get("exact_raw")
            ]
            if canonical_names:
                branch_d = f"{branch_d} ({', '.join(canonical_names)})"
                lines = [
                    f"- **Branch:** {branch_d}" if line.startswith("- **Branch:**") else line
                    for line in lines
                ]
        requested_filters = []
        ownership_label = state.get("ownership") or state.get("college_type")
        if ownership_label and not is_any(ownership_label):
            requested_filters.append(f"ownership: {ownership_label}")
        if state.get("autonomous") is not None:
            requested_filters.append(
                "autonomous status: Yes" if state["autonomous"] else "autonomous status: No"
            )
        lines.append(
            "> ⚠️ **Verified metadata limitation:** "
            + ("I cannot reliably apply " + "; ".join(requested_filters) + " because ")
            + "verified ownership/autonomous information is unavailable for the matching colleges. "
            "Cutoff, branch, district, community, and historical 2025 data are still applied where supported."
        )
        lines.append("")

        # A missing verified classification is not evidence that the requested
        # college type has no matches. Do not relax ownership/autonomous filters
        # implicitly and then show unrelated branches or districts as if they
        # satisfied the original query. Ask the student before broadening it.
        lines.append(
            "I have not substituted colleges with different branches or districts. "
            "To explore results using the supported filters, remove the ownership/autonomous filter "
            "or reply `any type`."
        )
        return "\n".join(lines)

    ow = state.get("ownership") if not is_any(state.get("ownership")) else None

    # Check if requested branch(es) exist in requested district(s) at all
    has_branch_in_dist = True
    if active_districts and active_branches:
        has_branch_in_dist = any(
            any(district_matches(r.get("district"), d) for d in active_districts)
            and any(branch_matches(r.get("branch", ""), b) for b in active_branches)
            for r in ALL_RECORDS
        )
        if not has_branch_in_dist:
            lines.append(f"> ⚠️ **Note:** **{branch_d}** is not offered by any engineering college in **{dist_d}**.\n")

    # Alternative 1: Same branch(es) across all Tamil Nadu
    alt_recs_tn = []
    if active_branches and sc is not None and state.get("category"):
        alt_state_tn = dict(state)
        alt_state_tn["district"] = None
        alt_state_tn["districts"] = []
        alt_state_tn["ownership"] = None
        alt_state_tn["college_type"] = None
        alt_state_tn["limit"] = 5
        alt_recs_tn = filter_and_rank(alt_state_tn, limit=5, with_reach=True)
        if alt_recs_tn:
            lines.append(f"### 💡 Colleges offering **{branch_d}** across Tamil Nadu:")
            lines.append("| College | District | Branch | Cutoff | Chance |")
            lines.append("|:--------|:---------|:-------|-------:|:-------|")
            for r in alt_recs_tn[:4]:
                co = r.get("cutoff")
                co_str = f"{co:g}" if co is not None else "N/A"
                lines.append(f"| {_short_name(r.get('name', ''))} | {r.get('district', '')} | {r.get('branch', '')} | {co_str} | {chance_label(sc, co)} |")
            lines.append("")

    # Alternative 2: Available branches in this district for user's cutoff
    if active_districts and sc is not None and state.get("category") and (not active_branches or not alt_recs_tn or not has_branch_in_dist):
        alt_state_dist = dict(state)
        alt_state_dist["branch"] = None
        alt_state_dist["branches"] = []
        alt_state_dist["ownership"] = None
        alt_state_dist["college_type"] = None
        alt_state_dist["limit"] = 5
        alt_recs_dist = filter_and_rank(alt_state_dist, limit=5, with_reach=True)
        if alt_recs_dist:
            lines.append(f"### 💡 Available branches in **{dist_d}** for your cutoff:")
            lines.append("| College | Branch | Cutoff | Chance |")
            lines.append("|:--------|:-------|-------:|:-------|")
            for r in alt_recs_dist[:4]:
                co = r.get("cutoff")
                co_str = f"{co:g}" if co is not None else "N/A"
                lines.append(f"| {_short_name(r.get('name', ''))} | {r.get('branch', '')} | {co_str} | {chance_label(sc, co)} |")
            lines.append("")

    lines += [
        "**Quick ways to explore options:**",
        f"- Reply with `any district` to see colleges offering **{branch_d}** across Tamil Nadu" if dist_d and branch_d else "",
        f"- Reply with `any branch` to see all available engineering branches in **{dist_d}**" if branch_d and dist_d else "",
        "- Reply with `any type` to include Self-Financing colleges" if ow else "",
        "- Reply with `clear filters` to start fresh with a new search",
    ]
    lines = [l for l in lines if l != ""]
    return "\n".join(lines)


# ================================================================
# FORMAT: COLLEGE DETAIL CARD
# ================================================================

def format_college_detail(records: List[Dict]) -> str:
    """Rich Markdown card for a single college backed by college_info.json + data.txt."""
    if not records:
        return "No records found for this college code."
    code = str(records[0].get("code", ""))
    return CollegeDetailsService.build_profile_markdown(
        code=code,
        cutoff_records=records,
        college_info=COLLEGE_INFO,
        short_name_fn=_short_name,
        community_display=COMMUNITY_DISPLAY,
    )


def format_college_branches(records: List[Dict]) -> str:
    """Markdown list of all branches offered by a specific college."""
    if not records:
        return "No records found for this college."

    name     = records[0].get("name", "Unknown")
    code     = records[0].get("code", "?")
    district = records[0].get("district", "?")
    year     = records[0].get("year", "2025")
    ctype    = _type_from_name(name)

    branches_seen = set()
    branch_rows = []

    for r in sorted(records, key=lambda x: x.get("branch", "")):
        b = r.get("branch")
        if b and b not in branches_seen:
            branches_seen.add(b)
            co = r.get("cutoff")
            co_str = f"{co:g}" if co is not None else "N/A"
            branch_rows.append(f"| {b} | {r.get('community', 'OC')} | {co_str} |")

    lines = [
        f"### 🏫 {_short_name(name)} (Code: `{code}`)",
        f"**District:** {district} | **Type:** {ctype} | **Data Year:** {year}\n",
        f"**Available Branches ({len(branches_seen)} Total):**\n",
        "| Branch | Category | Cutoff |",
        "|:---|:---:|---:|",
    ] + branch_rows + [
        "",
        "> *All cutoffs are TNEA historical closing marks.*"
    ]
    return "\n".join(lines)


# ================================================================
# COLLEGE COMPARISON
# ================================================================

def _parse_comparison_targets_multi(text: str) -> List[str]:
    """Extract 2 or 3 college identifiers from a compare query."""
    cleaned = re.sub(r"[?.!]+$", "", text.strip())
    # Strip leading trigger phrases
    body = re.sub(
        r"(?i)^\s*(?:compare|comparison(?:\s+between|\s+of)?|between|which\s+(?:college\s+)?is\s+better(?:\s+between)?|better\s+between)\s+",
        "",
        cleaned,
    ).strip()
    body = re.sub(r"(?i)\s+which\s+is\s+better$", "", body).strip()
    # Split on commas, "and", "or", "vs", "versus"
    parts = [p.strip() for p in re.split(r"\s*(?:,|\band\b|\bor\b|\bvs\.?\b|\bversus\b)\s*", body, flags=re.IGNORECASE) if p.strip()]
    return parts[:3]


def _parse_comparison_targets(text: str) -> Tuple[Optional[str], Optional[str]]:
    """Extract two identifiers from a compare query (backward-compatible helper)."""
    targets = _parse_comparison_targets_multi(text)
    if len(targets) >= 2:
        return targets[0], targets[1]
    return None, None


def _resolve_college(identifier: str) -> Optional[str]:
    """Resolve an identifier to a college code. Code-first, then fuzzy name."""
    identifier = identifier.strip()
    if not identifier:
        return None
    if re.fullmatch(r"\d{4,6}", identifier):
        if find_by_code(identifier):
            return identifier
    return find_by_name_fuzzy(identifier)


def compare_colleges(text: str, branch_filter: Optional[str] = None) -> str:
    """
    Compare 2 or 3 colleges side-by-side using enriched college_info.json + data.txt.
    Supports: 'compare SVCE and SRM Valliammai', 'compare 1, 2006 and 1315',
    or 'Which is better PSG or CIT?'.
    """
    targets = _parse_comparison_targets_multi(text)
    if len(targets) < 2:
        return (
            "To compare 2 or 3 colleges, use:\n\n"
            "`compare SVCE and SSN`\n\n"
            "or\n\n"
            "`compare 1, 2006, and 1315`"
        )

    codes: List[str] = []
    missing: List[str] = []
    for ident in targets:
        code = _resolve_college(ident)
        if code:
            if code not in codes:
                codes.append(code)
        else:
            missing.append(ident)

    if missing and len(codes) < 2:
        miss_str = ", ".join(f"**`{m}`**" for m in missing)
        return (
            f"I couldn't find {miss_str} in the TNEA data.\n\n"
            "Try using college codes — e.g. `compare 1413 and 2347`"
        )

    return CollegeComparisonService.compare_multiple(
        codes=codes,
        find_by_code_fn=find_by_code,
        college_info=COLLEGE_INFO,
        short_name_fn=_short_name,
        community_display=COMMUNITY_DISPLAY,
        branch_map=BRANCH_MAP,
        branch_filter=branch_filter,
    )


# ================================================================
# WHY THIS COLLEGE — explanation
# ================================================================

def explain_recommendation(state: Dict) -> str:
    """Explain the top college from last_recommendations."""
    recs = state.get("last_recommendations", [])
    if not recs:
        return (
            "I don't have an active recommendation to explain. "
            "Please ask for college suggestions first, then ask me to explain."
        )

    sc   = state.get("cutoff")
    cat  = state.get("category")
    top  = recs[0]

    name     = _short_name(top.get("name", "this college"))
    code     = top.get("code", "?")
    district = top.get("district", "?")
    branch   = top.get("branch", "?")
    co       = top.get("cutoff")
    cat_disp = COMMUNITY_DISPLAY.get(cat, cat) if cat else "your category"

    lines = [f"## 💡 Why was **{name}** recommended?", ""]

    if sc is not None and co is not None:
        diff = sc - co
        lines += [
            f"| Detail | Value |",
            f"|:-------|:------|",
            f"| Your cutoff | {sc:g} |",
            f"| {cat_disp} closing cutoff (2025) | {co:g} |",
            f"| Your margin | {diff:+.1f} marks |",
            f"| Chance label | {chance_label(sc, co)} |",
            "",
        ]
        if diff < 0:
            lines.append(
                f"This is a **Reach** college. Its {cat_disp} closing cutoff ({co:g}) is "
                f"{abs(diff):.1f} marks **above** your score ({sc:g}). "
                f"It appears because it is within the {REACH_BAND}-mark reach band. "
                "Competition and seat availability determine actual chances."
            )
        elif diff < 4:
            lines.append(
                f"This is a **Moderate** match. The closing cutoff ({co:g}) is very close "
                f"to your score ({sc:g}). Historical data suggests a reasonable chance, "
                "but competition in this band is high."
            )
        elif diff < 10:
            lines.append(
                f"This is a **Good** match. Your score ({sc:g}) is {diff:.1f} marks above "
                f"the {cat_disp} closing cutoff ({co:g}). Strong historical chance based on 2025 data."
            )
        else:
            lines.append(
                f"This is a **Safe** option. Your score ({sc:g}) is {diff:.1f} marks above "
                f"the {cat_disp} closing cutoff ({co:g}). Very strong historical chance."
            )
    else:
        co_str = f"{co:g}" if co is not None else "N/A"
        lines += [
            f"Since no personal cutoff was provided yet, **{name}** appeared at the top because it had the "
            f"highest historical **OC closing cutoff ({co_str})** among colleges matching your filters in TNEA 2025.",
            "",
            f"- College Code: `{code}` | District: {district} | Branch: {branch}",
            "Share your **cutoff and community** (e.g. `160 BC`) for personalised Reach / Good / Safe recommendations.",
        ]

    lines += [
        "",
        f"**Other details:**",
        f"- College Code: `{code}`",
        f"- District: {district}",
        f"- Branch: {branch}",
        f"- Type: {_type_from_name(top.get('name', ''))}",
        "",
        "> ⚠️ *Based on historical TNEA 2025 closing cutoffs. "
        "Actual admission depends on counselling round, seat availability, "
        "and competition. Not an admission guarantee.*",
    ]
    return "\n".join(lines)


# ================================================================
# TNEA KNOWLEDGE GUIDES & PCM CALCULATOR
# ================================================================

_CUTOFF_FORMULA_PATTERNS = [
    r"how\s+is\s+(?:the\s+)?(?:tnea\s+)?cutoff\s+calculated",
    r"how\s+to\s+calculate\s+(?:the\s+)?(?:tnea\s+)?cutoff",
    r"\bcutoff\s+formula\b",
    r"\bcalculate\s+(?:my\s+)?(?:tnea\s+)?cutoff\b",
    r"what\s+is\s+(?:the\s+)?(?:tnea\s+)?cutoff\s+formula",
    r"how\s+to\s+calculate\s+cutoff",
    r"how\s+cutoff\s+is\s+calculated",
    # "What is my cutoff?" — answered from saved marks, never sent to the LLM
    r"\b(?:what(?:'s|\s+is)|show|tell\s+me|check)\s+my\s+(?:tnea\s+)?(?:engineering\s+)?cut[\s\-]?off\b",
]

# Patterns that signal "I already HAVE a cutoff" — these must NOT trigger formula guide
_CUTOFF_ALREADY_SET_PATTERNS = [
    r"\bmy\s+(?:tnea\s+)?(?:engineering\s+)?cutoff\s+is\s+\d",      # "my cutoff is 145"
    r"\bi\s+have\s+(?:a\s+)?(?:cutoff\s+of\s+)?\d",                  # "I have 145" / "I have a cutoff of 145"
    r"\bi\s+scored\s+\d",                                             # "I scored 145"
    r"\bi\s+got\s+\d",                                                # "I got 145"
    r"\bwith\s+\d+\s+cutoff\b",                                       # "with 145 cutoff"
    r"\b\d+\s+cutoff\b",                                              # "145 cutoff"
    r"\bcutoff\s+(?:of\s+|=\s*)?\d",                                  # "cutoff 145" / "cutoff of 145"
]


def is_cutoff_formula_query(text: str) -> bool:
    """Return True ONLY when user is genuinely asking HOW to calculate the cutoff.
    Returns False when the user has already stated their cutoff numerically."""
    t = text.lower().strip()
    # If the message already contains a numeric cutoff value, it is NOT a formula query
    if any(re.search(p, t) for p in _CUTOFF_ALREADY_SET_PATTERNS):
        return False
    # If all three PCM marks are given → let the PCM extractor handle it
    if extract_pcm_marks(text) and all(extract_pcm_marks(text).values()):
        return False
    return any(re.search(p, t) for p in _CUTOFF_FORMULA_PATTERNS)

_COUNSELLING_PATTERNS = [
    r"explain\s+(?:the\s+)?(?:tnea\s+)?counselling\s+process",
    r"(?:what\s+is\s+)?(?:the\s+)?(?:tnea\s+)?counselling\s+process",
    r"counselling\s+(?:process|procedure|steps|stages)",
    r"how\s+(?:does\s+)?(?:tnea\s+)?counselling\s+work",
    r"tnea\s+procedure",
]


def is_counselling_process_query(text: str) -> bool:
    t = text.lower().strip()
    return any(re.search(p, t) for p in _COUNSELLING_PATTERNS)



def format_cutoff_calculation_guide() -> str:
    return """\
## 🎯 TNEA Engineering Cutoff Calculation

### Verified Formula (200-mark Scale):
$$\\text{TNEA Cutoff} = \\text{Maths} + \\left(\\frac{\\text{Physics}}{2}\\right) + \\left(\\frac{\\text{Chemistry}}{2}\\right)$$

- **Mathematics:** 100 marks
- **Physics:** 50 marks (Physics ÷ 2)
- **Chemistry:** 50 marks (Chemistry ÷ 2)
- **Total:** 200 marks

### Enter your marks:
Provide your subject marks in this format:
`Maths = 57, Physics = 69, Chemistry = 70`"""


def format_counselling_process_guide() -> str:
    return """\
## 📘 TNEA 2025 Counselling Process

The Tamil Nadu Engineering Admissions (TNEA) single-window counselling is conducted online by DOTE in sequential stages:

### 1. 📝 Online Registration & Application
- Register online at [tneaonline.org](https://www.tneaonline.org).
- Enter academic marks and upload certificates (10th/12th marksheets, community certificate, special reservation forms).

### 2. 🔍 Certificate Verification (TFC)
- Certificates are verified online or at TNEA Facilitation Centres (TFCs).
- Eligible candidates are assigned a random number.

### 3. 📊 Rank List Publication
- Overall Rank and Community Rank are released based on normalized 200-mark cutoffs.
- Tie-breaking order: Mathematics > Physics > Optional Subject > Date of Birth (older preferred) > Random Number.

### 4. 🎯 General Online Counselling (4 Rounds)
Students participate round-wise based on their rank:
1. **Choice Filling (3 Days):** Add and prioritize as many college/branch choices as possible in preferred order.
2. **Tentative Allotment:** System allots the highest preferred choice available for your rank and community.
3. **Seat Confirmation (2 Days):**
   - **Accept & Join:** Confirm allotment and proceed to admission.
   - **Accept & Upward:** Hold current seat while competing for a higher preference choice in sliding.
   - **Decline & Upward:** Relinquish current seat and try for higher choices in next round.
   - **Decline & Quit:** Exit counselling.
4. **Provisional Allotment:** Download final allotment letter.

### 5. 🏫 College Reporting & Admission
- Report to the allotted college with original certificates and pay the tuition fees within the designated deadline.

---
👉 *Tell me your **cutoff and category** (e.g. `160 BC CSE Chennai`) to see colleges you can target in counselling!*"""


def offline_tnea_faq_response(text: str) -> Optional[str]:
    """Answer basic, stable TNEA questions locally without requiring OpenRouter."""
    normalized = re.sub(r"[^a-z0-9 ]", "", text.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()

    if normalized in {
        "what is tnea",
        "what does tnea stand for",
        "what is the full form of tnea",
        "tnea full form",
    }:
        return (
            "**TNEA** stands for **Tamil Nadu Engineering Admissions**. It is the "
            "admission and counselling process for participating undergraduate "
            "engineering courses in Tamil Nadu. Check the official TNEA website "
            "for the current year's eligibility, schedule, and rules."
        )

    if normalized in {
        "how is cutoff calculated",
        "how is the cutoff calculated",
        "how is tnea cutoff calculated",
        "how is the tnea cutoff calculated",
        "how to calculate cutoff",
        "how to calculate the tnea cutoff",
        "what is the cutoff formula",
        "what is the tnea cutoff formula",
    }:
        return format_cutoff_calculation_guide()

    if normalized in {"what is counselling", "what is counseling", "what is tnea counselling"}:
        return (
            "TNEA counselling is the process through which eligible applicants "
            "submit and prioritize college-and-branch choices and receive an "
            "allotment under the current year's rank, reservation, vacancy, and "
            "counselling rules. The official TNEA notice defines the current "
            "schedule and required confirmation steps."
        )

    if normalized in {"what is choice filling", "what is choice filling in tnea"}:
        return (
            "Choice filling is where you enter and order the college-and-branch "
            "options you would accept. Put your genuine preferences in order; "
            "allotment depends on your rank, applicable reservation, available "
            "seats, and the current year's counselling rules."
        )

    if normalized in {"what is seat allotment", "what is seat allotment in tnea"}:
        return (
            "Seat allotment is the result assigning an available college-and-branch "
            "choice under the current counselling rules, considering factors such "
            "as rank, applicable reservation, seat availability, and your ordered "
            "choices. Follow the official notice for confirmation and reporting "
            "requirements."
        )

    return None


_GREETINGS = {
    "hi", "hello", "hey", "hai", "hii", "helo", "hiya",
    "good morning", "good afternoon", "good evening", "vanakkam", "sup", "yo",
}

_IDENTITY_PHRASES = [
    "who are you", "who r you", "who r u", "what are you",
    "who is this", "tell me about yourself", "what can you do", "what do you do",
    "what is this chatbot", "what is this bot", "how can you help",
]

_KNOWLEDGE_PHRASES = [
    "what is tnea", "what does tnea", "how does tnea", "tnea full form",
    "how is cutoff calculated", "how is tnea cutoff calculated", "how to calculate cutoff", "cutoff formula",
    "what is counselling", "what is choice filling", "what is seat allotment",
    "what is sliding", "what is upward movement", "what is supplementary",
    "what is government college", "what is autonomous college",
    "what is self financing", "what is college code", "what is branch",
    "what is community", "what is category", "tnea process", "tnea procedure",
    "how does admission work", "what documents", "tnea registration",
    "what is oc", "what is bc", "what is bcm", "what is mbc", "what is sc", "what is st",
    "what is cse", "what is ece", "what is eee", "what is mechanical", "what is civil",
    "what is ai and data science", "what is ai and machine learning",
    "cse or ece", "which engineering branch", "how do i choose a college",
    "what is engineering", "is cse difficult", "jobs after cse", "jobs after ece",
]

_REC_PATTERNS = [
    r"\btop\b", r"\brecommend", r"\bsuggest",
    r"\bbest\b",
    r"\bshow\s+(?:me\s+|my\s+)?(?:colleges?|options?)\b",
    r"\bgive\s+(?:me\s+|my\s+)?(?:colleges?|options?)\b",
    r"\bfind\s+(?:me\s+|my\s+)?(?:colleges?|options?)\b",
    r"\blist\s+(?:of\s+)?(?:colleges?|options?)\b",
    r"\bwhich\s+(?:are\s+the\s+)?colleges?\b",      # UPDATED
    r"\bwhat\s+(?:are\s+the\s+)?colleges?\b",       # UPDATED
    r"\bcollege\s+list\b",
    r"\bmy\s+options?\b",
    r"\bcollege\s+options?\b",
    r"\beligible\s+colleges?\b",
    r"\bavailable\s+colleges?\b",
    r"\bcolleges?\s+in\b", r"\bcolleges?\s+for\b", r"\bcolleges?\s+with\b",
    r"\bwhere\s+can\s+i\s+(?:get|join|apply)\b",
    r"\bcolleges?\s+(?:i\s+|we\s+)?can\s+(?:get|join)\b", # ADDED
]
_COMPARE_PATTERNS = [
    r"\bcompare\b", r"\bcomparison\b", r"\bversus\b",
    r"\bdifference\s+between\b",
]

_EXPLAIN_PATTERNS = [
    r"\bwhy\s+(?:did\s+you|this)\s+(?:recommend|suggest|college)\b",
    r"\bexplain\s+(?:the\s+)?recommendation\b",
    r"\bwhy\s+(?:was|is)\s+(?:this|that)\s+college\b",
    r"\bwhy\s+this\s+college\b",
    r"\bwhy\s+these\s+colleges\b",
    r"\btell\s+me\s+(?:more\s+)?about\s+(?:this|the)\s+recommendation\b",
]

# Branch pairs in "X vs Y" comparisons — treated as general questions, not college compare
_BRANCH_VS_PATTERN = re.compile(
    r"\b(cse|ece|eee|mech|mechanical|civil|it|aiml|aids|aero|auto|bio)\s+vs\s+"
    r"(cse|ece|eee|mech|mechanical|civil|it|aiml|aids|aero|auto|bio)\b",
    re.IGNORECASE,
)


def is_general_question(text: str) -> bool:
    """True if text is a general TNEA knowledge / educational / career question."""
    text_l = text.lower().strip()

    if _is_explicit_branch_search(text) or _is_branch_only_followup(text):
        return False

    # Cutoff mark or community entry is NOT a general question
    if extract_cutoff(text) is not None or extract_category(text) is not None:
        return False

    question_starters = [
        "what is", "what does", "what do", "what are", "what stand", "what means",
        "how is", "how does", "how to", "how do", "how can", "how many",
        "which is", "which branch", "is it", "is cse", "is ece",
        "is autonomous", "is government",
        "jobs after", "career after", "salary after", "future of",
        "difference between", "explain", "tell me about",
        "what happens", "what should", "why", "where", "when",
    ]
    general_topics = [
        "tnea", "counselling", "choice filling", "seat allotment", "upward movement",
        "sliding", "community", "category", "open category", "backward class",
        "scheduled caste", "autonomous", "government college", "self financing",
        "anna university", "computer science", "mechanical engineering",
        "civil engineering", "electrical and electronics",
        "electronics and communication", "artificial intelligence",
        "data science", "machine learning", "engineering", "placements",
        "salary", "jobs",
    ]

    has_rec     = any(re.search(p, text_l) for p in _REC_PATTERNS)
    has_starter = any(qs in text_l for qs in question_starters) or text_l.endswith("?")
    has_topic   = any(gt in text_l for gt in general_topics)

    return has_starter or (has_topic and not has_rec)


_ORDINAL_COLLEGE_MAP = {
    "first": 1, "1st": 1,
    "second": 2, "2nd": 2,
    "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4,
    "fifth": 5, "5th": 5,
    "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7,
    "eighth": 8, "8th": 8,
    "ninth": 9, "9th": 9,
    "tenth": 10, "10th": 10,
}


def _extract_displayed_college_index(text: str) -> Optional[int]:
    """Extract a 1-based list selection such as 'college 2', 'college #5', or 'second college'."""
    t = (text or "").lower().strip()
    if not t or re.search(r"\b(?:compare|vs\.?|versus|cutoff|code)\b", t):
        return None
    m = re.search(
        r"\b(?:college|option|result)\s*(?:number|no\.?)?\s*#?\s*([1-9]\d?)\b"
        r"|(?:^|\s)#([1-9]\d?)\b",
        t,
    )
    if m:
        num = m.group(1) or m.group(2)
        return int(num)
    m_ord = re.search(
        r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|seventh|7th|eighth|8th|ninth|9th|tenth|10th)"
        r"\s+(?:college|option|result)\b",
        t,
    )
    if m_ord:
        return _ORDINAL_COLLEGE_MAP[m_ord.group(1)]
    return None


def detect_intent(text: str) -> str:
    """Deterministic intent router. Returns a single intent string."""
    text_l = text.lower().strip()

    if text_l in {"reset", "restart", "reset chat", "start again", "start over", "new chat"}:
        return "reset"

    if any(p in text_l for p in [
        "clear filter", "remove filter", "clear all filter",
        "remove all filter", "reset filter", "reset filters", "clear preferences",
    ]):
        return "clear_filters"

    if re.search(r"\b(?:start\s+counselling|start\s+counseling|guided\s+mode|guide\s+me)\b", text_l):
        return "start_counselling"

    if re.search(
        r"\b(?:i\s+don'?t\s+know(?:\s+my\s+cutoff|\s+how\s+to\s+calculate(?:\s+it)?)?|"
        r"dont\s+know(?:\s+my\s+cutoff)?|"
        r"help\s+me\s+calculate|"
        r"i\s+need\s+help\s+understanding(?:\s+the\s+calculation)?|"
        r"enter\s+marks\s+manually)\b",
        text_l,
    ):
        return "cutoff_help"

    if re.search(r"\bi\s+already\s+know\s+my\s+cutoff\b", text_l):
        return "know_cutoff"

    if re.search(r"\b(?:show|list)\s+all\s+districts?\b", text_l):
        return "show_all_districts"

    if re.search(r"\bexplain\s+this(?:\s+parameter)?\b", text_l):
        return "explain_parameter"

    if re.fullmatch(r"skip(?:\s+this(?:\s+question)?)?", text_l):
        return "skip_question"

    if re.fullmatch(r"confirm(?:\s+and\s+find\s+colleges)?", text_l):
        return "confirm_profile"

    if re.fullmatch(r"edit\s+preferences", text_l):
        return "edit_preferences"

    if any(re.search(p, text_l) for p in _EXPLAIN_PATTERNS):
        return "explain"

    # "compare" intent — but NOT for "CSE vs ECE" style branch comparisons
    has_compare = any(re.search(p, text_l) for p in _COMPARE_PATTERNS)
    has_vs      = re.search(r"\bvs\b", text_l)
    has_which_better = bool(re.search(r"\b(?:which\s+(?:college\s+)?is\s+better|better\s+between)\b", text_l))
    if has_compare or has_vs or (has_which_better and not _is_branch_comparison_question(text) and not extract_branches(text)):
        if not _BRANCH_VS_PATTERN.search(text_l):
            return "compare"

    if re.fullmatch(
        r"(?:show\s+|give\s+me\s+|view\s+|get\s+)?(?:more|next)"
        r"(?:\s+(?:colleges?|options?|results?|list|batch|page))?",
        text_l,
    ):
        return "more_results"

    if text_l in _GREETINGS:
        return "greeting"

    if text_l == "help" or any(p in text_l for p in _IDENTITY_PHRASES):
        return "identity"

    if _is_branch_comparison_question(text):
        return "general"

    if _is_explicit_branch_search(text):
        return "recommendation"
    if _is_branch_only_followup(text):
        return "recommendation"

    target_col = extract_target_college_query(text)
    col_code   = extract_college_code(text)
    if target_col or col_code:
        if re.search(r"\b(branches?|courses?|departments?)\b", text_l):
            return "college_branch_search"
        if re.search(r"\b(code|number|details?|info|information|where|located|district)\b", text_l):
            return "college_details"
        if extract_cutoff(text) is not None or is_college_eligibility_query(text_l):
            return "college_eligibility"
        return "college_details"

    if is_college_eligibility_query(text_l):
        return "college_eligibility"

    if (extract_district(text_l) or extract_branch(text_l)) and (extract_cutoff(text_l) is not None or any(k in text_l for k in ["can i get", "eligible", "eligibility", "chance", "chances", "available", "options"])):
        return "branch_eligibility_search"

    if re.search(r"college\s+code\s+\d{3,6}", text_l):
        return "college_lookup"
    if _extract_displayed_college_index(text) is not None:
        return "select_recommendation"
    if re.search(r"college\s+\d{3,6}", text_l):
        return "college_lookup"
    if re.search(r"\bcode\s*[:#]?\s*\d{3,6}\b", text_l):
        return "college_lookup"

    if any(re.search(p, text_l) for p in _REC_PATTERNS):
        return "recommendation"

    if any(p in text_l for p in _KNOWLEDGE_PHRASES):
        return "knowledge"

    return "general"


# ================================================================
# GUIDED FLOW (NLP REFACTOR)
# ================================================================

_CAT_PROMPT = "To give you accurate results, what is your **community category** (OC, BC, BCM, MBC, SC, SCA, ST)?"

# Overwrite the old table prompts so they don't render if called elsewhere
_DIST_PROMPT = ""
_BRANCH_PROMPT = ""
_TYPE_PROMPT = ""

def _advance_flow(state: Dict, newly_set: List[str]) -> Optional[str]:
    """
    NLP-friendly flow: We ONLY interrupt to ask for Category if Cutoff is provided.
    We completely skip asking for District, Branch, or Type. If the user didn't 
    provide them, we just assume 'Any' and show results immediately.
    """
    cutoff = state.get("cutoff")
    cat = state.get("category")

    # If we have cutoff but no category, we MUST ask for category.
    if cutoff is not None and not cat:
        # Acknowledge whatever they already told us to sound natural
        prefs = []
        if state.get("branch") and state.get("branch") != "Any":
            prefs.append(f"**{state.get('branch')}**")
        if state.get("district") and state.get("district") != "Any":
            prefs.append(f"in **{state.get('district')}**")
            
        pref_text = f" for {' '.join(prefs)}" if prefs else ""
        
        return f"Got it, your cutoff is **{cutoff:g}**{pref_text}. \n\n{_CAT_PROMPT}"

    # If both Cutoff and Category are present, return None to instantly show recommendations.
    return None


# ================================================================
# OPENROUTER SYSTEM PROMPT + CALL
# ================================================================

_SYSTEM_PROMPT = """\
You are a TNEA Engineering College Counselling Assistant for Tamil Nadu, India.

RESPONSIBILITIES:
- Answer general questions clearly (TNEA, cutoff calculation, counselling process,
  choice filling, seat allotment, community categories, engineering branches,
  career guidance, college choice advice, etc.)
- Maintain conversation history for natural follow-up questions.
- If off-topic, answer briefly and add: "I'm mainly designed for TNEA guidance."
- For official TNEA dates, fees, or seat matrix, remind users to check tneaonline.org.
- Explain college information ONLY from the structured data supplied by Python.

IMPORTANT TNEA CUTOFF RULES:
- For TNEA engineering cutoff calculations, NEVER use:
  (Maths + Physics + Chemistry) / 3
  Never average the three marks.
  Never invent a different cutoff formula.
- Use only the verified backend calculation:
  TNEA Cutoff = Maths + (Physics / 2) + (Chemistry / 2)
  The result is on a 200-mark scale (Mathematics = 100, Physics = 50, Chemistry = 50, Total = 200 marks).
- The Python backend is the source of truth.
- The LLM must NOT independently calculate or modify the cutoff.
- Never override a cutoff supplied by the Python application.
- When Python supplies a verified cutoff, use that exact value.
- The LLM must only explain the cutoff value supplied by Python.

STRICT DATA RULES:
1. NEVER invent college names, codes, cutoffs, fees, placements, seats, or rankings.
2. NEVER guarantee admission.
3. Use ONLY the supplied college data for college-specific answers.
4. If data is missing, say: "I don't have that information in my TNEA data."
5. Do not say "As an AI language model..."
6. Do not fabricate data to fill gaps.
7. Chance labels: Safe | Good | Moderate | Reach (historical estimate only).

LANGUAGE: Simple English. Tamil-English mix acceptable if student uses it.
TONE: Helpful, direct, honest, realistic, student-friendly."""


def ask_openrouter(
    user_message: str,
    state: Dict,
    context: str,
    chat_history: List[Dict],
) -> str:
    if client is None:
        return (
            "⚠️ OpenRouter API key is not configured. "
            "Add `OPENROUTER_API_KEY=...` to your `.env` file."
        )
    safe_user_message = str(user_message or "")[:MAX_USER_QUERY_CHARS]
    if len(str(user_message or "")) > MAX_USER_QUERY_CHARS:
        safe_user_message = safe_user_message.rstrip() + "\n[Input truncated]"

    state_block = (
        "\n\nCURRENT STUDENT STATE\n"
        "=====================\n"
        f"Cutoff:        {'Not shared' if state.get('_cutoff_from_marksheet') else (state.get('cutoff') or 'Not set')}\n"
        f"Category:      {state.get('category') or 'Not set'}\n"
        f"District:      {state.get('district') or 'Any'}\n"
        f"Branch:        {state.get('branch') or 'Any'}\n"
        f"College Type:  {state.get('college_type') or 'Any'}\n"
        "\nSUPPLIED DATA (Python-filtered; NOT the full dataset)\n"
        "======================================================\n"
        f"{context}"
    )

    messages = [{"role": "system", "content": _SYSTEM_PROMPT + state_block}]
    private_filtered_history = [message for message in chat_history if not message.get("local_private")]
    messages.extend(private_filtered_history[-MAX_HISTORY:])
    messages.append({"role": "user", "content": safe_user_message})

    try:
        resp = client.chat.completions.create(
            model=OPENROUTER_MODEL,
            messages=messages,
            temperature=0.3,
            max_tokens=1500,
            timeout=OPENROUTER_TIMEOUT,
        )
        choices = getattr(resp, "choices", None)
        if not choices:
            return "Sorry, I received an empty response from the AI service. Please try again."
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None) if message else None
        return content if content else "Sorry, I couldn't generate a response. Please try again."

    except Exception as exc:
        # Log only type and safe status; provider exceptions may contain sensitive request details.
        from saathi_logging import log_event

        log_event(
            "openrouter_call",
            status="error",
            error_code=type(exc).__name__,
            provider="openrouter",
        )
        err = str(exc).lower()
        if any(kw in err for kw in ("api key", "authentication", "401", "403")):
            return "⚠️ API key error. Please check your `OPENROUTER_API_KEY` in `.env`."
        if any(kw in err for kw in ("rate limit", "429", "too many")):
            return "⚠️ Rate limit reached. Please wait a moment and try again."
        if any(kw in err for kw in ("timeout", "connection", "network")):
            return (
                "⚠️ Connection to AI service timed out. "
                "Your college data is still available — try a structured search:\n\n"
                "`160 BC CSE Chennai`"
            )
        return (
            "⚠️ I'm temporarily unable to contact the AI service. "
            "Your college data is still available for structured searches.\n\n"
            "Example: `160 BC CSE Chennai`"
        )


# ================================================================
# COUNSELLING PROGRESS, PROFILE VALIDATION & MARKSHEET PARSING
# ================================================================

def compute_counselling_progress(state: Dict) -> Dict:
    """
    Compute completed vs pending counselling parameters (counts real parameters,
    never chat message count).
    """
    cutoff_ok = (
        (state.get("cutoff") is not None and 0 <= float(state["cutoff"]) <= 200)
        or state.get("cutoff_status") in {"preliminary_calculated", "official_cutoff_provided", "skipped"}
    )
    cat_ok = bool(state.get("category") and state["category"] in CANONICAL_COMMUNITIES)
    dist_ok = state.get("district") is not None or bool(state.get("districts")) or state.get("_district_set")
    branch_ok = state.get("branch") is not None or bool(state.get("branches")) or state.get("_branch_set")
    type_ok = (
        state.get("ownership") is not None
        or state.get("autonomous") is not None
        or state.get("_college_type_set")
    )
    prio_ok = bool(state.get("priorities")) or bool(state.get("_priorities_set"))

    params = [
        ("Cutoff", cutoff_ok, True),
        ("Community", cat_ok, True),
        ("District", bool(dist_ok), False),
        ("Branch", bool(branch_ok), False),
        ("College Type", bool(type_ok), False),
        ("Priorities", bool(prio_ok), False),
    ]
    completed = [name for name, ok, _ in params if ok]
    pending = [name for name, ok, _ in params if not ok]
    required_done = sum(1 for _, ok, req in params if req and ok)
    return {
        "completed": completed,
        "pending": pending,
        "completed_count": len(completed),
        "total_count": len(params),
        "required_completed": required_done,
        "required_total": 2,
        "percent": int(round(100 * len(completed) / len(params))),
    }


def validate_counselling_profile(state: Dict) -> Tuple[bool, List[str]]:
    """Validate all 6 counselling parameters before generating recommendations."""
    errors: List[str] = []
    co = state.get("cutoff")
    if co is not None:
        if not (0 <= float(co) <= 200):
            errors.append("Cutoff must be a valid number between 0 and 200.")
    elif state.get("cutoff_status") not in {"preliminary_calculated", "skipped"}:
        errors.append("Cutoff must be a valid number between 0 and 200 (or calculate a preliminary score / skip).")
    cat = state.get("category")
    if not cat or cat not in CANONICAL_COMMUNITIES:
        errors.append("Community category must be one of OC, BC, BCM, MBC, SC, SCA, ST.")
    for d in (state.get("districts") or []):
        if not is_any(d) and normalize_district(d) is None:
            errors.append(f"Unsupported district: {d}")
    for b in (state.get("branches") or []):
        if not is_any(b) and b not in BRANCH_MAP and not _branch_has_data(b):
            errors.append(f"Unsupported branch: {b}")
    return len(errors) == 0, errors


def format_confirmation_summary(state: Dict) -> str:
    """Stage 5 Confirmation Summary before generating guided recommendations."""
    co = state.get("official_normalized_cutoff") if state.get("official_normalized_cutoff") is not None else state.get("cutoff")
    prelim = state.get("preliminary_unnormalized_score")
    if co is not None:
        co_str = f"{co:g}/200"
        if state.get("official_normalized_cutoff") is not None:
            co_str += " *(official normalized cutoff)*"
        elif state.get("_provisional_cutoff"):
            co_str += " *(provisional — pending board topper normalization)*"
    elif prelim is not None:
        co_str = f"Preliminary unnormalized score: {format_score_display(prelim)}/200 *(not an official normalized cutoff)*"
    elif state.get("cutoff_status") == "skipped":
        co_str = "Skipped *(no official cutoff provided)*"
    else:
        co_str = "Not set"
    cat = state.get("category")
    cat_str = "MBC/DNC" if cat == "MBC" else (cat or "Not set")
    dists = state.get("districts") or ([state["district"]] if state.get("district") else [])
    dist_str = ", ".join(dists) if dists else "Any"
    if state.get("nearby_districts") and dist_str != "Any":
        dist_str += " (+ nearby districts)"
    branches = state.get("branches") or ([state["branch"]] if state.get("branch") else [])
    branch_str = _display_branches(branches) if branches else "Any"
    ow = state.get("ownership") or "Any"
    auto = "Autonomous" if state.get("autonomous") is True else ("Non-Autonomous" if state.get("autonomous") is False else "Any")
    if ow != "Any" and auto != "Any":
        ctype_str = f"{ow}, {auto}"
    elif ow != "Any":
        ctype_str = ow
    elif auto != "Any":
        ctype_str = auto
    else:
        ctype_str = "Any"
    prios = state.get("priorities") or []
    prio_str = ", ".join(prios) if prios else "No specific preference"

    return (
        "### 📋 Your Counselling Profile\n\n"
        f"- **Cutoff:** {co_str}\n"
        f"- **Community:** {cat_str}\n"
        f"- **District:** {dist_str}\n"
        f"- **Branch:** {branch_str}\n"
        f"- **College Type:** {ctype_str}\n"
        f"- **Priorities:** {prio_str}\n\n"
        "**Are these preferences correct?**\n"
        "- Reply **`Confirm and Find Colleges`** to view recommendations\n"
        "- Reply **`Edit Preferences`** (or e.g. `change district to Madurai`)\n"
        "- Reply **`Start Again`** to restart"
    )


def parse_marksheet_text(raw_text: str) -> Dict[str, Optional[float]]:
    """
    Extract Class 12 Maths, Physics, Chemistry marks (and board if mentioned)
    from uploaded plain-text or CSV marksheet content.
    """
    pcm = extract_pcm_marks(raw_text)
    if pcm["maths"] is None or pcm["physics"] is None or pcm["chemistry"] is None:
        # Try line-by-line "Subject,Mark" or "Subject: Mark"
        for line in raw_text.splitlines():
            l_low = line.lower()
            nums = re.findall(r"\b(\d{1,3}(?:\.\d+)?)\b", l_low)
            if not nums:
                continue
            val = float(nums[-1])
            if 0 <= val <= 100:
                if pcm["maths"] is None and ("math" in l_low or "mat" in l_low):
                    pcm["maths"] = val
                elif pcm["physics"] is None and ("phys" in l_low or "phy" in l_low):
                    pcm["physics"] = val
                elif pcm["chemistry"] is None and ("chem" in l_low or "che" in l_low):
                    pcm["chemistry"] = val
    return pcm


def explain_parameter_guide(field: Optional[str]) -> str:
    """Explain the currently asked counselling parameter clearly."""
    guides = {
        "cutoff": "Your **TNEA Cutoff** is out of 200: `Mathematics + (Physics / 2) + (Chemistry / 2)`. Only PCM marks (out of 100 each) are used.",
        "board": "Your **Qualifying Examination Board** determines whether TN State Board direct scoring, inter-board topper normalization (CBSE/ICSE/Other), or Vocational stream rules apply.",
        "category": "**Community Category** (`OC`, `BC`, `BCM`, `MBC/DNC`, `SC`, `SCA`, `ST`) determines which historical TNEA closing cutoff column applies to you.",
        "district": "**Preferred District** narrows colleges to one or more of Tamil Nadu's 38 districts, nearby adjacent districts, or `Any District`.",
        "branch": "**Preferred Branch** selects your engineering major (e.g., `CSE`, `ECE`, `MECH`, `AI & DS`, `Petroleum Engineering`, or `Any Branch`).",
        "college_type": "**College Type** has two separate dimensions: **Ownership** (`Government`, `Government Aided`, `Private`) and **Autonomous Status** (`Autonomous`, `Non-Autonomous`).",
        "priorities": "**Student Priorities** record what matters most to you (Placements, Fees, Hostel, etc.) so verified highlights can be surfaced without fabricating missing data.",
    }
    if field in guides:
        return guides[field]
    return (
        "TNEA counselling uses 6 parameters: **Cutoff (0–200)**, **Community** (`OC/BC/BCM/MBC/SC/SCA/ST`), "
        "**District**, **Branch**, **College Type** (Ownership + Autonomous separately), and **Priorities**."
    )


def _next_guided_prompt(state: Dict) -> Tuple[str, str]:
    """Return (field_key, prompt_markdown) for the next unanswered guided step."""
    cutoff_addressed = (
        state.get("cutoff") is not None
        or state.get("official_normalized_cutoff") is not None
        or state.get("cutoff_status") in {"preliminary_calculated", "official_cutoff_provided", "skipped"}
    )
    if not cutoff_addressed:
        return "cutoff", "What is your **TNEA cutoff mark** (0–200), or say **`I don't know my cutoff`** to calculate it from your Class 12 marks?"
    if not state.get("category"):
        return "category", "What is your **community category** (`OC`, `BC`, `BCM`, `MBC/DNC`, `SC`, `SCA`, `ST`)?"
    if not state.get("_district_set") and not state.get("districts") and not state.get("district"):
        return "district", "Which **district** do you prefer (e.g., `Chennai`, `Coimbatore`, `Any district`, or type **`Show all districts`**)?"
    if not state.get("_branch_set") and not state.get("branches") and not state.get("branch"):
        return "branch", "Which **engineering branch** do you prefer (e.g., `CSE`, `ECE`, `Mechanical`, or `Any branch`, or `Skip`)?"
    if not state.get("_college_type_set") and state.get("ownership") is None and state.get("autonomous") is None:
        return "college_type", "Any preference for **College Type** (`Government`, `Government Aided`, `Private`, `Autonomous`, `Non-Autonomous`, or `Any` / `Skip`)?"
    if not state.get("_priorities_set") and not state.get("priorities"):
        return "priorities", (
            "Select any **priorities** (e.g., `Placement opportunities, Hostel facilities, Affordable fees`, or `No specific preference` / `Skip`):"
        )
    return "confirm", format_confirmation_summary(state)


# ================================================================
# UNSUPPORTED INFORMATION QUERY GUARDS
# ================================================================

_UNSUPPORTED_INFO_PATTERNS: List[Tuple[str, str, str]] = [
    (
        "fees",
        "tuition fees / fee structure",
        r"\b(?:fees?|tuition|fee\s+structure|cost|affordable|cheap|cheapest|low\s+cost|scholarship)\b",
    ),
    (
        "hostel",
        "hostel / accommodation facilities",
        r"\b(?:hostels?|boarding|dormitory|dorm|mess\s+facilit(?:y|ies)|accommodation)\b",
    ),
    (
        "placements",
        "placement statistics / salary packages",
        r"\b(?:placements?|placed|packages?|salary|salaries|ctc|lpa|recruiters?|highest\s+package|average\s+package|campus\s+recruitment)\b",
    ),
    (
        "seats",
        "seat availability / intake / vacancy counts",
        r"\b(?:seat\s+(?:availability|matrix|count|vacanc(?:y|ies))|vacant\s+seats?|how\s+many\s+seats?|total\s+seats?|intake)\b",
    ),
    (
        "special_quota",
        "special reservation quotas (7.5% govt-school, sports, ex-servicemen, PwD, etc.)",
        r"(?:7\.5\s*%|7\.5\s+percent|government\s+school\s+quota|govt\s+school\s+quota|\b(?:sports|ex[\s-]?servicem[ae]n|pwd|differently\s+abled|nri|management|first\s+graduate|vocational)\s+quota\b|\b7\.5\s+quota\b)",
    ),
    (
        "schedule",
        "official TNEA counselling dates / schedule",
        r"\b(?:counselling\s+(?:dates?|schedule|calendar|timings?)|counseling\s+(?:dates?|schedule|calendar|timings?)|tnea\s+(?:\d{4}\s+)?(?:dates?|schedule|calendar)|(?:start|end|last|closing)\s+dates?|when\s+(?:does|will|is)\s+(?:tnea|counselling|counseling|registration|choice\s+filling|allotment)[\w\s]{0,25}?\b(?:start(?:ing)?|begin(?:ning)?|open(?:ing)?|close|end(?:ing)?))\b",
    ),
]


def detect_unsupported_info_topics(text: str) -> List[Tuple[str, str]]:
    """Return list of (topic_key, human_label) for data categories absent from data.txt."""
    text_l = text.lower()
    hits: List[Tuple[str, str]] = []
    for key, label, pattern in _UNSUPPORTED_INFO_PATTERNS:
        if re.search(pattern, text_l, re.IGNORECASE):
            hits.append((key, label))
    return hits


def _is_combined_supported_search_with_unsupported_topic(text: str, topics: List[Tuple[str, str]]) -> bool:
    """
    True only when the user asks for a valid cutoff/branch/district college search AND
    appends an extra criterion like 'with hostel facilities' (not ranking by placements/fees
    and not asking a pure single-college fee/seat/quota/schedule question).
    """
    topic_keys = {k for k, _ in topics}
    if topic_keys & {"schedule", "seats", "special_quota"}:
        return False
    # Queries asking to rank/select by placements or fees (e.g. "best placements", "low fees")
    if re.search(
        r"\b(?:best|top|good|high|highest|better)\s+placements?\b"
        r"|\b(?:low|lowest|less|cheap|cheapest|affordable)\s+fees?\b"
        r"|\b(?:what|how\s+much)\s+(?:is|are)\s+(?:the\s+)?(?:tuition\s+)?fees?\b",
        text,
        re.IGNORECASE,
    ):
        return False
    # Pure single-college attribute question without a list/search request
    if extract_target_college_query(text) or extract_college_code(text):
        return False
    has_search_verb = bool(re.search(r"\b(?:show|list|find|search|recommend|suggest|give)\b", text, re.IGNORECASE))
    has_supported_filter = bool(extract_branches(text) or extract_districts(text) or extract_cutoff(text) is not None)
    return has_search_verb and has_supported_filter


def format_unsupported_info_response(topics: List[Tuple[str, str]], combined_mode: bool = False) -> str:
    """Honest deterministic notice explaining which requested data is unavailable."""
    labels = ", ".join(f"**{label}**" for _, label in topics)
    if combined_mode:
        return (
            f"> ⚠️ **Unverified Criteria Notice:** The TNEA 2025 dataset only contains historical closing cutoff marks "
            f"and does **not** include verified data for {labels}. "
            f"That criterion was **not** verified or used to filter/rank the cutoff-based options below — please check "
            f"the official college website or [tneaonline.org](https://www.tneaonline.org)."
        )
    return (
        f"I don't have verified data for {labels} in my TNEA 2025 dataset.\n\n"
        "The dataset only contains **TNEA 2025 closing cutoff marks** by college, branch, district, and community "
        "(OC, BC, BCM, MBC, SC, SCA, ST) — it does **not** contain fees, hostel availability, placement statistics, "
        "seat counts, special reservation quotas, or official counselling dates.\n\n"
        "👉 Please verify these details directly on [tneaonline.org](https://www.tneaonline.org) or the official college website.\n"
        "*If you'd like cutoff-based college options instead, share your cutoff, community, branch, or district (e.g. `160 BC CSE Chennai`).*"
    )


# ================================================================
# MAIN MESSAGE ROUTER
# ================================================================

def process_message(
    user_message: str,
    state: Dict,
    chat_history: List[Dict],
) -> Tuple[str, List[Dict]]:
    """
    Route user message → (response_text, updated_chat_history).

    Python  → state extraction, filtering, ranking, tiers, comparison, explanation
    OpenRouter → TNEA knowledge, conversational explanations
    """

    def done(text: str) -> Tuple[str, List[Dict]]:
        active_list = []
        if state.get("district"): active_list.append("district")
        if state.get("branch"): active_list.append("branch")
        if state.get("cutoff") is not None: active_list.append("cutoff")
        if state.get("category"): active_list.append("category")
        if state.get("ownership"): active_list.append("ownership")
        if state.get("autonomous") is not None: active_list.append("autonomous")

        branch_list = state.get("branches") or ([state["branch"]] if state.get("branch") else [])
        if len(branch_list) > 1:
            branch_disp = _display_branches(branch_list)
        elif branch_list:
            b0 = branch_list[0]
            branch_disp = BRANCH_MAP.get(b0, {}).get("user", [b0])[0].title()
        else:
            branch_disp = None

        dist_list = state.get("districts") or ([state["district"]] if state.get("district") else [])
        dist_disp = ", ".join(dist_list) if dist_list else None

        recs = state.get("last_recommendations") or []

        state["_debug_info"] = {
            "User question": user_message,
            "Intent": intent,
            "College": state.get("selected_college"),
            "District": dist_disp,
            "Branch": branch_disp,
            "Cutoff": state.get("cutoff"),
            "Category": state.get("category"),
            "Active filters": " + ".join(active_list) if active_list else "None",
            "Result count": len(recs),
        }
        request_id = str(uuid.uuid4())
        evidence = state.pop("_last_rag_evidence", None)
        assistant_message = {"id": f"{request_id}:assistant", "role": "assistant", "content": text}
        if evidence:
            assistant_message["rag_evidence"] = evidence
        return text, chat_history + [
            {"id": f"{request_id}:user", "role": "user", "content": user_message},
            assistant_message,
        ]

    def _answer_via_rag() -> Tuple[str, List[Dict]]:
        try:
            from knowledge_service import RAGKnowledgeService

            rag_service = RAGKnowledgeService()
            rag_response = rag_service.answer_response(
                query=user_message,
                context={"chat_history": chat_history},
            )
            evidence = [
                {
                    "document_id": c.document_id,
                    "document_title": c.document_title,
                    "publisher": c.publisher,
                    "admission_year": c.admission_year,
                    "page_start": c.page_start,
                    "page_end": c.page_end,
                    "section_title": c.section_title,
                    "source_url": c.source_url,
                    "verification_status": c.verification_status,
                    "active_status": c.active_status,
                }
                for c in rag_response.citations
            ]
            state["_last_rag_evidence"] = evidence
            return done(rag_response.answer_markdown)
        except Exception as exc:
            return done(
                "The TNEA document knowledge service is temporarily unavailable "
                f"({type(exc).__name__}). Structured college recommendations remain available."
            )

    text_l = user_message.lower().strip()
    intent = detect_intent(user_message)

    # Stage 4 conversational orchestration. Deterministic extraction and state
    # updates remain in Python; only genuinely ambiguous wording uses the router.
    manager = ConversationStateManager(state)
    manager.record_message("user", user_message)
    routed = route_conversation(
        user_message,
        {"pending_question": state["_conversation_metadata"].get("pending_question")},
    )
    manager.record_intent(routed.intent)
    extracted = extract_entities(user_message)
    is_academic_comparison = bool(
        re.search(r"\b(?:is|are)\b.*\b(?:better|beneficial|which)\b", text_l)
        or _is_branch_comparison_question(user_message)
    )
    allow_entity_updates = not (
        intent in {"general", "knowledge", "explain", "compare"}
        or is_academic_comparison
    )

    if allow_entity_updates and "cutoff" in extracted.entities:
        cutoff_entity = extracted.entities["cutoff"]
        if 0 <= cutoff_entity.value <= 200:
            manager.set_field("official_normalized_cutoff", cutoff_entity.value, "corrected" if state.get("cutoff") is not None else "known",
                              "user_message", cutoff_entity.confidence)
    if allow_entity_updates and "community" in extracted.entities:
        manager.set_field("community", extracted.entities["community"].value, "known",
                          "user_message", extracted.entities["community"].confidence)
    if allow_entity_updates and "district" in extracted.entities:
        manager.set_field("district", extracted.entities["district"].value, "known",
                          "user_message", extracted.entities["district"].confidence)
    if allow_entity_updates and "branches" in extracted.entities:
        branches = list(extracted.entities["branches"].value)
        manager.set_field("branches", branches, "known", "user_message",
                          extracted.entities["branches"].confidence)
    if allow_entity_updates and "ownership" in extracted.entities:
        manager.set_field("ownership", extracted.entities["ownership"].value, "known",
                          "user_message", extracted.entities["ownership"].confidence)
    if allow_entity_updates and "autonomous" in extracted.entities:
        manager.set_field("autonomous", extracted.entities["autonomous"].value, "known",
                          "user_message", extracted.entities["autonomous"].confidence)
    if allow_entity_updates and "admission_year" in extracted.entities:
        manager.set_field("admission_year", extracted.entities["admission_year"].value, "known",
                          "user_message", extracted.entities["admission_year"].confidence)
    if allow_entity_updates and "board" in extracted.entities:
        board = extracted.entities["board"].value
        if board != state.get("board"):
            manager.set_field("board", board, "corrected" if state.get("board") is not None else "known",
                              "user_message", extracted.entities["board"].confidence)
            state["cutoff"] = None
            state["official_normalized_cutoff"] = None
            state["preliminary_unnormalized_score"] = None
            state["cutoff_status"] = "awaiting_official_cutoff" if board != "TN_STATE" else "not_provided"
            state["recommendations"] = []
            state["recommendation_offset"] = 0

    for mark_field in ("maths", "physics", "chemistry"):
        if mark_field in extracted.entities:
            mark = extracted.entities[mark_field]
            if 0 <= mark.value <= 100:
                manager.set_field(mark_field, float(mark.value), "known", "user_message", mark.confidence)

    followup = resolve_follow_up(user_message, state)
    if followup.kind == "undo_change":
        if manager.undo_last():
            return done("Last preference change undone. Your previous known preferences are restored.")
        return done("There is no previous preference change available to undo.")
    if followup.kind == "clarification":
        return done(followup.clarification or "Please clarify your previous reference.")

    explicit_year = extract_admission_year(user_message)
    is_pure_rag_knowledge = routed.intent in {
        "DOCUMENT_REQUIREMENT_QUERY",
        "COUNSELLING_PROCEDURE_QUERY",
        "GENERAL_TNEA_QUESTION",
    } or (
        routed.intent == "ELIGIBILITY_QUERY"
        and not re.search(r"\b(?:can\s+i\s+get|cutoff|college|colleges)\b", text_l)
        and not extract_target_college_query(user_message)
        and not extract_college_code(user_message)
    )
    if explicit_year and explicit_year not in DATASET_ADMISSION_YEARS and not is_pure_rag_knowledge:
        years = ", ".join(DATASET_ADMISSION_YEARS) or "none"
        return done(
            f"The local cutoff dataset contains {years} data only. "
            f"It does not contain TNEA {explicit_year} closing cutoffs, "
            "so I cannot present 2025 historical cutoffs as that year's results."
        )
    if explicit_year:
        state["admission_year"] = explicit_year

    # ── RESET ────────────────────────────────────────────────────
    if intent == "reset":
        was_guided = state.get("_guided_mode", False)
        reset_state(state)
        if was_guided or "again" in text_l or "counselling" in text_l or "counseling" in text_l:
            state["_guided_mode"] = True
            state["_confirmed"] = False
            state["_awaiting_field"] = "board"
            state["cutoff_status"] = "awaiting_board"
            return (
                "Counselling restarted. 🔄\n\n"
                "Let's start fresh! **What is your TNEA cutoff mark?**\n\n"
                "Or tell me your qualifying examination board (`Tamil Nadu State Board`, `CBSE`, `ICSE`, `Other recognized board`, or `Vocational stream`), "
                "or say `I don't know` to calculate it from your marks.",
                [],
            )
        return (
            "Chat reset. 🔄\n\n"
            "What is your **TNEA cutoff mark**?\n\n"
            "Example: `160` or `my cutoff is 160`",
            [],
        )

    # ── CLEAR FILTERS ────────────────────────────────────────────
    if intent == "clear_filters":
        cutoff_val = state.get("cutoff")
        cat_val    = state.get("category")
        clear_filters(state)
        msg = "Filters cleared ✅"
        notes = []
        if cutoff_val is not None:
            notes.append(f"Cutoff **{cutoff_val:g}** retained.")
        if cat_val:
            notes.append(f"Category **{cat_val}** retained.")
        if notes:
            msg += "\n\n" + "  ".join(notes)
        msg += "\n\nWhat would you like to search for?"
        return done(msg)

    # ── GREETING ─────────────────────────────────────────────────
    if intent == "greeting":
        return done(
            "👋 Hello! I'm your **TNEA Engineering College Counselling Assistant**. 🎓\n\n"
            "I use real TNEA 2025 data to help you find the right colleges.\n\n"
            "**To get started**, tell me your cutoff:\n\n"
            "`160`  or  `my cutoff is 160`\n\n"
            "Or give me everything at once:\n\n"
            "`160 BC CSE Chennai`"
        )

    # ── IDENTITY / HELP ──────────────────────────────────────────
    if intent == "identity":
        return done(
            "I'm a **TNEA Engineering College Counselling Assistant**. 🎓\n\n"
            "**What I can do:**\n"
            "- 🎯 Find colleges by cutoff, category, district, branch, and type\n"
            "- 🔍 Look up any college by code — `college code 2347`\n"
            "- 🔎 Compare two colleges — `compare SVCE and SRM Valliammai`\n"
            "- 💡 Explain my recommendations — `why this college?`\n"
            "- ❓ Answer general TNEA questions\n\n"
            "**To start:** `my cutoff is 160`  or  `160 BC CSE Chennai`"
        )

    # ── START COUNSELLING / CUTOFF HELP / GUIDED INTENTS ─────────
    if intent == "start_counselling":
        state["_guided_mode"] = True
        state["_confirmed"] = False
        state["_awaiting_field"] = "board"
        state["cutoff_status"] = "awaiting_board"
        return done(
            "Let's find the right TNEA colleges for you step by step!\n\n"
            "Which board did you study under?\n"
            "1. **Tamil Nadu State Board**\n"
            "2. **CBSE**\n"
            "3. **ICSE**\n"
            "4. **Other recognized board**\n\n"
            "*(Or type your TNEA cutoff directly, e.g. `170`, or say `I don't know`.)*"
        )

    if intent == "cutoff_help":
        state["_guided_mode"] = True
        if "enter marks manually" in text_l:
            if not state.get("board"):
                state["_awaiting_field"] = "board"
                state["cutoff_status"] = "awaiting_board"
                return done(
                    "I can help collect your marks and calculate a preliminary score where appropriate.\n\n"
                    "Which board did you study under?\n"
                    "1. **Tamil Nadu State Board**\n"
                    "2. **CBSE**\n"
                    "3. **ICSE**\n"
                    "4. **Other recognized board**"
                )
            state["_awaiting_field"] = "maths"
            state["cutoff_status"] = "awaiting_mathematics"
            return done("Enter your Mathematics mark out of 100 (for example, 85).")
        state["_awaiting_field"] = "maths" if state.get("board") in {"TN_STATE", "CBSE"} else "board"
        if state["_awaiting_field"] == "board":
            state["cutoff_status"] = "awaiting_board"
            return done(format_cutoff_help_response())
        return done(format_cutoff_help_response())

    if intent == "know_cutoff":
        co_in_msg = extract_cutoff(user_message)
        if co_in_msg is not None and 0 <= co_in_msg <= 200:
            state["cutoff"] = co_in_msg
            state["official_normalized_cutoff"] = co_in_msg
            state["_provisional_cutoff"] = False
            state["cutoff_status"] = "official_cutoff_provided"
            state["recommendation_offset"] = 0
            if state.get("_guided_mode"):
                state["_awaiting_field"] = None
                nxt_field, nxt_msg = _next_guided_prompt(state)
                state["_awaiting_field"] = nxt_field
                return done(f"Got it — your TNEA cutoff is **{co_in_msg:g}/200**.\n\n{nxt_msg}")
            if not state.get("category"):
                return done(f"Got it — your TNEA cutoff is **{co_in_msg:g}/200**.\n\n{_CAT_PROMPT}")
        state["_guided_mode"] = True
        state["_awaiting_field"] = "cutoff"
        return done("Great! Please enter your **TNEA cutoff mark** (between `0` and `200`, e.g. `170`).")

    if intent == "show_all_districts":
        return done(format_all_districts_response())

    if intent == "explain_parameter":
        return done(explain_parameter_guide(state.get("_awaiting_field")))

    if intent == "edit_preferences":
        state["_confirmed"] = False
        state["_awaiting_field"] = None
        return done(
            "Sure! Tell me what you'd like to change without resetting your other details:\n"
            "- `change cutoff to 175`\n"
            "- `change category to BC`\n"
            "- `change district to Coimbatore`\n"
            "- `change branch to CSE`\n"
            "- `change college type to Government`"
        )

    if intent == "confirm_profile":
        ok, errs = validate_counselling_profile(state)
        if not ok:
            return done("⚠️ Please complete the required details first:\n- " + "\n- ".join(errs))
        state["_confirmed"] = True
        state["_awaiting_field"] = None
        resp, recs = build_guided_recommendations(state, initial_limit=3)
        state["last_recommendations"] = recs
        return done(resp)

    if intent == "skip_question":
        awaiting = state.get("_awaiting_field")
        if awaiting in {"cutoff", "official_cutoff", "cbse_cutoff_choice"}:
            state["cutoff_status"] = "skipped"
            state["cutoff"] = None
            state["official_normalized_cutoff"] = None
            state["preliminary_unnormalized_score"] = None
            state["_awaiting_field"] = None
            nxt_field, nxt_msg = _next_guided_prompt(state)
            state["_awaiting_field"] = nxt_field
            return done(f"Skipped cutoff entry.\n\n{nxt_msg}")
        if awaiting in {"category", "maths", "physics", "chemistry", "vocational_marks"}:
            return done(
                "Please enter a valid value, or say **`I don't know`** if you need help with cutoff calculation."
            )
        if awaiting == "board_toppers":
            state["_awaiting_field"] = None
            nxt_field, nxt_msg = _next_guided_prompt(state)
            state["_awaiting_field"] = nxt_field
            return done(f"Proceeding without board topper normalization.\n\n{nxt_msg}")
        if awaiting == "district" or (not awaiting and state.get("category") and not state.get("_district_set") and not state.get("district")):
            state["_district_set"] = True
            state["district"] = None
            state["districts"] = []
        elif awaiting == "branch" or (not awaiting and state.get("_district_set") and not state.get("_branch_set") and not state.get("branch")):
            state["_branch_set"] = True
            state["branch"] = None
            state["branches"] = []
        elif awaiting == "college_type" or (not awaiting and state.get("_branch_set") and not state.get("_college_type_set") and state.get("ownership") is None and state.get("autonomous") is None):
            state["_college_type_set"] = True
        else:
            state["_priorities_set"] = True
            if not state.get("priorities"):
                state["priorities"] = ["No specific preference"]
        nxt_field, nxt_msg = _next_guided_prompt(state)
        state["_awaiting_field"] = nxt_field
        return done(nxt_msg)

    # ── STREAM / BOARD SELECTION / CBSE / VOCATIONAL FLOW ────────
    detected_stream = extract_stream(user_message)
    if detected_stream == "Vocational":
        state["stream"] = "Vocational"
        state["board"] = "VOCATIONAL"
        state["_guided_mode"] = True
        voc_marks = extract_vocational_marks(user_message)
        if voc_marks["related_subject"] is not None and voc_marks["vocational_score"] is not None:
            rel, voc = voc_marks["related_subject"], voc_marks["vocational_score"]
            if 0 <= rel <= 100 and 0 <= voc <= 100:
                co = calculate_vocational_cutoff(rel, voc)
                state["vocational_marks"] = {"related_subject": rel, "vocational_score": voc}
                state["cutoff"] = co
                state["cutoff_status"] = "official_cutoff_provided"
                state["_awaiting_field"] = None
                nxt_field, nxt_msg = _next_guided_prompt(state)
                state["_awaiting_field"] = nxt_field
                return done(
                    f"**Vocational TNEA Cutoff:** `{rel:g} + {voc:g} = {co:g} / 200`\n\n{nxt_msg}"
                )
        state["_awaiting_field"] = "vocational_marks"
        state["cutoff_status"] = "awaiting_vocational_marks"
        return done(
            "Selected **Vocational stream**.\n\n"
            "Under TNEA rules for Vocational stream candidates, cutoff out of 200 is:\n"
            "`Related Engineering Subject (out of 100) + Vocational Theory & Practical (out of 100) = Cutoff / 200`\n\n"
            "Please enter both marks (for example: `Related 80, Vocational 92`, or `80 and 92`), or enter your official TNEA cutoff out of 200."
        )
    elif detected_stream:
        state["stream"] = detected_stream

    if state.get("_awaiting_field") == "vocational_marks":
        voc_marks = extract_vocational_marks(user_message)
        rel, voc = voc_marks.get("related_subject"), voc_marks.get("vocational_score")
        if rel is None or voc is None:
            bare_nums = re.findall(r"-?\d+(?:\.\d+)?", user_message)
            if len(bare_nums) == 2:
                rel, voc = float(bare_nums[0]), float(bare_nums[1])
        if rel is None or voc is None:
            return done(
                "Please enter your **Related Subject mark (0–100)** and **Vocational Subject mark (0–100)**, e.g. `80 and 92`."
            )
        if not (0 <= rel <= 100 and 0 <= voc <= 100):
            return done("⚠️ Both marks must be between **0 and 100**. Please enter them again.")
        co = calculate_vocational_cutoff(rel, voc)
        state["vocational_marks"] = {"related_subject": rel, "vocational_score": voc}
        state["cutoff"] = co
        state["official_normalized_cutoff"] = co
        state["_provisional_cutoff"] = False
        state["cutoff_status"] = "official_cutoff_provided"
        state["_awaiting_field"] = None
        nxt_field, nxt_msg = _next_guided_prompt(state)
        state["_awaiting_field"] = nxt_field
        return done(
            f"**Vocational TNEA Cutoff Calculated:**\n"
            f"- Related Engineering Subject: `{rel:g} / 100`\n"
            f"- Vocational Theory & Practical: `{voc:g} / 100`\n"
            f"- **Cutoff:** **{co:g} / 200** (`{rel:g} + {voc:g}`)\n\n{nxt_msg}"
        )

    detected_board = extract_board(user_message)
    if not detected_board and state.get("_awaiting_field") == "board":
        board_num_map = {"1": "TN_STATE", "2": "CBSE", "3": "ICSE", "4": "OTHER"}
        detected_board = board_num_map.get(text_l)
    if detected_board:
        if state.get("board") and state.get("board") != detected_board:
            state["maths"] = None
            state["physics"] = None
            state["chemistry"] = None
            state["original_marks"] = {"maths": None, "physics": None, "chemistry": None}
            state["preliminary_unnormalized_score"] = None
            state["official_normalized_cutoff"] = None
            state["cutoff"] = None
            state["_provisional_cutoff"] = False
            state["cutoff_status"] = "not_provided"
        state["board"] = detected_board
        pcm_in_msg = extract_pcm_marks(user_message)
        if not any(v is not None for v in pcm_in_msg.values()):
            if detected_board == "CBSE":
                state["_awaiting_field"] = "cbse_cutoff_choice"
                state["cutoff_status"] = "not_provided"
                return done(
                    "CBSE students may need to follow the applicable TNEA normalization procedure. "
                    "Your raw CBSE marks cannot automatically be treated as the official normalized TNEA cutoff.\n\n"
                    "This app does not have the required official maxima for your admission year, so it cannot calculate an official normalized score.\n\n"
                    "Do you know your official normalized TNEA cutoff mark?\n"
                    "1. Yes, I know my official normalized cutoff.\n"
                    "2. No, calculate my preliminary score using my raw marks.\n"
                    "3. Skip the cutoff calculation and continue counselling."
                )
            if detected_board in {"ICSE", "OTHER"}:
                state["_awaiting_field"] = "official_cutoff"
                state["cutoff_status"] = "awaiting_official_cutoff"
                return done(
                    f"For **{BOARD_OPTIONS[detected_board]}** candidates, TNEA applies board normalization using the applicable admission-year rules and subject-wise maximum marks. "
                    f"This app does not have verified calculation rules or official maxima for {BOARD_OPTIONS[detected_board]}, so it cannot calculate an official normalized score.\n\n"
                    "Please enter your **official normalized TNEA cutoff mark** out of 200, or type **Skip** to continue counselling."
                )
            state["_awaiting_field"] = "maths"
            state["cutoff_status"] = "awaiting_mathematics"
            return done(
                f"Selected **{BOARD_OPTIONS[detected_board]}**.\n\n"
                "What is your Class 12 **Mathematics** mark out of 100?"
            )

    if state.get("_awaiting_field") == "cbse_cutoff_choice":
        if text_l in {"1", "yes"} or "yes" in text_l or "official" in text_l:
            state["_awaiting_field"] = "official_cutoff"
            state["cutoff_status"] = "awaiting_official_cutoff"
            return done("Please enter your official normalized TNEA cutoff mark out of 200 (for example, 175.5).")
        if text_l in {"2", "no"} or "preliminary" in text_l or "raw" in text_l or "calculate" in text_l:
            state["_awaiting_field"] = "maths"
            state["cutoff_status"] = "awaiting_mathematics"
            return done("Enter your Mathematics mark out of 100 (for example, 85).")
        if text_l == "3" or "skip" in text_l or "continue" in text_l:
            state["cutoff"] = None
            state["official_normalized_cutoff"] = None
            state["preliminary_unnormalized_score"] = None
            state["cutoff_status"] = "skipped"
            state["_awaiting_field"] = None
            nxt_field, nxt_msg = _next_guided_prompt(state)
            state["_awaiting_field"] = nxt_field
            return done(f"Skipped cutoff calculation.\n\nNow let's continue with your counselling preferences.\n\n{nxt_msg}")
        return done(
            "Please choose one of:\n"
            "1. Yes, I know my official normalized cutoff.\n"
            "2. No, calculate my preliminary score using my raw marks.\n"
            "3. Skip the cutoff calculation and continue counselling."
        )

    if state.get("_awaiting_field") == "official_cutoff":
        pcm_pairs = extract_pcm_marks_with_max(user_message, allow_single_letter_space=True)
        named_updates = {k: v for k, v in pcm_pairs.items() if v is not None}
        if named_updates:
            for subj_k, pair in named_updates.items():
                ok, err = validate_subject_mark(subj_k.capitalize(), pair[0], pair[1])
                if not ok:
                    return done(f"⚠️ {err}")
            for subj_k, pair in named_updates.items():
                val, mx = pair
                state.setdefault("original_marks", {})[subj_k] = {"obtained": val, "max": mx}
                state[subj_k] = round((val / mx) * 100.0, 6)
            if all(state.get(k) is not None for k in ("maths", "physics", "chemistry")):
                state["_awaiting_field"] = "cutoff_mismatch_choice"
                return done(
                    format_cutoff_mismatch_prompt(
                        {"maths": state["maths"], "physics": state["physics"], "chemistry": state["chemistry"]}
                    )
                )
            missing_lbls = [
                lbl for k, lbl in (("maths", "Mathematics"), ("physics", "Physics"), ("chemistry", "Chemistry"))
                if state.get(k) is None
            ]
            entered_lbls = ", ".join(
                f"{lbl}: {state[k]:g}/100"
                for k, lbl in (("maths", "Mathematics"), ("physics", "Physics"), ("chemistry", "Chemistry"))
                if state.get(k) is not None
            )
            return done(
                f"I saved your subject marks ({entered_lbls}).\n\n"
                "These are raw subject marks, not your official normalized TNEA cutoff.\n\n"
                f"Enter your remaining subject mark(s) ({', '.join(missing_lbls)}) to calculate a preliminary score, "
                "or enter your official normalized cutoff out of 200."
            )

        parsed_co = extract_single_mark_with_max(user_message)
        if parsed_co is None:
            return done("Please enter a valid official normalized TNEA cutoff mark between 0 and 200, or type **Skip**.")
        co_val, co_max = parsed_co
        if co_max != 200.0 and co_max != 100.0:
            return done("Please enter your official normalized TNEA cutoff out of 200 (between 0 and 200).")
        if not (0 <= co_val <= 200):
            return done("Official normalized TNEA cutoff must be between 0 and 200. Please enter it again.")
        state["official_normalized_cutoff"] = co_val
        state["cutoff"] = co_val
        state["_provisional_cutoff"] = False
        state["cutoff_status"] = "official_cutoff_provided"
        state["_awaiting_field"] = None
        nxt_field, nxt_msg = _next_guided_prompt(state)
        state["_awaiting_field"] = nxt_field
        return done(f"Saved your official normalized TNEA cutoff: **{co_val:g} / 200**.\n\n{nxt_msg}")

    if state.get("_awaiting_field") == "cutoff_mismatch_choice":
        if text_l in {"1", "yes"} or "preliminary" in text_l or "calculate" in text_l:
            m, p, c = state["maths"], state["physics"], state["chemistry"]
            prelim = calculate_preliminary_score(m, p, c)
            state["preliminary_unnormalized_score"] = prelim
            state["cutoff"] = None
            state["official_normalized_cutoff"] = None
            state["_provisional_cutoff"] = True
            state["cutoff_status"] = "preliminary_calculated"
            state["_awaiting_field"] = None
            msg = format_preliminary_score_message(prelim, m, p, c, board=state.get("board"))
            nxt_field, nxt_msg = _next_guided_prompt(state)
            state["_awaiting_field"] = nxt_field
            return done(f"{msg}\n\nLet's continue with your counselling preferences.\n\n{nxt_msg}")
        if text_l == "2" or "official" in text_l or "enter official" in text_l:
            state["_awaiting_field"] = "official_cutoff"
            state["cutoff_status"] = "awaiting_official_cutoff"
            return done("Please enter your official normalized TNEA cutoff mark out of 200 (for example, 175.5).")
        if text_l == "3" or "skip" in text_l or "continue" in text_l:
            state["cutoff"] = None
            state["official_normalized_cutoff"] = None
            state["cutoff_status"] = "skipped"
            state["_awaiting_field"] = None
            nxt_field, nxt_msg = _next_guided_prompt(state)
            state["_awaiting_field"] = nxt_field
            return done(f"Skipped cutoff calculation.\n\nLet's continue with your counselling preferences.\n\n{nxt_msg}")
        return done(
            "Please choose one of:\n"
            "1. Calculate preliminary score.\n"
            "2. Enter official normalized cutoff.\n"
            "3. Skip cutoff and continue counselling."
        )

    # ── SEQUENTIAL SUBJECT MARK ENTRY (MATHS -> PHYSICS -> CHEMISTRY) ──
    if state.get("_awaiting_field") in {"maths", "physics", "chemistry"}:
        named = extract_pcm_marks_with_max(user_message, allow_single_letter_space=True)
        if any(v is not None for v in named.values()):
            for subj_k, pair in named.items():
                if pair is not None:
                    ok, err = validate_subject_mark(subj_k.capitalize(), pair[0], pair[1])
                    if not ok:
                        return done(f"⚠️ {err}")
            for subj_k, pair in named.items():
                if pair is not None:
                    val, mx = pair
                    state.setdefault("original_marks", {})[subj_k] = {"obtained": val, "max": mx}
                    state[subj_k] = round((val / mx) * 100.0, 6)
        else:
            single = extract_single_mark_with_max(user_message)
            cur_f = state["_awaiting_field"]
            subj_label = {"maths": "Mathematics", "physics": "Physics", "chemistry": "Chemistry"}[cur_f]
            if single is None:
                return done(f"Please enter a valid number for {subj_label} (0 to 100).")
            val, mx = single
            ok, err = validate_subject_mark(subj_label, val, mx)
            if not ok:
                return done(f"⚠️ {err}")
            state.setdefault("original_marks", {})[cur_f] = {"obtained": val, "max": mx}
            state[cur_f] = round((val / mx) * 100.0, 6)

        missing = next((f for f in ("maths", "physics", "chemistry") if state.get(f) is None), None)
        if missing:
            state["_awaiting_field"] = missing
            status_map = {
                "maths": "awaiting_mathematics",
                "physics": "awaiting_physics",
                "chemistry": "awaiting_chemistry",
            }
            state["cutoff_status"] = status_map[missing]
            lbl = {"maths": "Mathematics", "physics": "Physics", "chemistry": "Chemistry"}[missing]
            return done(f"Enter your {lbl} mark out of 100.")

        m, p, c = state["maths"], state["physics"], state["chemistry"]
        if state.get("board") == "CBSE":
            prelim = calculate_preliminary_score(m, p, c)
            state["preliminary_unnormalized_score"] = prelim
            state["cutoff"] = None
            state["official_normalized_cutoff"] = None
            state["_provisional_cutoff"] = True
            state["cutoff_status"] = "preliminary_calculated"
            state["_awaiting_field"] = None
            msg = format_preliminary_score_message(prelim, m, p, c, board="CBSE")
            if state.get("_guided_mode"):
                nxt_field, nxt_msg = _next_guided_prompt(state)
                state["_awaiting_field"] = nxt_field
                msg += f"\n\nLet's continue with your counselling preferences.\n\n{nxt_msg}"
            return done(msg)

        co = calculate_tnea_cutoff(m, p, c)
        state["cutoff"] = co
        state["_provisional_cutoff"] = False
        state["cutoff_status"] = "official_cutoff_provided"
        state["_awaiting_field"] = None
        breakdown = (
            f"### 📐 TNEA Engineering Cutoff\n\n"
            f"- **Mathematics:** {m:g}\n"
            f"- **Physics:** {p:g} ({p / 2:g})\n"
            f"- **Chemistry:** {c:g} ({c / 2:g})\n"
            f"- **Cutoff:** **{co:g} / 200** (`{m:g} + {p/2:g} + {c/2:g}`)"
        )
        if state.get("_guided_mode"):
            nxt_field, nxt_msg = _next_guided_prompt(state)
            state["_awaiting_field"] = nxt_field
            return done(f"{breakdown}\n\n{nxt_msg}")
        return done(breakdown)

    faq_answer = offline_tnea_faq_response(user_message)
    if faq_answer is not None:
        return done(faq_answer)

    # ── EXPLAIN RECOMMENDATION ───────────────────────────────────
    if intent == "explain":
        return done(explain_recommendation(state))

    # ── COLLEGE COMPARISON (supports "compare 1 and 2" or names/codes) ──
    if intent == "compare":
        cmp_msg = user_message
        if state.get("last_recommendations"):
            def _sub_idx(m_obj):
                idx = int(m_obj.group(0))
                if 1 <= idx <= len(state["last_recommendations"]):
                    return str(state["last_recommendations"][idx - 1].get("code", idx))
                return m_obj.group(0)
            cmp_msg = re.sub(r"\b([1-9]|1[0-9]|20)\b", _sub_idx, cmp_msg)
        return done(compare_colleges(cmp_msg, branch_filter=state.get("branch")))

    # ── UNSUPPORTED INFORMATION QUERIES ──────────────────────────
    is_priority_selection = bool(
        (state.get("_awaiting_field") == "priorities" or state.get("_guided_mode"))
        and extract_priorities(user_message)
        and "?" not in user_message
        and not re.search(r"\b(?:what|which|how|do\s+these|does|tell\s+me|when)\b", text_l)
    )
    unsupported_topics = [] if is_priority_selection else detect_unsupported_info_topics(user_message)
    combined_notice: Optional[str] = None
    if unsupported_topics and not _is_branch_comparison_question(user_message):
        if _is_combined_supported_search_with_unsupported_topic(user_message, unsupported_topics):
            combined_notice = format_unsupported_info_response(unsupported_topics, combined_mode=True)
        else:
            return done(format_unsupported_info_response(unsupported_topics, combined_mode=False))

    rag_intents = {
        "ELIGIBILITY_QUERY",
        "COUNSELLING_PROCEDURE_QUERY",
        "DOCUMENT_REQUIREMENT_QUERY",
        "GENERAL_TNEA_QUESTION",
        "FOLLOW_UP_QUERY",
    }
    is_rag_policy_query = (
        routed.intent in rag_intents
        and not _is_branch_comparison_question(user_message)
        and not is_academic_comparison
    )

    is_recommendation_question = any(re.search(p, text_l) for p in _REC_PATTERNS)
    if (
        intent in {"general", "knowledge"}
        and is_general_question(user_message)
        and not is_recommendation_question
        and not _is_explicit_branch_search(user_message)
        and not is_cutoff_formula_query(user_message)
        and not is_counselling_process_query(user_message)
        and not is_priority_selection
        and not extract_unsupported_district_request(user_message)
        and not extract_unsupported_branch_request(user_message)
        and not extract_ambiguous_branch_request(user_message)
    ):
        if is_rag_policy_query:
            return _answer_via_rag()
        return done(
            ask_openrouter(
                user_message,
                state,
                "Answer this general TNEA or engineering question. Do not invent college data.",
                chat_history,
            )
        )

    # ── SELECT COLLEGE FROM LAST RECOMMENDATIONS ("college 1", "college 5") ──
    if intent == "select_recommendation":
        idx = _extract_displayed_college_index(user_message)
        recs = state.get("last_recommendations") or []
        if idx is not None and recs:
            if 1 <= idx <= len(recs):
                chosen = recs[idx - 1]
                c_code = str(chosen.get("code", ""))
                state["selected_college"] = c_code
                return done(format_college_detail(find_by_code(c_code)))
            return done(
                f"College **{idx}** is outside the current recommendation list (1 to {len(recs)}). "
                f"Choose a number from **1 to {len(recs)}**, or type **`more`** for additional colleges."
            )
        return done(
            "No recommendation list is currently displayed. Share your cutoff, community, district, or branch first, "
            "or look up a college by its TNEA code (for example, `college code 1211`)."
        )

    # ── COLLEGE DETAILS & BRANCHES ────────────────────────────────
    if intent in ("college_branch_search", "college_details"):
        target = extract_target_college_query(user_message) or user_message
        code = extract_college_code(user_message)
        if not code and target:
            codes, _ = resolve_colleges(target)
            if codes:
                code = codes[0]
        if code:
            recs = find_by_code(code)
            if recs:
                state["selected_college"] = code
                if intent == "college_branch_search" or any(w in text_l for w in ["branch", "branches", "course", "courses"]):
                    return done(format_college_branches(recs))
                return done(format_college_detail(recs))

    # ── COLLEGE LOOKUP ───────────────────────────────────────────
    if intent == "college_lookup":
        code = extract_college_code(user_message)
        if not code:
            return done("Please provide a college code.\n\nExample: `college code 2347`")
        recs = find_by_code(code)
        if not recs:
            return done(
                f"I couldn't find college code `{code}` in the TNEA data.\n\n"
                "Check the code and try again, or ask me another question."
            )
        state["selected_college"] = code
        return done(format_college_detail(recs))

    # ── COLLEGE ELIGIBILITY CHECK ────────────────────────────────
    if intent == "college_eligibility":
        # Extract and update any parameters from current message
        cutoff       = extract_cutoff(user_message)
        district     = extract_district(user_message)
        branch       = extract_branch(user_message)
        unsupported_branch = extract_unsupported_branch_request(user_message)
        if branch is None and unsupported_branch and _branch_has_data(unsupported_branch):
            branch = unsupported_branch
            unsupported_branch = None
        category     = extract_category(user_message)
        ownership    = extract_ownership(user_message)
        autonomous   = extract_autonomous(user_message)

        if cutoff is not None and cutoff <= 200:
            state["cutoff"] = cutoff
        if district is not None and district != "Any":
            state["district"] = district
        if branch is not None and branch != "Any":
            state["branch"] = branch
        if category is not None:
            state["category"] = category
        if ownership is not None and ownership != "Any":
            state["ownership"] = ownership
            state["college_type"] = ownership
        if autonomous is not None:
            state["autonomous"] = autonomous

        if unsupported_branch:
            state["branch"] = None
            state["recommendation_offset"] = 0
            state["last_recommendations"] = []
            state["_shown_codes"] = set()
            state["selected_college"] = None
            return done(
                f"**{unsupported_branch.title()}** is not available in the TNEA dataset. "
                "I cleared the previous branch filter; your other filters remain in place."
            )

        resp, matched_code = check_college_eligibility(user_message, state)
        if matched_code:
            state["selected_college"] = matched_code
        if resp:
            return done(resp)

    # ── PCM MARKS INPUT ──────────────────────────────────────────
    pcm_pairs = extract_pcm_marks_with_max(user_message)
    if any(v is not None for v in pcm_pairs.values()):
        for subj_k, pair in pcm_pairs.items():
            if pair is not None:
                ok, err = validate_subject_mark(subj_k.capitalize(), pair[0], pair[1])
                if not ok:
                    return done(f"⚠️ **Invalid Marks:** {err}\n\nPlease enter valid marks for each subject.")

        for subj_k, pair in pcm_pairs.items():
            if pair is not None:
                val, mx = pair
                state.setdefault("original_marks", {})[subj_k] = {"obtained": val, "max": mx}
                state[subj_k] = round((val / mx) * 100.0, 6)

        m, p, c = state.get("maths"), state.get("physics"), state.get("chemistry")
        if m is not None and p is not None and c is not None:
            try:
                curr_cat = extract_category(user_message)
                curr_dist = extract_district(user_message)
                curr_br = extract_branch(user_message)
                curr_ow = extract_ownership(user_message)
                curr_auto = extract_autonomous(user_message)

                if curr_cat:
                    state["category"] = curr_cat
                if curr_dist and curr_dist != "Any":
                    state["district"] = curr_dist
                if curr_br and curr_br != "Any":
                    state["branch"] = curr_br
                if curr_ow and curr_ow != "Any":
                    state["ownership"] = curr_ow
                    state["college_type"] = curr_ow
                if curr_auto is not None:
                    state["autonomous"] = curr_auto

                if state.get("board") == "CBSE":
                    prelim = calculate_preliminary_score(m, p, c)
                    state["preliminary_unnormalized_score"] = prelim
                    state["cutoff"] = None
                    state["official_normalized_cutoff"] = None
                    state["_provisional_cutoff"] = True
                    state["cutoff_status"] = "preliminary_calculated"
                    prelim_disp = format_score_display(prelim)
                    msg = (
                        f"**Your preliminary unnormalized score: {prelim_disp} / 200**\n\n"
                        f"Calculation: `{m:g} + ({p:g} / 2) + ({c:g} / 2) = {prelim_disp} / 200`\n\n"
                        f"{CBSE_PRELIMINARY_LIMITATIONS}"
                    )
                    if state.get("_guided_mode"):
                        nxt_field, nxt_msg = _next_guided_prompt(state)
                        state["_awaiting_field"] = nxt_field
                        msg += f"\n\nNow let's continue with your counselling preferences.\n\n{nxt_msg}"
                    return done(msg)

                co = calculate_tnea_cutoff(m, p, c)
                state["cutoff"] = co
                state["_provisional_cutoff"] = False
                state["cutoff_status"] = "official_cutoff_provided"
                state["_flow_step"] = 1

                msg = (
                    f"### 📐 TNEA Engineering Cutoff\n\n"
                    f"**Mathematics:** {m:g}\n"
                    f"**Physics:** {p:g}\n"
                    f"**Chemistry:** {c:g}\n\n"
                    f"**Cutoff:**\n"
                    f"### **{co:g} / 200**\n\n"
                    f"*Calculation:*\n"
                    f"`{m:g} + ({p:g} ÷ 2) + ({c:g} ÷ 2) = {co:g}`\n\n"
                    f"Tell me your preferred branch or district, and I can find suitable colleges."
                )
                if state.get("board") in {"ICSE", "OTHER"}:
                    state["_provisional_cutoff"] = True
                    state["cutoff"] = None
                    state["preliminary_unnormalized_score"] = co
                    state["cutoff_status"] = "preliminary_calculated"
                    msg = (
                        f"**Preliminary estimate (unnormalized): {co:g} / 200**\n\n"
                        f"This app does not have verified normalization rules/maxima for **{BOARD_OPTIONS[state['board']]}**. "
                        "Please enter your official normalized cutoff out of 200 when available."
                    )
                if state.get("_guided_mode"):
                    nxt_field, nxt_msg = _next_guided_prompt(state)
                    state["_awaiting_field"] = nxt_field
                    msg += f"\n\n{nxt_msg}"
                return done(msg)
            except ValueError as err:
                return done(f"⚠️ **Invalid Marks:** {err}\n\nPlease enter marks between 0 and 100 for each subject.")
        else:
            missing_keys = [k for k in ("maths", "physics", "chemistry") if state.get(k) is None]
            labels = {"maths": "Mathematics", "physics": "Physics", "chemistry": "Chemistry"}
            missing = [labels[k] for k in missing_keys]
            state["_awaiting_field"] = missing_keys[0]
            return done(
                f"Saved the provided mark(s). Missing: **{', '.join(missing)}**.\n\n"
                f"Enter your {labels[missing_keys[0]]} mark out of 100."
            )

    # ── CUTOFF FORMULA QUERY ─────────────────────────────────────
    if is_cutoff_formula_query(user_message):
        if state.get("cutoff") is not None and ("my cutoff" in text_l or "what is" in text_l or "calculate my" in text_l):
            m, p, c = state.get("maths"), state.get("physics"), state.get("chemistry")
            co = state.get("cutoff")
            if m is not None and p is not None and c is not None:
                return done(
                    f"### 📐 TNEA Engineering Cutoff\n\n"
                    f"**Mathematics:** {m:g}\n"
                    f"**Physics:** {p:g}\n"
                    f"**Chemistry:** {c:g}\n\n"
                    f"**Cutoff:**\n"
                    f"### **{co:g} / 200**\n\n"
                    f"*Calculation:*\n"
                    f"`{m:g} + ({p:g} ÷ 2) + ({c:g} ÷ 2) = {co:g}`"
                )
            else:
                return done(f"Your TNEA engineering cutoff is **{co:g}** out of 200.")
        if re.search(r"\bmy\s+(?:tnea\s+)?(?:engineering\s+)?cut[\s\-]?off\b", text_l) and state.get("cutoff") is None:
            return done(
                "I don't have your cutoff yet. Share your marks like this:\n\n"
                "`Maths = 57, Physics = 69, Chemistry = 70`\n\n"
                "or just type your cutoff directly, e.g. `my cutoff is 160`."
            )
        return done(format_cutoff_calculation_guide())

    # ── COUNSELLING PROCESS QUERY ────────────────────────────────
    if is_counselling_process_query(user_message):
        return done(format_counselling_process_guide())

# ── PURE NUMERIC INPUT (Select college #N, Cutoff 0-200, or College Code) ──
    if re.fullmatch(r"\d{1,6}(?:\.\d+)?", text_l):
        num_val = float(text_l)

        # Select college by number from last_recommendations (e.g. "1", "2", "3")
        if (
            state.get("_awaiting_field") is None
            and state.get("last_recommendations")
            and num_val.is_integer()
            and 1 <= int(num_val) <= min(20, len(state["last_recommendations"]))
        ):
            chosen = state["last_recommendations"][int(num_val) - 1]
            c_code = str(chosen.get("code", ""))
            state["selected_college"] = c_code
            return done(format_college_detail(find_by_code(c_code)))

        # Looks like a cutoff mark (0–200)
        if 0 <= num_val <= 200:
            state["cutoff"] = num_val
            state["_provisional_cutoff"] = False
            state["recommendation_offset"] = 0
            if state.get("_awaiting_field") in {"cutoff", "cutoff_help"}:
                state["_awaiting_field"] = None

            if state.get("_guided_mode") and not state.get("_confirmed"):
                nxt_field, nxt_msg = _next_guided_prompt(state)
                state["_awaiting_field"] = nxt_field
                return done(f"Got it — your TNEA cutoff is **{num_val:g}/200**.\n\n{nxt_msg}")

            # Never silently assume OC when community is missing
            if not state.get("category"):
                return done(
                    f"Got it — your TNEA cutoff is **{num_val:g}**.\n\n"
                    f"{_CAT_PROMPT}"
                )

            if state.get("_guided_mode") and state.get("_confirmed"):
                resp, top_recs = build_guided_recommendations(state, initial_limit=3)
                state["last_recommendations"] = top_recs
                return done(resp)

            # Cutoff updated with category already set → re-run recommendation
            resp, top_recs = build_tiered_response(state)
            state["last_recommendations"]  = top_recs
            state["recommendation_offset"] = state.get("limit", 10)
            return done(resp)

        # Looks like a college code (> 200)
        if num_val.is_integer():
            code_str = str(int(num_val))
            recs = find_by_code(code_str)
            if recs:
                state["selected_college"] = code_str
                return done(format_college_detail(recs))
        return done(
            f"I couldn't find college code `{text_l}` in the TNEA data.\n\n"
            "Check the code and try again, or ask me another question."
        )

    # ── APPLY "ANY" CLEARS & NEARBY DISTRICTS ────────────────────
    if re.search(r"\bany\s+districts?\b|\ball\s+districts?\b|\bno\s+district\b", text_l):
        state["district"] = None
        state["districts"] = []
        state["nearby_districts"] = False
        state["_district_set"] = True
        state["recommendation_offset"] = 0
    if re.search(r"\b(?:nearby|adjacent|neighboring|neighbouring)\s+districts?\b|\binclude\s+nearby\b", text_l):
        state["nearby_districts"] = True
        state["recommendation_offset"] = 0
    if re.search(r"\bany\s+branch(?:es)?\b|\ball\s+branch(?:es)?\b|\bno\s+branch\b", text_l):
        state["branch"] = None
        state["branches"] = []
        state["_branch_set"] = True
        state["recommendation_offset"] = 0
    if re.search(r"\bany\s+(?:college\s+)?type\b|\ball\s+(?:college\s+)?types\b", text_l):
        state["college_type"] = None
        state["ownership"] = None
        state["autonomous"] = None
        state["_college_type_set"] = True

    # Handle explicit "change my <parameter>" without a value
    m_chg_only = re.fullmatch(
        r"(?:change|edit|update)\s+(?:my\s+)?(cutoff|category|community|district|branch|college\s+type|ownership|priorities)",
        text_l,
    )
    if m_chg_only:
        tgt = m_chg_only.group(1).replace("community", "category").replace("ownership", "college type")
        f_map = {
            "cutoff": "cutoff", "category": "category", "district": "district",
            "branch": "branch", "college type": "college_type", "priorities": "priorities",
        }
        state["_awaiting_field"] = f_map.get(tgt)
        return done(f"Sure! What would you like to set your **{tgt}** to?\n\n{explain_parameter_guide(state['_awaiting_field'])}")

    # ── NEGATION OWNERSHIP CLEAR ─────────────────────────────────
    _NEG_OWN = re.compile(
        r"\b(?:not\s+(?:just\s+)?|no\s+|except\s+|excluding\s+|remove\s+|clear\s+|all\s+)"
        r"(?:government|govt|self\s*financ|private|aided)\b"
        r"|"
        r"\b(?:government|govt|self\s*financ|private|aided)\b"
        r"(?:\s+filter|\s+restriction)?"
        r"\s+(?:cleared?|removed?|off)",
        re.IGNORECASE,
    )
    if _NEG_OWN.search(text_l):
        state["ownership"] = None
        state["college_type"] = None
        state["recommendation_offset"] = 0

    # ── EXTRACT FIELDS FROM CURRENT MESSAGE ─────────────────────
    cutoff       = extract_cutoff(user_message)
    districts    = extract_districts(user_message)
    district     = districts[0] if districts else ("Any" if re.search(r"\bany\s+districts?\b|\bno\s+district\b", text_l) else None)
    unsupported_district = extract_unsupported_district_request(user_message)

    branches     = extract_branches(user_message)
    branch       = branches[0] if branches else ("Any" if re.search(r"\bany\s+branch(?:es)?\b|\ball\s+branch(?:es)?\b|\bno\s+branch\b", text_l) else None)
    ambig_branch = None if branches else extract_ambiguous_branch_request(user_message)
    unsupported_branch = None if (branches or ambig_branch) else extract_unsupported_branch_request(user_message)
    if branch is None and unsupported_branch and _branch_has_data(unsupported_branch):
        branch = unsupported_branch
        branches = [unsupported_branch]
        unsupported_branch = None

    category     = extract_category(user_message)
    ownership    = extract_ownership(user_message)
    autonomous   = extract_autonomous(user_message)
    priorities   = extract_priorities(user_message)
    limit        = extract_result_limit(user_message)

    # Detect newly set fields
    newly_set: List[str] = []

    if cutoff is not None and cutoff <= 200:
        state["cutoff"] = cutoff
        state["_provisional_cutoff"] = False
        state["recommendation_offset"] = 0
        newly_set.append("cutoff")
    if districts:
        state["districts"] = districts
        state["district"] = ", ".join(districts) if len(districts) > 1 else districts[0]
        state["_district_set"] = True
        state["recommendation_offset"] = 0
        newly_set.append("district")
    if branches:
        state["branches"] = branches
        state["branch"] = ", ".join(branches) if len(branches) > 1 else branches[0]
        state["_branch_set"] = True
        state["recommendation_offset"] = 0
        newly_set.append("branch")
    if category is not None:
        state["category"] = category
        state["recommendation_offset"] = 0
        newly_set.append("category")
    if ownership is not None and ownership != "Any":
        state["ownership"] = ownership
        state["college_type"] = ownership
        state["_college_type_set"] = True
        state["recommendation_offset"] = 0
        newly_set.append("ownership")
    if autonomous is not None:
        state["autonomous"] = autonomous
        state["_college_type_set"] = True
        state["recommendation_offset"] = 0
        newly_set.append("autonomous")
    if priorities:
        state["priorities"] = priorities
        state["_priorities_set"] = True
        newly_set.append("priorities")
    if limit is not None:
        state["limit"] = limit
        newly_set.append("limit")

    if unsupported_district:
        state["district"] = None
        state["districts"] = []
        state["recommendation_offset"] = 0
        state["last_recommendations"] = []
        state["_shown_codes"] = set()
        state["selected_college"] = None
        return done(
            f"**{unsupported_district.title()}** is not one of the 38 Tamil Nadu districts in the TNEA dataset. "
            "I cleared the previous district filter; your other filters remain in place."
        )

    if ambig_branch:
        term, options = ambig_branch
        state["branch"] = None
        state["branches"] = []
        state["recommendation_offset"] = 0
        state["last_recommendations"] = []
        state["_shown_codes"] = set()
        state["selected_college"] = None
        opts_str = " or ".join(f"**{_display_branch(o)}** (`{o}`)" for o in options)
        return done(
            f"`{term}` can refer to multiple TNEA branches. Please confirm whether you want {opts_str}."
        )

    unavailable_branch = unsupported_branch
    if branches:
        for b_item in branches:
            if not _branch_has_data(b_item):
                unavailable_branch = b_item
                break
    if unavailable_branch:
        available_districts = branch_districts(unavailable_branch) if _branch_has_data(unavailable_branch) else []
        state["branch"] = None
        state["branches"] = []
        state["recommendation_offset"] = 0
        state["last_recommendations"] = []
        state["_shown_codes"] = set()
        state["selected_college"] = None
        if available_districts and state.get("district") and not is_any(state.get("district")):
            options = ", ".join(available_districts)
            return done(
                f"I couldn't find **{_display_branch(unavailable_branch)}** colleges in "
                f"**{state['district']}** in the current TNEA dataset. This branch appears in: "
                f"{options}. Would you like to change the district? Your cutoff and category are retained."
            )
        suggestions = suggest_branch_spelling(unavailable_branch)
        if suggestions:
            opts_str = " or ".join(f"**{_display_branch(s)}** (`{s}`)" for s in suggestions[:3])
            return done(
                f"I couldn't find an exact branch match for **{unavailable_branch}** "
                "(I cleared any previous branch filter). "
                f"Did you mean {opts_str}? Please reply with the branch name to confirm."
            )
        return done(
            f"**{unavailable_branch.title()}** is not available in the TNEA dataset. "
            "I cleared the previous branch filter; your other filters remain in place."
        )

    # A recognized branch can still be absent from the selected district. Resolve
    # that case against the full dataset before producing an empty recommendation.
    if branches and districts:
        for requested_branch in branches:
            matching_districts = branch_districts(requested_branch)
            if matching_districts and not any(
                district_matches(record.get("district"), district_filter)
                and branch_matches(record.get("branch"), requested_branch)
                for record in ALL_RECORDS
                for district_filter in districts
            ):
                options = ", ".join(matching_districts)
                state["last_recommendations"] = []
                state["recommendation_offset"] = 0
                state["_shown_codes"] = set()
                return done(
                    f"I couldn't find **{_display_branch(requested_branch)}** colleges in "
                    f"**{state.get('district')}** in the current TNEA dataset. This branch appears in: "
                    f"{options}. Broaden the district search or choose a listed district. "
                    "Your current cutoff, community, and branch are retained."
                )

    # Clear old branch only when the user explicitly asks for any/all/no branch
    if districts and not branches:
        if any(kw in text_l for kw in ["any branch", "all branches", "no branch", "clear branch", "remove branch"]):
            state["branch"] = None
            state["branches"] = []

    # Clear old district if user explicitly asks for TN-wide search
    if branches and not districts:
        if any(kw in text_l for kw in ["in tn", "across tamil nadu", "all districts", "across tn", "in tamil nadu"]):
            state["district"] = None
            state["districts"] = []

    state["selected_college"] = None

    # ── MORE RESULTS ─────────────────────────────────────────────
    if intent == "more_results":
        offset = state.get("recommendation_offset", 0)
        lim    = state.get("limit", 10)

        if state.get("cutoff") is not None and state.get("category") is not None:
            all_recs = filter_and_rank(state, limit=9999)   # STRICT — no reach for pagination
            shown = state.get("_shown_codes") or set()
            remaining = [r for r in all_recs if r.get("code") not in shown]
            if not remaining:
                return done("No more colleges matching your current filters.")
            page = remaining[:lim]
            start = len(shown)
            state["_shown_codes"] = shown | {r.get("code") for r in page}
            state["recommendation_offset"] = len(state["_shown_codes"])
            state["last_recommendations"]  = page
            return done(generate_recommendation_table(page, state, start_offset=start))
        else:
            all_recs = get_general_colleges(
                district=state.get("district"),
                branch=state.get("branch"),
                college_type=state.get("college_type"),
                ownership=state.get("ownership"),
                autonomous=state.get("autonomous"),
                limit=9999,
                districts=state.get("districts"),
                branches=state.get("branches"),
            )
            if offset >= len(all_recs):
                return done("No more colleges matching your current filters.")
            page = all_recs[offset: offset + lim]
            state["recommendation_offset"] = offset + len(page)
            state["last_recommendations"] = page
            return done(build_general_recommendation_response(page, state, start_offset=offset))

    # ── GUIDED MODE STEP ADVANCEMENT (BEFORE CONFIRMATION) ───────
    if state.get("_guided_mode") and not state.get("_confirmed") and (
        newly_set
        or state.get("_district_set")
        or state.get("_branch_set")
        or state.get("_college_type_set")
        or state.get("_priorities_set")
    ) and intent not in {"more_results", "explain", "compare", "college_details", "college_lookup", "college_eligibility"}:
        # Clear awaiting if the user answered it or gave any valid field
        state["_awaiting_field"] = None
        nxt_field, nxt_msg = _next_guided_prompt(state)
        state["_awaiting_field"] = nxt_field
        return done(nxt_msg)

    # ── GENERAL vs RECOMMENDATION ROUTING ───────────────────────
    has_rec = (intent == "recommendation") or any(re.search(p, text_l) for p in _REC_PATTERNS)
    is_rec  = has_rec or (
        bool(districts) or bool(branches)
        or ownership is not None or autonomous is not None or limit is not None
        or "cutoff" in newly_set or "category" in newly_set or state.get("nearby_districts")
    )
    has_gen = is_general_question(user_message)

    # Pure general question → RAG for TNEA policy/docs/procedures, else OpenRouter
    if has_gen and not has_rec and not newly_set and intent not in ("college_lookup", "compare", "explain"):
        if is_rag_policy_query:
            return _answer_via_rag()
        response = ask_openrouter(
            user_message, state,
            "The user is asking a general TNEA knowledge / educational / career question. "
            "Answer clearly and concisely. Do not invent college data or official TNEA dates/fees.",
            chat_history,
        )
        return done(response)

    # Mixed question (general + recommendation)
    if has_gen and has_rec:
        lim = state.get("limit", 10)
        if state.get("cutoff") is not None and state.get("category") is not None:
            recs = filter_and_rank(state, limit=lim)
            rec_table = generate_recommendation_table(recs, state)
            state["last_recommendations"]  = recs
        else:
            recs = get_general_colleges(
                district=state.get("district"),
                branch=state.get("branch"),
                college_type=state.get("college_type"),
                ownership=state.get("ownership"),
                autonomous=state.get("autonomous"),
                limit=lim,
                districts=state.get("districts"),
                branches=state.get("branches"),
            )
            state["last_recommendations"] = recs
            rec_table = build_general_recommendation_response(recs, state)
        state["recommendation_offset"] = len(recs)
        response = ask_openrouter(
            user_message, state,
            "MIXED QUESTION INSTRUCTIONS:\n"
            "1. Briefly answer the general question part (2–3 sentences).\n"
            "2. Then present the Python college data table below exactly as-is.\n\n"
            f"PYTHON COLLEGE DATA TABLE:\n{rec_table}",
            chat_history,
        )
        return done(response)

    # ── DIRECT RECOMMENDATION & STATE UPDATES ────────────────────
    if is_rec or state.get("district") is not None or state.get("branch") is not None or state.get("ownership") is not None:
        state["recommendation_offset"] = 0

        # Cutoff is present, community is NOT set → ask for community deterministically (never assume OC)
        if state.get("cutoff") is not None and state.get("category") is None:
            prefs = []
            if state.get("branches") or state.get("branch"):
                prefs.append(f"for **{_display_branches(state.get('branches'), state.get('branch'))}**")
            if state.get("districts") or state.get("district"):
                d_txt = ", ".join(state["districts"]) if state.get("districts") else state.get("district")
                prefs.append(f"in **{d_txt}**")
            pref_text = f" {' '.join(prefs)}" if prefs else ""
            msg = f"Got it — your TNEA cutoff is **{state['cutoff']:g}**{pref_text}.\n\n{_CAT_PROMPT}"
            if combined_notice:
                msg = combined_notice + "\n\n" + msg
            return done(msg)

        # Community set without cutoff and no active browse filters → ask for cutoff deterministically
        if state.get("cutoff") is None and state.get("category") is not None and not (
            state.get("districts") or state.get("district") or state.get("branches") or state.get("branch") or state.get("ownership") or state.get("autonomous") is not None
        ):
            return done(
                f"Got it — your community category is set to **{COMMUNITY_DISPLAY.get(state['category'], state['category'])}**.\n\n"
                "Please share your **TNEA cutoff** (e.g. `160`) or your **Maths, Physics, Chemistry** marks so I can show matching colleges."
            )

        # Personalised — cutoff + category both available
        if state.get("cutoff") is not None and state.get("category") is not None:
            if state.get("_guided_mode") and state.get("_confirmed"):
                resp, top_recs = build_guided_recommendations(state, initial_limit=3)
            else:
                resp, top_recs = build_tiered_response(state)
                state["recommendation_offset"] = state.get("limit", 10)
            state["last_recommendations"] = top_recs
            if combined_notice:
                resp = combined_notice + "\n\n" + resp
            return done(resp)

        # No cutoff → general top colleges (if community was just updated without cutoff, note it)
        lim  = state.get("limit", 10)
        eff_dists = list(state.get("districts") or ([state["district"]] if state.get("district") else []))
        if state.get("nearby_districts") and eff_dists:
            for d in list(eff_dists):
                for nb in get_nearby_districts(d):
                    if nb not in eff_dists:
                        eff_dists.append(nb)
        recs = get_general_colleges(
            district=state.get("district"),
            branch=state.get("branch"),
            college_type=state.get("college_type"),
            ownership=state.get("ownership"),
            autonomous=state.get("autonomous"),
            limit=lim,
            districts=eff_dists or None,
            branches=state.get("branches"),
        )
        state["last_recommendations"] = recs
        state["recommendation_offset"] = len(recs)
        resp = build_general_recommendation_response(recs, state)
        if state.get("category") is not None:
            resp = (
                f"*Saved community: **{COMMUNITY_DISPLAY.get(state['category'], state['category'])}**. "
                "Share your cutoff (e.g. `160`) for personalised results.*\n\n" + resp
            )
        if combined_notice:
            resp = combined_notice + "\n\n" + resp
        return done(resp)

    # ── GROUNDED RAG FALLBACK / GENERAL TNEA KNOWLEDGE ──────────────
    if routed.intent in rag_intents:
        return _answer_via_rag()

    # ── FALLBACK → OPENROUTER ────────────────────────────────────
    response = ask_openrouter(
        user_message, state,
        "No specific college data for this query. "
        "Answer from general TNEA knowledge. Do not invent college names or data.",
        chat_history,
    )
    return done(response)
