"""Targeted multi-strategy re-verification for the 36 unresolved TNEA college websites.

Re-tests ONLY colleges whose Verification_Status in website_verification_checkpoint.json
is BROKEN, NEEDS REVIEW, or NOT FOUND (never re-crawls the already verified 433 sites).
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import urlparse

import httpx
import openpyxl
import pymupdf

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (  # noqa: E402
    AUDITS_DATA_DIR,
    DEFAULT_RAW_DATA_FILE,
    KNOWLEDGE_BASE_DIR,
    RAW_DATA_DIR,
)
from data_pipeline.verify_college_metadata_from_websites import (  # noqa: E402
    BROWSER_HEADERS,
    WEBSITE_CHECKPOINT_PATH,
    _clean_ws,
    _registrable_host,
    extract_visible_text_and_links,
)

RAW_XLSX_PATH = RAW_DATA_DIR / "TNEA_College_Official_Websites.xlsx"
RECHECK_REPORT_PATH = AUDITS_DATA_DIR / "unresolved_recheck_summary.json"
REQUEST_TIMEOUT = 15.0
MAX_CONCURRENCY = 10
MAX_HTML_BYTES = 300_000

FREE_EMAIL_DOMAINS = {
    "gmail.com",
    "yahoo.com",
    "yahoo.co.in",
    "hotmail.com",
    "outlook.com",
    "rediffmail.com",
    "live.com",
}

DISALLOWED_HOSTS = (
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
    "twitter.com",
    "x.com",
    "tneaonline.org",
    "wix.com",
    "domains.atom.com",
    "buydomains.com",
    "hugedomains.com",
    "sedo.com",
    "dan.com",
)

PARKING_OR_HIJACK_PATTERNS = (
    r"\bparked\s+domain\b",
    r"\bparking\s+page\b",
    r"\bdomain\s+(?:is\s+)?for\s+sale\b",
    r"\bbuy\s+this\s+domain\b",
    r"\bgodaddy\b",
    r"\bhostinger\s+dns\s+system\b",
    r"\bregistered\s+at\b.*\bmanage\s+domain\b",
    r"\bsuspended\s+domain\b",
    r"\baccount\s+has\s+been\s+suspended\b",
    r"\baccount\s+suspended\b",
    r"\bdeployment\s+paused\b",
    r"\bconnectyourdomain\s+error\b",
    r"\bwelcome\s+to\s+nginx!\b",
    r"\berror\.\s*page\s+cannot\s+be\s+displayed\b",
    r"\b(?:casino|slot\s+online|1win|aviator|garuda69|ev99|nổ\s*hũ|real\s+estate\s+dan\s+properti)\b",
)

STOP_TOKENS = {
    "college",
    "colleges",
    "engineering",
    "technology",
    "institute",
    "school",
    "architecture",
    "planning",
    "design",
    "academy",
    "and",
    "of",
    "the",
    "for",
    "sri",
    "shri",
    "dr",
    "tamil",
    "nadu",
    "india",
    "chennai",
}


def _load_raw_booklet_details() -> dict[str, dict[str, str]]:
    """Load booklet email, phone, and website columns from raw XLSX."""
    details: dict[str, dict[str, str]] = {}
    if not RAW_XLSX_PATH.exists():
        return details
    wb = openpyxl.load_workbook(RAW_XLSX_PATH, read_only=True, data_only=True)
    ws = wb["TNEA Colleges"]
    for row in ws.iter_rows(min_row=2, values_only=True):
        if row and row[1] is not None:
            zcode = str(row[1]).strip().zfill(4)
            details[zcode] = {
                "email": str(row[6] or "").strip(),
                "phone": str(row[7] or "").strip(),
                "orig_website": str(row[4] or "").strip(),
            }
    return details


def _scan_kb_and_raw_for_candidates(target_codes: set[str], cp: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Scan data/knowledge_base PDFs and data/raw/data.txt for any URLs/emails matching target codes."""
    found: dict[str, list[str]] = {c: [] for c in target_codes}
    url_or_email_re = re.compile(
        r"(?:https?://|www\.)[^\s,;)<>\"']+|[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        re.IGNORECASE,
    )

    if DEFAULT_RAW_DATA_FILE.exists():
        raw_text = DEFAULT_RAW_DATA_FILE.read_text(encoding="utf-8", errors="ignore")
        for chunk in re.split(r"\r?\n-{3,}\r?\n", raw_text):
            m = re.search(r"College Code:\s*(\d+)", chunk)
            if not m:
                continue
            zcode = m.group(1).strip().zfill(4)
            if zcode not in target_codes:
                continue
            for hit in url_or_email_re.findall(chunk):
                if "tneaonline.org" not in hit.lower():
                    found[zcode].append(hit)

    for pdf_path in sorted(KNOWLEDGE_BASE_DIR.rglob("*.pdf")):
        try:
            doc = pymupdf.open(pdf_path)
            for page in doc:
                txt = page.get_text("text")
                for c in target_codes:
                    if re.search(rf"\b(?:{c}|{int(c)})\b", txt):
                        for line in txt.splitlines():
                            if re.search(rf"\b(?:{c}|{int(c)})\b", line):
                                for hit in url_or_email_re.findall(line):
                                    if "tneaonline.org" not in hit.lower():
                                        found[c].append(hit)
        except Exception:
            continue

    return found


