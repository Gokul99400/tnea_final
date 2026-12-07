"""Deterministic entity extraction for the Stage 4 conversational layer."""

from __future__ import annotations

from dataclasses import dataclass
import difflib
from typing import Dict, Iterable, List, Optional
import re


COMMUNITIES = {
    "oc": "OC", "open": "OC", "open category": "OC",
    "bc": "BC", "backward": "BC", "backward class": "BC",
    "bcm": "BCM", "backward class muslim": "BCM",
    "mbc": "MBC", "mbc/dnc": "MBC", "dnc": "MBC", "most backward": "MBC",
    "sc": "SC", "scheduled caste": "SC",
    "sca": "SCA", "arunthathiyar": "SCA",
    "st": "ST", "scheduled tribe": "ST",
}

DISTRICTS = (
    "Ariyalur", "Chengalpattu", "Chennai", "Coimbatore", "Cuddalore",
    "Dharmapuri", "Dindigul", "Erode", "Kallakurichi", "Kancheepuram",
    "Kanniyakumari", "Karur", "Krishnagiri", "Madurai", "Mayiladuthurai",
    "Nagapattinam", "Namakkal", "Perambalur", "Pudukkottai",
    "Ramanathapuram", "Ranipet", "Salem", "Sivagangai", "Tenkasi",
    "Thanjavur", "The Nilgiris", "Theni", "Thoothukudi", "Tiruchirappalli",
    "Tirunelveli", "Tirupathur", "Tiruppur", "Tiruvallur",
    "Tiruvannamalai", "Tiruvarur", "Vellore", "Viluppuram", "Virudhunagar",
)

BOARD_ALIASES = (
    ("CBSE", ("cbse",)),
    ("ICSE", ("icse",)),
    ("VOCATIONAL", ("vocational",)),
    ("TN_STATE", ("tamil nadu", "tn state", "state board")),
)

BRANCH_ALIASES = (
    ("CSE_AIML", ("cse ai", "cse (ai & ml)", "ai and ml", "ai & ml", "artificial intelligence and machine learning")),
    ("CSE_DS", ("cse data science", "computer science data science")),
    ("AI_DS", ("ai & ds", "ai and ds", "artificial intelligence and data science")),
    ("CSE", ("cse", "computer science and engineering", "computer science")),
    ("IT", ("it", "information technology")),
    ("ECE", ("ece", "electronics and communication engineering", "electronics and communication")),
    ("EEE", ("eee", "electrical and electronics engineering", "electrical and electronics")),
    ("VLSI", ("vlsi",)),
    ("INDUSTRIAL_BIOTECH", ("industrial biotechnology", "industrial bio technology")),
    ("BIOTECH_BIOCHEM", ("biotechnology and biochemical engineering", "bio technology and bio chemical engineering")),
    ("BIOMED", ("biomedical engineering", "bio medical engineering", "biomedical", "bio medical")),
    ("BIOTECH", ("biotechnology", "bio technology", "biotech", "bio tech", "bio")),
    ("CHEMICAL", ("chemical engineering", "chemical engineer", "chemical engg", "chemical eng.", "chemical")),
    ("CHEMICAL", ("chemcical enginerring", "chemical enginerring", "chemcial engg", "chemcal engineering")),
    ("CIVIL", ("civil engineering", "civil")),
    ("MECH", ("mechanical engineering", "mechanical", "mech")),
    ("AERONAUTICAL", ("aeronautical engineering", "aeronautical", "aero")),
    ("AEROSPACE", ("aerospace engineering", "aerospace")),
    ("AUTOMOBILE", ("automobile engineering", "automobile")),
)


@dataclass
class ExtractedEntity:
    value: object
    confidence: float
    span: str
    status: str = "known"
    requires_confirmation: bool = False

    def as_dict(self) -> Dict:
        return {
            "value": self.value,
            "confidence": self.confidence,
            "span": self.span,
            "status": self.status,
            "requires_confirmation": self.requires_confirmation,
        }


@dataclass
class ExtractionResult:
    entities: Dict[str, ExtractedEntity]
    original_text: str

    def as_dict(self) -> Dict[str, Dict]:
        return {name: entity.as_dict() for name, entity in self.entities.items()}


def _single_number(text: str, pattern: str) -> Optional[ExtractedEntity]:
    match = re.search(pattern, text, re.I)
    if not match:
        return None
    try:
        value = float(match.group(1))
    except (TypeError, ValueError):
        return None
    return ExtractedEntity(value=value, confidence=0.98, span=match.group(0))


