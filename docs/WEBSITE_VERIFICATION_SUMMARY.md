# TNEA Official College Website Verification Summary

## 1. Pipeline Overview & Source Rules

All **469** institutions in the unmodified reference workbook `data/raw/TNEA_College_Official_Websites.xlsx` (covering TNEA codes `0001`–`5990` across 24 batches of 20 colleges) were audited and verified using strict official-source rules:

1. **Official Domains Only:** Only institutional or parent trust/university domains are accepted. Directory/aggregator portals (`shiksha.com`, `collegedunia.com`, `careers360.com`, `collegedekho.com`, `wikipedia.org`, `justdial.com`, `sulekha.com`, social media) are strictly excluded.
2. **Live Identity & Location Verification:** Candidate URLs were verified via live HTTP, `curl`, browser subagent, and manual browser review (including Cloudflare-WAF-protected portals and the 5 user-confirmed official institutional domains `1135`, `1221`, `2643`, `3841`, `5703`) for HTTP load status, institutional name match, district/address match, and official admission/contact subpages.
3. **Security & Safeguard Filtering:** Domains exhibiting DNS failure, hosting suspension, parking, or unresolved hijacks remain unverified (`website_verified=False`).
4. **Preserved Leading Zeros & Normalization:** `TNEA_Code` is preserved as 4-character text (`0001`–`5990`), malformed `District` entries (such as PIN codes) were normalized cleanly, and TNEA code `1138` reflects the updated institution name `St. Joseph Institute of Technology` (`https://sjiet.org/`).

---

## 2. Final Reconciled Counts (`469` Colleges)

| Category / Status | Count | Share (%) | Notes |
|---|---:|---:|---|
| **Active Verified Official Websites (`MATCH` + `UPDATED`)** | **433** | **92.32%** | Confirmed live official websites |
| `MATCH` | 334 | 71.22% | Booklet domain verified live (including manual browser-verified Cloudflare portals and user-confirmed `1135`, `1221`, `2643`, `5703`) |
| `UPDATED` | 99 | 21.11% | Replaced outdated, dead, typo, renamed, merged, or missing URLs (including `1441`, `1158`, `1130`, `1132`, `1138`, `3841`) |
| **Unresolved Records (`NEEDS REVIEW` + `BROKEN` + `NOT FOUND`)** | **36** | **7.68%** | Excluded from chatbot verified links (`website_verified=False`) |
| `NEEDS REVIEW` | 2 | 0.43% | Ambiguous group/code associations (`2376`, `3814`) |
| `BROKEN` | 33 | 7.04% | DNS failed, timeout, HTTP 402/404, suspended, parked, or hijacked |
| `NOT FOUND` | 1 | 0.21% | Missing in 2021 booklet and no active official domain found (`1146`) |

---

## 3. Deliverables & Chatbot Integration

### Generated Files (`data/processed/`)
- `data/processed/TNEA_College_Official_Websites_Verified.xlsx` — Complete 469-college dataset (`TNEA Colleges Verified`, `Summary`, and `About` sheets) with `TNEA_Code`, `College_Name`, `District`, `Address`, `Original_Website`, `Current_Official_Website`, `Admission_Page`, `Contact_Page`, `HTTP_Status`, `Verification_Status`, `Verification_Evidence`, and `Last_Verified`.
- `data/processed/college_website_verification_report.xlsx` — Multi-sheet report (`Executive_Summary`, `Batch_Breakdown`, `Unresolved_Colleges`, `District_Summary`).
- `data/processed/college_websites_verified.csv` — UTF-8 CSV mirror of the verified 469-college dataset.
- `data/processed/college_metadata_verified.csv` — Combined 469-college official website & `college_master.csv` institutional metadata view.
- `data/processed/audits/website_verification_checkpoint.json` — Canonical audited verification snapshot used by pipeline rebuild/integration scripts.

### Chatbot Database Integration (`397` Cutoff Colleges)
- `data/processed/college_info.json` and `data/processed/college_master.csv` cover all `397` colleges in the TNEA cutoff dataset (`364` with `website_verified=True` and valid host evidence in `website_verification_sources`; `33` unverified displaying `"Official website not verified"` safely without invented URLs).

---

## 4. Re-Running QA Reconciliation & Verification Tests

From the project root (`tnea_final/`):

```powershell
# Reconcile all Excel, CSV, and chatbot JSON deliverables (expects 0 discrepancies)
& ".\.venv\Scripts\python.exe" scripts\qa_audit_reconcile.py

# Run website verification schema & integration unit tests
& ".\.venv\Scripts\python.exe" -m unittest tests/test_official_website_verification.py -v

# Rebuild deliverables or re-apply chatbot DB integration from checkpoint
& ".\.venv\Scripts\python.exe" data_pipeline\finalize_deliverables.py
& ".\.venv\Scripts\python.exe" data_pipeline\integrate_chatbot_db.py
```