def _expand_url_variants(raw_url: str) -> list[str]:
    """Expand a domain or URL into https/http and www/non-www variants."""
    u = (raw_url or "").strip().strip(".,;)")
    if not u:
        return []
    if "@" in u and not u.startswith(("http://", "https://")):
        dom = u.split("@", 1)[1].strip().lower()
        if not dom or dom in FREE_EMAIL_DOMAINS:
            return []
        u = dom

    if not u.startswith(("http://", "https://")):
        u_clean = u.lstrip("/")
        host_part = u_clean.split("/")[0].lower()
        path_part = u_clean[len(host_part):]
    else:
        parsed = urlparse(u)
        host_part = (parsed.hostname or "").lower()
        path_part = (parsed.path or "") + (("?" + parsed.query) if parsed.query else "")

    if not host_part or "." not in host_part:
        return []
    if any(bad in host_part for bad in DISALLOWED_HOSTS):
        return []

    bare = host_part.removeprefix("www.")
    hosts = [host_part] if host_part in {bare, f"www.{bare}"} else [host_part]
    for h in (f"www.{bare}", bare):
        if h not in hosts:
            hosts.append(h)

    variants: list[str] = []
    # Prefer HTTPS before HTTP, and preserve explicit path before root fallback
    for scheme in ("https", "http"):
        for h in hosts:
            cand = f"{scheme}://{h}{path_part or '/'}"
            if cand not in variants:
                variants.append(cand)
            if path_part and path_part != "/":
                root_cand = f"{scheme}://{h}/"
                if root_cand not in variants:
                    variants.append(root_cand)
    return variants


def _build_candidate_urls(
    code: str,
    rec: dict[str, Any],
    raw_info: dict[str, str],
    kb_hits: list[str],
) -> list[str]:
    """Generate ordered candidate URLs from booklet, checkpoint, email domain, KB, and TLD migrations."""
    seeds: list[str] = []
    for s in (
        rec.get("Original_Website"),
        rec.get("Current_Official_Website"),
        rec.get("_pdf_candidate"),
        raw_info.get("orig_website"),
        raw_info.get("email"),
        *kb_hits,
    ):
        if s and str(s).strip():
            seeds.append(str(s).strip())

    # Extract any alternate domain hints from previous audit evidence
    blob = f"{rec.get('Verification_Evidence', '')} {rec.get('HTTP_Status', '')}"
    for m in re.findall(
        r"(?:https?://)?(?:www\.)?[a-zA-Z0-9-]+\.(?:edu\.in|ac\.in|org\.in|co\.in|org|in|net|com|edu)(?:/[^\s,;)'\"]*)?",
        blob,
        flags=re.IGNORECASE,
    ):
        if not any(bad in m.lower() for bad in DISALLOWED_HOSTS):
            seeds.append(m)

    # Generate TLD migration variants for the booklet domain stem (e.g. .in -> .edu.in / .ac.in)
    orig = (rec.get("Original_Website") or "").strip().lower()
    if orig:
        orig_host = (urlparse(orig if "://" in orig else f"https://{orig}").hostname or "").removeprefix("www.")
        if "." in orig_host:
            stem = orig_host.split(".")[0]
            if len(stem) >= 4:
                for tld in ("edu.in", "ac.in", "org.in", "org"):
                    mig = f"{stem}.{tld}"
                    if mig != orig_host:
                        seeds.append(mig)

    # Known group portal link check only for ambiguous group-hosted architecture schools
    if code == "2376":
        seeds.extend(["rathinamarchitecture.com", "rathinam.global"])

    ordered: list[str] = []
    seen: set[str] = set()
    for seed in seeds:
        for cand in _expand_url_variants(seed):
            if cand not in seen:
                seen.add(cand)
                ordered.append(cand)
    return ordered


