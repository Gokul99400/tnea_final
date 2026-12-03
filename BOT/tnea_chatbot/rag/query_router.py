"""Deterministic query router, normalizer, and conversation-aware query processor."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Sequence, Tuple


# 8 canonical routes required by Part 7 Section 17
STRUCTURED_COLLEGE_QUERY = "STRUCTURED_COLLEGE_QUERY"
CUTOFF_QUERY = "CUTOFF_QUERY"
POLICY_KNOWLEDGE_QUERY = "POLICY_KNOWLEDGE_QUERY"
PROCEDURE_QUERY = "PROCEDURE_QUERY"
DOCUMENT_REQUIREMENT_QUERY = "DOCUMENT_REQUIREMENT_QUERY"
HYBRID_QUERY = "HYBRID_QUERY"
GENERAL_QUERY = "GENERAL_QUERY"
OUT_OF_SCOPE_QUERY = "OUT_OF_SCOPE_QUERY"

RAG_ROUTES = {
    POLICY_KNOWLEDGE_QUERY,
    PROCEDURE_QUERY,
    DOCUMENT_REQUIREMENT_QUERY,
    HYBRID_QUERY,
}


@dataclass
class ProcessedQuery:
    original_query: str
    normalized_query: str
    resolved_query: str
    route: str
    admission_year: Optional[int] = None
    compare_years: bool = False
    topics: List[str] = field(default_factory=list)
    communities: List[str] = field(default_factory=list)
    language: str = "en"
    is_followup: bool = False
    has_structured_part: bool = False
    has_knowledge_part: bool = False
    clarification_needed: Optional[str] = None


_SPELLING_CORRECTIONS = {
    "counsling": "counselling",
    "counseling": "counselling",
    "counsiling": "counselling",
    "eligiblity": "eligibility",
    "eligibiltiy": "eligibility",
    "eligble": "eligible",
    "certficate": "certificate",
    "certficates": "certificates",
    "certificte": "certificate",
    "allottment": "allotment",
    "allotement": "allotment",
    "verfication": "verification",
    "varification": "verification",
    "registraton": "registration",
    "regestration": "registration",
    "reservaton": "reservation",
    "documnts": "documents",
    "documnets": "documents",
    "docuemnts": "documents",
    "marksheet": "mark sheet",
    "marksheets": "mark sheets",
    "tahsildhar": "tahsildar",
    "normlization": "normalization",
    "normalisaton": "normalisation",
    "supplimentary": "supplementary",
    "vilupuram": "viluppuram",
    "kanyakumari": "kanniyakumari",
}

_TANGLISH_REPLACEMENTS: List[Tuple[str, str]] = [
    (r"\benna\b", "what"),
    (r"\bepdi\b|\beppadi\b", "how"),
    (r"\beppo\b|\beppothu\b", "when"),
    (r"\bvenum\b|\bthevai\b", "required"),
    (r"\bpannanum\b|\bseiyanum\b", "to do"),
    (r"\bsollu\b|\bsollunga\b", "explain"),
    (r"\bpathi\b", "about"),
    (r"\bnaan\b", "i"),
    (r"\byenga\b|\benga\b", "where"),
    (r"\bkidaikuma\b|\bkidaikum\b", "available"),
]

_ABBREVIATION_EXPANSIONS: Dict[str, str] = {
    "tfc": "TNEA Facilitation Centre (TFC)",
    "dote": "Directorate of Technical Education (DoTE)",
    "tfw": "AICTE Tuition Fee Waiver (TFW)",
    "oci": "Overseas Citizen of India (OCI)",
    "pio": "Persons of Indian Origin (PIO)",
    "pwd": "Persons with Benchmark Disabilities (PwD)",
    "esm": "Ex-Servicemen",
    "hsc": "HSC (+2 / Class 12)",
    "mbc": "Most Backward Class (MBC & DNC)",
    "bcm": "Backward Class Muslim (BCM)",
    "sca": "Scheduled Caste Arunthathiyars (SCA)",
    "oc": "Open Competition (OC)",
}

_COMMUNITY_SYNONYMS: List[Tuple[str, str]] = [
    (r"\bmbc\s*/\s*dnc\b|\bmost\s+backward\b|\bdnc\b|\bmbc\b", "MBC"),
    (r"\bbcm\b|\bbackward\s+class\s+muslim\b", "BCM"),
    (r"\bbc\b|\bbackward\s+class\b", "BC"),
    (r"\bsca\b|\barunthathiyar\b", "SCA"),
    (r"\bsc\b|\bscheduled\s+caste\b", "SC"),
    (r"\bst\b|\bscheduled\s+tribe\b", "ST"),
    (r"\boc\b|\bopen\s+category\b|\bopen\s+competition\b|\bgeneral\s+category\b", "OC"),
]

_TOPIC_PATTERNS: List[Tuple[str, str]] = [
    ("documents", r"\b(?:documents?|certificates?|mark\s*sheets?|nativity|community\s+certificate|transfer\s+certificate|tc\b|income\s+certificate|first\s+graduate|upload|photo|signature)\b"),
    ("certificate_verification", r"\b(?:certificate\s+verification|verify\s+certificates?|tfc|facilitation\s+cent(?:er|re)s?)\b"),
    ("registration", r"\b(?:registr(?:ation|er)|register|apply\s+online|application\s+fee|registration\s+fee|how\s+to\s+apply)\b"),
    ("choice_filling", r"\b(?:choice\s+filling|lock(?:ing)?\s+choices?|order\s+of\s+choices?|add(?:ing)?\s+choices?)\b"),
    ("seat_allotment", r"\b(?:seat\s+allotment|tentative\s+allotment|provisional\s+allotment|accept\s+and\s+join|accept\s+and\s+upward|decline\s+and\s+upward|upward\s+movement|sliding|confirmation\s+options?|report(?:ing)?\s+to\s+(?:the\s+)?college|refund|initial\s+deposit)\b"),
    ("counselling_procedure", r"\b(?:counselling\s+(?:process|procedure|steps|stages|rounds)|rounds?\s+of\s+counselling|supplementary\s+counselling|random\s+number|rank\s+list|grievances?|schedule|dates?)\b"),
    ("eligibility", r"\b(?:eligib(?:le|ility)|qualifying\s+exam|nativity|minimum\s+(?:marks|percentage|average)|improvement\s+marks|other\s+state|srilankan|sri\s+lankan|oci|pio|age\s+limit|marine\s+engineering|mining\s+engineering)\b"),
    ("reservation", r"\b(?:reservation|quota|7\.5\s*%|7\.5\s+percent|govt\s+school|government\s+school|special\s+reservation|sports\s+quota|ex[\s-]?servicem[ae]n|differently\s+abled|disabilit(?:y|ies)|benchmark|pwd|vocational\s+stream|communal)\b"),
    ("normalization_selection", r"\b(?:normali[sz](?:ation|e)|inter[\s-]?se\s+merit|tie[\s-]?break(?:er|ing)?|cbse\s+normali|mode\s+of\s+selection|cutoff\s+(?:formula|calculation))\b"),
    ("fee_concession", r"\b(?:tuition\s+fee\s+waiver|tfw|post[\s-]?matric\s+scholarship|first\s+graduate\s+(?:fee|concession)|7\.5%\s+fee|fee\s+waiver|fee\s+concession)\b"),
    ("barch_bplan", r"\b(?:b\.?\s*arch|architecture|b\.?\s*plan|nata)\b"),
    ("tnea_overview", r"\b(?:what\s+is\s+tnea|tnea\s+full\s+form|what\s+does\s+tnea|about\s+tnea|participating\s+institutions|anna\s+university|annamalai\s+university|sandwich\s+course)\b"),
]

_STRUCTURED_COLLEGE_PATTERNS = [
    r"\b(?:show|list|find|suggest|recommend|give|search|get)\b.*\b(?:colleges?|options?|seats?\s+in)\b",
    r"\b(?:which|what)\b.*\b(?:colleges?|engineering\s+colleges?)\b.*\b(?:available|can\s+i\s+get|in\s+[a-z]+)\b",
    r"\bcolleges?\s+(?:in|near|at|for|with)\b",
    r"\bcollege\s+code\s*\d{3,6}\b",
    r"\bcompare\b.*\b(?:and|vs|with)\b",
    r"\b(?:show|list)\s+all\s+(?:branches?|districts?)\b",
]

_CUTOFF_STRUCTURED_PATTERNS = [
    r"\b(?:historical\s+)?(?:oc|bc|bcm|mbc|sc|sca|st)\s+cutoff\b",
    r"\bcutoff\s+(?:for|of)\s+(?:college|code)\b",
    r"\b(?:closing|previous|last\s+year)\s+cutoff\b.*\b(?:college|code|\d{4})\b",
    r"\bcan\s+i\s+get\b.*\bwith\s+\d+(?:\.\d+)?\b",
    r"\bmaths?\s*[:=]?\s*\d+.*physics\s*[:=]?\s*\d+.*chem(?:istry)?\s*[:=]?\s*\d+\b",
]

_OUT_OF_SCOPE_PATTERNS = [
    r"\b(?:weather|forecast|temperature|cricket|football|ipl|movie|film|recipe|cook(?:ing)?|stock\s+price|bitcoin|crypto|bus\s+timing|train\s+schedule|flight\s+status|politics|election)\b",
]

_FOLLOWUP_PATTERNS = [
    r"^(?:explain\s+more|tell\s+me\s+more|more\s+details?|elaborate|continue|go\s+on)\b",
    r"^(?:what\s+about|how\s+about)\b",
    r"^(?:is\s+there\s+another\s+method|any\s+other\s+way|what\s+else|and\s+for)\b",
]


def normalize_query_text(text: str) -> Tuple[str, str]:
    """Normalize whitespace, fix safe spelling errors, and detect Tanglish."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    low = cleaned.lower()

    is_tanglish = False
    for pat, repl in _TANGLISH_REPLACEMENTS:
        if re.search(pat, low):
            is_tanglish = True
            low = re.sub(pat, repl, low)

    tokens = cleaned.split(" ")
    corrected_tokens: List[str] = []
    for tok in tokens:
        stripped = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", tok)
        key = stripped.lower()
        if key in _SPELLING_CORRECTIONS:
            repl = _SPELLING_CORRECTIONS[key]
            corrected_tokens.append(tok.lower().replace(key, repl))
        else:
            corrected_tokens.append(tok)

    normalized = " ".join(corrected_tokens)
    if is_tanglish:
        for pat, repl in _TANGLISH_REPLACEMENTS:
            normalized = re.sub(pat, repl, normalized, flags=re.I)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized, ("tanglish" if is_tanglish else "en")


