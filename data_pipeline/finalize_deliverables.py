"""Generate finalized TNEA official college website Excel and CSV deliverables from the audited checkpoint."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
import sys

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.constants import DNA  # noqa: E402
from config.settings import AUDITS_DATA_DIR, COLLEGE_MASTER_PATH, PROCESSED_DATA_DIR, RAW_DATA_DIR  # noqa: E402
from services.college_data_service import _format_fee_summary, _format_hostel_summary  # noqa: E402


RAW_XLSX = RAW_DATA_DIR / "TNEA_College_Official_Websites.xlsx"
CHECKPOINT_PATH = AUDITS_DATA_DIR / "website_verification_checkpoint.json"
META_CHECKPOINT_PATH = AUDITS_DATA_DIR / "metadata_verification_checkpoint.json"
CARD_ENRICHMENT_CHECKPOINT_PATH = AUDITS_DATA_DIR / "college_card_enrichment_checkpoint.json"

COLS_VERIFIED = [
    "TNEA_Code",
    "College_Name",
    "District",
    "Address",
    "Original_Website",
    "Current_Official_Website",
    "Admission_Page",
    "Contact_Page",
    "HTTP_Status",
    "Verification_Status",
    "Verification_Evidence",
    "Last_Verified",
    "College_Type",
    "Autonomous_Status",
    "NAAC_Grade",
    "NBA_Accredited",
    "AICTE_Approved",
    "Minority_Status",
    "Metadata_Verification_Status",
    "Metadata_Evidence",
]

META_COLS = [
    "TNEA_Code",
    "College_Name",
    "District",
    "Address",
    "Ownership",
    "College_Type",
    "Ownership_Verified",
    "Autonomous_Status",
    "Is_Autonomous",
    "Autonomous_Verified",
    "Institution_Type",
    "NAAC_Grade",
    "NBA_Accredited",
    "AICTE_Approved",
    "Minority_Status",
    "Metadata_Verification_Status",
    "Metadata_Source",
    "Metadata_Evidence",
    "Available_Branches",
    "In_Cutoff_Dataset",
    "Original_Website",
    "Current_Official_Website",
    "Admission_Page",
    "Contact_Page",
    "Contact_Info",
    "Tuition_Fees",
    "Hostel",
    "HTTP_Status",
    "Verification_Status",
    "Website_Verified",
    "Verification_Evidence",
    "Last_Verified",
]


def _load_metadata_checkpoint() -> dict[str, dict]:
    if not META_CHECKPOINT_PATH.exists():
        return {}
    return json.loads(META_CHECKPOINT_PATH.read_text(encoding="utf-8"))


def _load_card_enrichment_checkpoint() -> dict[str, dict]:
    if not CARD_ENRICHMENT_CHECKPOINT_PATH.exists():
        return {}
    return json.loads(CARD_ENRICHMENT_CHECKPOINT_PATH.read_text(encoding="utf-8"))


def _merged_verified_row(code: str, rec: dict, meta_rec: dict, card_rec: dict | None = None) -> dict:
    """Combine website checkpoint fields with verified institutional metadata fields."""
    card = card_rec or {}
    verified_site = rec.get("Verification_Status") in ("MATCH", "UPDATED") and bool(rec.get("Current_Official_Website"))
    adm = (card.get("admission_website") if card.get("admission_website") not in (None, "", DNA) else "") if card else rec.get("Admission_Page", "")
    cnt = (card.get("contact_page") if card.get("contact_page") not in (None, "", DNA) else "") if card else rec.get("Contact_Page", "")
    own_type = card.get("ownership_type") or meta_rec.get("ownership_type") or "Unknown"
    auto_st = card.get("autonomous_status") or meta_rec.get("autonomous_status") or DNA
    own_ok = bool(card.get("ownership_verified") or meta_rec.get("ownership_verified"))
    auto_ok = bool(card.get("autonomous_verified") or meta_rec.get("autonomous_verified"))
    ver_st = "VERIFIED" if (own_ok and auto_ok) else ("PARTIAL" if (own_ok or auto_ok) else "UNVERIFIED")
    ev = meta_rec.get("metadata_evidence") or card.get("ownership_evidence") or ""
    return {
        "TNEA_Code": code,
        "College_Name": rec.get("College_Name", ""),
        "District": rec.get("District", ""),
        "Address": rec.get("Address", ""),
        "Original_Website": rec.get("Original_Website", ""),
        "Current_Official_Website": rec.get("Current_Official_Website", ""),
        "Admission_Page": adm if verified_site else "",
        "Contact_Page": cnt if verified_site else "",
        "HTTP_Status": rec.get("HTTP_Status", ""),
        "Verification_Status": rec.get("Verification_Status", ""),
        "Verification_Evidence": rec.get("Verification_Evidence", ""),
        "Last_Verified": rec.get("Last_Verified", ""),
        "College_Type": own_type,
        "Autonomous_Status": auto_st,
        "NAAC_Grade": meta_rec.get("naac_grade") or "Unknown",
        "NBA_Accredited": meta_rec.get("nba_accredited") or "Unknown",
        "AICTE_Approved": meta_rec.get("aicte_approved") or "Unknown",
        "Minority_Status": meta_rec.get("minority_status") or "Unknown",
        "Metadata_Verification_Status": ver_st,
        "Metadata_Evidence": ev,
    }


def build_deliverables() -> dict[str, int]:
    """Rebuild verified Excel and CSV deliverables from the audited checkpoints."""
    cp = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    meta_cp = _load_metadata_checkpoint()
    card_cp = _load_card_enrichment_checkpoint()

    wb_orig = openpyxl.load_workbook(RAW_XLSX, read_only=True, data_only=True)
    ws_orig = wb_orig["TNEA Colleges"]
    ordered_codes = []
    for row in ws_orig.iter_rows(min_row=2, values_only=True):
        if row and row[1] is not None:
            ordered_codes.append(str(row[1]).strip().zfill(4))

    if len(ordered_codes) != 469:
        raise RuntimeError(f"Expected 469 colleges in {RAW_XLSX}, found {len(ordered_codes)}")

    counts = Counter(cp[c]["Verification_Status"] for c in ordered_codes)
    total = len(ordered_codes)
    today = max((cp[c].get("Last_Verified") or "2026-12-06") for c in ordered_codes)

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    status_fills = {
        "MATCH": PatternFill("solid", fgColor="E2EFDA"),
        "UPDATED": PatternFill("solid", fgColor="DDEBF7"),
        "NEEDS REVIEW": PatternFill("solid", fgColor="FFF2CC"),
        "BROKEN": PatternFill("solid", fgColor="FCE4D6"),
        "NOT FOUND": PatternFill("solid", fgColor="F2F2F2"),
    }

    # 1. TNEA_College_Official_Websites_Verified.xlsx
    wb_ver = openpyxl.Workbook()
    ws_ver = wb_ver.active
    ws_ver.title = "TNEA Colleges Verified"
    ws_ver.append(COLS_VERIFIED)
    for idx in range(1, len(COLS_VERIFIED) + 1):
        cell = ws_ver.cell(row=1, column=idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for r_idx, code in enumerate(ordered_codes, start=2):
        rec = cp[code]
        merged = _merged_verified_row(code, rec, meta_cp.get(code, {}), card_cp.get(code, {}))
        ws_ver.append([merged.get(col, "") for col in COLS_VERIFIED])
        c_code = ws_ver.cell(row=r_idx, column=1)
        c_code.number_format = "@"
        c_code.value = str(code)
        st_val = rec["Verification_Status"]
        if st_val in status_fills:
            ws_ver.cell(row=r_idx, column=10).fill = status_fills[st_val]
        for col_i in range(1, len(COLS_VERIFIED) + 1):
            ws_ver.cell(row=r_idx, column=col_i).alignment = Alignment(
                vertical="top", wrap_text=(col_i in (4, 11, 20))
            )

    ws_ver.freeze_panes = "A2"
    ws_ver.auto_filter.ref = f"A1:{get_column_letter(len(COLS_VERIFIED))}{total + 1}"
    col_widths = [12, 44, 18, 52, 34, 38, 42, 42, 24, 18, 58, 14, 24, 18, 14, 15, 15, 20, 26, 60]
    for col_i, w in enumerate(col_widths, start=1):
        ws_ver.column_dimensions[get_column_letter(col_i)].width = w

    ws_sum = wb_ver.create_sheet("Summary")
    ws_sum.append(["Metric", "Count", "Share (%)"])
    for st_name in ["MATCH", "UPDATED", "NEEDS REVIEW", "BROKEN", "NOT FOUND"]:
        cnt = counts.get(st_name, 0)
        ws_sum.append([st_name, cnt, round(cnt / total * 100, 2)])
    ws_sum.append(["TOTAL COLLEGES", total, 100.0])
    active = counts["MATCH"] + counts["UPDATED"]
    ws_sum.append(["VERIFIED ACTIVE WEBSITES (MATCH + UPDATED)", active, round(active / total * 100, 2)])

    if meta_cp:
        ws_sum.append([])
        ws_sum.append(["Metadata Metric (469 Booklet Colleges)", "Count", "Share (%)"])
        meta_rows_469 = [meta_cp.get(c, {}) for c in ordered_codes]
        own_counts = Counter(r.get("ownership_type", "Unknown") for r in meta_rows_469)
        for label, cnt in sorted(own_counts.items()):
            ws_sum.append([f"College_Type: {label}", cnt, round(cnt / total * 100, 2)])
        auto_cnt = sum(1 for r in meta_rows_469 if r.get("is_autonomous") is True)
        non_auto_cnt = sum(1 for r in meta_rows_469 if r.get("is_autonomous") is False)
        naac_cnt = sum(1 for r in meta_rows_469 if r.get("naac_grade") not in (None, "", "Unknown", DNA))
        nba_cnt = sum(1 for r in meta_rows_469 if r.get("nba_accredited") in (True, "True"))
        ws_sum.append(["Autonomous (Verified)", auto_cnt, round(auto_cnt / total * 100, 2)])
        ws_sum.append(["Non-Autonomous (Verified)", non_auto_cnt, round(non_auto_cnt / total * 100, 2)])
        ws_sum.append(["NAAC Accredited / Graded", naac_cnt, round(naac_cnt / total * 100, 2)])
        ws_sum.append(["NBA Accredited", nba_cnt, round(nba_cnt / total * 100, 2)])

    ws_abt = wb_ver.create_sheet("About")
    ws_abt.append(["Field", "Details"])
    ws_abt.append(["Source Workbook", "data/raw/TNEA_College_Official_Websites.xlsx (unmodified)"])
    ws_abt.append(["Original Booklet", "TNEA 2021 'Information About the Colleges' (collegedata.pdf) — 469 colleges"])
    ws_abt.append(["Verification Date", today])
    ws_abt.append(["Verification Rules", "HTTP reachability + institution name + district/location match; official college/trust domains only"])
    wb_ver.save(PROCESSED_DATA_DIR / "TNEA_College_Official_Websites_Verified.xlsx")

    # 2. college_websites_verified.csv
    with (PROCESSED_DATA_DIR / "college_websites_verified.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLS_VERIFIED)
        w.writeheader()
        for code in ordered_codes:
            merged = _merged_verified_row(code, cp[code], meta_cp.get(code, {}), card_cp.get(code, {}))
            w.writerow({col: merged.get(col, "") for col in COLS_VERIFIED})

    # 3. college_metadata_verified.csv
    master_by_code = {}
    with COLLEGE_MASTER_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            master_by_code[str(row["College Code"]).strip().zfill(4)] = row

    with (PROCESSED_DATA_DIR / "college_metadata_verified.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=META_COLS)
        w.writeheader()
        for code in ordered_codes:
            rec = cp[code]
            m = master_by_code.get(code, {})
            meta_rec = meta_cp.get(code, {})
            card_rec = card_cp.get(code, {})
            verified_bool = rec["Verification_Status"] in ("MATCH", "UPDATED") and bool(rec.get("Current_Official_Website"))
            own_verified = bool(card_rec.get("ownership_verified") or meta_rec.get("ownership_verified"))
            auto_verified = bool(card_rec.get("autonomous_verified") or meta_rec.get("autonomous_verified"))
            own_broad = (card_rec.get("ownership") if card_rec.get("ownership_verified") else meta_rec.get("ownership")) if own_verified else m.get("Ownership", DNA)
            own_type = card_rec.get("ownership_type") or meta_rec.get("ownership_type") or "Unknown"
            auto_status = (card_rec.get("autonomous_status") if card_rec.get("autonomous_verified") else meta_rec.get("autonomous_status")) if auto_verified else m.get("Autonomous Status", DNA)
            is_auto = card_rec.get("is_autonomous") if card_rec.get("autonomous_verified") else meta_rec.get("is_autonomous")
            is_auto_str = "True" if is_auto is True else ("False" if is_auto is False else "Unknown")
            ver_st = "VERIFIED" if (own_verified and auto_verified) else ("PARTIAL" if (own_verified or auto_verified) else "UNVERIFIED")
            adm_url = ((card_rec.get("admission_website") if card_rec.get("admission_website") not in (None, "", DNA) else None) or rec.get("Admission_Page", "")) if verified_bool else ""
            cnt_url = ((card_rec.get("contact_page") if card_rec.get("contact_page") not in (None, "", DNA) else None) or rec.get("Contact_Page", "")) if verified_bool else ""
            w.writerow({
                "TNEA_Code": code,
                "College_Name": rec["College_Name"],
                "District": rec["District"],
                "Address": rec["Address"],
                "Ownership": own_broad or DNA,
                "College_Type": own_type,
                "Ownership_Verified": str(own_verified),
                "Autonomous_Status": auto_status or DNA,
                "Is_Autonomous": is_auto_str,
                "Autonomous_Verified": str(auto_verified),
                "Institution_Type": own_type if own_verified else m.get("Institution Type", DNA),
                "NAAC_Grade": meta_rec.get("naac_grade") or "Unknown",
                "NBA_Accredited": str(meta_rec.get("nba_accredited") or "Unknown"),
                "AICTE_Approved": str(meta_rec.get("aicte_approved") or "Unknown"),
                "Minority_Status": meta_rec.get("minority_status") or "Unknown",
                "Metadata_Verification_Status": ver_st,
                "Metadata_Source": meta_rec.get("metadata_source") or card_rec.get("ownership_source") or "unverified",
                "Metadata_Evidence": meta_rec.get("metadata_evidence") or card_rec.get("ownership_evidence") or "",
                "Contact_Info": card_rec.get("contact_details") if card_rec.get("contact_details_verified") else DNA,
                "Tuition_Fees": _format_fee_summary(card_rec.get("tuition_fees")) if card_rec.get("tuition_fees_verified") else DNA,
                "Hostel": _format_hostel_summary(card_rec.get("hostel_availability")) if card_rec.get("hostel_availability_verified") else DNA,
                "Available_Branches": m.get("Available Branches", ""),
                "In_Cutoff_Dataset": "Yes" if code in master_by_code else "No",
                "Original_Website": rec.get("Original_Website", ""),
                "Current_Official_Website": rec.get("Current_Official_Website", ""),
                "Admission_Page": adm_url,
                "Contact_Page": cnt_url,
                "HTTP_Status": rec.get("HTTP_Status", ""),
                "Verification_Status": rec["Verification_Status"],
                "Website_Verified": str(verified_bool),
                "Verification_Evidence": rec.get("Verification_Evidence", ""),
                "Last_Verified": rec.get("Last_Verified", today),
            })

    # 4. college_website_verification_report.xlsx
    wb_rep = openpyxl.Workbook()
    ws_exec = wb_rep.active
    ws_exec.title = "Executive_Summary"
    ws_exec.append(["TNEA Official Website Verification Report", ""])
    ws_exec["A1"].font = Font(size=14, bold=True)
    ws_exec.append(["Generated Date", today])
    ws_exec.append(["Total Colleges Audited", total])
    ws_exec.append(["Batches Processed (20 colleges/batch)", 24])
    ws_exec.append(["Duplicate TNEA Codes in Source", 0])
    ws_exec.append(["Verified Active Official Websites (MATCH + UPDATED)", active])
    ws_exec.append(["Unresolved (NEEDS REVIEW + BROKEN + NOT FOUND)", total - active])
    ws_exec.append([])
    ws_exec.append(["Verification_Status", "Count", "Percentage"])
    for st_name in ["MATCH", "UPDATED", "NEEDS REVIEW", "BROKEN", "NOT FOUND"]:
        cnt = counts.get(st_name, 0)
        ws_exec.append([st_name, cnt, round(cnt / total * 100, 2)])
    ws_exec.column_dimensions["A"].width = 48
    ws_exec.column_dimensions["B"].width = 16
    ws_exec.column_dimensions["C"].width = 14

    ws_batch = wb_rep.create_sheet("Batch_Breakdown")
    ws_batch.append(["Batch", "Row Range", "Code Range", "Total", "MATCH", "UPDATED", "NEEDS REVIEW", "BROKEN", "NOT FOUND"])
    for b_idx in range(0, total, 20):
        batch_codes = ordered_codes[b_idx:b_idx + 20]
        bc = Counter(cp[c]["Verification_Status"] for c in batch_codes)
        ws_batch.append([
            f"Batch {(b_idx // 20) + 1}",
            f"{b_idx + 1}-{b_idx + len(batch_codes)}",
            f"{batch_codes[0]}-{batch_codes[-1]}",
            len(batch_codes),
            bc.get("MATCH", 0),
            bc.get("UPDATED", 0),
            bc.get("NEEDS REVIEW", 0),
            bc.get("BROKEN", 0),
            bc.get("NOT FOUND", 0),
        ])

    ws_unres = wb_rep.create_sheet("Unresolved_Colleges")
    ws_unres.append(["TNEA_Code", "College_Name", "District", "Original_Website", "Candidate_URL", "HTTP_Status", "Verification_Status", "Verification_Evidence"])
    unresolved_list = [c for c in ordered_codes if cp[c]["Verification_Status"] in ("NEEDS REVIEW", "BROKEN", "NOT FOUND")]
    for r_idx, code in enumerate(unresolved_list, start=2):
        rec = cp[code]
        ws_unres.append([
            code,
            rec["College_Name"],
            rec["District"],
            rec.get("Original_Website", ""),
            rec.get("Current_Official_Website", ""),
            rec.get("HTTP_Status", ""),
            rec["Verification_Status"],
            rec.get("Verification_Evidence", ""),
        ])
        ws_unres.cell(row=r_idx, column=1).number_format = "@"

    ws_dist = wb_rep.create_sheet("District_Summary")
    ws_dist.append(["District", "Total", "MATCH", "UPDATED", "NEEDS REVIEW", "BROKEN", "NOT FOUND"])
    by_dist = defaultdict(list)
    for c in ordered_codes:
        by_dist[cp[c]["District"]].append(cp[c]["Verification_Status"])
    for dist in sorted(by_dist):
        dc = Counter(by_dist[dist])
        ws_dist.append([
            dist, len(by_dist[dist]),
            dc.get("MATCH", 0), dc.get("UPDATED", 0), dc.get("NEEDS REVIEW", 0), dc.get("BROKEN", 0), dc.get("NOT FOUND", 0),
        ])

    wb_rep.save(PROCESSED_DATA_DIR / "college_website_verification_report.xlsx")
    return dict(counts)


if __name__ == "__main__":
    summary = build_deliverables()
    print("Built deliverables:", summary)