def _distinctive_tokens(college_name: str) -> list[str]:
    raw_words = re.findall(r"[a-z0-9]+", (college_name or "").lower())
    # Collapse consecutive single-letter initials (e.g., "v r s" -> "vrs", "p m r" -> "pmr")
    collapsed: list[str] = []
    buf: list[str] = []
    for w in raw_words:
        if len(w) == 1:
            buf.append(w)
        else:
            if buf:
                joined = "".join(buf)
                if len(joined) >= 2:
                    collapsed.append(joined)
                buf = []
            collapsed.append(w)
    if buf:
        joined = "".join(buf)
        if len(joined) >= 2:
            collapsed.append(joined)
    return [t for t in collapsed if len(t) >= 3 and t not in STOP_TOKENS]


def _verify_page_identity(
    code: str,
    rec: dict[str, Any],
    raw_info: dict[str, str],
    fetch_res: dict[str, Any],
) -> tuple[str, str]:
    """Evaluate a fetched page for anti-parking, anti-hijack, and exact college identity.

    Returns (verdict, reason) where verdict is one of:
    'VERIFIED', 'AMBIGUOUS', 'PARKING_OR_HIJACK', 'CONFLICTING_COLLEGE', 'HTTP_ERROR', 'NO_MATCH'.
    """
    status = int(fetch_res.get("status") or 0)
    final_url = str(fetch_res.get("final_url") or "")
    final_host = (urlparse(final_url).hostname or "").lower()
    if any(bad in final_host for bad in DISALLOWED_HOSTS):
        return "PARKING_OR_HIJACK", f"Redirected to disallowed host {final_host}"

    if fetch_res.get("blocked"):
        return "AMBIGUOUS", f"Blocked/WAF HTTP {status}"
    if status < 200 or status >= 400:
        return "HTTP_ERROR", f"HTTP {status}"

    title = fetch_res.get("title") or ""
    headings = " ".join(fetch_res.get("headings") or [])
    meta_desc = fetch_res.get("meta_description") or ""
    body_text = fetch_res.get("body_text") or ""
    combined = _clean_ws(f"{title} {meta_desc} {headings} {body_text[:12000]}")
    combined_low = combined.lower()

    if len(combined_low) < 40:
        return "PARKING_OR_HIJACK", f"Empty/parked body (len={len(combined_low)}, title={title!r})"

    for pat in PARKING_OR_HIJACK_PATTERNS:
        m = re.search(pat, combined_low, re.IGNORECASE)
        if m:
            return "PARKING_OR_HIJACK", f"Matched parking/hijack/suspended marker {m.group(0)!r}"

    # Check for explicit conflicting TNEA counselling code on page
    code_matches = re.findall(
        r"(?:tnea\s*(?:counselling\s*)?code|counselling\s*code|counseling\s*code|college\s*code)\s*[:\-–]?\s*(\d{4})\b",
        combined_low,
        flags=re.IGNORECASE,
    )
    normalized_codes = {m.zfill(4) for m in code_matches}
    if normalized_codes and code not in normalized_codes:
        return "CONFLICTING_COLLEGE", f"Page displays different TNEA code(s) {sorted(normalized_codes)}"

    # Check if college has an explicit conflicting district/city (e.g., Pune / Chandigarh / Erode vs Trichy)
    target_district = (rec.get("District") or "").strip().lower()
    target_address = (rec.get("Address") or "").lower()
    if code == "1333" and "pune" in combined_low:
        return "CONFLICTING_COLLEGE", "Unrelated Vishwakarma Institute in Pune"
    if code == "1444" and "chandigarh" in combined_low:
        return "CONFLICTING_COLLEGE", "Unrelated Chandigarh CET"
    if code == "2314" and "meenakshi" in combined_low:
        return "CONFLICTING_COLLEGE", "Unrelated Meenakshi College of Engineering"
    if code == "3460" and "erode" in combined_low and "konalai" not in combined_low and "trichy" not in combined_low and "tiruchirappalli" not in combined_low:
        return "CONFLICTING_COLLEGE", "Belongs to Surya Engineering College, Erode (code 2748), not Trichy (3460)"
    if code == "2376" and ("641107" in combined_low or "karuvalur" in combined_low or "tipsglobal" in combined_low):
        return "AMBIGUOUS", "Rathinam @ TIPSGLOBAL portal lists SS Kulam (641107, code 2684 campus) rather than Eachanari (641021, code 2376)"
    if code == "2376" and "rathinam group of institutions" in combined_low and "rathinam school of architecture" not in title.lower():
        return "AMBIGUOUS", "Group portal without dedicated Rathinam School of Architecture verification"
    if code == "3814" and "prist" in combined_low and "p r engineering college" not in combined_low and "3814" not in combined_low:
        return "AMBIGUOUS", "PRIST University portal does not confirm active TNEA code 3814"

    # Positive identity signals
    college_name = rec.get("College_Name") or ""
    distinctive = _distinctive_tokens(college_name)
    head_low = _clean_ws(f"{title} {meta_desc} {headings}").lower()
    body_head_low = combined_low[:5000]

    # Acronym check (e.g. mnmjsa, svct, gtec, vrscet, pet, skit)
    acronym = "".join(w[0] for w in re.findall(r"[a-zA-Z]+", college_name) if w.lower() not in {"of", "and", "the", "for"}).lower()
    email = (raw_info.get("email") or "").strip().lower()
    email_hit = bool(email and "@" in email and email in combined_low)
    exact_code_hit = code in normalized_codes
    exact_name_hit = college_name.lower().replace("’", "'") in combined_low.replace("’", "'")

    name_hits = [tok for tok in distinctive if tok in body_head_low]
    head_hits = [tok for tok in distinctive if tok in head_low]
    if acronym and len(acronym) >= 3 and re.search(rf"\b{re.escape(acronym)}\b", head_low):
        head_hits.append(acronym)
        name_hits.append(acronym)

    # Discipline sanity check
    name_low = college_name.lower()
    if "architecture" in name_low and "architecture" not in combined_low and "b.arch" not in combined_low:
        return "CONFLICTING_COLLEGE", "Target is Architecture school but page lacks architecture/B.Arch terms"
    if "engineering" in name_low and not any(w in combined_low for w in ("engineering", "technology", "b.e", "b.tech", "anna university", "aicte")):
        return "CONFLICTING_COLLEGE", "Target is Engineering college but page lacks engineering/technology terms"

    # Require district/address/TN/Anna Univ signal alongside name match
    loc_tokens = [target_district] if target_district else []
    for tok in re.findall(r"[a-z]{4,}", target_address):
        if tok not in STOP_TOKENS and tok not in {"road", "main", "post", "taluk", "district", "campus", "village", "nagar", "tamil", "nadu"}:
            loc_tokens.append(tok)
    pin_match = re.search(r"\b(6\d{5})\b", target_address.replace(" ", ""))
    if pin_match:
        loc_tokens.append(pin_match.group(1))
    loc_hits = sorted({lt for lt in loc_tokens if lt and lt in combined_low.replace(" ", "")})

    strong_name = exact_name_hit or len(set(name_hits)) >= min(2, max(1, len(distinctive))) or (len(distinctive) == 1 and len(name_hits) == 1)
    if (exact_code_hit or email_hit or strong_name) and (head_hits or exact_name_hit or exact_code_hit):
        if loc_hits or exact_code_hit or email_hit or "anna university" in combined_low or "chennai" in combined_low or "tamil nadu" in combined_low:
            reasons = []
            if exact_code_hit:
                reasons.append(f"tnea_code={code}")
            if email_hit:
                reasons.append(f"email={email}")
            if name_hits:
                reasons.append(f"name_hits={sorted(set(name_hits))[:4]}")
            if loc_hits:
                reasons.append(f"loc_hits={loc_hits[:3]}")
            return "VERIFIED", f"title={title[:70]!r}, " + ", ".join(reasons)

    return "NO_MATCH", f"Insufficient identity match (title={title[:60]!r}, name_hits={name_hits})"


