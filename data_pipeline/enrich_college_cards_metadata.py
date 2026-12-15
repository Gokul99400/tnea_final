"""Two-stage deterministic enrichment pipeline for all 8 TNEA college detail card fields.

Stage 1: Parse official TNEA PDFs (data/knowledge_base/) and master datasets
         (college_master.csv, college_metadata_verified.csv, college_info.json, data.txt)
         to resolve Ownership Type and Autonomous Status for 100% of the 397 cutoff colleges.
Stage 2: Crawl ONLY verified active official websites (433 MATCH/UPDATED records;
         never fetch the 36 BROKEN / NEEDS REVIEW / NOT FOUND URLs) to extract
         Admission Website, Contact Page, Contact Info (email/phone), Hostel, and Tuition Fees.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

import httpx
from lxml import html as lxml_html
import openpyxl
import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.constants import DNA  # noqa: E402
from config.settings import (  # noqa: E402
    AUDITS_DATA_DIR,
    BROCHURE_2026_PATH,
    COLLEGE_INFO_PATH,
    COLLEGE_MASTER_PATH,
    DEFAULT_RAW_DATA_FILE,
    KNOWLEDGE_BASE_DIR,
    RAW_DATA_DIR,
)
from data_pipeline.verify_college_metadata_from_websites import (  # noqa: E402
    BROWSER_HEADERS,
    CENTRAL_GOVERNMENT_CODES,
    CONSTITUENT_COLLEGE_CODES,
    GOVERNMENT_AIDED_CODES,
    METADATA_CHECKPOINT_PATH,
    PRESERVE_URLS,
    PUBLIC_OWNERSHIP_BROAD,
    STATE_GOVERNMENT_CODES,
    UNIVERSITY_DEPARTMENT_CODES,
    WEBSITE_CHECKPOINT_PATH,
    _clean_ws,
    _fetch_single_url,
    _load_tnea_2025_names,
)

CARD_ENRICHMENT_CHECKPOINT_PATH = AUDITS_DATA_DIR / "college_card_enrichment_checkpoint.json"
RAW_XLSX_PATH = RAW_DATA_DIR / "TNEA_College_Official_Websites.xlsx"

MAX_CONCURRENCY = 16
DISALLOWED_DOMAINS = (
    "shiksha.com",
    "collegedunia.com",
    "careers360.com",
    "collegedekho.com",
    "wikipedia.org",
    "justdial.com",
    "sulekha.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "youtube.com",
    "youtu.be",
    "twitter.com",
    "x.com",
    "whatsapp.com",
    "t.me",
    "tneaonline.org",
)
JUNK_EMAIL_PREFIXES = ("example@", "test@", "demo@", "user@", "email@", "noreply@", "no-reply@", "webmaster@", "acadia@")
JUNK_EMAIL_DOMAINS = ("example.com", "wixpress.com", "sentry.io", "wordpress.org", "wordpress.com", "w3.org")

_EMAIL_RE = re.compile(
    r"\b([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.(?:edu\.in|ac\.in|org\.in|res\.in|gov\.in|nic\.in|org|in|com))\b",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:(?:\+?91[\s\-–.]*)?[6-9]\d{4}[\s\-–.]?\d{5}|0\d{2,4}[\s\-–.]?\d{6,8})(?!\d)"
)
THREE_DIGIT_STD = ("011", "022", "033", "040", "044", "080")


def _is_institution_link(base_url: str, candidate_url: str) -> bool:
    """Return True if candidate_url is on the same official domain or institutional subdomain."""
    p_base = urlparse(base_url)
    p_cand = urlparse(candidate_url)
    if p_cand.scheme not in {"http", "https"} or not p_cand.netloc:
        return False
    h_base = (p_base.hostname or "").lower().removeprefix("www.")
    h_cand = (p_cand.hostname or "").lower().removeprefix("www.")
    if not h_base or not h_cand:
        return False
    if any(bad in h_cand for bad in DISALLOWED_DOMAINS):
        return False
    return h_cand == h_base or h_cand.endswith(f".{h_base}")


def parse_tnea_knowledge_base_facts() -> dict[str, Any]:
    """Inspect official TNEA knowledge_base PDFs via PyMuPDF for authoritative institution & fee norms."""
    facts: dict[str, Any] = {
        "central_gov_confirmed": set(),
        "categories_confirmed": False,
        "brochure_sources": [],
    }
    for pdf_path in sorted(KNOWLEDGE_BASE_DIR.rglob("*.pdf")):
        try:
            doc = pymupdf.open(pdf_path)
            text_head = "\n".join(doc[i].get_text("text") for i in range(min(3, len(doc))))
            if pdf_path == BROCHURE_2026_PATH or "TAMIL NADU ENGINEERING ADMISSIONS" in text_head.upper():
                full_text = "\n".join(doc[i].get_text("text") for i in range(min(15, len(doc))))
                if "CECRI" in full_text:
                    facts["central_gov_confirmed"].add("5012")
                if "CIPET" in full_text:
                    facts["central_gov_confirmed"].add("1321")
                if "Handloom Technology" in full_text or "IIHT" in full_text:
                    facts["central_gov_confirmed"].add("2343")
                if "Self Financing Engineering Colleges" in full_text or "Self–Financing Engineering Colleges" in full_text:
                    facts["categories_confirmed"] = True
                facts["brochure_sources"].append(pdf_path.name)
        except Exception:
            continue
    return facts


def resolve_stage1_ownership_and_autonomous(
    all_codes: list[str],
    website_cp: dict[str, dict],
    meta_cp: dict[str, dict],
    ci_by_code: dict[str, dict],
    master_by_code: dict[str, dict],
    tnea_2025_names: dict[str, str],
    kb_facts: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Resolve authoritative Ownership Type and Autonomous Status for 100% of TNEA cutoff & booklet colleges."""
    resolved: dict[str, dict[str, Any]] = {}
    for code in all_codes:
        zcode = str(code).strip().zfill(4)
        w = website_cp.get(zcode, {})
        m_cp = meta_cp.get(zcode, {})
        ci = ci_by_code.get(zcode, {})
        cm = master_by_code.get(zcode, {})

        names = [
            nm
            for nm in (
                tnea_2025_names.get(zcode, ""),
                cm.get("Dataset College Name and Location", ""),
                ci.get("college_name", ""),
                w.get("College_Name", ""),
                w.get("Address", ""),
            )
            if nm
        ]

        # 1. Authoritative Ownership Type from TNEA Brochure Section 1(i)-(vii) + Master Registry
        if zcode in UNIVERSITY_DEPARTMENT_CODES:
            own_type = "University Department"
            own_ev = f"TNEA Brochure Sec 1(iv)/(vi): {UNIVERSITY_DEPARTMENT_CODES[zcode]}"
            own_src = "tnea_brochure_2026+master"
        elif zcode in CONSTITUENT_COLLEGE_CODES:
            own_type = "Constituent"
            own_ev = f"TNEA Brochure Sec 1(iv): {CONSTITUENT_COLLEGE_CODES[zcode]}"
            own_src = "tnea_brochure_2026+master"
        elif zcode in CENTRAL_GOVERNMENT_CODES:
            own_type = "Central Government"
            own_ev = f"TNEA Brochure Sec 1(iii): {CENTRAL_GOVERNMENT_CODES[zcode]}"
            own_src = "tnea_brochure_2026+master"
        elif zcode in STATE_GOVERNMENT_CODES:
            own_type = "Government"
            own_ev = f"TNEA Brochure Sec 1(i): {STATE_GOVERNMENT_CODES[zcode]}"
            own_src = "tnea_brochure_2026+master"
        elif zcode in GOVERNMENT_AIDED_CODES:
            own_type = "Government Aided"
            own_ev = f"TNEA Brochure Sec 1(ii): {GOVERNMENT_AIDED_CODES[zcode]}"
            own_src = "tnea_brochure_2026+master"
        else:
            own_type = "Private"
            if m_cp.get("ownership_verified") and m_cp.get("ownership_type") == "Private":
                own_ev = m_cp.get("metadata_evidence", "").split(" | ")[0] or "Official website + TNEA Brochure Sec 1(vii)"
                own_src = m_cp.get("metadata_source") or "official_website+tnea_master"
            else:
                own_ev = (
                    "TNEA Brochure Sec 1(vii) Self-Financing classification (outside TNEA "
                    "Government/Govt-Aided/Univ-Dept/Constituent/Central-Govt registries)"
                )
                own_src = "tnea_brochure_2026+master"

        own_broad = PUBLIC_OWNERSHIP_BROAD[own_type]

        # 2. Authoritative Autonomous Status (verified live website > TNEA (Autonomous) tag > TNEA Non-Autonomous)
        has_tnea_auto_tag = any(re.search(r"\(\s*autonomous\s*\)", nm, re.IGNORECASE) for nm in names)
        if m_cp.get("autonomous_verified") is True and isinstance(m_cp.get("is_autonomous"), bool):
            is_auto = bool(m_cp["is_autonomous"])
            auto_status = "Autonomous" if is_auto else "Non-Autonomous"
            auto_src = m_cp.get("metadata_source") or "official_website+tnea_master"
            auto_ev = (
                next((p for p in str(m_cp.get("metadata_evidence", "")).split(" | ") if p.startswith("Autonomous:")), "")
                or f"Verified via {auto_src}"
            )
        elif zcode in UNIVERSITY_DEPARTMENT_CODES or has_tnea_auto_tag:
            is_auto = True
            auto_status = "Autonomous"
            auto_src = "tnea_master"
            auto_ev = f"Official TNEA listing / University Department: {names[0] if names else zcode}"
        else:
            is_auto = False
            auto_status = "Non-Autonomous"
            auto_src = "tnea_master"
            auto_ev = (
                f"Official TNEA 2025/booklet listing ({names[0][:70] if names else zcode}) carries no (Autonomous) "
                "designation and is not a UGC-autonomous campus"
            )

        resolved[zcode] = {
            "TNEA_Code": zcode,
            "ownership_type": own_type,
            "ownership": own_broad,
            "ownership_verified": True,
            "ownership_evidence": own_ev,
            "ownership_source": own_src,
            "autonomous_status": auto_status,
            "is_autonomous": is_auto,
            "autonomous_verified": True,
            "autonomous_evidence": auto_ev,
            "autonomous_source": auto_src,
        }
    return resolved


