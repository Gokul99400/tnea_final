"""Deterministic QA audit and reconciliation across all 469-college deliverables and chatbot databases."""

import csv
import json
from collections import Counter
from pathlib import Path
import sys
from urllib.parse import urlparse

import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import COLLEGE_INFO_PATH, COLLEGE_MASTER_PATH, PROCESSED_DATA_DIR, RAW_DATA_DIR  # noqa: E402
from services.college_data_service import verified_official_website  # noqa: E402


RAW_XLSX = RAW_DATA_DIR / "TNEA_College_Official_Websites.xlsx"
VERIFIED_XLSX = PROCESSED_DATA_DIR / "TNEA_College_Official_Websites_Verified.xlsx"
REPORT_XLSX = PROCESSED_DATA_DIR / "college_website_verification_report.xlsx"
WEB_CSV = PROCESSED_DATA_DIR / "college_websites_verified.csv"
META_CSV = PROCESSED_DATA_DIR / "college_metadata_verified.csv"

EXPECTED_STATUS = {
    "MATCH": 334,
    "UPDATED": 99,
    "NEEDS REVIEW": 2,
    "BROKEN": 33,
    "NOT FOUND": 1,
}
EXPECTED_NR_403 = set()
EXPECTED_NR_WP = set()
EXPECTED_NR_AMBIG = {"2376", "3814"}
EXPECTED_NOT_FOUND = {"1146"}

DISALLOWED = (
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
    "tneaonline.org",
)