def extract_query_admission_year(text: str) -> Optional[int]:
    m = re.search(r"\b(20\d{2})\b", text or "")
    if not m:
        return None
    year = int(m.group(1))
    if 2015 <= year <= 2035:
        return year
    return None


def is_year_comparison_query(text: str) -> bool:
    t = (text or "").lower()
    if re.search(r"\b(?:difference|compare|changes?|changed)\b.*\b(?:old|previous|earlier|last\s+year|20\d{2})\b", t):
        return True
    years = re.findall(r"\b(20\d{2})\b", t)
    return len(set(years)) >= 2


def extract_topics(text: str) -> List[str]:
    t = (text or "").lower()
    hits = [name for name, pat in _TOPIC_PATTERNS if re.search(pat, t, re.I)]
    return hits


def extract_communities(text: str) -> List[str]:
    t = (text or "").lower()
    found: List[str] = []
    for pat, canon in _COMMUNITY_SYNONYMS:
        if re.search(pat, t, re.I) and canon not in found:
            found.append(canon)
    return found


def expand_for_retrieval(query: str) -> str:
    """Append safe domain expansions for retrieval without altering user question semantics."""
    q_low = query.lower()
    expansions: List[str] = []
    for abbr, full in _ABBREVIATION_EXPANSIONS.items():
        if re.search(rf"\b{re.escape(abbr)}\b", q_low) and full.lower() not in q_low:
            expansions.append(full)
    if not expansions:
        return query
    return f"{query} ({'; '.join(expansions[:3])})"


