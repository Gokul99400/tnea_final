"""Integrate verified TNEA official college websites into college_info.json and college_master.csv."""

import csv
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.constants import DNA  # noqa: E402
from config.settings import AUDITS_DATA_DIR, COLLEGE_INFO_PATH, COLLEGE_MASTER_PATH  # noqa: E402
from services.college_data_service import _format_fee_summary, _format_hostel_summary  # noqa: E402


CHECKPOINT_PATH = AUDITS_DATA_DIR / "website_verification_checkpoint.json"
META_CHECKPOINT_PATH = AUDITS_DATA_DIR / "metadata_verification_checkpoint.json"
CARD_ENRICHMENT_CHECKPOINT_PATH = AUDITS_DATA_DIR / "college_card_enrichment_checkpoint.json"
PRESERVE_URLS = {
    "0001": "https://ceg.annauniv.edu",
    "1315": "https://www.ssn.edu.in",
    "2006": "https://www.psgtech.edu",
}


def _apply_metadata_to_entry(entry: dict, meta_rec: dict, card_rec: dict) -> None:
    """Apply verified institutional and card metadata to a college_info entry without inventing facts."""
    # Ownership & Autonomous Status (prefer Stage 1+2 card_rec, fall back to meta_rec)
    own_src = card_rec if card_rec.get("ownership_verified") else meta_rec
    if own_src.get("ownership_verified") is True and own_src.get("ownership_type") not in (None, "", "Unknown", DNA):
        entry["ownership"] = own_src.get("ownership") or entry.get("ownership") or DNA
        entry["ownership_type"] = own_src["ownership_type"]
        entry["ownership_verified"] = True
    else:
        entry.setdefault("ownership_type", "Unknown")
        if entry.get("ownership_verified") is not True:
            entry["ownership"] = DNA
            entry["ownership_verified"] = False

    auto_src = card_rec if card_rec.get("autonomous_verified") else meta_rec
    if auto_src.get("autonomous_verified") is True and isinstance(auto_src.get("is_autonomous"), bool):
        entry["is_autonomous"] = auto_src["is_autonomous"]
        entry["autonomous_status"] = "Autonomous" if auto_src["is_autonomous"] else "Non-Autonomous"
        entry["autonomous_status_verified"] = True
    else:
        entry.setdefault("is_autonomous", None)
        if entry.get("autonomous_status_verified") is not True:
            entry["autonomous_status_verified"] = False

    if meta_rec:
        entry["naac_grade"] = meta_rec.get("naac_grade") or entry.get("naac_grade") or "Unknown"
        entry["nba_accredited"] = meta_rec.get("nba_accredited") or entry.get("nba_accredited") or "Unknown"
        entry["aicte_approved"] = meta_rec.get("aicte_approved") or entry.get("aicte_approved") or "Unknown"
        entry["minority_status"] = meta_rec.get("minority_status") or entry.get("minority_status") or "Unknown"
        entry["metadata_source"] = meta_rec.get("metadata_source") or card_rec.get("ownership_source") or "tnea_master"
        entry["metadata_evidence"] = meta_rec.get("metadata_evidence") or card_rec.get("ownership_evidence") or ""
        entry["metadata_verification_date"] = meta_rec.get("last_verified") or "2026-12-07"

    if entry.get("ownership_verified") and entry.get("autonomous_status_verified"):
        entry["metadata_verification_status"] = "VERIFIED"
    elif entry.get("ownership_verified") or entry.get("autonomous_status_verified"):
        entry["metadata_verification_status"] = "PARTIAL"
    else:
        entry["metadata_verification_status"] = "UNVERIFIED"

    if card_rec:
        if card_rec.get("contact_details_verified") and card_rec.get("contact_details") not in (None, "", DNA):
            entry["contact_details"] = card_rec["contact_details"]
            entry["contact_details_verified"] = True
        elif entry.get("contact_details_verified") is not True:
            entry["contact_details"] = entry.get("contact_details") or DNA
            entry["contact_details_verified"] = False

        if card_rec.get("hostel_availability_verified") and card_rec.get("hostel_availability") not in (None, "", DNA):
            entry["hostel_availability"] = card_rec["hostel_availability"]
            entry["hostel_availability_verified"] = True
        elif entry.get("hostel_availability_verified") is not True:
            entry["hostel_availability_verified"] = False

        if card_rec.get("tuition_fees_verified") and card_rec.get("tuition_fees") not in (None, "", DNA):
            entry["tuition_fees"] = card_rec["tuition_fees"]
            entry["tuition_fees_verified"] = True
        elif entry.get("tuition_fees_verified") is not True:
            entry["tuition_fees_verified"] = False

        if card_rec.get("enrichment_sources"):
            entry["enrichment_sources"] = card_rec["enrichment_sources"]
        if card_rec.get("enrichment_timestamp"):
            entry["enrichment_timestamp"] = card_rec["enrichment_timestamp"]