def main() -> int:
    discrepancies = []

    wb_raw = openpyxl.load_workbook(RAW_XLSX, read_only=True, data_only=True)
    raw_rows = [r for r in wb_raw["TNEA Colleges"].iter_rows(min_row=2, values_only=True) if r and r[1] is not None]
    raw_codes = [str(r[1]).strip().zfill(4) for r in raw_rows]
    if len(raw_codes) != 469 or len(set(raw_codes)) != 469:
        discrepancies.append(f"Raw workbook count/uniqueness issue: total={len(raw_codes)}, unique={len(set(raw_codes))}")

    wb_ver = openpyxl.load_workbook(VERIFIED_XLSX, data_only=True)
    ws_ver = wb_ver["TNEA Colleges Verified"]
    ver_rows = list(ws_ver.iter_rows(values_only=True))
    ver_headers = list(ver_rows[0])
    ver_data = [r for r in ver_rows[1:] if r and r[0] is not None]
    ver_codes = [str(r[0]) for r in ver_data]

    required_meta_cols = {
        "College_Type",
        "Autonomous_Status",
        "NAAC_Grade",
        "NBA_Accredited",
        "Metadata_Verification_Status",
        "Metadata_Evidence",
    }
    if not required_meta_cols.issubset(set(ver_headers)):
        discrepancies.append(f"Verified XLSX missing metadata columns: {sorted(required_meta_cols - set(ver_headers))}")

    if ver_codes != raw_codes:
        discrepancies.append("Verified XLSX TNEA_Code list/order differs from raw workbook")
    if any(len(c) != 4 or not c.isdigit() for c in ver_codes):
        discrepancies.append("Some TNEA_Code values in verified XLSX are not 4-digit strings")
    if ver_codes[0] != "0001" or ver_codes[-1] != "5990":
        discrepancies.append(f"Unexpected code bounds: {ver_codes[0]}..{ver_codes[-1]}")

    ver_status_counts = Counter(r[9] for r in ver_data)
    if dict(ver_status_counts) != EXPECTED_STATUS:
        discrepancies.append(f"Verified XLSX status counts mismatch: {dict(ver_status_counts)}")

    unresolved_codes = set()
    nr_codes = set()
    nf_codes = set()
    xlsx_meta_by_code = {}
    h_idx = {h: i for i, h in enumerate(ver_headers)}
    for r in ver_data:
        code, _name, _dist, _addr, _orig, cur, _adm, _cnt, _http_s, st, ev, _lv = r[:12]
        xlsx_meta_by_code[code] = {
            "College_Type": r[h_idx["College_Type"]] if "College_Type" in h_idx else "",
            "Autonomous_Status": r[h_idx["Autonomous_Status"]] if "Autonomous_Status" in h_idx else "",
            "NAAC_Grade": r[h_idx["NAAC_Grade"]] if "NAAC_Grade" in h_idx else "",
            "NBA_Accredited": r[h_idx["NBA_Accredited"]] if "NBA_Accredited" in h_idx else "",
            "Metadata_Verification_Status": r[h_idx["Metadata_Verification_Status"]] if "Metadata_Verification_Status" in h_idx else "",
        }
        if not str(ev or "").strip():
            discrepancies.append(f"Empty Verification_Evidence for {code}")
        if st in ("MATCH", "UPDATED"):
            p = urlparse(str(cur or ""))
            if p.scheme not in ("http", "https") or not p.netloc:
                discrepancies.append(f"Invalid verified URL for {code} ({st}): {cur!r}")
            if any(bad in p.netloc.lower() for bad in DISALLOWED):
                discrepancies.append(f"Disallowed domain for {code}: {cur!r}")
        else:
            unresolved_codes.add(code)
            if st == "NEEDS REVIEW":
                nr_codes.add(code)
            elif st == "NOT FOUND":
                nf_codes.add(code)

    if nr_codes != (EXPECTED_NR_403 | EXPECTED_NR_WP | EXPECTED_NR_AMBIG):
        discrepancies.append(f"NEEDS REVIEW code set mismatch: {sorted(nr_codes)}")
    if nf_codes != EXPECTED_NOT_FOUND:
        discrepancies.append(f"NOT FOUND code set mismatch: {sorted(nf_codes)}")
    if len(unresolved_codes) != 36:
        discrepancies.append(f"Unresolved count != 36: {len(unresolved_codes)}")

    wb_rep = openpyxl.load_workbook(REPORT_XLSX, data_only=True)
    exec_rows = {str(r[0]): r[1] for r in wb_rep["Executive_Summary"].iter_rows(values_only=True) if r and r[0] is not None}
    for k, exp in [
        ("Total Colleges Audited", 469),
        ("Verified Active Official Websites (MATCH + UPDATED)", 433),
        ("Unresolved (NEEDS REVIEW + BROKEN + NOT FOUND)", 36),
        *EXPECTED_STATUS.items(),
    ]:
        if exec_rows.get(k) != exp:
            discrepancies.append(f"Report Executive_Summary mismatch for {k!r}: got {exec_rows.get(k)!r}, expected {exp!r}")

    batch_rows = [r for r in wb_rep["Batch_Breakdown"].iter_rows(min_row=2, values_only=True) if r and r[0]]
    if len(batch_rows) != 24 or sum(int(r[3]) for r in batch_rows) != 469:
        discrepancies.append(f"Report Batch_Breakdown mismatch: batches={len(batch_rows)}")
    unres_rep_rows = [r for r in wb_rep["Unresolved_Colleges"].iter_rows(min_row=2, values_only=True) if r and r[0] is not None]
    if len(unres_rep_rows) != 36 or {str(r[0]).zfill(4) for r in unres_rep_rows} != unresolved_codes:
        discrepancies.append(f"Report Unresolved_Colleges mismatch: count={len(unres_rep_rows)}")

    with WEB_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        web_csv_rows = list(csv.DictReader(f))
    if len(web_csv_rows) != 469 or [r["TNEA_Code"] for r in web_csv_rows] != ver_codes:
        discrepancies.append("college_websites_verified.csv row/code mismatch vs verified XLSX")
    if Counter(r["Verification_Status"] for r in web_csv_rows) != Counter(EXPECTED_STATUS):
        discrepancies.append("college_websites_verified.csv status count mismatch")

    with META_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        meta_csv_rows = list(csv.DictReader(f))
    if len(meta_csv_rows) != 469 or [r["TNEA_Code"] for r in meta_csv_rows] != ver_codes:
        discrepancies.append("college_metadata_verified.csv row/code mismatch vs verified XLSX")
    if sum(1 for r in meta_csv_rows if r["Website_Verified"] == "True") != 433:
        discrepancies.append("college_metadata_verified.csv Website_Verified True count != 433")
    if any(r["Website_Verified"] == "True" and r["TNEA_Code"] in unresolved_codes for r in meta_csv_rows):
        discrepancies.append("Unresolved code marked Website_Verified=True in college_metadata_verified.csv")
    for r in meta_csv_rows:
        xm = xlsx_meta_by_code.get(r["TNEA_Code"], {})
        for fld in ("College_Type", "Autonomous_Status", "NAAC_Grade", "NBA_Accredited", "Metadata_Verification_Status"):
            if str(r.get(fld, "")) != str(xm.get(fld, "")):
                discrepancies.append(f"Metadata mismatch {r['TNEA_Code']} {fld}: meta_csv={r.get(fld)!r} vs xlsx={xm.get(fld)!r}")

    ci_payload = json.loads(COLLEGE_INFO_PATH.read_text(encoding="utf-8"))
    colleges = ci_payload["colleges"]
    if len(colleges) != 397 or len({str(c["college_code"]) for c in colleges}) != 397:
        discrepancies.append(f"college_info.json count/uniqueness issue: {len(colleges)}")

    ci_ver = 0
    ci_unver = 0
    ci_unresolved_leaks = []
    for c in colleges:
        zcode = str(c["college_code"]).strip().zfill(4)
        vurl = verified_official_website(c)
        if c.get("website_verified") is True:
            ci_ver += 1
            if not vurl:
                discrepancies.append(f"college_info.json {zcode} has website_verified=True but fails verified_official_website()")
            if zcode in unresolved_codes:
                ci_unresolved_leaks.append(zcode)
        else:
            ci_unver += 1
            if c.get("official_website") != "Data Not Available":
                discrepancies.append(f"college_info.json unverified {zcode} has official_website={c.get('official_website')!r}")

    if ci_ver != 364 or ci_unver != 33:
        discrepancies.append(f"college_info.json verified/unverified mismatch: {ci_ver}/{ci_unver} != 364/33")
    if ci_unresolved_leaks:
        discrepancies.append(f"Unresolved codes leaked into website_verified=True in college_info.json: {ci_unresolved_leaks}")

    with COLLEGE_MASTER_PATH.open("r", encoding="utf-8", newline="") as f:
        cm_rows = list(csv.DictReader(f))
    if len(cm_rows) != 397:
        discrepancies.append(f"college_master.csv row count != 397: {len(cm_rows)}")
    cm_ver = sum(1 for r in cm_rows if r["Website Verified"] == "True")
    cm_unver = sum(1 for r in cm_rows if r["Website Verified"] == "False")
    if cm_ver != 364 or cm_unver != 33:
        discrepancies.append(f"college_master.csv verified/unverified mismatch: {cm_ver}/{cm_unver}")
    if any(r["Website Verified"] == "True" and str(r["College Code"]).strip().zfill(4) in unresolved_codes for r in cm_rows):
        discrepancies.append("Unresolved code leaked into Website Verified=True in college_master.csv")

    ci_by_zcode = {str(c["college_code"]).strip().zfill(4): c for c in colleges}
    for r in cm_rows:
        zcode = str(r["College Code"]).strip().zfill(4)
        c = ci_by_zcode.get(zcode, {})
        if str(r.get("College Type", "")) != str(c.get("ownership_type", "")):
            discrepancies.append(f"College Type mismatch {zcode}: master={r.get('College Type')!r} vs json={c.get('ownership_type')!r}")
        if str(r.get("NAAC Grade", "")) != str(c.get("naac_grade", "")):
            discrepancies.append(f"NAAC Grade mismatch {zcode}: master={r.get('NAAC Grade')!r} vs json={c.get('naac_grade')!r}")
        if str(r.get("Metadata Verification Status", "")) != str(c.get("metadata_verification_status", "")):
            discrepancies.append(f"Metadata status mismatch {zcode}: master={r.get('Metadata Verification Status')!r} vs json={c.get('metadata_verification_status')!r}")

    print("=== QA RECONCILIATION SUMMARY ===")
    print("Raw XLSX rows:", len(raw_codes), "| Unique codes:", len(set(raw_codes)))
    print("Verified XLSX rows:", len(ver_data), "| Bounds:", ver_codes[0], "..", ver_codes[-1])
    print("Status counts:", dict(ver_status_counts))
    print("Verified active %:", round(433 / 469 * 100, 2), "| Unresolved %:", round(36 / 469 * 100, 2))
    print("NEEDS REVIEW breakdown -> 403:", sorted(nr_codes & EXPECTED_NR_403), "| WP:", sorted(nr_codes & EXPECTED_NR_WP), "| Ambig:", sorted(nr_codes & EXPECTED_NR_AMBIG))
    print("NOT FOUND:", sorted(nf_codes))
    print("college_info.json -> total:", len(colleges), "| verified:", ci_ver, "| unverified:", ci_unver)
    print("college_master.csv -> total:", len(cm_rows), "| verified:", cm_ver, "| unverified:", cm_unver)
    print("Discrepancies found:", len(discrepancies))
    for d in discrepancies:
        print("  DISCREPANCY:", d)
    return 1 if discrepancies else 0


if __name__ == "__main__":
    raise SystemExit(main())