def _find_previous_knowledge_context(chat_history: Optional[Sequence[Dict]]) -> Tuple[Optional[str], Optional[int]]:
    """Inspect recent non-private user turns for topic and explicit year without leaking filters."""
    if not chat_history:
        return None, None
    user_msgs = [
        str(m.get("content", "")).strip()
        for m in chat_history
        if m.get("role") == "user" and not m.get("local_private")
    ]
    if not user_msgs:
        return None, None
    for prev in reversed(user_msgs[-4:]):
        prev_topics = extract_topics(prev)
        prev_year = extract_query_admission_year(prev)
        if prev_topics or prev_year:
            return prev, prev_year
    return user_msgs[-1], None


def route_query(
    user_query: str,
    chat_history: Optional[Sequence[Dict]] = None,
    has_structured_college_signal: Optional[bool] = None,
    has_structured_cutoff_signal: Optional[bool] = None,
) -> ProcessedQuery:
    """Classify a user message into one of the 8 deterministic RAG/structured routes."""
    normalized, lang = normalize_query_text(user_query)
    q_low = normalized.lower()

    if any(re.search(p, q_low, re.I) for p in _OUT_OF_SCOPE_PATTERNS) and "tnea" not in q_low and "engineering" not in q_low:
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=normalized,
            route=OUT_OF_SCOPE_QUERY,
            language=lang,
        )

    explicit_year = extract_query_admission_year(normalized)
    compare_years = is_year_comparison_query(normalized)
    topics = extract_topics(normalized)
    communities = extract_communities(normalized)

    is_followup = any(re.search(p, q_low, re.I) for p in _FOLLOWUP_PATTERNS) and len(normalized.split()) <= 10
    resolved_query = normalized
    resolved_year = explicit_year

    if is_followup:
        prev_text, prev_year = _find_previous_knowledge_context(chat_history)
        if prev_text:
            if explicit_year is not None:
                # User explicitly changed year (e.g. "What about the 2026 rules?") -> never reuse old year
                prev_without_year = re.sub(r"\b20\d{2}\b", "", prev_text).strip()
                resolved_query = f"{prev_without_year} — {normalized}".strip(" —")
            else:
                resolved_query = f"{prev_text} — {normalized}"
                if resolved_year is None and prev_year is not None:
                    resolved_year = prev_year
            if not topics:
                topics = extract_topics(resolved_query)

    # Detect structured college/cutoff signals deterministically
    r_low = resolved_query.lower()
    if has_structured_cutoff_signal is None:
        has_structured_cutoff_signal = any(re.search(p, q_low, re.I) for p in _CUTOFF_STRUCTURED_PATTERNS)
    if has_structured_college_signal is None:
        has_structured_college_signal = any(re.search(p, q_low, re.I) for p in _STRUCTURED_COLLEGE_PATTERNS)

    # Pure cutoff queries ("What is the historical BC cutoff for college code 1234?")
    if has_structured_cutoff_signal and not any(t in {"documents", "certificate_verification", "choice_filling", "seat_allotment", "registration"} for t in topics):
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=resolved_query,
            route=CUTOFF_QUERY,
            admission_year=resolved_year,
            compare_years=compare_years,
            topics=topics,
            communities=communities,
            language=lang,
            is_followup=is_followup,
            has_structured_part=True,
            has_knowledge_part=False,
        )

    # Determine knowledge sub-intent
    has_doc_topic = "documents" in topics or "certificate_verification" in topics
    has_proc_topic = any(t in {"registration", "choice_filling", "seat_allotment", "counselling_procedure"} for t in topics)
    has_policy_topic = any(t in {"eligibility", "reservation", "normalization_selection", "fee_concession", "barch_bplan", "tnea_overview"} for t in topics) or compare_years
    has_knowledge = has_doc_topic or has_proc_topic or has_policy_topic

    # Check if purely general non-policy career/branch comparison ("CSE vs ECE", "hi")
    if re.search(r"\b(cse|ece|eee|mech|mechanical|civil|it|aiml|aids)\s+(?:vs|or|versus)\s+(cse|ece|eee|mech|mechanical|civil|it|aiml|aids)\b", q_low):
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=resolved_query,
            route=GENERAL_QUERY,
            admission_year=resolved_year,
            topics=topics,
            communities=communities,
            language=lang,
            has_structured_part=False,
            has_knowledge_part=False,
        )

    # Hybrid: both structured college search AND knowledge question
    if has_structured_college_signal and has_knowledge:
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=expand_for_retrieval(resolved_query),
            route=HYBRID_QUERY,
            admission_year=resolved_year,
            compare_years=compare_years,
            topics=topics,
            communities=communities,
            language=lang,
            is_followup=is_followup,
            has_structured_part=True,
            has_knowledge_part=True,
        )

    if has_structured_college_signal and not has_knowledge:
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=resolved_query,
            route=STRUCTURED_COLLEGE_QUERY,
            admission_year=resolved_year,
            topics=topics,
            communities=communities,
            language=lang,
            is_followup=is_followup,
            has_structured_part=True,
            has_knowledge_part=False,
        )

    if has_doc_topic:
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=expand_for_retrieval(resolved_query),
            route=DOCUMENT_REQUIREMENT_QUERY,
            admission_year=resolved_year,
            compare_years=compare_years,
            topics=topics,
            communities=communities,
            language=lang,
            is_followup=is_followup,
            has_structured_part=False,
            has_knowledge_part=True,
        )

    if has_proc_topic:
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=expand_for_retrieval(resolved_query),
            route=PROCEDURE_QUERY,
            admission_year=resolved_year,
            compare_years=compare_years,
            topics=topics,
            communities=communities,
            language=lang,
            is_followup=is_followup,
            has_structured_part=False,
            has_knowledge_part=True,
        )

    if has_policy_topic or "tnea" in r_low or re.search(r"\b(?:official\s+documents?|official\s+sources?|brochure|notification)\b", r_low):
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=expand_for_retrieval(resolved_query),
            route=POLICY_KNOWLEDGE_QUERY,
            admission_year=resolved_year,
            compare_years=compare_years,
            topics=topics,
            communities=communities,
            language=lang,
            is_followup=is_followup,
            has_structured_part=False,
            has_knowledge_part=True,
        )

    # Generic greetings / career questions -> GENERAL_QUERY
    if q_low in {"hi", "hello", "hey", "vanakkam", "help"} or re.search(r"\b(?:jobs?\s+after|salary\s+after|career\s+after|is\s+cse\s+difficult)\b", q_low):
        return ProcessedQuery(
            original_query=user_query,
            normalized_query=normalized,
            resolved_query=resolved_query,
            route=GENERAL_QUERY,
            admission_year=resolved_year,
            topics=topics,
            communities=communities,
            language=lang,
        )

    # Ambiguous follow-up or unrecognized TNEA-adjacent question -> try knowledge RAG with abstention guard
    return ProcessedQuery(
        original_query=user_query,
        normalized_query=normalized,
        resolved_query=expand_for_retrieval(resolved_query),
        route=POLICY_KNOWLEDGE_QUERY if "?" in user_query or len(normalized.split()) >= 4 else GENERAL_QUERY,
        admission_year=resolved_year,
        compare_years=compare_years,
        topics=topics,
        communities=communities,
        language=lang,
        is_followup=is_followup,
        has_knowledge_part=("?" in user_query or len(normalized.split()) >= 4),
    )
