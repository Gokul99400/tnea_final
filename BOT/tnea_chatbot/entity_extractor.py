"""Deterministic entity extraction for the Stage 4 conversational layer."""

from __future__ import annotations

from dataclasses import dataclass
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
    ("CSE", ("cse", "computer science")),
    ("CSE_AIML", ("cse ai", "ai and ml", "ai & ml", "artificial intelligence and machine learning")),
    ("CSE_DS", ("cse data science", "computer science data science")),
    ("AI_DS", ("ai & ds", "ai and ds", "artificial intelligence and data science")),
    ("IT", ("it", "information technology")),
    ("ECE", ("ece", "electronics and communication")),
    ("EEE", ("eee", "electrical and electronics")),
    ("VLSI", ("vlsi",)),
    ("MECH", ("mechanical",)),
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

    branches: List[str] = []
    branch_spans: List[str] = []
    for branch, aliases in BRANCH_ALIASES:
        for alias in aliases:
            match = re.search(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", low)
            if match:
                if branch not in branches:
                    branches.append(branch)
                    branch_spans.append(match.group(0))
                break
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