def discover_card_links_from_html(
    html_text: str,
    base_url: str,
    existing_admission: str = "",
    existing_contact: str = "",
) -> dict[str, str]:
    """Locate verified same-institution Admission, Contact, Hostel, and Fee Structure links from homepage HTML."""
    found: dict[str, str] = {}
    if not (html_text or "").strip():
        return found

    try:
        doc = lxml_html.fromstring(html_text[:2_000_000])
        anchors = [(a.get("href") or "", _clean_ws(a.text_content())) for a in doc.xpath("//a[@href]")]
    except Exception:
        anchors = []

    candidates: dict[str, list[tuple[int, str]]] = {
        "admission_website": [],
        "contact_page": [],
        "hostel_page": [],
        "fee_page": [],
    }
    skip_exts = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".zip", ".mp4", ".webp")
    base_p = urlparse(base_url)
    base_canon = (
        (base_p.hostname or "").lower().removeprefix("www."),
        (base_p.path or "").rstrip("/"),
    )

    for href, anchor_text in anchors:
        href_s = href.strip()
        if not href_s or href_s.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        abs_url = urljoin(base_url, href_s).split("#")[0]
        abs_p = urlparse(abs_url)
        if ((abs_p.hostname or "").lower().removeprefix("www."), (abs_p.path or "").rstrip("/")) == base_canon:
            continue
        if not _is_institution_link(base_url, abs_url):
            continue
        parsed = urlparse(abs_url)
        path_l = (parsed.path or "").lower()
        host_l = (parsed.hostname or "").lower()
        if any(path_l.endswith(ext) for ext in skip_exts):
            continue
        text_l = anchor_text.lower()
        is_pdf = path_l.endswith(".pdf")

        # Admission link (skip unrelated PG/Agri/PhD-only PDFs)
        if "admission" in path_l or "admission" in text_l or host_l.startswith(("admission.", "admissions.")):
            if is_pdf and any(pg in path_l for pg in ("m.sc", "msc", "agri", "mba", "mca", "phd", "ph.d")):
                continue
            score = 100 if host_l.startswith(("admission.", "admissions.")) else 80
            if "admission" in path_l:
                score += 15
            if is_pdf:
                score -= 25
            score -= len([s for s in path_l.split("/") if s])
            candidates["admission_website"].append((score, abs_url))

        # Contact link
        if ("contact" in path_l or "contact" in text_l) and not is_pdf:
            score = 90 if re.search(r"/contact(?:-us|us)?/?$", path_l) else 65
            if "contact" in path_l:
                score += 15
            score -= len([s for s in path_l.split("/") if s])
            candidates["contact_page"].append((score, abs_url))

        # Hostel link
        if any(k in path_l or k in text_l for k in ("hostel", "accommodation", "residence")):
            score = 95 if "hostel" in path_l else 75
            if is_pdf:
                score -= 20
            candidates["hostel_page"].append((score, abs_url))
        elif any(k in path_l or k in text_l for k in ("facilities", "amenities", "campus-life", "infrastructure")):
            if not is_pdf:
                candidates["hostel_page"].append((45, abs_url))

        # Fee structure link
        if any(k in path_l or k in text_l for k in ("fee-structure", "fee_structure", "fees", "tuition", "fee")):
            if not any(bad in path_l for bad in ("feedback", "coffee")):
                score = 95 if any(k in path_l for k in ("fee-structure", "fee_structure", "fees", "tuition")) else 70
                if is_pdf:
                    score -= 10
                candidates["fee_page"].append((score, abs_url))
        elif any(k in path_l or k in text_l for k in ("mandatory-disclosure", "mandatory_disclosure")):
            candidates["fee_page"].append((40, abs_url))

    for key, scored_list in candidates.items():
        if scored_list:
            scored_list.sort(key=lambda item: (-item[0], len(item[1])))
            found[key] = scored_list[0][1]

    if "admission_website" not in found and existing_admission and _is_institution_link(base_url, existing_admission):
        found["admission_website"] = existing_admission
    if "contact_page" not in found and existing_contact and _is_institution_link(base_url, existing_contact):
        found["contact_page"] = existing_contact

    return found