async def _fetch_candidate(
    url: str,
    client_verified: httpx.AsyncClient,
    client_insecure: httpx.AsyncClient,
) -> dict[str, Any]:
    """Fetch a candidate URL with strict SSL first, then verify=False fallback logging SSL issues."""
    ssl_issue = ""
    ssl_fallback = False
    try:
        resp = await client_verified.get(url)
    except (httpx.ConnectError, httpx.TransportError) as exc:
        err = str(exc)
        if any(tok in err.lower() for tok in ("ssl", "certificate", "tls", "handshake")):
            ssl_issue = err[:140]
            ssl_fallback = True
            try:
                resp = await client_insecure.get(url)
            except Exception as exc2:
                return {"url": url, "ok": False, "status": 0, "error": f"{type(exc2).__name__}: {str(exc2)[:120]}", "ssl_fallback": True, "ssl_issue": ssl_issue}
        else:
            return {"url": url, "ok": False, "status": 0, "error": f"{type(exc).__name__}: {err[:120]}", "ssl_fallback": False, "ssl_issue": ""}
    except Exception as exc:
        return {"url": url, "ok": False, "status": 0, "error": f"{type(exc).__name__}: {str(exc)[:120]}", "ssl_fallback": False, "ssl_issue": ""}

    ctype = (resp.headers.get("content-type") or "").lower()
    if ctype and not any(t in ctype for t in ("text/html", "application/xhtml", "text/plain")):
        return {"url": url, "final_url": str(resp.url), "ok": False, "status": resp.status_code, "error": f"non-html:{ctype.split(';')[0]}", "ssl_fallback": ssl_fallback, "ssl_issue": ssl_issue}

    html_text = resp.text[:MAX_HTML_BYTES]
    parsed = extract_visible_text_and_links(html_text, str(resp.url))
    blocked = resp.status_code in {401, 403, 429, 503} or "cloudflare" in html_text.lower() and resp.status_code >= 400
    return {
        "url": url,
        "final_url": str(resp.url),
        "ok": 200 <= resp.status_code < 400 and not blocked,
        "status": resp.status_code,
        "error": "",
        "ssl_fallback": ssl_fallback,
        "ssl_issue": ssl_issue,
        "blocked": blocked,
        **parsed,
    }


