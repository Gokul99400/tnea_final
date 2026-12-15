"""Deterministic, resumable metadata verification pipeline for TNEA colleges.

Inspects verified official college websites (MATCH / UPDATED only; never fetches
BROKEN / NEEDS REVIEW / NOT FOUND URLs) and cross-references authoritative TNEA
and Anna University records to verify:
- ownership_type / ownership (Government, Government Aided, Constituent,
  University Department, Central Government, Private)
- autonomous_status / is_autonomous (Autonomous vs Non-Autonomous)
- naac_grade, nba_accredited, aicte_approved, minority_status, canonical_name
"""

from __future__ import annotations

import argparse
import asyncio
import csv
from datetime import date
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

import httpx
from lxml import html as lxml_html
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
    PROCESSED_DATA_DIR,
)

WEBSITE_CHECKPOINT_PATH = AUDITS_DATA_DIR / "website_verification_checkpoint.json"
METADATA_CHECKPOINT_PATH = AUDITS_DATA_DIR / "metadata_verification_checkpoint.json"
METADATA_AUDIT_CSV_PATH = AUDITS_DATA_DIR / "metadata_verification_audit.csv"
METADATA_VERIFIED_CSV_PATH = PROCESSED_DATA_DIR / "college_metadata_verified.csv"

REQUEST_TIMEOUT = 15.0
MAX_CONCURRENCY = 16
MAX_INTERNAL_PAGES = 3
MAX_HTML_BYTES = 2_000_000

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
}

PRESERVE_URLS = {
    "0001": "https://ceg.annauniv.edu",
    "1315": "https://www.ssn.edu.in",
    "2006": "https://www.psgtech.edu",
}

# Authoritative TNEA governance registries cross-referenced against TNEA 2026 Brochure & Anna University
UNIVERSITY_DEPARTMENT_CODES = {
    "0001": "University Departments of Anna University - CEG Campus",
    "0002": "University Departments of Anna University - ACT Campus",
    "0003": "University Departments of Anna University - SAP Campus",
    "0004": "University Departments of Anna University - MIT Campus",
    "0005": "Annamalai University Faculty of Engineering and Technology",
}

CONSTITUENT_COLLEGE_CODES = {
    "1013": "University College of Engineering Villupuram",
    "1014": "University College of Engineering Tindivanam",
    "1015": "University College of Engineering Arni",
    "1026": "University College of Engineering Kancheepuram",
    "2025": "Anna University Regional Campus - Coimbatore",
    "3011": "University College of Engineering Tiruchirappalli (BIT Campus)",
    "3016": "University College of Engineering Ariyalur",
    "3018": "University College of Engineering Thirukkuvalai",
    "3019": "University College of Engineering Panruti",
    "3021": "University College of Engineering Pattukkottai",
    "4020": "Anna University Regional Campus - Tirunelveli",
    "4023": "University College of Engineering Nagercoil",
    "4024": "University V.O.C. College of Engineering Thoothukudi",
    "5010": "Anna University Regional Campus - Madurai",
    "5017": "University College of Engineering Ramanathapuram",
    "5022": "University College of Engineering Dindigul",
}

CENTRAL_GOVERNMENT_CODES = {
    "1321": "Central Institute of Plastics Engineering and Technology (CIPET)",
    "2343": "Indian Institute of Handloom Technology (IIHT)",
    "5012": "Central Electrochemical Research Institute (CECRI)",
}

STATE_GOVERNMENT_CODES = {
    "1516": "Thanthai Periyar Government Institute of Technology",
    "2005": "Government College of Technology (Autonomous)",
    "2369": "Government College of Engineering, Dharmapuri",
    "2603": "Government College of Engineering (Autonomous), Bargur",
    "2615": "Government College of Engineering (Autonomous), Salem",
    "2709": "Government College of Engineering, Erode",
    "3464": "Government College of Engineering, Thanjavur",
    "3465": "Government College of Engineering, Srirangam",
    "4974": "Government College of Engineering, Tirunelveli",
    "5009": "Government College of Engineering, Bodinayakanur",
    "5901": "Alagappa Chettiar Government College of Engineering and Technology (Autonomous)",
}

GOVERNMENT_AIDED_CODES = {
    "2006": "PSG College of Technology (Autonomous)",
    "2007": "Coimbatore Institute of Technology (Autonomous)",
    "5008": "Thiagarajar College of Engineering (Autonomous)",
}

PUBLIC_OWNERSHIP_BROAD = {
    "University Department": "Government",
    "Constituent": "Government",
    "Central Government": "Government",
    "Government": "Government",
    "Government Aided": "Government Aided",
    "Private": "Private",
}

HIGH_SIGNAL_PATH_TOKENS = (
    ("autonomous", 10),
    ("naac", 9),
    ("iqac", 9),
    ("accreditation", 8),
    ("mandatory-disclosure", 8),
    ("mandatory_disclosure", 8),
    ("disclosure", 7),
    ("nirf", 6),
    ("approvals", 6),
    ("affiliation", 6),
    ("about-us", 5),
    ("aboutus", 5),
    ("about", 4),
)

FALLBACK_INTERNAL_PATHS = (
    "/about",
    "/about-us",
    "/iqac",
    "/naac",
    "/mandatory-disclosure",
    "/accreditation",
)

BLOCKED_MARKERS = (
    "attention required! | cloudflare",
    "cf-browser-verification",
    "just a moment...",
    "checking your browser before accessing",
    "sucuri website firewall",
    "request unsuccessful. incapsula",
    "access denied - goDaddy",
    "403 forbidden",
)