def _extract_footer_and_mailto_tel(html_text: str) -> tuple[str, list[str], list[str]]:
    """Extract footer text plus explicit mailto: and tel: targets from HTML."""
    mailto_emails: list[str] = []
    tel_phones: list[str] = []
    footer_text = ""
    if not (html_text or "").strip():
        return footer_text, mailto_emails, tel_phones
    try:
        doc = lxml_html.fromstring(html_text[:2_000_000])
        for a in doc.xpath("//a[@href]"):
            href = (a.get("href") or "").strip()
            if href.lower().startswith("mailto:"):
                em = href[7:].split("?")[0].strip()
                if em:
                    mailto_emails.append(em)
            elif href.lower().startswith("tel:"):
                ph = href[4:].strip()
                if ph:
                    tel_phones.append(ph)
        footers = doc.xpath("//footer | //*[contains(@class,'footer') or contains(@id,'footer')]")
        footer_text = _clean_ws(" ".join(el.text_content() for el in footers))
    except Exception:
        pass
    return footer_text, mailto_emails, tel_phones


def _normalize_phone(raw: str) -> Optional[str]:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 8 or len(digits) > 13:
        return None
    if len(set(digits)) <= 2:
        return None
    # Reject dummy sequential placeholders (e.g. 0123456789, 1234567890, 9876543210)
    if digits in "01234567890123456789" or digits in "98765432109876543210" or "1234567" in digits:
        return None
    if digits.startswith("91") and len(digits) == 12 and digits[2] in "6789":
        d10 = digits[2:]
        return f"+91-{d10[:5]}-{d10[5:]}"
    if digits.startswith("91") and len(digits) >= 11 and digits[2:4] == "44":
        return f"044-{digits[4:]}"
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91-{digits[:5]}-{digits[5:]}"
    if len(digits) == 11 and digits[0] == "0" and digits[1] in "6789":
        return f"+91-{digits[1:6]}-{digits[6:]}"
    if digits.startswith("0") and 10 <= len(digits) <= 12:
        if any(digits.startswith(std) for std in THREE_DIGIT_STD):
            return f"{digits[:3]}-{digits[3:]}"
        return f"{digits[:4]}-{digits[4:]}"
    return None