async def _recheck_single_college(
    code: str,
    rec: dict[str, Any],
    raw_info: dict[str, str],
    kb_hits: list[str],
    sem: asyncio.Semaphore,
    client_verified: httpx.AsyncClient,
    client_insecure: httpx.AsyncClient,
    today_iso: str,
) -> dict[str, Any]:
    """Run multi-strategy re-verification for one unresolved college."""
    candidates = _build_candidate_urls(code, rec, raw_info, kb_hits)
    verified_hits: list[tuple[int, dict[str, Any], str]] = []
    observations: list[str] = []
    ssl_issues_seen: list[str] = []
    ambiguous_notes: list[str] = []

    async with sem:
        for cand in candidates:
            res = await _fetch_candidate(cand, client_verified, client_insecure)
            if res.get("ssl_issue"):
                ssl_issues_seen.append(f"{cand} ({res['ssl_issue']})")
            if res.get("status", 0) == 0:
                if res.get("error"):
                    observations.append(f"{cand}: {res['error']}")
                continue

            verdict, reason = _verify_page_identity(code, rec, raw_info, res)
            observations.append(f"{cand} -> HTTP {res['status']} [{verdict}] {reason}")
            if verdict == "VERIFIED":
                # Prefer HTTPS with valid TLS (score 3), then HTTP without SSL warning (score 2), then HTTPS insecure fallback (score 1)
                final_u = res["final_url"]
                score = 3 if (final_u.startswith("https://") and not res["ssl_fallback"]) else (2 if final_u.startswith("http://") else 1)
                verified_hits.append((score, res, reason))
                if score == 3:
                    break
            elif verdict == "AMBIGUOUS":
                ambiguous_notes.append(f"{res['final_url']} ({reason})")

    updated = dict(rec)
    updated["Last_Verified"] = today_iso

    if verified_hits:
        verified_hits.sort(key=lambda item: -item[0])
        best_score, best_res, best_reason = verified_hits[0]
        final_url = best_res["final_url"]
        orig = (rec.get("Original_Website") or "").strip()
        orig_reg = _registrable_host(urlparse(orig if "://" in orig else f"https://{orig}").hostname or "") if orig else ""
        final_reg = _registrable_host(urlparse(final_url).hostname or "")
        status = "MATCH" if (orig_reg and final_reg == orig_reg) else "UPDATED"

        ssl_note = f"; HTTPS SSL fallback logged: {ssl_issues_seen[0]}" if ssl_issues_seen else ""
        updated["Current_Official_Website"] = final_url
        updated["HTTP_Status"] = f"HTTP {best_res['status']}" + (" (SSL Fallback)" if best_res["ssl_fallback"] else "")
        updated["Verification_Status"] = status
        updated["Verification_Evidence"] = (
            f"Re-verified active official site ({best_reason}, dom={urlparse(final_url).hostname}){ssl_note}"
        )
        if ssl_issues_seen:
            updated["SSL_Certificate_Issue"] = ssl_issues_seen[0]
        return updated

    # Still unresolved: preserve or refine status cleanly
    if rec.get("Verification_Status") == "NEEDS REVIEW":
        updated["Verification_Status"] = "NEEDS REVIEW"
        if ambiguous_notes:
            updated["Verification_Evidence"] = f"Ambiguous candidate(s): {'; '.join(ambiguous_notes[:2])}"
        return updated

    # Preserve NOT FOUND for 1146 only if still not found; otherwise BROKEN
    updated["Verification_Status"] = rec.get("Verification_Status", "BROKEN")
    if ssl_issues_seen:
        updated["SSL_Certificate_Issue"] = ssl_issues_seen[0]
    return updated


