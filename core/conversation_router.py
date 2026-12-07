"""Deterministic conversational intent routing for Stage 4."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional
import re

from core.entity_extractor import extract_entities


INTENTS = (
    "GREETING", "GOODBYE", "GENERAL_TNEA_QUESTION", "ELIGIBILITY_QUERY",
    "COUNSELLING_PROCEDURE_QUERY", "DOCUMENT_REQUIREMENT_QUERY", "CUTOFF_QUERY",
    "COLLEGE_SEARCH", "BRANCH_SEARCH", "DISTRICT_SEARCH", "COLLEGE_COMPARISON",
    "COMMUNITY_SELECTION", "BRANCH_SELECTION", "DISTRICT_SELECTION",
    "MARKS_COLLECTION", "PROFILE_CORRECTION", "FOLLOW_UP_QUERY",
    "MORE_RESULTS", "FILTER_CHANGE", "RESULT_EXPLANATION", "HELP_REQUEST",
    "OUT_OF_SCOPE", "AMBIGUOUS_QUERY", "RESET_CONVERSATION", "UNDO_CHANGE",
)


@dataclass
class RoutedIntent:
    intent: str
    confidence: float
    entities: Dict
    reason: str


def route_conversation(text: str, context: Optional[Dict] = None) -> RoutedIntent:
    low = re.sub(r"\s+", " ", (text or "").lower().strip())
    context = context or {}
    extraction = extract_entities(text)
    entities = extraction.as_dict()

    if low in {"reset", "reset chat", "start over", "start again", "new chat", "clear conversation"}:
        return RoutedIntent("RESET_CONVERSATION", 1.0, entities, "explicit reset phrase")
    if re.search(r"\bundo\b|\brevert\b", low):
        return RoutedIntent("UNDO_CHANGE", 0.99, entities, "explicit undo phrase")
    if re.fullmatch(r"(?:hi|hello|hey|good\s+(?:morning|afternoon|evening))", low):
        return RoutedIntent("GREETING", 1.0, entities, "greeting")
    if re.search(r"\b(?:bye|goodbye|see you)\b", low):
        return RoutedIntent("GOODBYE", 1.0, entities, "goodbye")
    if re.search(r"\b(?:weather|movie|recipe|cricket|politics|bitcoin)\b", low):
        return RoutedIntent("OUT_OF_SCOPE", 0.99, entities, "out-of-scope phrase")
    if re.search(r"\bi\s+(?:don'?t|do\s+not)\s+know\s+(?:my\s+)?cutoff\b", low):
        return RoutedIntent("FOLLOW_UP_QUERY", 0.99, entities, "cutoff assistance request")

    if re.search(r"\b(?:more\s+information\s+about\s+tnea|which\s+is\s+better|what\s+is\s+better|more\s+beneficial|better\s+between|vs|versus)\b", low):
        if re.search(r"\bwhich\s+is\s+better|better\s+between|vs|versus\b", low):
            return RoutedIntent("GENERAL_TNEA_QUESTION", 0.93, entities, "academic comparison")
        return RoutedIntent("GENERAL_TNEA_QUESTION", 0.90, entities, "information request")
    if re.search(r"\b(?:show|give|view|get|next)\s+(?:more|next)\b|^(?:more|next)\s*(?:colleges?|options?|results?)?$", low):
        return RoutedIntent("MORE_RESULTS", 1.0, entities, "explicit more-results phrase")
    if re.search(r"\bcompare\b|^\s*(?:first|second|1|2)\s*(?:and|vs)\s*(?:second|two|2)\b", low):
        return RoutedIntent("COLLEGE_COMPARISON", 0.99, entities, "comparison request")
    if re.search(r"\b(?:explain|why|what about this|details? of)\b", low):
        if re.search(r"\b(?:college|option|first|second|third|rank|result)\b", low):
            return RoutedIntent("RESULT_EXPLANATION", 0.97, entities, "result explanation")

    if re.search(r"\b(?:actually|i meant|not \w+|change|correct|remove|add)\b", low):
        if re.search(r"\bcutoff|category|community|branch|district|board|college type|ownership|autonomous\b", low):
            return RoutedIntent("PROFILE_CORRECTION", 0.99, entities, "explicit correction")
        if re.search(r"\bfilter|preference\b", low):
            return RoutedIntent("FILTER_CHANGE", 0.99, entities, "explicit filter change")

    if re.search(r"\b(?:what about|how about)\b", low):
        return RoutedIntent("FOLLOW_UP_QUERY", 0.96, entities, "contextual what-about follow-up")
    if re.search(r"\b(?:go back|previous|back to)\b", low):
        return RoutedIntent("FOLLOW_UP_QUERY", 0.90, entities, "contextual go-back request")

    if re.search(r"\b(?:documents?|certificates?|nativity|transfer certificate|community certificate)\b", low):
        return RoutedIntent("DOCUMENT_REQUIREMENT_QUERY", 0.98, entities, "document phrase")
    if re.search(r"\b(?:counselling process|counseling process|choice filling|seat allotment|allotment|rounds?)\b", low):
        return RoutedIntent("COUNSELLING_PROCEDURE_QUERY", 0.98, entities, "procedure phrase")
    if re.search(r"\b(?:can i get|eligib|chance|qualif)\b", low):
        return RoutedIntent("ELIGIBILITY_QUERY", 0.95, entities, "eligibility phrase")

    if re.search(r"\bmaths?|mathematics|physics|chemistry|chem\b", low):
        if re.search(r"\b(?:marks?|score|raw)\b", low) or len(re.findall(r"\b\d+(?:\.\d+)?\b", low)) >= 2:
            return RoutedIntent("MARKS_COLLECTION", 0.98, entities, "marks pattern")

    if "community" in entities or re.search(r"\b(?:belong to|community|mbc/dnc|bc|bcm|mbc|sc|sca|st|oc)\b", low):
        if re.search(r"\bi (?:am|belong)|community", low) or "community" in entities:
            return RoutedIntent("COMMUNITY_SELECTION", 0.96, entities, "community selection")

    if re.search(r"\b(?:show|list|find|suggest|recommend|search)\b.*\b(?:colleges?|options?)\b", low):
        return RoutedIntent("COLLEGE_SEARCH", 0.98, entities, "structured college search")

    if "branches" in entities:
        if re.search(r"\b(?:change|add|remove|prefer|want|interested|show|department|dept|branch|branches|cse|ece|eee|it)\b", low):
            return RoutedIntent("BRANCH_SELECTION", 0.94, entities, "branch selection")
    if "district" in entities:
        if re.search(r"\b(?:change|add|prefer|want|in|at|near)\b", low):
            return RoutedIntent("DISTRICT_SELECTION", 0.94, entities, "district selection")

    if re.search(r"\b(?:cutoff|closing mark|historical cutoff)\b", low):
        return RoutedIntent("CUTOFF_QUERY", 0.97, entities, "cutoff phrase")
    if re.search(r"\b(?:college|colleges|engineering)\b", low):
        if re.search(r"\b(?:show|list|find|suggest|recommend|search|options)\b", low):
            return RoutedIntent("COLLEGE_SEARCH", 0.97, entities, "college search")

    if re.search(r"\b(?:help|what can you do|how do i|guide me)\b", low):
        return RoutedIntent("HELP_REQUEST", 0.95, entities, "help request")
    if re.search(r"\b(?:weather|movie|recipe|cricket|politics|bitcoin)\b", low):
        return RoutedIntent("OUT_OF_SCOPE", 0.99, entities, "out-of-scope phrase")

    if context.get("pending_question") and low:
        return RoutedIntent("FOLLOW_UP_QUERY", 0.75, entities, "message answers pending question")
    if not low:
        return RoutedIntent("AMBIGUOUS_QUERY", 0.50, {}, "empty message")
    return RoutedIntent("GENERAL_TNEA_QUESTION", 0.55, entities, "deterministic fallback")