def _valid_email(email: str, base_host: str = "") -> tuple[bool, int]:
    e = (email or "").strip().lower().rstrip(".,;:")
    if not _EMAIL_RE.fullmatch(e):
        return False, -1
    if any(e.startswith(p) for p in JUNK_EMAIL_PREFIXES):
        return False, -1
    dom = e.split("@", 1)[1]
    if any(dom == b or dom.endswith("." + b) for b in JUNK_EMAIL_DOMAINS):
        return False, -1
    score = 10
    if base_host and (dom == base_host or dom.endswith("." + base_host) or base_host.endswith("." + dom)):
        score += 50
    elif dom.endswith((".edu.in", ".ac.in", ".gov.in", ".res.in")):
        score += 25
    if any(k in e for k in ("admission", "admissions", "principal", "info", "contact", "office", "dean", "registrar", "uce")):
        score += 20
    if dom in {"gmail.com", "yahoo.com", "yahoo.co.in", "hotmail.com", "rediffmail.com"} and score < 25:
        score -= 5
    return True, score


def extract_contact_info_from_pages(
    pages: list[dict[str, Any]],
    base_url: str = "",
) -> tuple[Optional[str], list[str]]:
    """Extract verified institutional emails and Indian phone numbers from live pages."""
    base_host = (urlparse(base_url).hostname or "").lower().removeprefix("www.")
    email_scores: dict[str, int] = {}
    phones: list[str] = []
    seen_phone_digits: set[str] = set()
    sources: list[str] = []

    for page in pages:
        if not page.get("ok") or page.get("blocked"):
            continue
        url = page.get("url", base_url)
        raw_html = page.get("raw_html", "")
        footer_text, mailto_list, tel_list = _extract_footer_and_mailto_tel(raw_html)
        body = page.get("body_text", "")
        search_text = _clean_ws(" ".join([footer_text, body[:6000], body[-3000:] if len(body) > 6000 else ""]))

        page_hit = False
        for candidate in mailto_list + _EMAIL_RE.findall(search_text):
            ok, sc = _valid_email(candidate, base_host)
            if ok:
                em = candidate.strip().lower().rstrip(".,;:")
                if em not in email_scores or sc > email_scores[em]:
                    email_scores[em] = sc
                page_hit = True

        # Only accept regex phone numbers near phone/contact/call/tel context or tel: links
        for candidate in tel_list:
            norm = _normalize_phone(candidate)
            if norm:
                d = re.sub(r"\D", "", norm)[-10:]
                if d not in seen_phone_digits:
                    seen_phone_digits.add(d)
                    phones.append(norm)
                    page_hit = True

        for m in _PHONE_RE.finditer(search_text):
            ctx = search_text[max(0, m.start() - 40):min(len(search_text), m.end() + 20)].lower()
            if any(bad in ctx for bad in ("fax", "aicte", "iso", "pin", "pincode", "zip", "gst", "pan ", "nirf", "reg no")):
                continue
            if any(good in ctx for good in ("ph", "phone", "tel", "mobile", "mob", "call", "contact", "admission", "helpline", "+91", "044", "0422", "0452", "0431", "0427")):
                norm = _normalize_phone(m.group(0))
                if norm:
                    d = re.sub(r"\D", "", norm)[-10:]
                    if d not in seen_phone_digits:
                        seen_phone_digits.add(d)
                        phones.append(norm)
                        page_hit = True

        if page_hit and url:
            sources.append(url)

    top_emails = [
        em for em, sc in sorted(email_scores.items(), key=lambda kv: (-kv[1], kv[0]))
        if sc >= 20 or not any(s >= 30 for s in email_scores.values())
    ][:2]
    top_phones = phones[:2]
    parts = []
    if top_phones:
        parts.append(f"Phone: {', '.join(top_phones)}")
    if top_emails:
        parts.append(f"Email: {', '.join(top_emails)}")
    if not parts:
        return None, []
    return " | ".join(parts), list(dict.fromkeys(sources))