def integrate() -> dict[str, int]:
    """Update college_info.json and college_master.csv cleanly from the audited checkpoints."""
    cp = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    meta_cp = json.loads(META_CHECKPOINT_PATH.read_text(encoding="utf-8")) if META_CHECKPOINT_PATH.exists() else {}
    card_cp = json.loads(CARD_ENRICHMENT_CHECKPOINT_PATH.read_text(encoding="utf-8")) if CARD_ENRICHMENT_CHECKPOINT_PATH.exists() else {}
    ci_payload = json.loads(COLLEGE_INFO_PATH.read_text(encoding="utf-8"))
    colleges = ci_payload["colleges"]

    updated_verified = 0
    updated_unverified = 0
    not_in_excel = 0

    for entry in colleges:
        raw_code = str(entry["college_code"]).strip()
        zcode = raw_code.zfill(4)
        card_rec = card_cp.get(zcode, {})
        _apply_metadata_to_entry(entry, meta_cp.get(zcode, {}), card_rec)
        rec = cp.get(zcode)
        if not rec:
            not_in_excel += 1
            entry["official_website"] = DNA
            entry["website_verified"] = False
            entry["admission_website"] = DNA
            entry["contact_page"] = DNA
            continue

        status = rec["Verification_Status"]
        url = (rec.get("Current_Official_Website") or "").strip()
        if zcode in PRESERVE_URLS and status in ("MATCH", "UPDATED"):
            url = PRESERVE_URLS[zcode]

        if status in ("MATCH", "UPDATED") and url.startswith(("http://", "https://")):
            entry["official_website"] = url
            entry["website_verified"] = True
            adm_cand = card_rec.get("admission_website")
            cnt_cand = card_rec.get("contact_page")
            if card_rec:
                entry["admission_website"] = adm_cand if adm_cand not in (None, "", DNA) else DNA
                entry["contact_page"] = cnt_cand if cnt_cand not in (None, "", DNA) else DNA
            else:
                entry["admission_website"] = rec.get("Admission_Page") or DNA
                entry["contact_page"] = rec.get("Contact_Page") or DNA
            entry["website_source"] = f"Verified {status} ({rec.get('HTTP_Status', 'HTTP 200')})"
            entry["website_verification_sources"] = [
                url,
                "https://www.tneaonline.org",
                "data/processed/TNEA_College_Official_Websites_Verified.xlsx",
            ]
            entry["website_verification_date"] = rec.get("Last_Verified") or "2026-12-07"
            existing_sources = entry.get("source_urls") if isinstance(entry.get("source_urls"), list) else []
            if url not in existing_sources:
                entry["source_urls"] = [url] + [s for s in existing_sources if s]
            updated_verified += 1
        else:
            entry["official_website"] = DNA
            entry["website_verified"] = False
            entry["admission_website"] = DNA
            entry["contact_page"] = DNA
            entry["website_source"] = f"{status}: {rec.get('HTTP_Status', '')}".strip(": ")
            entry["website_verification_sources"] = []
            entry["website_verification_date"] = rec.get("Last_Verified") or "2026-12-07"
            updated_unverified += 1

    ci_payload["website_verification_summary"] = {
        "verification_date": "2026-12-07",
        "total_cutoff_colleges": len(colleges),
        "matched_in_excel": len(colleges) - not_in_excel,
        "not_in_2021_excel": not_in_excel,
        "website_verified_count": updated_verified,
        "website_unverified_count": updated_unverified + not_in_excel,
    }
    ci_payload["metadata_verification_summary"] = {
        "verification_date": "2026-12-07",
        "total_cutoff_colleges": len(colleges),
        "ownership_verified_count": sum(1 for c in colleges if c.get("ownership_verified") is True),
        "autonomous_verified_count": sum(1 for c in colleges if c.get("autonomous_status_verified") is True),
        "autonomous_true_count": sum(1 for c in colleges if c.get("autonomous_status_verified") is True and c.get("is_autonomous") is True),
        "naac_graded_or_accredited_count": sum(1 for c in colleges if c.get("naac_grade") not in (None, "", "Unknown", DNA)),
        "nba_accredited_count": sum(1 for c in colleges if c.get("nba_accredited") in (True, "True")),
    }
    COLLEGE_INFO_PATH.write_text(json.dumps(ci_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    with COLLEGE_MASTER_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        orig_fields = list(reader.fieldnames or [])
        master_rows = list(reader)

    extra_fields = [
        "Official Website",
        "Admission Page",
        "Contact Page",
        "Contact Info",
        "Tuition Fees",
        "Hostel",
        "Website Verification Status",
        "Website Verified",
        "Website Verification Date",
        "College Type",
        "Ownership Verified",
        "Is Autonomous",
        "Autonomous Verified",
        "NAAC Grade",
        "NBA Accredited",
        "AICTE Approved",
        "Minority Status",
        "Metadata Verification Status",
        "Metadata Source",
        "Metadata Evidence",
        "Metadata Verification Date",
    ]
    new_fields = orig_fields + [fld for fld in extra_fields if fld not in orig_fields]
    ci_by_zcode = {str(c["college_code"]).strip().zfill(4): c for c in colleges}

    for row in master_rows:
        zcode = str(row["College Code"]).strip().zfill(4)
        ci_ent = ci_by_zcode.get(zcode, {})
        meta_rec = meta_cp.get(zcode, {})
        own_ver = bool(ci_ent.get("ownership_verified"))
        auto_ver = bool(ci_ent.get("autonomous_status_verified"))
        if own_ver:
            row["Ownership"] = ci_ent.get("ownership") or DNA
            row["College Type"] = ci_ent.get("ownership_type") or "Unknown"
            row["Institution Type"] = ci_ent.get("ownership_type") or DNA
        else:
            row["Ownership"] = DNA
            row["College Type"] = "Unknown"
            row["Institution Type"] = DNA
        row["Ownership Verified"] = str(own_ver)
        if auto_ver and isinstance(ci_ent.get("is_autonomous"), bool):
            row["Autonomous Status"] = "Autonomous" if ci_ent["is_autonomous"] else "Non-Autonomous"
            row["Is Autonomous"] = str(ci_ent["is_autonomous"])
        else:
            row["Autonomous Status"] = DNA
            row["Is Autonomous"] = "Unknown"
        row["Autonomous Verified"] = str(auto_ver)
        row["Contact Info"] = ci_ent.get("contact_details") if ci_ent.get("contact_details_verified") else DNA
        row["Tuition Fees"] = _format_fee_summary(ci_ent.get("tuition_fees")) if ci_ent.get("tuition_fees_verified") else DNA
        row["Hostel"] = _format_hostel_summary(ci_ent.get("hostel_availability")) if ci_ent.get("hostel_availability_verified") else DNA
        row["NAAC Grade"] = ci_ent.get("naac_grade") or meta_rec.get("naac_grade") or "Unknown"
        row["NBA Accredited"] = str(ci_ent.get("nba_accredited") or meta_rec.get("nba_accredited") or "Unknown")
        row["AICTE Approved"] = str(ci_ent.get("aicte_approved") or meta_rec.get("aicte_approved") or "Unknown")
        row["Minority Status"] = ci_ent.get("minority_status") or meta_rec.get("minority_status") or "Unknown"
        row["Metadata Verification Status"] = ci_ent.get("metadata_verification_status") or "UNVERIFIED"
        row["Metadata Source"] = ci_ent.get("metadata_source") or "unverified"
        row["Metadata Evidence"] = ci_ent.get("metadata_evidence") or ""
        row["Metadata Verification Date"] = ci_ent.get("metadata_verification_date") or "2026-12-07"
        rec = cp.get(zcode)
        if rec and rec["Verification_Status"] in ("MATCH", "UPDATED") and rec.get("Current_Official_Website"):
            url = PRESERVE_URLS.get(zcode, rec["Current_Official_Website"])
            row["Official Website"] = url
            row["Admission Page"] = ci_ent.get("admission_website") or rec.get("Admission_Page") or DNA
            row["Contact Page"] = ci_ent.get("contact_page") or rec.get("Contact_Page") or DNA
            row["Website Verification Status"] = rec["Verification_Status"]
            row["Website Verified"] = "True"
            row["Website Verification Date"] = rec.get("Last_Verified") or "2026-12-06"
            cur_src = row.get("Source URL") or ""
            if cur_src == DNA or not cur_src.strip():
                row["Source URL"] = url
            elif url not in cur_src:
                row["Source URL"] = f"{url}; {cur_src}"
        elif rec:
            row["Official Website"] = DNA
            row["Admission Page"] = DNA
            row["Contact Page"] = DNA
            row["Website Verification Status"] = rec["Verification_Status"]
            row["Website Verified"] = "False"
            row["Website Verification Date"] = rec.get("Last_Verified") or "2026-12-06"
        else:
            row["Official Website"] = DNA
            row["Admission Page"] = DNA
            row["Contact Page"] = DNA
            row["Website Verification Status"] = "NOT IN 2021 BOOKLET"
            row["Website Verified"] = "False"
            row["Website Verification Date"] = "2026-12-06"

    with COLLEGE_MASTER_PATH.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=new_fields)
        w.writeheader()
        w.writerows(master_rows)

    return {
        "total": len(colleges),
        "verified": updated_verified,
        "unverified_in_excel": updated_unverified,
        "not_in_excel": not_in_excel,
    }


if __name__ == "__main__":
    print("Integration summary:", integrate())
