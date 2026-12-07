"""Official brochure-backed TNEA eligibility analysis and citation service."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from config.constants import (
    ACTIVE_ELIGIBILITY_YEAR,
    BROCHURE_2026_URL,
    COMMUNITY_MIN_PCM_2026,
    SCHEDULE_2026_URL,
    TNEA_PORTAL_URL,
)
from config.settings import BROCHURE_2026_PATH, SCHEDULE_2026_PATH


@dataclass(frozen=True)
class OfficialCitation:
    document_name: str
    admission_year: int
    brochure_page: int
    pdf_page: int
    section: str
    rule_summary: str
    url: str

    def format_markdown(self) -> str:
        page_str = (
            f"Page {self.brochure_page}"
            if self.brochure_page == self.pdf_page
            else f"Page {self.brochure_page} (PDF Page {self.pdf_page})"
        )
        return (
            f"**Source:** {self.document_name} (Admission Year: {self.admission_year}), "
            f"{page_str}, {self.section}.\n"
            f"- **Relevant rule:** {self.rule_summary}\n"
            f"- **Link:** {self.url}"
        )

    def to_evidence_dict(self) -> Dict[str, object]:
        return {
            "document_id": "tnea_2026_brochure" if "Brochure" in self.document_name else "tnea_2026_schedule",
            "document_title": self.document_name,
            "publisher": "Directorate of Technical Education (DoTE), Tamil Nadu",
            "admission_year": self.admission_year,
            "page_start": self.pdf_page,
            "page_end": self.pdf_page,
            "section_title": self.section,
            "source_url": self.url,
            "verification_status": "OFFICIALLY_VERIFIED",
            "active_status": "active",
        }


CIT_GENERAL_DEADLINE = OfficialCitation(
    document_name="TNEA 2026 Information Brochure",
    admission_year=2026,
    brochure_page=1,
    pdf_page=2,
    section="Section 3 – Eligibility Rules (General)",
    rule_summary=(
        "Candidates satisfying the eligibility conditions as on the last date of submission of online "
        "application are eligible to apply. Passing the qualifying examination after the last date of "
        "submission of online application shall not be considered."
    ),
    url=BROCHURE_2026_URL,
)

CIT_QUALIFYING_PCM = OfficialCitation(
    document_name="TNEA 2026 Information Brochure",
    admission_year=2026,
    brochure_page=2,
    pdf_page=3,
    section="Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    rule_summary=(
        "A pass in the HSC (Academic: both +1 and +2) or its equivalent with minimum average marks in "
        "Mathematics, Physics and Chemistry put together in +2: General Category (OC) 45.00%, BC/BCM 40.00%, "
        "MBC & DNC 40.00%, SC/SCA/ST 40.00% (same minimum average % applies to prescribed HSC Vocational stream)."
    ),
    url=BROCHURE_2026_URL,
)

CIT_ELIGIBILITY_NOTES = OfficialCitation(
    document_name="TNEA 2026 Information Brochure",
    admission_year=2026,
    brochure_page=3,
    pdf_page=4,
    section="Section 3 – Eligibility Rules (Notes & Improvement Marks)",
    rule_summary=(
        "Note (i): Grade certificates must be accompanied by actual marks. Note (ii): For minimum eligibility, "
        "rounding of marks and normalized marks will not be considered. Improvement marks from 2006 onwards "
        "(including Other State candidates) will not be considered."
    ),
    url=BROCHURE_2026_URL,
)

CIT_NORMALISATION = OfficialCitation(
    document_name="TNEA 2026 Information Brochure",
    admission_year=2026,
    brochure_page=9,
    pdf_page=10,
    section="Section 6(a)(ii) – Mode of Selection (Normalisation of Marks and Inter-se Merit)",
    rule_summary=(
        "Marks in Mathematics (100), Physics (50), and Chemistry (50) are normalized to 200 against State Board "
        "marks for ranking; for CBSE and ISCE, the National Level highest mark in the relevant subject is used "
        "for normalization. For minimum eligibility, normalised marks will not be considered."
    ),
    url=BROCHURE_2026_URL,
)

CIT_SUPPLEMENTARY_COUNSELLING = OfficialCitation(
    document_name="TNEA 2026 Tentative Counselling Schedule",
    admission_year=2026,
    brochure_page=1,
    pdf_page=1,
    section="Schedule Items B & J – Online Application & Supplementary Counseling (Online)",
    rule_summary=(
        "Proposed last date for Registration of Online Applications is 05.06.2026 (*subject to AICTE approval). "
        "Item J (Supplementary Counseling Online): Dates for application registration and counseling will be "
        "announced after the release of +2 supplementary examinations result."
    ),
    url=SCHEDULE_2026_URL,
)


@lru_cache(maxsize=1)
def verify_brochure_rules_from_pdf() -> Dict[str, bool]:
    """Cross-verify core 2026 eligibility constants directly against the local official PDFs."""
    checks = {
        "brochure_exists": BROCHURE_2026_PATH.exists(),
        "schedule_exists": SCHEDULE_2026_PATH.exists(),
        "general_deadline_verified": False,
        "pcm_thresholds_verified": False,
        "normalization_verified": False,
        "supplementary_schedule_verified": False,
    }
    if checks["brochure_exists"]:
        doc = pymupdf.open(str(BROCHURE_2026_PATH))
        p2 = re.sub(r"\s+", " ", doc[1].get_text("text")) if len(doc) > 1 else ""
        p3 = re.sub(r"\s+", " ", doc[2].get_text("text")) if len(doc) > 2 else ""
        p4 = re.sub(r"\s+", " ", doc[3].get_text("text")) if len(doc) > 3 else ""
        p10 = re.sub(r"\s+", " ", doc[9].get_text("text")) if len(doc) > 9 else ""
        doc.close()
        checks["general_deadline_verified"] = (
            "3. ELIGIBILITY RULES" in p2
            and "last date of submission of online application" in p2.lower()
        )
        checks["pcm_thresholds_verified"] = (
            "45.00 %" in p3
            and "40.00 %" in p3
            and "mbc & dnc" in p3.lower()
            and "minimum eligibility rounding of marks and normalized marks will not be considered" in p4.lower()
        )
        checks["normalization_verified"] = (
            "cbse" in p10.lower()
            and "for minimum eligibility, normalised marks will not be considered" in p10.lower()
        )
    if checks["schedule_exists"]:
        sdoc = pymupdf.open(str(SCHEDULE_2026_PATH))
        sp1 = re.sub(r"\s+", " ", sdoc[0].get_text("text")) if len(sdoc) > 0 else ""
        sdoc.close()
        checks["supplementary_schedule_verified"] = (
            "supplementary counseling" in sp1.lower()
            and "05.06.2026" in sp1
        )
    return checks


def new_eligibility_profile() -> Dict[str, object]:
    """Return a clean student eligibility conversation-memory structure."""
    return {
        "active": False,
        "pending_question": None,  # supplementary_status | supplementary_before_deadline | overall_result | community | pcm_average
        "last_failed_subject": None,
        "board": None,
        "overall_result": None,  # PASS | FAIL | None
        "subject_results": {"maths": None, "physics": None, "chemistry": None},
        "community": None,
        "supplementary_status": None,  # PASSED | NOT_PASSED | APPEARING | None
        "supplementary_before_deadline": None,  # True | False | None
        "pcm_percentage": None,
        "admission_year": ACTIVE_ELIGIBILITY_YEAR,
    }


def _extract_community_from_text(text_l: str) -> Optional[str]:
    patterns = [
        (r"\bmbc\s*(?:/|&|and)?\s*dnc\b|\bmost\s+backward\b|\bmbc\b|\bdnc\b", "MBC"),
        (r"\bbcm\b|\bbackward\s+class\s+muslim\b", "BCM"),
        (r"\bbc\b|\bbackward\s+class\b", "BC"),
        (r"\bsca\b|\barunthathiyar\b", "SCA"),
        (r"\bsc\b|\bscheduled\s+caste\b", "SC"),
        (r"\bst\b|\bscheduled\s+tribe\b", "ST"),
        (r"\boc\b|\bopen\s+category\b|\bopen\s+competition\b|\bgeneral\s+category\b|\bgeneral\b", "OC"),
    ]
    for pat, code in patterns:
        if re.search(pat, text_l):
            return code
    return None


def _extract_board_from_text(text_l: str) -> Optional[str]:
    if re.search(r"\bcbse\b|\bcentral\s+board\b", text_l):
        return "CBSE"
    if re.search(r"\b(?:icse|isc|cisce)\b", text_l):
        return "ICSE"
    if re.search(r"\b(?:tamil\s+nadu\s+state\s+board|tn\s+state\s+board|state\s+board|tn\s+hsc)\b", text_l):
        return "TN_STATE"
    if re.search(r"\bother\s+recogni[sz]ed\s+board|\bother\s+board\b", text_l):
        return "OTHER"
    return None


def _extract_failed_subjects(text_l: str) -> List[str]:
    subjects: List[str] = []
    if re.search(r"\b(?:fail(?:ed)?|arrear|compartment|not\s+pass(?:ed)?)\b", text_l):
        for subj, pat in (
            ("maths", r"\b(?:math|maths|mathematics)\b"),
            ("physics", r"\b(?:physics|phy)\b"),
            ("chemistry", r"\b(?:chemistry|chem)\b"),
        ):
            if re.search(pat, text_l):
                subjects.append(subj)
    return subjects


def _extract_pcm_percentage(text_l: str) -> Optional[float]:
    m = re.search(r"\b(\d{1,3}(?:\.\d+)?)\s*(?:%|\bpercent(?:age)?\b)", text_l)
    if m and re.search(r"\b(?:pcm|average|aggregate|eligib\w*|marks?|score)\b", text_l):
        val = float(m.group(1))
        if 0 <= val <= 100:
            return val
    return None


def _format_citations(citations: List[OfficialCitation]) -> str:
    seen = set()
    blocks = []
    for cit in citations:
        key = (cit.document_name, cit.brochure_page, cit.section)
        if key in seen:
            continue
        seen.add(key)
        blocks.append(cit.format_markdown())
    return "\n\n".join(blocks)


def is_brochure_eligibility_query(text: str, state: Optional[Dict] = None) -> bool:
    """Detect whether the user is asking a general/personal TNEA eligibility rule question."""
    t = (text or "").strip()
    if not t:
        return False
    low = re.sub(r"\s+", " ", t.lower())

    # Never hijack explicit college/district recommendation searches with cutoff+branch/district
    # unless the user is asking about failing subjects, supplementary exams, HSC fail, or minimum PCM %.
    has_rule_signal = bool(
        re.search(
            r"\b(?:fail(?:ed)?|supplementary|compartment|arrear|overall\s+hsc|hsc\s+result|"
            r"minimum\s+(?:pcm|marks?|average|percentage)|pcm\s+(?:average|percentage|marks?)|"
            r"eligibility\s+(?:rules?|criteria|requirements?)|eligible\s+for\s+tnea|"
            r"can\s+i\s+apply(?:\s+for\s+tnea)?|apply\s+after\s+supplementary|"
            r"pass\s+after\s+(?:the\s+)?(?:application\s+)?deadline|application\s+deadline|"
            r"cbse\s+(?:students?|eligibility)|separate\s+eligibility)\b",
            low,
        )
    )
    if has_rule_signal:
        return True

    # Handle contextual replies when eligibility flow is awaiting a clarification
    profile = (state or {}).get("eligibility_profile") or {}
    if profile.get("active") and profile.get("pending_question"):
        # Avoid intercepting explicit new commands/college searches
        if not re.search(r"\b(?:cutoff|colleges?|recommend|suggest|reset|restart|compare)\b", low):
            if re.search(
                r"\b(?:yes|yeah|yep|no|nope|passed?|fail(?:ed)?|cleared|before|after|"
                r"deadline|last\s+date|cbse|icse|state\s+board|oc|bc|bcm|mbc|sc|sca|st)\b|\d+\s*%",
                low,
            ):
                return True

    return False


def _sync_profile_from_message(text: str, state: Dict) -> Tuple[Dict[str, object], Optional[int]]:
    """Update persisted eligibility_profile from user text and return (profile, explicit_year)."""
    profile = state.setdefault("eligibility_profile", new_eligibility_profile())
    low = re.sub(r"\s+", " ", text.lower().strip())

    # Inherit already-known category or board from shared conversation state
    if not profile.get("community") and state.get("category"):
        profile["community"] = state["category"]
    if not profile.get("board") and state.get("board"):
        profile["board"] = state["board"]

    board = _extract_board_from_text(low)
    if board:
        profile["board"] = board

    comm = _extract_community_from_text(low)
    # Only persist student's own community if stated as personal or answering pending question;
    # keep track cleanly for rule lookup.
    if comm and (
        profile.get("pending_question") == "community"
        or re.search(r"\b(?:i\s+am|i\s+belong|my\s+community|my\s+category)\b", low)
    ):
        profile["community"] = comm

    if re.search(r"\b(?:overall\s+(?:hsc\s+)?(?:result\s+is\s+|is\s+)?fail(?:ed)?|hsc\s+result\s+is\s+fail)\b", low):
        profile["overall_result"] = "FAIL"
    elif re.search(r"\boverall\s+(?:hsc\s+)?(?:result\s+is\s+)?pass(?:ed)?\b", low):
        profile["overall_result"] = "PASS"

    failed_subjs = _extract_failed_subjects(low)
    for subj in failed_subjs:
        profile["subject_results"][subj] = "FAIL"
        profile["last_failed_subject"] = subj

    if re.search(r"\bsupplementary\b", low):
        if re.search(r"\b(?:passed?|cleared)\b", low):
            profile["supplementary_status"] = "PASSED"
            for subj, pat in (
                ("maths", r"\b(?:math|maths|mathematics)\b"),
                ("physics", r"\b(?:physics|phy)\b"),
                ("chemistry", r"\b(?:chemistry|chem)\b"),
            ):
                if re.search(pat, low) or profile.get("last_failed_subject") == subj:
                    profile["subject_results"][subj] = "PASS"
        elif re.search(r"\b(?:not\s+pass(?:ed)?|fail(?:ed)?|waiting|awaiting|not\s+yet)\b", low):
            profile["supplementary_status"] = "NOT_PASSED"
        elif re.search(r"\b(?:appearing|writing|applied)\b", low):
            profile["supplementary_status"] = "APPEARING"

    if re.search(r"\bbefore\s+(?:the\s+)?(?:tnea\s+)?(?:application\s+)?(?:deadline|last\s+date)\b", low):
        profile["supplementary_before_deadline"] = True
    elif re.search(r"\bafter\s+(?:the\s+)?(?:tnea\s+)?(?:application\s+)?(?:deadline|last\s+date)\b", low):
        profile["supplementary_before_deadline"] = False

    # Contextual answers to the currently pending follow-up question
    pending = profile.get("pending_question")
    if pending == "supplementary_status":
        if re.search(r"\b(?:yes|yeah|yep|passed?|cleared)\b", low) and not re.search(r"\bnot\s+pass(?:ed)?\b", low):
            profile["supplementary_status"] = "PASSED"
            last_subj = profile.get("last_failed_subject")
            if last_subj in profile["subject_results"]:
                profile["subject_results"][last_subj] = "PASS"
        elif re.search(r"\b(?:no|nope|not\s+yet|fail(?:ed)?|haven'?t)\b", low):
            profile["supplementary_status"] = "NOT_PASSED"
    elif pending == "supplementary_before_deadline":
        if re.search(r"\b(?:yes|before)\b", low) and "after" not in low:
            profile["supplementary_before_deadline"] = True
        elif re.search(r"\b(?:no|after)\b", low):
            profile["supplementary_before_deadline"] = False
    elif pending == "overall_result":
        if re.search(r"\bpass(?:ed)?\b", low):
            profile["overall_result"] = "PASS"
        elif re.search(r"\bfail(?:ed)?\b", low):
            profile["overall_result"] = "FAIL"

    pcm_pct = _extract_pcm_percentage(low)
    if pcm_pct is not None:
        profile["pcm_percentage"] = pcm_pct

    # Also compute PCM % from already-confirmed raw marks if available
    if profile.get("pcm_percentage") is None and state.get("_cutoff_from_marksheet"):
        m, p, c = state.get("maths"), state.get("physics"), state.get("chemistry")
        if all(isinstance(v, (int, float)) for v in (m, p, c)):
            profile["pcm_percentage"] = round((float(m) + float(p) + float(c)) / 3.0, 2)

    year_match = re.search(r"\b(20\d{2})\b", low)
    explicit_year = int(year_match.group(1)) if year_match else None
    if explicit_year:
        profile["admission_year"] = explicit_year

    return profile, explicit_year


def _missing_follow_up_items(profile: Dict[str, object]) -> List[str]:
    missing: List[str] = []
    if not profile.get("board"):
        missing.append("Education board (Tamil Nadu State Board, CBSE, ICSE, or equivalent)")
    if not profile.get("overall_result"):
        missing.append("Class 12 / HSC overall result (PASS or FAIL)")
    subjs = profile.get("subject_results") or {}
    missing_subjs = [k.capitalize() for k in ("maths", "physics", "chemistry") if not subjs.get(k)]
    if missing_subjs and profile.get("overall_result") != "PASS":
        missing.append(f"Individual subject pass status ({', '.join(missing_subjs)})")
    if not profile.get("community"):
        missing.append("Community category (OC, BC, BCM, MBC/DNC, SC, SCA, or ST)")
    if profile.get("pcm_percentage") is None:
        missing.append("Raw PCM average percentage across Mathematics, Physics, and Chemistry")
    return missing


def answer_eligibility_query(
    user_message: str,
    state: Dict,
) -> Tuple[str, List[Dict[str, object]]]:
    """Produce a brochure-backed eligibility response, minimal follow-up prompt, and official citations."""
    rules_check = verify_brochure_rules_from_pdf()
    if not (rules_check["general_deadline_verified"] and rules_check["pcm_thresholds_verified"]):
        return (
            "The official TNEA eligibility rules could not be verified from the local brochure file. "
            f"Please consult the official TNEA portal ({TNEA_PORTAL_URL}).",
            [],
        )

    low = re.sub(r"\s+", " ", (user_message or "").lower().strip())
    profile, explicit_year = _sync_profile_from_message(user_message, state)

    # Guard against applying 2026 rules to an unverified admission year
    if explicit_year is not None and explicit_year != ACTIVE_ELIGIBILITY_YEAR:
        citations = [CIT_GENERAL_DEADLINE, CIT_QUALIFYING_PCM]
        msg = (
            f"The verified active eligibility brochure in this system is for **TNEA {ACTIVE_ELIGIBILITY_YEAR}** "
            f"(`2_Information_Brochure_2026.pdf`). Eligibility rules and deadlines for **TNEA {explicit_year}** "
            "cannot be verified directly because an active official brochure for that year is not verified here, "
            "and older-year rules should not be assumed without verifying that year's official brochure.\n\n"
            f"Please check the official TNEA portal ({TNEA_PORTAL_URL}) for TNEA {explicit_year} notifications.\n\n"
            + _format_citations(citations)
        )
        return msg, [c.to_evidence_dict() for c in citations]

    # 1. Passing after application deadline / supplementary timeline
    if (
        re.search(r"\bpass(?:ed)?\s+after\s+(?:the\s+)?(?:application\s+)?deadline\b", low)
        or re.search(r"\bafter\s+(?:the\s+)?(?:application\s+)?deadline\b", low)
        or profile.get("supplementary_before_deadline") is False
    ):
        profile["active"] = False
        profile["pending_question"] = None
        citations = [CIT_GENERAL_DEADLINE, CIT_SUPPLEMENTARY_COUNSELLING]
        msg = (
            "According to the official **TNEA 2026 eligibility rules**:\n\n"
            "- **Main Online Application:** Candidates must satisfy the eligibility conditions **as on the last date of submission of online application** "
            "(tentatively **05.06.2026**, subject to AICTE approval). Passing the qualifying examination **after the last date of submission of online application shall not be considered** for the main online application.\n"
            "- **Supplementary Counselling (Online):** DoTE lists a separate **Supplementary Counseling (Online)** stage in the TNEA 2026 Tentative Schedule, where separate registration and counselling dates are announced **after the release of +2 supplementary examination results** (subject to official DoTE notification and seat availability).\n\n"
            "Please verify any separate supplementary counselling notification on https://www.tneaonline.org/.\n\n"
            + _format_citations(citations)
        )
        return msg, [c.to_evidence_dict() for c in citations]

    # 2. Student confirmed supplementary exam passed BEFORE deadline
    if profile.get("supplementary_status") == "PASSED" and profile.get("supplementary_before_deadline") is True:
        comm = profile.get("community")
        pcm_pct = profile.get("pcm_percentage")
        if comm and pcm_pct is not None:
            req = COMMUNITY_MIN_PCM_2026[comm]["min_percent"]
            status_line = (
                f"Your stated PCM average (**{pcm_pct:g}%**) meets the **{req:.2f}%** minimum raw PCM threshold for **{comm}**."
                if pcm_pct >= float(req)
                else f"Your stated PCM average (**{pcm_pct:g}%**) is below the **{req:.2f}%** minimum raw PCM average required for **{comm}** (note: rounding and normalized marks are not considered for minimum eligibility)."
            )
            profile["active"] = False
            profile["pending_question"] = None
        else:
            missing_parts = []
            if not comm:
                missing_parts.append("your **community category** (OC, BC, BCM, MBC/DNC, SC, SCA, or ST)")
            if pcm_pct is None:
                missing_parts.append("your **raw PCM average percentage** (`45.00%` for OC; `40.00%` for BC, BCM, MBC & DNC, SC, SCA, ST)")
            if profile.get("overall_result") != "PASS":
                missing_parts.append("confirmation of your **overall HSC (+1 and +2) PASS** result")
            status_line = (
                "Since you passed before the application deadline, we still need to verify "
                + ", ".join(missing_parts)
                + ". Passing PCM average alone does not guarantee eligibility or admission; nativity and official certificate rules also apply."
            )
            profile["active"] = True
            profile["pending_question"] = "community" if not comm else ("pcm_average" if pcm_pct is None else None)
        citations = [CIT_GENERAL_DEADLINE, CIT_QUALIFYING_PCM, CIT_ELIGIBILITY_NOTES]
        msg = (
            f"Under the official **TNEA 2026** rules, passing the qualifying examination on or before the last date of online application satisfies the deadline timing condition.\n\n"
            f"{status_line}\n\n"
            + _format_citations(citations)
        )
        return msg, [c.to_evidence_dict() for c in citations]

    # 3. Supplementary examination passed (either directly asked or as follow-up to failed subject)
    if (
        profile.get("supplementary_status") == "PASSED"
        or re.search(r"\b(?:passed?\s+supplementary|after\s+supplementary\s+results?|supplementary\s+results?)\b", low)
    ):
        profile["active"] = True
        profile["pending_question"] = "supplementary_before_deadline"
        citations = [CIT_GENERAL_DEADLINE, CIT_QUALIFYING_PCM, CIT_SUPPLEMENTARY_COUNSELLING]
        msg = (
            "Thank you. Under the official **TNEA 2026 eligibility rules**:\n\n"
            "- To be considered for the **main online application**, you must have passed the qualifying examination **on or before the last date of submission of online application** (tentatively **05.06.2026**, subject to AICTE approval); passing after that closing date is not considered for the main round.\n"
            "- If supplementary results are declared after the main deadline, DoTE's TNEA 2026 Tentative Schedule separately lists **Supplementary Counseling (Online)** whose registration and counselling dates are announced **after the release of +2 supplementary examination results**.\n\n"
            "**Please confirm whether your supplementary result was published before the TNEA application deadline.** "
            "We also need to verify your **community category**, **overall HSC (+1 and +2) PASS** status, and **PCM average** (`45.00%` for OC; `40.00%` for BC, BCM, MBC & DNC, SC, SCA, ST).\n\n"
            + _format_citations(citations)
        )
        return msg, [c.to_evidence_dict() for c in citations]

    # 4. Failed Mathematics / Physics / Chemistry or explicit NOT_PASSED supplementary
    failed_subjs = _extract_failed_subjects(low)
    subj_key = failed_subjs[0] if failed_subjs else (
        profile.get("last_failed_subject") if profile.get("supplementary_status") == "NOT_PASSED" else None
    )
    if subj_key or (
        profile.get("overall_result") == "FAIL" and profile.get("supplementary_status") != "PASSED"
    ):
        subj_label = (
            {"maths": "Mathematics", "physics": "Physics", "chemistry": "Chemistry"}.get(str(subj_key), "")
        )
        profile["active"] = True
        profile["pending_question"] = "supplementary_status"
        citations = [CIT_GENERAL_DEADLINE, CIT_QUALIFYING_PCM]
        if subj_label:
            lead = (
                f"If your HSC result is officially **FAIL** because of **{subj_label}**, you have **not yet satisfied** "
                "the qualifying examination pass requirement."
            )
            followup_q = f"**Have you passed the {subj_label} supplementary examination?**"
        else:
            lead = (
                "If your overall **HSC (+1 and +2) result is FAIL**, you have **not satisfied** the qualifying examination "
                "pass requirement—even if your combined PCM score looks high."
            )
            followup_q = "**Have you passed the qualifying subjects through a supplementary examination?**"
        msg = (
            "According to the official **TNEA 2026 eligibility rules**, candidates must satisfy the qualifying examination "
            "pass requirement (a pass in HSC Academic: both +1 and +2, or its equivalent) **and** the prescribed "
            "Mathematics, Physics, and Chemistry average.\n\n"
            f"{lead}\n\n"
            f"If you subsequently clear it through a supplementary examination, your eligibility must be assessed against the "
            "official application deadline and other applicable conditions.\n\n"
            f"{followup_q}\n\n"
            + _format_citations(citations)
        )
        return msg, [c.to_evidence_dict() for c in citations]

    # 5. CBSE / ICSE eligibility rules
    if re.search(r"\b(?:cbse|icse|isc|cisce)\b", low) and re.search(r"\b(?:eligib\w*|require\w*|rules?|marks?|normali\w*)\b", low):
        citations = [CIT_QUALIFYING_PCM, CIT_ELIGIBILITY_NOTES, CIT_NORMALISATION]
        msg = (
            "According to the official **TNEA 2026 Information Brochure**, **CBSE / ISCE (ICSE)** students are eligible under equivalent 10+2 qualifying rules as follows:\n\n"
            "1. **Qualifying Examination Pass:** You must have passed the qualifying examination (`+1 and +2` / Class 12 equivalent) with Mathematics, Physics, and Chemistry on or before the online application closing date.\n"
            "2. **Minimum Raw PCM Average (No Normalization / No Rounding):**\n"
            "   - **General Category (OC):** **45.00%**\n"
            "   - **BC, BCM, MBC & DNC, SC, SCA, ST:** **40.00%** *(Communal reservation applies only to Tamil Nadu native candidates with valid permanent/digitally signed Tamil Nadu Community Certificates; Other State candidates and uncertified applicants are considered under Open Competition at 45.00%.)*\n"
            "   - **Crucial note:** *\"For minimum eligibility rounding of marks and normalized marks will not be considered.\"*\n"
            "3. **Marks Normalization (For Merit Rank List Only):** After meeting minimum eligibility, marks in Mathematics (100), Physics (50), and Chemistry (50) are normalized to 200 against Tamil Nadu State Board marks using the **National Level highest mark** secured in each relevant subject in CBSE/ISCE.\n"
            "4. **Grade Certificates & Improvement Marks:** If submitting grade certificates, actual marks must also be submitted; improvement marks from 2006 onwards are not considered.\n\n"
            + _format_citations(citations)
        )
        return msg, [c.to_evidence_dict() for c in citations]

    # 6. Community-wise minimum PCM average / MBC separate eligibility query
    query_comm = _extract_community_from_text(low)
    if re.search(r"\b(?:minimum|pcm|average|percentage|separate\s+eligibility|criteria)\b", low) or query_comm:
        citations = [CIT_QUALIFYING_PCM, CIT_ELIGIBILITY_NOTES]
        table_lines = [
            "| Community Category | Minimum Average in PCM (+2) |",
            "|:-------------------|----------------------------:|",
            "| General Category (`OC`) | **45.00%** |",
            "| Backward Class (`BC`) & Backward Class Muslim (`BCM`) | **40.00%** |",
            "| MBC & DNC (`MBC`) | **40.00%** |",
            "| `SC` / `SCA` / `ST` | **40.00%** |",
        ]
        if query_comm and query_comm in COMMUNITY_MIN_PCM_2026:
            entry = COMMUNITY_MIN_PCM_2026[query_comm]
            specific_intro = (
                f"For **{entry['official_label']}**, the official **TNEA 2026** minimum average mark in "
                f"Mathematics, Physics, and Chemistry put together in `+2` is **{entry['display_percent']}**."
            )
            if query_comm == "MBC" or "separate" in low:
                specific_intro += (
                    "\n\nThere is **no separate PCM percentage** for MBC & DNC compared to BC, BCM, SC, SCA, or ST — all reserved categories "
                    "have a **40.00%** minimum PCM average (while Open Competition / General Category requires **45.00%**). "
                    "Tamil Nadu nativity and a valid Tamil Nadu permanent/digitally signed e-Community Certificate are required to claim MBC & DNC reservation."
                )
        else:
            specific_intro = (
                "Under **TNEA 2026**, candidates must pass HSC (both `+1 and +2`) or equivalent and obtain the following "
                "community-wise minimum average marks in **Mathematics, Physics, and Chemistry** put together in `+2`:"
            )
        msg = (
            f"{specific_intro}\n\n"
            + "\n".join(table_lines)
            + "\n\n**Important official notes:**\n"
            "- **No rounding / no normalization for eligibility:** *\"For minimum eligibility rounding of marks and normalized marks will not be considered.\"* (Section 3, Note ii)\n"
            "- Having at least `45.00%` / `40.00%` PCM average alone does **not** make a candidate eligible unless they have officially **passed** HSC (`+1` & `+2`) on or before the application deadline and satisfy nativity conditions.\n"
            "- *Vocational stream:* Same `45.00%` (General) / `40.00%` (BC/BCM/MBC&DNC/SC/SCA/ST) minimum average in Related Subject + Vocational Theory & Practicals.\n\n"
            + _format_citations(citations)
        )
        return msg, [c.to_evidence_dict() for c in citations]

    # 7. General "Can I apply / Check my eligibility" with intelligent missing-info analysis
    missing = _missing_follow_up_items(profile)
    citations = [CIT_GENERAL_DEADLINE, CIT_QUALIFYING_PCM, CIT_ELIGIBILITY_NOTES]
    comm = profile.get("community")
    pcm_pct = profile.get("pcm_percentage")
    known_notes = []
    if profile.get("board"):
        known_notes.append(f"Education board: **{profile['board']}**")
    if comm:
        known_notes.append(f"Community category: **{comm}** (minimum raw PCM: **{COMMUNITY_MIN_PCM_2026[comm]['display_percent']}**)")
    if pcm_pct is not None:
        known_notes.append(f"PCM average noted: **{pcm_pct:g}%**")
    if profile.get("overall_result"):
        known_notes.append(f"Overall HSC result: **{profile['overall_result']}**")

    if comm and pcm_pct is not None and profile.get("overall_result") == "PASS":
        req = float(COMMUNITY_MIN_PCM_2026[comm]["min_percent"])
        meets = pcm_pct >= req
        eval_text = (
            f"Based on your details ({'; '.join(known_notes)}), your PCM average "
            + (
                f"meets the **{req:.2f}%** minimum raw PCM percentage for **{comm}** and you have passed HSC. "
                "Your eligibility still remains subject to passing on or before the application deadline, nativity rules, and official TNEA document verification (and does not guarantee admission)."
                if meets
                else f"is **below** the **{req:.2f}%** minimum raw PCM percentage required for **{comm}** (rounding and normalized marks are not considered for minimum eligibility)."
            )
        )
        profile["active"] = False
        profile["pending_question"] = None
    else:
        profile["active"] = True
        profile["pending_question"] = (
            "overall_result" if not profile.get("overall_result")
            else ("community" if not comm else ("pcm_average" if pcm_pct is None else None))
        )
        known_block = ("Known from this conversation: " + "; ".join(known_notes) + ".\n\n") if known_notes else ""
        missing_bullets = "\n".join(f"- {item}" for item in missing)
        eval_text = (
            "To evaluate your TNEA 2026 eligibility accurately under the official brochure rules (Qualifying Exam Pass + "
            "Mathematics/Physics/Chemistry minimum average + Application Deadline),\n\n"
            f"{known_block}"
            "please share the missing details:\n"
            f"{missing_bullets}"
        )

    msg = eval_text + "\n\n" + _format_citations(citations)
    return msg, [c.to_evidence_dict() for c in citations]