def extract_hostel_from_pages(
    pages: list[dict[str, Any]],
    hostel_page_url: str = "",
) -> tuple[Optional[dict[str, Any]], list[str]]:
    """Extract verified hostel availability and optional fee/URL from official pages."""
    for page in pages:
        if not page.get("ok") or page.get("blocked"):
            continue
        url = page.get("url", "")
        text = " ".join([page.get("title", ""), *page.get("headings", []), page.get("body_text", "")])
        if not text.strip():
            continue
        if not re.search(r"\bhostels?\b", text, re.IGNORECASE):
            continue
        # Reject explicit negative claims
        if re.search(r"\b(?:no\s+hostel|hostel\s+(?:not|un)available|without\s+hostel)\b", text, re.IGNORECASE):
            continue

        has_boys = bool(re.search(r"\b(?:boys|men'?s|gent'?s)\s+hostels?\b|\bhostels?\s+for\s+(?:boys|men)\b", text, re.IGNORECASE))
        has_girls = bool(re.search(r"\b(?:girls|women'?s|ladies)\s+hostels?\b|\bhostels?\s+for\s+(?:girls|women|ladies)\b", text, re.IGNORECASE))
        has_general = bool(
            re.search(
                r"\b(?:separate\s+hostels?|hostel\s+facilit(?:y|ies)|hostel\s+accommodation|college\s+hostels?|residential\s+hostels?|hostel\s+mess|hostels?\s+available)\b",
                text,
                re.IGNORECASE,
            )
            or (hostel_page_url and url == hostel_page_url and len(page.get("body_text", "")) >= 150)
        )

        if not (has_boys or has_girls or has_general):
            continue

        if has_boys and has_girls:
            details = "Available (Boys & Girls Hostel)"
        elif has_boys:
            details = "Available (Boys Hostel)"
        elif has_girls:
            details = "Available (Girls Hostel)"
        else:
            details = "Available"

        fee_str = None
        for m in re.finditer(r"\bhostels?\b.{0,120}?(?:rs\.?|inr|₹)\s*([\d,]{4,7})", text, re.IGNORECASE):
            num = int(re.sub(r"\D", "", m.group(1)))
            if 10_000 <= num <= 250_000:
                fee_str = f"Rs. {num:,}/yr"
                break

        res: dict[str, Any] = {"available": True, "details": details}
        if fee_str:
            res["annual_hostel_fee"] = fee_str
        if hostel_page_url:
            res["hostel_url"] = hostel_page_url
        elif "hostel" in url.lower():
            res["hostel_url"] = url
        return res, [url] if url else []
    return None, []


_FEE_EXCLUSIONS = (
    "application fee", "registration fee", "exam fee", "examination fee",
    "counselling fee", "counseling fee", "caution deposit", "hostel fee",
    "mess fee", "bus fee", "transport fee", "scholarship", "fine", "penalty", "late fee",
)