class _FallbackTextParser(HTMLParser):
    """Lightweight stdlib HTML text/link extractor used if lxml fails."""

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self._skip_depth = 0
        self._in_title = False
        self._in_heading = False
        self._cur_href: Optional[str] = None
        self._cur_anchor_text: list[str] = []
        self.title_parts: list[str] = []
        self.headings: list[str] = []
        self.text_parts: list[str] = []
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg", "nav"}:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if t == "title":
            self._in_title = True
        elif t in {"h1", "h2", "h3"}:
            self._in_heading = True
        elif t == "a":
            attr_map = dict(attrs)
            href = (attr_map.get("href") or "").strip()
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                self._cur_href = urljoin(self.base_url, href)
                self._cur_anchor_text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg", "nav"} and self._skip_depth:
            self._skip_depth -= 1
            return
        if t == "title":
            self._in_title = False
        elif t in {"h1", "h2", "h3"}:
            self._in_heading = False
        elif t == "a" and self._cur_href:
            self.links.append((self._cur_href, _clean_ws(" ".join(self._cur_anchor_text))))
            self._cur_href = None
            self._cur_anchor_text = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        txt = _clean_ws(data)
        if not txt:
            return
        if self._in_title:
            self.title_parts.append(txt)
        if self._in_heading:
            self.headings.append(txt)
        if self._cur_href is not None:
            self._cur_anchor_text.append(txt)
        self.text_parts.append(txt)


