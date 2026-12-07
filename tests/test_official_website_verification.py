"""Automated Phase 8 validation tests for TNEA official college website deliverables and integration."""

import csv
import json
from pathlib import Path
import unittest
from urllib.parse import urlparse

import openpyxl

from core import chatbot
from services.college_data_service import verified_official_website


ROOT = Path(__file__).resolve().parent.parent
RAW_XLSX = ROOT / "data" / "raw" / "TNEA_College_Official_Websites.xlsx"
PROCESSED = ROOT / "data" / "processed"
VERIFIED_XLSX = PROCESSED / "TNEA_College_Official_Websites_Verified.xlsx"
WEBSITES_CSV = PROCESSED / "college_websites_verified.csv"
METADATA_CSV = PROCESSED / "college_metadata_verified.csv"
REPORT_XLSX = PROCESSED / "college_website_verification_report.xlsx"
COLLEGE_INFO_JSON = PROCESSED / "college_info.json"
COLLEGE_MASTER_CSV = PROCESSED / "college_master.csv"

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
)


class OfficialWebsiteVerificationTests(unittest.TestCase):
    """Validate Excel/CSV deliverables and chatbot dataset integrity after official website verification."""

    def test_verified_workbook_schema_leading_zeros_and_counts(self):
        self.assertTrue(RAW_XLSX.exists())
        self.assertTrue(VERIFIED_XLSX.exists())

        wb = openpyxl.load_workbook(VERIFIED_XLSX, read_only=True, data_only=True)
        self.assertIn("TNEA Colleges Verified", wb.sheetnames)
        self.assertIn("Summary", wb.sheetnames)
        ws = wb["TNEA Colleges Verified"]
        rows = list(ws.iter_rows(values_only=True))
        headers = list(rows[0])
        self.assertEqual(
            headers,
            [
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
            ],
        )
        data_rows = [r for r in rows[1:] if r and r[0] is not None]
        self.assertEqual(len(data_rows), 469)

        codes = [str(r[0]) for r in data_rows]
        self.assertEqual(len(set(codes)), 469, "Duplicate TNEA_Code found in verified workbook")
        self.assertEqual(codes[:5], ["0001", "0002", "0003", "0004", "0005"])

        valid_statuses = {"MATCH", "UPDATED", "NEEDS REVIEW", "BROKEN", "NOT FOUND"}
        for r in data_rows:
            code, _name, district, _addr, _orig, cur_url, _adm, _cnt, _http, status, _ev, last_v = r[:12]
            self.assertIn(status, valid_statuses, f"Invalid status for {code}: {status}")
            self.assertTrue(district and not str(district).isdigit(), f"Non-canonical district for {code}: {district}")
            self.assertRegex(str(last_v), r"^\d{4}-\d{2}-\d{2}$")
            if status in ("MATCH", "UPDATED"):
                parsed = urlparse(str(cur_url))
                self.assertIn(parsed.scheme, {"http", "https"}, f"Invalid verified URL scheme for {code}: {cur_url}")
                self.assertTrue(parsed.netloc, f"Missing host for {code}: {cur_url}")
                host = parsed.netloc.lower()
                self.assertFalse(any(bad in host for bad in DISALLOWED_DOMAINS), f"Directory URL disallowed: {cur_url}")

    def test_csv_deliverables_and_report_workbook(self):
        for path in (WEBSITES_CSV, METADATA_CSV, REPORT_XLSX):
            self.assertTrue(path.exists(), f"Missing deliverable: {path}")

        with WEBSITES_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            web_rows = list(csv.DictReader(f))
        self.assertEqual(len(web_rows), 469)
        self.assertEqual(len({r["TNEA_Code"] for r in web_rows}), 469)
        self.assertEqual(web_rows[0]["TNEA_Code"], "0001")

        with METADATA_CSV.open("r", encoding="utf-8-sig", newline="") as f:
            meta_rows = list(csv.DictReader(f))
        self.assertEqual(len(meta_rows), 469)

        wb_rep = openpyxl.load_workbook(REPORT_XLSX, read_only=True, data_only=True)
        self.assertIn("Executive_Summary", wb_rep.sheetnames)
        self.assertIn("Batch_Breakdown", wb_rep.sheetnames)
        self.assertIn("Unresolved_Colleges", wb_rep.sheetnames)
        batch_rows = list(wb_rep["Batch_Breakdown"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(batch_rows), 24)
        self.assertEqual(sum(int(r[3]) for r in batch_rows if r[3] is not None), 469)

    def test_chatbot_database_integration_consistency(self):
        payload = json.loads(COLLEGE_INFO_JSON.read_text(encoding="utf-8"))
        colleges = payload["colleges"]
        self.assertEqual(len(colleges), 397)
        self.assertEqual(len({str(c["college_code"]) for c in colleges}), 397)

        verified_count = 0
        for entry in colleges:
            vurl = verified_official_website(entry)
            if entry.get("website_verified"):
                self.assertIsNotNone(vurl, f"website_verified=True but invalid/missing evidence for {entry['college_code']}")
                host = urlparse(vurl).netloc.lower()
                self.assertFalse(any(bad in host for bad in DISALLOWED_DOMAINS))
                verified_count += 1
            else:
                self.assertIsNone(vurl)

        self.assertEqual(verified_count, 364)
        self.assertEqual(len(chatbot.COLLEGE_INFO), 397)

        with COLLEGE_MASTER_CSV.open("r", encoding="utf-8", newline="") as f:
            master_rows = list(csv.DictReader(f))
        self.assertEqual(len(master_rows), 397)
        self.assertIn("Official Website", master_rows[0])
        self.assertIn("Website Verification Status", master_rows[0])


if __name__ == "__main__":
    unittest.main()