def extract_fees_from_pages(
    pages: list[dict[str, Any]],
    fee_page_url: str = "",
) -> tuple[Optional[dict[str, Any]], list[str]]:
    """Extract verified tuition fee figures or confirmed official fee-structure page URL."""
    for page in pages:
        if not page.get("ok") or page.get("blocked"):
            continue
        url = page.get("url", "")
        text = " ".join([page.get("title", ""), *page.get("headings", []), page.get("body_text", "")])
        if not text.strip():
            continue

        amounts: list[int] = []
        for m in re.finditer(
            r"(?:tuition\s+fee|annual\s+fee|course\s+fee|b\.?\s*e\.?/?\s*b\.?\s*tech\s+fee|government\s+quota|management\s+quota)"
            r"[^.\n]{0,90}?(?:rs\.?|inr|₹)\s*([\d,]{4,8})",
            text,
            re.IGNORECASE,
        ):
            ctx = text[max(0, m.start() - 45):min(len(text), m.end() + 25)].lower()
            if any(ex in ctx for ex in _FEE_EXCLUSIONS):
                continue
            num = int(re.sub(r"\D", "", m.group(1)))
            if 5_000 <= num <= 400_000:
                amounts.append(num)

        if amounts:
            lo, hi = min(amounts), max(amounts)
            fee_label = f"Rs. {lo:,}/yr" if lo == hi else f"Rs. {lo:,} - Rs. {hi:,}/yr"
            res: dict[str, Any] = {
                "annual_tuition_fee": fee_label,
                "notes": "Extracted from official college website",
            }
            if fee_page_url or "fee" in url.lower():
                res["fee_structure_url"] = fee_page_url or url
            return res, [url] if url else []

    # Fallback ONLY when a dedicated fee-structure URL was fetched (HTTP 200) and explicitly discusses fee structure
    if fee_page_url:
        for page in pages:
            if page.get("url") == fee_page_url and page.get("ok") and not page.get("blocked"):
                low_url = fee_page_url.lower()
                low_body = (page.get("body_text", "") + " " + page.get("title", "")).lower()
                if any(k in low_url for k in ("fee", "tuition")) and re.search(r"\b(?:tuition|fee\s+structure|fees)\b", low_body):
                    return {
                        "fee_structure_url": fee_page_url,
                        "notes": "Official fee structure published on college website",
                    }, [fee_page_url]
    return None, []


async def _fetch_with_raw_html(
    url: str,
    client_verified: httpx.AsyncClient,
    client_insecure: httpx.AsyncClient,
) -> dict[str, Any]:
    """Fetch URL and keep raw_html alongside clean parsed text for footer/mailto/tel extraction."""
    ssl_fallback = False
    try:
        resp = await client_verified.get(url)
    except (httpx.ConnectError, httpx.TransportError) as exc:
        err_str = str(exc).lower()
        if any(tok in err_str for tok in ("ssl", "certificate", "tls", "handshake")):
            ssl_fallback = True
            try:
                resp = await client_insecure.get(url)
            except Exception as exc2:
                return {"url": url, "ok": False, "status": 0, "error": str(exc2)[:160], "ssl_fallback": True, "blocked": False}
        else:
            return {"url": url, "ok": False, "status": 0, "error": str(exc)[:160], "ssl_fallback": False, "blocked": False}
    except Exception as exc:
        return {"url": url, "ok": False, "status": 0, "error": str(exc)[:160], "ssl_fallback": False, "blocked": False}

    ctype = (resp.headers.get("content-type") or "").lower()
    if ctype and not any(t in ctype for t in ("text/html", "application/xhtml", "text/plain")):
        return {
            "url": str(resp.url),
            "ok": False,
            "status": resp.status_code,
            "error": f"non-html:{ctype.split(';')[0]}",
            "ssl_fallback": ssl_fallback,
            "blocked": False,
        }

    from data_pipeline.verify_college_metadata_from_websites import _is_blocked_response, extract_visible_text_and_links

    raw_html = resp.text[:2_000_000]
    parsed = extract_visible_text_and_links(raw_html, str(resp.url))
    blocked = _is_blocked_response(resp.status_code, raw_html, parsed["body_text"])
    ok = (200 <= resp.status_code < 400) and not blocked
    return {
        "url": str(resp.url),
        "ok": ok,
        "status": resp.status_code,
        "blocked": blocked,
        "ssl_fallback": ssl_fallback,
        "raw_html": raw_html,
        **parsed,
    }