def extract_entities(text: str) -> ExtractionResult:
    original = str(text or "")
    low = re.sub(r"\s+", " ", original.lower().strip())
    entities: Dict[str, ExtractedEntity] = {}

    cutoff = _single_number(
        original,
        r"\b(?:cut[\s-]?off|tnea\s+cut[\s-]?off)\b\s*(?:is|=|:)?\s*(-?\d+(?:\.\d+)?)",
    )
    if cutoff and 0 <= cutoff.value <= 200:
        entities["cutoff"] = cutoff

    pcm = {}
    for field, labels in (
        ("maths", ("math", "maths", "mathematics")),
        ("physics", ("physics", "phy")),
        ("chemistry", ("chemistry", "chem")),
    ):
        pattern = r"(?:\b" + "|".join(re.escape(label) for label in labels) + r"\b)\s*(?:is|=|:)?\s*(-?\d+(?:\.\d+)?)"
        match = re.search(pattern, low)
        if match:
            value = float(match.group(1))
            pcm[field] = ExtractedEntity(value=value, confidence=0.96, span=match.group(0))
    if pcm:
        entities.update(pcm)

    for alias, forms in COMMUNITY_ALIASES().items():
        for form in forms:
            match = re.search(r"(?<![a-z])" + re.escape(form) + r"(?![a-z])", low)
            if match:
                entities["community"] = ExtractedEntity(alias, 0.99, match.group(0))
                break
        if "community" in entities:
            break

    for district in DISTRICTS:
        if re.search(r"(?<![a-z])" + re.escape(district.lower()) + r"(?![a-z])", low):
            entities.setdefault(
                "district",
                ExtractedEntity(district, 0.97, district),
            )
    if "district" not in entities:
        district_stop_words = {
            "college", "colleges", "district", "engineering", "branch", "branches",
            "cutoff", "marks", "government", "private", "options", "courses",
            "details", "compare", "explain", "chemical", "petroleum", "mechanical",
        }
        best_matches = {}
        for word in re.findall(r"[a-z]+", low):
            if len(word) < 5 or word in district_stop_words:
                continue
            matches = sorted(
                (
                    (district, difflib.SequenceMatcher(None, word, district.lower()).ratio())
                    for district in DISTRICTS
                ),
                key=lambda item: item[1],
                reverse=True,
            )
            if matches and matches[0][1] >= 0.72:
                best_matches[matches[0][0]] = max(
                    best_matches.get(matches[0][0], 0.0),
                    matches[0][1],
                )
        if best_matches:
            ranked_districts = sorted(best_matches.items(), key=lambda item: item[1], reverse=True)
            if len(ranked_districts) == 1 or ranked_districts[0][1] - ranked_districts[1][1] >= 0.06:
                district = ranked_districts[0][0]
                entities["district"] = ExtractedEntity(district, ranked_districts[0][1], district)

    branch_hits = []
    for branch, aliases in BRANCH_ALIASES:
        for alias in aliases:
            match = re.search(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", low)
            if match:
                branch_hits.append((len(alias), match.start(), match.end(), branch, match.group(0)))
    branch_hits.sort(key=lambda item: (-item[0], item[1]))
    occupied = []
    ordered_branches = []
    for _, start, end, branch, span_txt in branch_hits:
        if any(s <= start < e or s < end <= e for s, e in occupied):
            continue
        occupied.append((start, end))
        ordered_branches.append((start, branch, span_txt))
    ordered_branches.sort(key=lambda item: item[0])
    branches = list(dict.fromkeys(b for _, b, _ in ordered_branches))
    branch_spans = [s for _, _, s in ordered_branches]
    if branches:
        entities["branches"] = ExtractedEntity(
            branches,
            0.95,
            ", ".join(branch_spans),
        )

    for board, aliases in BOARD_ALIASES:
        for alias in aliases:
            match = re.search(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", low)
            if match:
                entities["board"] = ExtractedEntity(board, 0.99, match.group(0))
                break
        if "board" in entities:
            break

    year_match = re.search(r"\b(20\d{2})\b", original)
    if year_match and re.search(r"\b(?:cutoff|admission|counselling|counseling|historical|tnea)\b", low):
        entities["admission_year"] = ExtractedEntity(year_match.group(1), 0.97, year_match.group(0))

    college_code = re.search(r"\b(?:college\s+(?:code\s*)?|code\s*[:#]?\s*)?(\d{4,6})\b", low)
    if college_code:
        span = college_code.group(0)
        value = college_code.group(1)
        if "cutoff" not in entities:
            entities["college_code"] = ExtractedEntity(value, 0.93, span)

    if re.search(r"\bgovernment\s+aided\b|\bgovernment[- ]aided\b", low):
        entities["ownership"] = ExtractedEntity("Government Aided", 0.98, "government aided")
    elif re.search(r"\bgovernment\b|\bgovt\b", low):
        entities["ownership"] = ExtractedEntity("Government", 0.98, "government")
    elif re.search(r"\bself[- ]?financ(?:ing|e)\b|\bprivate\b", low):
        entities["ownership"] = ExtractedEntity("Self Financing", 0.97, "private")

    if re.search(r"\bnon[- ]?autonomous\b", low):
        entities["autonomous"] = ExtractedEntity(False, 0.98, "non-autonomous")
    elif re.search(r"\bautonomous\b", low):
        entities["autonomous"] = ExtractedEntity(True, 0.98, "autonomous")

    if re.search(r"\b(?:skip|dont\s+know|do\s+not\s+know|not\s+provided)\b", low):
        entities["cutoff_status"] = ExtractedEntity(
            "skipped" if re.search(r"\bski?p\b", low) else "unknown",
            0.95,
            re.search(r"\b(?:skip|dont\s+know|do\s+not\s+know|not\s+provided)\b", low).group(0),
        )

    return ExtractionResult(entities=entities, original_text=original)


def COMMUNITY_ALIASES() -> Dict[str, Iterable[str]]:
    return {
        "OC": ("oc", "open category", "open competition", "general category"),
        "BC": ("bc", "backward class"),
        "BCM": ("bcm", "backward class muslim"),
        "MBC": ("mbc/dnc", "mbc dnc", "mbc", "dnc", "most backward"),
        "SC": ("sc", "scheduled caste"),
        "SCA": ("sca", "arunthathiyar"),
        "ST": ("st", "scheduled tribe"),
    }