def _clean_ws(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _registrable_host(host: str) -> str:
    h = (host or "").lower().removeprefix("www.")
    parts = [p for p in h.split(".") if p]
    if len(parts) >= 3 and parts[-2] in {"ac", "edu", "gov", "org", "co", "res", "ernet", "nic"}:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return h


def _same_site(base_url: str, candidate_url: str) -> bool:
    p1 = urlparse(base_url)
    p2 = urlparse(candidate_url)
    if p2.scheme not in {"http", "https"} or not p2.netloc:
        return False
    h1 = (p1.hostname or "").lower().removeprefix("www.")
    h2 = (p2.hostname or "").lower().removeprefix("www.")
    return bool(h1 and h1 == h2)


def extract_visible_text_and_links(html: str, base_url: str) -> dict[str, Any]:
    """Extract clean visible text, title, headings, meta description, and internal links."""
    raw = (html or "")[:MAX_HTML_BYTES]
    if not raw.strip():
        return {"title": "", "headings": [], "meta_description": "", "body_text": "", "links": []}

    try:
        doc = lxml_html.fromstring(raw)
        title = _clean_ws(" ".join(doc.xpath("//title/text()")))
        meta_desc = _clean_ws(
            " ".join(
                doc.xpath(
                    "//meta[translate(@name,'DESCRIPTION','description')='description']/@content | "
                    "//meta[@property='og:description']/@content"
                )
            )
        )
        headings = [_clean_ws(el.text_content()) for el in doc.xpath("//h1 | //h2 | //h3")]
        headings = [h for h in headings if h]

        links: list[tuple[str, str]] = []
        for a in doc.xpath("//a[@href]"):
            href = (a.get("href") or "").strip()
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            abs_url = urljoin(base_url, href).split("#")[0]
            if _same_site(base_url, abs_url):
                links.append((abs_url, _clean_ws(a.text_content())))

        for tag in doc.xpath("//script | //style | //noscript | //svg | //nav"):
            parent = tag.getparent()
            if parent is not None:
                parent.remove(tag)

        body_nodes = doc.xpath("//body")
        body_text = _clean_ws(body_nodes[0].text_content()) if body_nodes else _clean_ws(doc.text_content())
        badge_alts = [
            _clean_ws(val)
            for val in doc.xpath("//img/@alt | //img/@title")
            if re.search(r"\b(?:naac|nba|aicte|autonomous)\b", str(val or ""), re.IGNORECASE)
        ]
        if badge_alts:
            body_text = _clean_ws(body_text + " " + " ".join(badge_alts))
        return {
            "title": title,
            "headings": headings[:40],
            "meta_description": meta_desc,
            "body_text": body_text,
            "links": links,
        }
    except Exception:
        parser = _FallbackTextParser(base_url)
        parser.feed(raw)
        return {
            "title": _clean_ws(" ".join(parser.title_parts)),
            "headings": parser.headings[:40],
            "meta_description": "",
            "body_text": _clean_ws(" ".join(parser.text_parts)),
            "links": [(u, t) for u, t in parser.links if _same_site(base_url, u)],
        }


def select_high_signal_links(base_url: str, links: list[tuple[str, str]], limit: int = MAX_INTERNAL_PAGES) -> list[str]:
    """Select up to `limit` high-signal internal links prioritized by institutional metadata value."""
    scored: dict[tuple[str, str, str], tuple[int, str]] = {}
    base_parsed = urlparse(base_url)
    base_key = (
        (base_parsed.hostname or "").lower().removeprefix("www."),
        (base_parsed.path or "").rstrip("/"),
        base_parsed.query,
    )
    for url, anchor in links:
        parsed = urlparse(url)
        canon_key = (
            (parsed.hostname or "").lower().removeprefix("www."),
            (parsed.path or "").rstrip("/"),
            parsed.query,
        )
        if canon_key == base_key:
            continue
        path_l = (parsed.path or "").lower()
        if any(path_l.endswith(ext) for ext in (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".zip", ".doc", ".docx", ".xls", ".xlsx")):
            continue
        anchor_l = anchor.lower()
        score = 0
        for tok, pts in HIGH_SIGNAL_PATH_TOKENS:
            if tok in path_l or tok.replace("-", " ") in anchor_l:
                score = max(score, pts)
        if score > 0:
            depth = len([seg for seg in path_l.split("/") if seg])
            https_bonus = 1 if parsed.scheme == "https" else 0
            adj = score * 10 - depth + https_bonus
            if canon_key not in scored or adj > scored[canon_key][0]:
                scored[canon_key] = (adj, url)

    ranked = sorted(scored.values(), key=lambda item: (-item[0], len(item[1])))
    chosen = [u for _, u in ranked[:limit]]
    if len(chosen) < limit:
        existing_paths = {urlparse(u).path.rstrip("/").lower() for u in chosen}
        for rel in FALLBACK_INTERNAL_PATHS:
            if len(chosen) >= limit:
                break
            if rel.lower() not in existing_paths:
                chosen.append(urljoin(base_url.rstrip("/") + "/", rel.lstrip("/")))
                existing_paths.add(rel.lower())
    return chosen


def _snippet(text: str, start: int, end: int, radius: int = 45) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return _clean_ws(text[lo:hi])


def _is_non_autonomous_context(text: str, start: int, end: int, college_name: str = "") -> bool:
    prefix_short = text[max(0, start - 50):start].lower()
    prefix_long = text[max(0, start - 150):start].lower()
    suffix = text[end:min(len(text), end + 45)].lower()
    if re.search(r"(?:non[\s-]+|semi[\s-]+)$", prefix_short):
        return True
    if re.match(r"^\s*(?:body|bodies|organization|organisation|society|council|system|vehicle|robot|drone|driving|car|navigation)\b", suffix):
        return True
    # Reject NAAC/UGC self-description ("NAAC was established in 1994 as an autonomous institution of the UGC")
    if re.search(r"\b(?:naac|national assessment and accreditation council)\b", prefix_long) and re.search(
        r"\b(?:established|autonomous institution of (?:the )?(?:ugc|university grants commission))\b",
        prefix_long + " " + suffix,
    ):
        return True
    # Reject aspirational/future statements ("qualify as an autonomous institution", "applying for autonomous")
    if re.search(
        r"\b(?:qualify\s+as|become|striv(?:e|ing)\s+to\s+be|aim(?:s|ing)?\s+to\s+be|apply(?:ing)?\s+for|towards\s+becoming|achieve)\s+(?:an?\s+)?$",
        prefix_short,
    ):
        return True
    # Reject Arts & Science / Polytechnic sister-college mentions
    if re.search(r"\b(?:arts\s+and\s+science|arts\s*&\s*science|polytechnic)\s*$", prefix_short):
        return True
    # Sister-college / partner-college guard when a college/school name immediately precedes the match
    clause = text[max(0, start - 105):start]
    # Isolate the nearest clause after sentence punctuation or 'and' (do not split on abbreviation dots like A.V.C.)
    clause_tail = re.split(r"(?<![A-Z])\.\s+|\s*[;\n]\s*|,\s*and\s+|\band\s+", clause)[-1].strip()
    m_named = re.search(
        r"([A-Z][A-Za-z0-9.&'\-\s]{2,70}?\b(?:College(?:\s+of\s+[A-Za-z&\s]+)?|School\s+of\s+[A-Za-z&\s]+|Institute\s+of\s+[A-Za-z&\s]+))"
        r"(?:,\s*[A-Za-z\s]{2,25})?[,(\-–\s]*(?:is\s+|has\s+been\s+|was\s+)?$",
        clause_tail,
    )
    if m_named and college_name:
        named_lower = m_named.group(1).lower()
        target_lower = college_name.lower()
        if "architecture" in target_lower and "architecture" not in named_lower and "engineering" in named_lower:
            return True
        if "engineering" in target_lower and "engineering" not in named_lower and "technology" not in named_lower:
            return True
        if "women" in target_lower and "women" not in named_lower and "rengasamy" in target_lower and "rengasamy" not in named_lower:
            return True
        if "college of engineering" in target_lower and "engineering college" in named_lower and "college of engineering" not in named_lower:
            return True
        named_toks = _college_tokens(named_lower)
        target_toks = _college_tokens(target_lower)
        if named_toks and target_toks and not (named_toks & target_toks):
            return True
    return False


def _college_tokens(college_name: str) -> set[str]:
    stop = {
        "college", "of", "engineering", "and", "technology", "institute", "university",
        "the", "for", "in", "at", "autonomous", "departments", "campus", "school",
        "faculty", "research", "applied", "studies", "chennai", "coimbatore", "madurai",
        "salem", "tiruchirappalli", "vellore", "dr", "sri", "st", "k", "s", "r", "a", "p", "m",
    }
    toks = {t for t in re.findall(r"[a-z0-9]+", (college_name or "").lower()) if len(t) >= 3 and t not in stop}
    return toks


def _page_matches_college_identity(page: dict[str, Any], college_name: str) -> bool:
    """Guard against group/trust portals leaking sister-college metadata."""
    toks = _college_tokens(college_name)
    if not toks:
        return True
    header_blob = " ".join([page.get("title", ""), *page.get("headings", [])[:5]]).lower()
    body_head = (page.get("body_text", "")[:1200]).lower()
    combined = header_blob + " " + body_head
    target_lower = (college_name or "").lower()
    if "architecture" in target_lower and "architecture" not in combined:
        return False
    if "women" in target_lower and "women" not in combined and "rengasamy" in target_lower and "rengasamy" not in combined:
        return False
    return any(tok in combined for tok in toks)


_AUTONOMOUS_PATTERNS = (
    re.compile(r"\ban?\s+autonomous\s+(?:institution|college|institute|engineering\s+college)\b", re.IGNORECASE),
    re.compile(r"\b(?:conferred|granted|awarded)\s+(?:with\s+)?autonomous\s+status\b", re.IGNORECASE),
    re.compile(r"\bautonomous\s+status\s+(?:conferred|granted|awarded)\b", re.IGNORECASE),
    re.compile(r"\bdeclared\s+(?:as\s+)?(?:an?\s+)?autonomous\b", re.IGNORECASE),
    re.compile(r"\bugc\s+autonomous\b", re.IGNORECASE),
    re.compile(r"\(\s*autonomous\s*\)", re.IGNORECASE),
    re.compile(r"(?:\||-|–)\s*autonomous\s*(?:\||-|–|$)", re.IGNORECASE),
)
_NON_AUTONOMOUS_RE = re.compile(r"\bnon[\s-]+autonomous\b", re.IGNORECASE)


def extract_autonomous_from_pages(
    pages: list[dict[str, Any]],
    official_tnea_names: list[str],
    college_name: str = "",
    tnea_code: str = "",
) -> tuple[str, Optional[bool], bool, Optional[str], str]:
    """Determine Autonomous vs Non-Autonomous strictly from explicit evidence."""
    # 1. Explicit `(Autonomous)` in official TNEA / booklet name, or Anna/Annamalai University Depts
    for nm in official_tnea_names:
        if re.search(r"\(\s*autonomous\s*\)", nm or "", re.IGNORECASE):
            return "Autonomous", True, True, f"Official TNEA title: {nm}", "tnea_master"
    if tnea_code in UNIVERSITY_DEPARTMENT_CODES:
        return "Autonomous", True, True, f"Statutory university department ({UNIVERSITY_DEPARTMENT_CODES[tnea_code]})", "tnea_master"

    # 2. Explicit website claims (title / headings / meta / body)
    matched_non_auto_ev: Optional[str] = None
    for idx, page in enumerate(pages):
        if idx > 0 and not _page_matches_college_identity(page, college_name):
            continue
        header_chunks = [page.get("title", ""), page.get("meta_description", ""), *page.get("headings", [])]
        page_url_l = (page.get("url") or "").lower()
        include_body = not any(seg in page_url_l for seg in ("/event/", "/events/", "/news/"))
        search_blobs = header_chunks + ([page.get("body_text", "")] if include_body else [])
        for blob in search_blobs:
            if not blob:
                continue
            m_non = _NON_AUTONOMOUS_RE.search(blob)
            if m_non and not matched_non_auto_ev:
                matched_non_auto_ev = _snippet(blob, m_non.start(), m_non.end())
            for pat in _AUTONOMOUS_PATTERNS:
                for m in pat.finditer(blob):
                    if _is_non_autonomous_context(blob, m.start(), m.end(), college_name=college_name):
                        continue
                    # For parenthetical `(Autonomous)` in body text, require target college tokens nearby
                    if pat.pattern.startswith(r"\(\s*autonomous") and blob is page.get("body_text", ""):
                        ctx = blob[max(0, m.start() - 100):m.start()].lower()
                        toks = _college_tokens(college_name)
                        if toks and not any(t in ctx for t in toks):
                            continue
                    return (
                        "Autonomous",
                        True,
                        True,
                        f"[{page.get('url', 'website')}] {_snippet(blob, m.start(), m.end())}",
                        "official_website",
                    )

    if matched_non_auto_ev:
        return "Non-Autonomous", False, True, f"Website explicitly states Non-Autonomous: {matched_non_auto_ev}", "official_website"

    # 3. Live non-blocked website inspected without autonomous claim -> verified Non-Autonomous when affiliated
    valid_pages = [p for p in pages if p.get("ok") and not p.get("blocked") and len(p.get("body_text", "")) >= 150]
    if valid_pages:
        return (
            "Non-Autonomous",
            False,
            True,
            f"Inspected {len(valid_pages)} live official page(s) ({valid_pages[0].get('url', '')}); no autonomous status claimed; listed without (Autonomous) in TNEA records",
            "official_website+tnea_master",
        )

    # 4. Blocked or no active website -> never guess from name alone
    return DNA, None, False, None, "unverified"


def extract_ownership_from_pages(
    tnea_code: str,
    pages: list[dict[str, Any]],
    official_tnea_names: list[str],
    existing_master_ownership: str = "",
    existing_ci_ownership: str = "",
) -> tuple[str, str, bool, Optional[str], str]:
    """Determine granular ownership_type and broad ownership without hallucination."""
    zcode = str(tnea_code).strip().zfill(4)

    if zcode in UNIVERSITY_DEPARTMENT_CODES:
        return (
            "University Department",
            "Government",
            True,
            f"TNEA Brochure & Anna/Annamalai University registry: {UNIVERSITY_DEPARTMENT_CODES[zcode]}",
            "tnea_master",
        )
    if zcode in CONSTITUENT_COLLEGE_CODES:
        return (
            "Constituent",
            "Government",
            True,
            f"TNEA Brochure Section 1(iv) Anna University constituent/regional campus: {CONSTITUENT_COLLEGE_CODES[zcode]}",
            "tnea_master",
        )
    if zcode in CENTRAL_GOVERNMENT_CODES:
        return (
            "Central Government",
            "Government",
            True,
            f"TNEA Brochure Section 1(iii) Central Government institution: {CENTRAL_GOVERNMENT_CODES[zcode]}",
            "tnea_master",
        )
    if zcode in STATE_GOVERNMENT_CODES:
        return (
            "Government",
            "Government",
            True,
            f"TNEA Brochure Section 1(i) State Government Engineering College: {STATE_GOVERNMENT_CODES[zcode]}",
            "tnea_master",
        )
    if zcode in GOVERNMENT_AIDED_CODES:
        return (
            "Government Aided",
            "Government Aided",
            True,
            f"TNEA Brochure Section 1(ii) Government Aided Engineering College: {GOVERNMENT_AIDED_CODES[zcode]}",
            "tnea_master",
        )

    # Website explicit evidence
    website_private_patterns = (
        re.compile(r"\bself[\s-]+financing\b", re.IGNORECASE),
        re.compile(r"\bunaided\b", re.IGNORECASE),
        re.compile(r"\bprivate\s+(?:engineering\s+)?(?:college|institution|institute)\b", re.IGNORECASE),
        re.compile(r"\b(?:managed|run|established|founded|sponsored)\s+by\s+[^.]{3,90}?\b(?:trust|society|foundation|charities|charitable)\b", re.IGNORECASE),
        re.compile(r"\b(?:educational|charitable)\s+(?:trust|society)\b", re.IGNORECASE),
        re.compile(r"\b(?:linguistic|religious|christian|muslim|hindu)\s+minority\b", re.IGNORECASE),
    )
    website_aided_re = re.compile(
        r"\b(?:government[\s-]+aided|govt\.?\s+aided)\s+(?:engineering\s+)?(?:college|institution|autonomous)\b",
        re.IGNORECASE,
    )
    website_govt_re = re.compile(
        r"\b(?:government\s+(?:college\s+of\s+(?:engineering|technology)|engineering\s+college)|state\s+government\s+institution)\b",
        re.IGNORECASE,
    )

    college_name = official_tnea_names[0] if official_tnea_names else ""
    for idx, page in enumerate(pages):
        if not page.get("ok") or page.get("blocked"):
            continue
        if idx > 0 and not _page_matches_college_identity(page, college_name):
            continue
        blob = " ".join([page.get("title", ""), page.get("meta_description", ""), page.get("body_text", "")])
        if not blob:
            continue
        m_aid = website_aided_re.search(blob)
        if m_aid:
            return "Government Aided", "Government Aided", True, f"[{page.get('url', '')}] {_snippet(blob, m_aid.start(), m_aid.end())}", "official_website"
        m_gov = website_govt_re.search(blob)
        if m_gov and any(w in " ".join(official_tnea_names).lower() for w in ("government", "govt", "thanthai periyar")):
            return "Government", "Government", True, f"[{page.get('url', '')}] {_snippet(blob, m_gov.start(), m_gov.end())}", "official_website"
        for pat in website_private_patterns:
            m_priv = pat.search(blob)
            if m_priv:
                return "Private", "Private", True, f"[{page.get('url', '')}] {_snippet(blob, m_priv.start(), m_priv.end())}", "official_website"

    # Cross-check authoritative TNEA master / info record if explicitly Private / Government / Aided
    for existing in (existing_master_ownership, existing_ci_ownership):
        val = (existing or "").strip()
        if val in {"Private", "Self Financing", "Self-Financing"}:
            return "Private", "Private", True, "TNEA master/college_info explicit Private/Self-Financing record", "tnea_master"
        if val == "Government Aided":
            return "Government Aided", "Government Aided", True, "TNEA master explicit Government Aided record", "tnea_master"
        if val == "Government":
            return "Government", "Government", True, "TNEA master explicit Government record", "tnea_master"

    # Live verified non-blocked affiliated college website outside public/aided TNEA registries -> Private (Self-Financing)
    valid_pages = [p for p in pages if p.get("ok") and not p.get("blocked") and len(p.get("body_text", "")) >= 120]
    if valid_pages:
        for p in valid_pages:
            blob = " ".join([p.get("title", ""), p.get("body_text", "")])
            if _page_matches_college_identity(p, college_name) or re.search(
                r"\b(?:anna\s+university|aicte|tnea|b\.?\s*e\.?|b\.?\s*tech|b\.?\s*arch|engineering|technology|architecture)\b",
                blob,
                re.IGNORECASE,
            ):
                return (
                    "Private",
                    "Private",
                    True,
                    f"Live official website ({p.get('url', '')}) confirms engineering/architecture institution outside TNEA Govt/Govt-Aided/Univ/Central registries (TNEA Brochure Sec 1(vii) Self-Financing)",
                    "official_website+tnea_master",
                )

    return "Unknown", DNA, False, None, "unverified"


_NAAC_GRADE_PATTERNS = (
    re.compile(r"\bnaac\b[^.;\n]{0,55}?\bwith\s+['\"(\[]?(A\+\+|A\+|B\+\+|B\+|A|B|C)['\")\]]?\s*(?:grade|\b)", re.IGNORECASE),
    re.compile(r"\bnaac\b[^.;\n]{0,45}?\bgrade\s*[:\-]?\s*['\"(\[]?(A\+\+|A\+|B\+\+|B\+|A|B|C)['\")\]]?(?:\s|$|[,.;|])", re.IGNORECASE),
    re.compile(r"\bnaac\s+['\"(\[]?(A\+\+|A\+|B\+\+|B\+|A|B|C)['\")\]]?\s*(?:grade|accredited)\b", re.IGNORECASE),
    re.compile(r"\baccredited\s+by\s+naac\s+(?:with\s+)?['\"(\[]?(A\+\+|A\+|B\+\+|B\+|A|B|C)['\")\]]?(?:\s+grade|\s|$|[,.;|])", re.IGNORECASE),
    re.compile(r"\bnaac\s*[:\-]\s*['\"(\[]?(A\+\+|A\+|B\+\+|B\+|A|B|C)['\")\]]?(?:\s|$|[,.;|])", re.IGNORECASE),
    re.compile(r"(?:^|[\s|(\[\"'])(A\+\+|A\+|B\+\+|B\+|A|B|C)['\")\]]?\s+(?:naac\s+grade|grade\s+(?:by|from)\s+naac|naac\s+accredited)\b", re.IGNORECASE),
)
_NAAC_ACCREDITED_ONLY_RE = re.compile(
    r"\b(?:accredited\s+by\s+naac|naac\s+accredited(?:\s+institution)?)\b",
    re.IGNORECASE,
)
_NAAC_ASPIRATIONAL_RE = re.compile(
    r"\b(?:applying|applied|preparing|proposed|aspiring)\s+(?:for\s+)?naac\b",
    re.IGNORECASE,
)


def extract_naac_from_pages(pages: list[dict[str, Any]], college_name: str = "") -> tuple[str, Optional[str]]:
    """Extract explicit NAAC grade or accredited status without false positives."""
    accredited_fallback: Optional[str] = None
    for idx, page in enumerate(pages):
        if not page.get("ok") or page.get("blocked"):
            continue
        if idx > 0 and not _page_matches_college_identity(page, college_name):
            continue
        for blob in (page.get("title", ""), page.get("meta_description", ""), *page.get("headings", []), page.get("body_text", "")):
            if not blob:
                continue
            for pat in _NAAC_GRADE_PATTERNS:
                for m in pat.finditer(blob):
                    ctx = _snippet(blob, m.start(), m.end(), radius=30)
                    if _NAAC_ASPIRATIONAL_RE.search(ctx):
                        continue
                    grade = m.group(1).upper()
                    return grade, f"[{page.get('url', '')}] {ctx}"
            m_acc = _NAAC_ACCREDITED_ONLY_RE.search(blob)
            if m_acc and not accredited_fallback:
                ctx = _snippet(blob, m_acc.start(), m_acc.end(), radius=30)
                if not _NAAC_ASPIRATIONAL_RE.search(ctx):
                    accredited_fallback = f"[{page.get('url', '')}] {ctx}"

    if accredited_fallback:
        return "Accredited", accredited_fallback
    return "Unknown", None


_NBA_TRUE_RE = re.compile(
    r"\b(?:accredited\s+by\s+(?:the\s+)?nba|nba\s+accredited|nba\s+accreditation|"
    r"accredited\s+by\s+(?:the\s+)?national\s+board\s+of\s+accreditation)\b",
    re.IGNORECASE,
)
_NBA_NEG_OR_ASP_RE = re.compile(
    r"\b(?:not\s+accredited\s+by\s+nba|applying\s+for\s+nba|applied\s+for\s+nba|nba\s+under\s+process)\b",
    re.IGNORECASE,
)


def extract_nba_from_pages(pages: list[dict[str, Any]], college_name: str = "") -> tuple[str, Optional[str]]:
    for idx, page in enumerate(pages):
        if not page.get("ok") or page.get("blocked"):
            continue
        if idx > 0 and not _page_matches_college_identity(page, college_name):
            continue
        for blob in (page.get("title", ""), page.get("meta_description", ""), *page.get("headings", []), page.get("body_text", "")):
            if not blob:
                continue
            m = _NBA_TRUE_RE.search(blob)
            if m:
                ctx = _snippet(blob, m.start(), m.end(), radius=35)
                if _NBA_NEG_OR_ASP_RE.search(ctx):
                    continue
                return "True", f"[{page.get('url', '')}] {ctx}"
    return "Unknown", None


_AICTE_RE = re.compile(
    r"\b(?:approved\s+by\s+(?:the\s+)?aicte|aicte\s+approved|"
    r"approved\s+by\s+all\s+india\s+council\s+for\s+technical\s+education|"
    r"aicte\s+permanent\s+id|aicte\s+approval)\b",
    re.IGNORECASE,
)


def extract_aicte_from_pages(pages: list[dict[str, Any]], college_name: str = "") -> tuple[str, Optional[str]]:
    for idx, page in enumerate(pages):
        if not page.get("ok") or page.get("blocked"):
            continue
        if idx > 0 and not _page_matches_college_identity(page, college_name):
            continue
        for blob in (page.get("title", ""), page.get("meta_description", ""), *page.get("headings", []), page.get("body_text", "")):
            if not blob:
                continue
            m = _AICTE_RE.search(blob)
            if m:
                return "True", f"[{page.get('url', '')}] {_snippet(blob, m.start(), m.end(), radius=35)}"
    return "Unknown", None


def extract_minority_from_pages(pages: list[dict[str, Any]], college_name: str = "") -> tuple[str, Optional[str]]:
    for idx, page in enumerate(pages):
        if not page.get("ok") or page.get("blocked"):
            continue
        if idx > 0 and not _page_matches_college_identity(page, college_name):
            continue
        for blob in (page.get("title", ""), page.get("meta_description", ""), *page.get("headings", []), page.get("body_text", "")):
            if not blob:
                continue
            m_non = re.search(r"\bnon[\s-]+minority\b", blob, re.IGNORECASE)
            if m_non:
                return "Non-Minority", f"[{page.get('url', '')}] {_snippet(blob, m_non.start(), m_non.end())}"
            m_ling = re.search(
                r"\b(?:linguistic|telugu|malayalam|tamil|kannada|hindi|sourashtra|gujarati|urdu|marathi)\s+minority\b",
                blob,
                re.IGNORECASE,
            )
            if m_ling:
                return "Linguistic Minority", f"[{page.get('url', '')}] {_snippet(blob, m_ling.start(), m_ling.end())}"
            m_rel = re.search(r"\b(?:religious|christian|muslim|islamic|hindu)\s+minority\b", blob, re.IGNORECASE)
            if m_rel:
                return "Religious Minority", f"[{page.get('url', '')}] {_snippet(blob, m_rel.start(), m_rel.end())}"
            m_min = re.search(r"\bminority\s+(?:institution|status|college)\b", blob, re.IGNORECASE)
            if m_min:
                return "Minority", f"[{page.get('url', '')}] {_snippet(blob, m_min.start(), m_min.end())}"
    return "Unknown", None


def _is_blocked_response(status_code: int, body_html: str, visible_text: str) -> bool:
    if status_code in {401, 403, 429, 503}:
        return True
    low_html = (body_html or "").lower()
    if any(marker in low_html for marker in BLOCKED_MARKERS):
        return True
    if len(visible_text) < 120 and (
        "enable javascript" in low_html
        or '<div id="root"></div>' in low_html
        or '<div id="app"></div>' in low_html
    ):
        return True
    return False


async def _fetch_single_url(
    url: str,
    client_verified: httpx.AsyncClient,
    client_insecure: httpx.AsyncClient,
) -> dict[str, Any]:
    """Fetch a single URL with SSL fallback logging and HTML extraction."""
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

    html_text = resp.text[:MAX_HTML_BYTES]
    parsed = extract_visible_text_and_links(html_text, str(resp.url))
    blocked = _is_blocked_response(resp.status_code, html_text, parsed["body_text"])
    ok = (200 <= resp.status_code < 400) and not blocked
    return {
        "url": str(resp.url),
        "ok": ok,
        "status": resp.status_code,
        "error": "",
        "ssl_fallback": ssl_fallback,
        "blocked": blocked,
        **parsed,
    }


def _load_tnea_2025_names() -> dict[str, str]:
    """Load official college names from data/raw/data.txt keyed by 4-digit code."""
    names: dict[str, str] = {}
    if not DEFAULT_RAW_DATA_FILE.exists():
        return names
    raw = DEFAULT_RAW_DATA_FILE.read_text(encoding="utf-8-sig")
    for chunk in re.split(r"\r?\n-{3,}\r?\n", raw):
        code = ""
        name = ""
        for line in chunk.splitlines():
            if line.startswith("College Code:"):
                code = line.split(":", 1)[1].strip().zfill(4)
            elif line.startswith("College Name and Location:"):
                name = line.split(":", 1)[1].strip()
        if code and name and code not in names:
            names[code] = name
    return names


def _verify_brochure_central_gov_mentions() -> set[str]:
    """Confirm Central Government institutions directly from TNEA 2026 Brochure PDF."""
    confirmed: set[str] = set()
    if not BROCHURE_2026_PATH.exists():
        return confirmed
    doc = pymupdf.open(BROCHURE_2026_PATH)
    full_text = "\n".join(doc[i].get_text("text") for i in range(min(5, len(doc))))
    if "CECRI" in full_text:
        confirmed.add("5012")
    if "CIPET" in full_text:
        confirmed.add("1321")
    if "Indian Institute of Handloom Technology" in full_text or "IIHT" in full_text:
        confirmed.add("2343")
    return confirmed


def _build_record_inputs() -> dict[str, dict[str, Any]]:
    """Assemble combined input records for all 469 booklet + 22 cutoff-only TNEA codes."""
    cp = json.loads(WEBSITE_CHECKPOINT_PATH.read_text(encoding="utf-8"))
    ci_payload = json.loads(COLLEGE_INFO_PATH.read_text(encoding="utf-8"))
    ci_by_code = {str(c["college_code"]).strip().zfill(4): c for c in ci_payload["colleges"]}

    master_by_code: dict[str, dict[str, str]] = {}
    if COLLEGE_MASTER_PATH.exists():
        with COLLEGE_MASTER_PATH.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                master_by_code[str(row["College Code"]).strip().zfill(4)] = row

    tnea_names = _load_tnea_2025_names()
    all_codes = sorted(set(cp.keys()) | set(ci_by_code.keys()))
    inputs: dict[str, dict[str, Any]] = {}
    for code in all_codes:
        w = cp.get(code, {})
        c = ci_by_code.get(code, {})
        m = master_by_code.get(code, {})
        w_status = w.get("Verification_Status") or "NOT IN 2021 BOOKLET"
        url = ""
        if w_status in {"MATCH", "UPDATED"}:
            url = (PRESERVE_URLS.get(code) or w.get("Current_Official_Website") or "").strip()
        official_names = [
            nm
            for nm in (
                w.get("College_Name", ""),
                w.get("Address", ""),
                m.get("Dataset College Name and Location", ""),
                c.get("college_name", ""),
                tnea_names.get(code, ""),
            )
            if nm
        ]
        inputs[code] = {
            "code": code,
            "college_name": w.get("College_Name") or c.get("college_name") or m.get("College Name") or code,
            "district": w.get("District") or c.get("district") or m.get("District") or DNA,
            "website_status": w_status,
            "official_website": url,
            "official_tnea_names": official_names,
            "existing_master_ownership": m.get("Ownership", ""),
            "existing_ci_ownership": c.get("ownership", ""),
            "in_cutoff_db": code in ci_by_code,
        }
    return inputs


async def _inspect_college(
    rec: dict[str, Any],
    sem: asyncio.Semaphore,
    client_verified: httpx.AsyncClient,
    client_insecure: httpx.AsyncClient,
    today_iso: str,
) -> dict[str, Any]:
    """Inspect one college (live site if MATCH/UPDATED, else authoritative TNEA records only)."""
    code = rec["code"]
    url = rec["official_website"]
    can_crawl = rec["website_status"] in {"MATCH", "UPDATED"} and url.startswith(("http://", "https://"))

    pages: list[dict[str, Any]] = []
    if can_crawl:
        async with sem:
            await asyncio.sleep(0.05)
            home = await _fetch_single_url(url, client_verified, client_insecure)
            pages.append(home)
            if home.get("ok") and not home.get("blocked"):
                sub_urls = select_high_signal_links(home["url"], home.get("links", []), limit=MAX_INTERNAL_PAGES)
                for sub in sub_urls:
                    await asyncio.sleep(0.03)
                    pages.append(await _fetch_single_url(sub, client_verified, client_insecure))

    auto_status, is_auto, auto_verified, auto_ev, auto_src = extract_autonomous_from_pages(
        pages,
        rec["official_tnea_names"],
        college_name=rec["college_name"],
        tnea_code=code,
    )
    own_type, own_broad, own_verified, own_ev, own_src = extract_ownership_from_pages(
        code,
        pages,
        rec["official_tnea_names"],
        existing_master_ownership=rec["existing_master_ownership"],
        existing_ci_ownership=rec["existing_ci_ownership"],
    )
    naac_grade, naac_ev = extract_naac_from_pages(pages, rec["college_name"])
    nba_acc, nba_ev = extract_nba_from_pages(pages, rec["college_name"])
    aicte_app, aicte_ev = extract_aicte_from_pages(pages, rec["college_name"])
    min_status, min_ev = extract_minority_from_pages(pages, rec["college_name"])

    sources_used = {s for s in (auto_src, own_src) if s and s != "unverified"}
    if "official_website+tnea_master" in sources_used or (
        "official_website" in sources_used and "tnea_master" in sources_used
    ):
        meta_source = "official_website+tnea_master"
    elif "official_website" in sources_used:
        meta_source = "official_website"
    elif "tnea_master" in sources_used:
        meta_source = "tnea_master_only"
    else:
        meta_source = "unverified"

    if own_verified and auto_verified:
        meta_ver_status = "VERIFIED"
    elif own_verified or auto_verified:
        meta_ver_status = "PARTIAL"
    else:
        meta_ver_status = "UNVERIFIED"

    evidence_parts = [
        part
        for part in (
            f"Ownership: {own_ev}" if own_ev else None,
            f"Autonomous: {auto_ev}" if auto_ev else None,
            f"NAAC: {naac_ev}" if naac_ev else None,
            f"NBA: {nba_ev}" if nba_ev else None,
            f"AICTE: {aicte_ev}" if aicte_ev else None,
            f"Minority: {min_ev}" if min_ev else None,
        )
        if part
    ]

    ssl_fallback = any(p.get("ssl_fallback") for p in pages)
    blocked = bool(pages) and any(p.get("blocked") for p in pages) and not any(p.get("ok") for p in pages)
    http_outcomes = "; ".join(f"{p.get('status')}:{p.get('url')}" for p in pages) if pages else "not_crawled"
    homepage_title = pages[0].get("title", "") if pages else ""

    return {
        "TNEA_Code": code,
        "College_Name": rec["college_name"],
        "Canonical_Name": rec["college_name"],
        "Website_Title": homepage_title,
        "District": rec["district"],
        "In_Cutoff_Dataset": rec["in_cutoff_db"],
        "Website_Status": rec["website_status"],
        "Official_Website": url,
        "Pages_Inspected": len(pages),
        "HTTP_Outcomes": http_outcomes[:300],
        "SSL_Fallback": ssl_fallback,
        "Blocked_Or_JS_Only": blocked,
        "ownership_type": own_type,
        "ownership": own_broad,
        "ownership_verified": own_verified,
        "autonomous_status": auto_status,
        "is_autonomous": is_auto,
        "autonomous_verified": auto_verified,
        "naac_grade": naac_grade,
        "nba_accredited": nba_acc,
        "aicte_approved": aicte_app,
        "minority_status": min_status,
        "metadata_verification_status": meta_ver_status,
        "metadata_source": meta_source,
        "metadata_evidence": " | ".join(evidence_parts)[:1000] if evidence_parts else "No explicit evidence available",
        "last_verified": today_iso,
    }


def _write_audit_csv(checkpoint: dict[str, dict[str, Any]]) -> None:
    AUDITS_DATA_DIR.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "TNEA_Code",
        "College_Name",
        "District",
        "In_Cutoff_Dataset",
        "Website_Status",
        "Official_Website",
        "Pages_Inspected",
        "HTTP_Outcomes",
        "SSL_Fallback",
        "Blocked_Or_JS_Only",
        "ownership_type",
        "ownership",
        "ownership_verified",
        "autonomous_status",
        "is_autonomous",
        "autonomous_verified",
        "naac_grade",
        "nba_accredited",
        "aicte_approved",
        "minority_status",
        "metadata_verification_status",
        "metadata_source",
        "metadata_evidence",
        "last_verified",
    ]
    with METADATA_AUDIT_CSV_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for code in sorted(checkpoint):
            w.writerow(checkpoint[code])