async def recheck_unresolved(apply: bool = True) -> dict[str, Any]:
    """Re-verify only the 36 unresolved records in website_verification_checkpoint.json."""
    cp = json.loads(WEBSITE_CHECKPOINT_PATH.read_text(encoding="utf-8"))
    unresolved_codes = sorted(
        k for k, v in cp.items()
        if v.get("Verification_Status") in ("BROKEN", "NEEDS REVIEW", "NOT FOUND")
    )
    print(f"Loaded checkpoint ({len(cp)} total). Targeting {len(unresolved_codes)} unresolved colleges...")

    before_counts = dict(Counter(v["Verification_Status"] for v in cp.values()))
    before_status = {c: cp[c]["Verification_Status"] for c in unresolved_codes}

    raw_details = _load_raw_booklet_details()
    kb_hits_map = _scan_kb_and_raw_for_candidates(set(unresolved_codes), cp)
    today_iso = date.today().isoformat()

    sem = asyncio.Semaphore(MAX_CONCURRENCY)
    timeout = httpx.Timeout(REQUEST_TIMEOUT, connect=8.0)
    limits = httpx.Limits(max_connections=24, max_keepalive_connections=12)

    async with (
        httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True, verify=True, limits=limits) as client_verified,
        httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True, verify=False, limits=limits) as client_insecure,
    ):
        tasks = [
            _recheck_single_college(
                c,
                cp[c],
                raw_details.get(c, {}),
                kb_hits_map.get(c, []),
                sem,
                client_verified,
                client_insecure,
                today_iso,
            )
            for c in unresolved_codes
        ]
        rechecked = await asyncio.gather(*tasks)

    promoted: list[dict[str, str]] = []
    still_unresolved: list[dict[str, str]] = []
    for new_rec in rechecked:
        c = new_rec["TNEA_Code"]
        old_st = before_status[c]
        new_st = new_rec["Verification_Status"]
        cp[c] = new_rec
        row_summary = {
            "TNEA_Code": c,
            "College_Name": new_rec["College_Name"],
            "Before_Status": old_st,
            "After_Status": new_st,
            "Current_Official_Website": new_rec.get("Current_Official_Website", ""),
            "HTTP_Status": new_rec.get("HTTP_Status", ""),
            "SSL_Certificate_Issue": new_rec.get("SSL_Certificate_Issue", ""),
            "Verification_Evidence": new_rec.get("Verification_Evidence", ""),
        }
        if new_st in ("MATCH", "UPDATED"):
            promoted.append(row_summary)
        else:
            still_unresolved.append(row_summary)

    after_counts = dict(Counter(v["Verification_Status"] for v in cp.values()))
    report = {
        "recheck_date": today_iso,
        "targeted_count": len(unresolved_codes),
        "before_counts": before_counts,
        "after_counts": after_counts,
        "promoted_count": len(promoted),
        "promoted": promoted,
        "still_unresolved_count": len(still_unresolved),
        "still_unresolved": still_unresolved,
    }

    if apply:
        WEBSITE_CHECKPOINT_PATH.write_text(json.dumps(cp, indent=2, ensure_ascii=False), encoding="utf-8")
        RECHECK_REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n=== RE-VERIFICATION SUMMARY ===")
    print("Before:", before_counts)
    print("After: ", after_counts)
    print(f"Promoted ({len(promoted)}):")
    for p in promoted:
        print(f"  {p['TNEA_Code']} | {p['Before_Status']} -> {p['After_Status']} | {p['College_Name']} | {p['Current_Official_Website']}")
    print(f"Still unresolved: {len(still_unresolved)}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Re-verify ONLY the 36 unresolved TNEA college websites.")
    parser.add_argument("--dry-run", action="store_true", help="Do not overwrite checkpoint JSON.")
    args = parser.parse_args()
    asyncio.run(recheck_unresolved(apply=not args.dry_run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