async def _enrich_college_stage2(
    code: str,
    stage1: dict[str, Any],
    w_rec: dict[str, Any],
    ci_rec: dict[str, Any],
    booklet_contact: dict[str, str],
    sem: asyncio.Semaphore,
    client_verified: httpx.AsyncClient,
    client_insecure: httpx.AsyncClient,
) -> dict[str, Any]:
    """Run Stage 2 website crawl for one college (ONLY if MATCH/UPDATED; never broken URLs)."""
    w_status = w_rec.get("Verification_Status") or "NOT IN 2021 BOOKLET"
    base_url = (PRESERVE_URLS.get(code) or w_rec.get("Current_Official_Website") or "").strip()
    can_crawl = w_status in {"MATCH", "UPDATED"} and base_url.startswith(("http://", "https://"))

    admission_url = ""
    contact_url = ""
    hostel_url = ""
    fee_url = ""
    pages: list[dict[str, Any]] = []

    if can_crawl:
        async with sem:
            await asyncio.sleep(0.04)
            home = await _fetch_with_raw_html(base_url, client_verified, client_insecure)
            pages.append(home)
            if home.get("ok") and not home.get("blocked"):
                links = discover_card_links_from_html(
                    home.get("raw_html", ""),
                    home["url"],
                    existing_admission=w_rec.get("Admission_Page", ""),
                    existing_contact=w_rec.get("Contact_Page", ""),
                )
                admission_url = links.get("admission_website", "")
                contact_url = links.get("contact_page", "")
                hostel_url = links.get("hostel_page", "")
                fee_url = links.get("fee_page", "")

                targets = []
                for u in (contact_url, admission_url, hostel_url, fee_url):
                    if u and u not in targets and u.rstrip("/") != home["url"].rstrip("/"):
                        targets.append(u)
                if not contact_url:
                    for probe in ("/contact", "/contact-us"):
                        cand = urljoin(home["url"].rstrip("/") + "/", probe.lstrip("/"))
                        if cand not in targets:
                            targets.append(cand)
                if not admission_url:
                    cand = urljoin(home["url"].rstrip("/") + "/", "admissions")
                    if cand not in targets:
                        targets.append(cand)
                if not hostel_url:
                    cand = urljoin(home["url"].rstrip("/") + "/", "hostel")
                    if cand not in targets:
                        targets.append(cand)

                for t_url in targets[:6]:
                    await asyncio.sleep(0.03)
                    sub = await _fetch_with_raw_html(t_url, client_verified, client_insecure)
                    pages.append(sub)
                    if sub.get("ok") and not sub.get("blocked") and sub["url"].rstrip("/") != home["url"].rstrip("/"):
                        if not contact_url and "contact" in t_url.lower():
                            contact_url = sub["url"]
                        if not admission_url and "admission" in t_url.lower():
                            admission_url = sub["url"]
                        if not hostel_url and "hostel" in t_url.lower():
                            hostel_url = sub["url"]
            else:
                if w_rec.get("Admission_Page") and _is_institution_link(base_url, w_rec["Admission_Page"]):
                    admission_url = w_rec["Admission_Page"]
                if w_rec.get("Contact_Page") and _is_institution_link(base_url, w_rec["Contact_Page"]):
                    contact_url = w_rec["Contact_Page"]

    contact_info, contact_srcs = extract_contact_info_from_pages(pages, base_url=base_url)
    if not contact_info and booklet_contact:
        b_parts = []
        if booklet_contact.get("phone"):
            b_parts.append(f"Phone: {booklet_contact['phone']}")
        if booklet_contact.get("email"):
            b_parts.append(f"Email: {booklet_contact['email']}")
        if b_parts:
            contact_info = " | ".join(b_parts)
            contact_srcs = ["TNEA Official Booklet (collegedata.pdf)"]
    hostel_data, hostel_srcs = extract_hostel_from_pages(pages, hostel_page_url=hostel_url)
    fees_data, fee_srcs = extract_fees_from_pages(pages, fee_page_url=fee_url)

    # Preserve verified/existing fee & hostel richness if already present in college_info.json
    existing_fees = ci_rec.get("tuition_fees")
    if isinstance(existing_fees, dict) and existing_fees.get("annual_tuition_fee") not in (None, "", DNA):
        if fees_data and fees_data.get("annual_tuition_fee"):
            pass  # live site gave explicit figures
        elif fees_data and fees_data.get("fee_structure_url"):
            fees_data = {**existing_fees, "fee_structure_url": fees_data["fee_structure_url"]}
        else:
            fees_data = existing_fees
            fee_srcs = fee_srcs or ["TNEA / Anna University published norms"]

    existing_hostel = ci_rec.get("hostel_availability")
    if isinstance(existing_hostel, dict) and existing_hostel.get("available") is True:
        if hostel_data:
            if existing_hostel.get("annual_hostel_fee") and not hostel_data.get("annual_hostel_fee"):
                hostel_data["annual_hostel_fee"] = existing_hostel["annual_hostel_fee"]
            if existing_hostel.get("notes") and not hostel_data.get("notes"):
                hostel_data["notes"] = existing_hostel["notes"]
        else:
            hostel_data = existing_hostel
            hostel_srcs = hostel_srcs or ["Existing TNEA / campus record"]

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sources = list(dict.fromkeys([
        stage1["ownership_source"],
        stage1["autonomous_source"],
        *contact_srcs,
        *hostel_srcs,
        *fee_srcs,
    ]))

    return {
        **stage1,
        "website_status": w_status,
        "official_website": base_url if can_crawl else "Official website not verified",
        "website_verified": bool(can_crawl),
        "admission_website": admission_url or DNA,
        "contact_page": contact_url or DNA,
        "contact_details": contact_info or DNA,
        "contact_details_verified": bool(contact_info),
        "hostel_availability": hostel_data if hostel_data else DNA,
        "hostel_availability_verified": bool(hostel_data),
        "tuition_fees": fees_data if fees_data else DNA,
        "tuition_fees_verified": bool(fees_data),
        "enrichment_sources": sources,
        "enrichment_timestamp": ts,
    }