async def run_pipeline(resume: bool = True, limit: Optional[int] = None, codes: Optional[list[str]] = None) -> dict[str, dict[str, Any]]:
    """Run resumable multi-page verification across all TNEA colleges."""
    brochure_central = _verify_brochure_central_gov_mentions()
    if brochure_central:
        print(f"Confirmed Central Government institutions in TNEA 2026 Brochure: {sorted(brochure_central)}")

    inputs = _build_record_inputs()
    checkpoint: dict[str, dict[str, Any]] = {}
    if resume and METADATA_CHECKPOINT_PATH.exists():
        checkpoint = json.loads(METADATA_CHECKPOINT_PATH.read_text(encoding="utf-8"))

    if codes:
        target_set = {str(c).strip().zfill(4) for c in codes}
        pending_codes = [c for c in sorted(inputs) if c in target_set]
    else:
        pending_codes = [c for c in sorted(inputs) if c not in checkpoint]
    if limit is not None:
        pending_codes = pending_codes[:limit]

    print(
        f"Total TNEA records: {len(inputs)} | Already checkpointed: {len(checkpoint)} | Pending: {len(pending_codes)}"
    )

    today_iso = date.today().isoformat()
    sem = asyncio.Semaphore(MAX_CONCURRENCY)
    timeout = httpx.Timeout(REQUEST_TIMEOUT, connect=10.0)
    limits = httpx.Limits(max_connections=32, max_keepalive_connections=16)

    async with (
        httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True, verify=True, limits=limits) as client_verified,
        httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True, verify=False, limits=limits) as client_insecure,
    ):
        for start in range(0, len(pending_codes), 20):
            batch = pending_codes[start:start + 20]
            results = await asyncio.gather(
                *[
                    _inspect_college(inputs[c], sem, client_verified, client_insecure, today_iso)
                    for c in batch
                ]
            )
            for res in results:
                checkpoint[res["TNEA_Code"]] = res
            METADATA_CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
            METADATA_CHECKPOINT_PATH.write_text(
                json.dumps(checkpoint, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            print(f"Checkpointed {len(checkpoint)}/{len(inputs)} colleges...")

    _write_audit_csv(checkpoint)
    return checkpoint


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify TNEA college ownership, autonomous status, and accreditation metadata.")
    parser.add_argument("--refresh", action="store_true", help="Ignore existing checkpoint and re-verify all colleges.")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit on pending colleges to inspect.")
    parser.add_argument("--codes", nargs="+", default=None, help="Specific TNEA codes to re-verify.")
    args = parser.parse_args()

    cp = asyncio.run(run_pipeline(resume=not args.refresh, limit=args.limit, codes=args.codes))
    print(f"Done. Total records in metadata checkpoint: {len(cp)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