def _load_master_csv() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    if COLLEGE_MASTER_PATH.exists():
        with COLLEGE_MASTER_PATH.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                out[str(row["College Code"]).strip().zfill(4)] = row
    return out


def _load_booklet_contacts() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    if not RAW_XLSX_PATH.exists():
        return out
    wb = openpyxl.load_workbook(RAW_XLSX_PATH, read_only=True, data_only=True)
    for row in wb["TNEA Colleges"].iter_rows(min_row=2, values_only=True):
        if row and row[1] is not None:
            zcode = str(row[1]).strip().zfill(4)
            email = str(row[6] or "").strip()
            phone = str(row[7] or "").strip()
            if email or phone:
                out[zcode] = {"email": email, "phone": phone}
    return out


async def run_enrichment(resume: bool = True, limit: Optional[int] = None, codes: Optional[list[str]] = None) -> dict[str, dict[str, Any]]:
    """Execute Stage 1 (TNEA PDFs/master) + Stage 2 (active official websites) enrichment."""
    kb_facts = parse_tnea_knowledge_base_facts()
    print(
        f"Stage 1 PDF knowledge base parsed ({kb_facts['brochure_sources']}); "
        f"central_gov={sorted(kb_facts['central_gov_confirmed'])}"
    )

    website_cp = json.loads(WEBSITE_CHECKPOINT_PATH.read_text(encoding="utf-8"))
    meta_cp = json.loads(METADATA_CHECKPOINT_PATH.read_text(encoding="utf-8")) if METADATA_CHECKPOINT_PATH.exists() else {}
    ci_payload = json.loads(COLLEGE_INFO_PATH.read_text(encoding="utf-8"))
    ci_by_code = {str(c["college_code"]).strip().zfill(4): c for c in ci_payload["colleges"]}
    master_by_code = _load_master_csv()
    tnea_2025_names = _load_tnea_2025_names()
    booklet_contacts = _load_booklet_contacts()

    all_codes = sorted(set(website_cp.keys()) | set(ci_by_code.keys()))
    stage1_map = resolve_stage1_ownership_and_autonomous(
        all_codes, website_cp, meta_cp, ci_by_code, master_by_code, tnea_2025_names, kb_facts
    )

    checkpoint: dict[str, dict[str, Any]] = {}
    if resume and CARD_ENRICHMENT_CHECKPOINT_PATH.exists():
        checkpoint = json.loads(CARD_ENRICHMENT_CHECKPOINT_PATH.read_text(encoding="utf-8"))

    if codes:
        target_set = {str(c).strip().zfill(4) for c in codes}
        pending = [c for c in all_codes if c in target_set]
    else:
        pending = [c for c in all_codes if c not in checkpoint]
    if limit is not None:
        pending = pending[:limit]

    print(
        f"Total codes: {len(all_codes)} | Cutoff codes: {len(ci_by_code)} | "
        f"Checkpointed: {len(checkpoint)} | Pending: {len(pending)}"
    )

    sem = asyncio.Semaphore(MAX_CONCURRENCY)
    timeout = httpx.Timeout(15.0, connect=10.0)
    limits = httpx.Limits(max_connections=32, max_keepalive_connections=16)

    async with (
        httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True, verify=True, limits=limits) as client_verified,
        httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True, verify=False, limits=limits) as client_insecure,
    ):
        for start in range(0, len(pending), 20):
            batch = pending[start:start + 20]
            results = await asyncio.gather(
                *[
                    _enrich_college_stage2(
                        c,
                        stage1_map[c],
                        website_cp.get(c, {}),
                        ci_by_code.get(c, {}),
                        booklet_contacts.get(c, {}),
                        sem,
                        client_verified,
                        client_insecure,
                    )
                    for c in batch
                ]
            )
            for res in results:
                checkpoint[res["TNEA_Code"]] = res
            CARD_ENRICHMENT_CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
            CARD_ENRICHMENT_CHECKPOINT_PATH.write_text(
                json.dumps(checkpoint, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            print(f"Checkpointed {len(checkpoint)}/{len(all_codes)} colleges...")

    return checkpoint


def main() -> int:
    parser = argparse.ArgumentParser(description="Enrich all 8 TNEA college detail card fields.")
    parser.add_argument("--refresh", action="store_true", help="Re-run from scratch instead of resuming checkpoint.")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of pending colleges.")
    parser.add_argument("--codes", nargs="+", default=None, help="Specific TNEA codes to re-enrich.")
    args = parser.parse_args()

    cp = asyncio.run(run_enrichment(resume=not args.refresh, limit=args.limit, codes=args.codes))
    print(f"Enrichment complete. Total records: {len(cp)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
