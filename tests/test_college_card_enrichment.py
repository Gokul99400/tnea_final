"""Unit tests for two-stage college detail card enrichment and unverified URL guardrails."""

from __future__ import annotations

import json
from pathlib import Path
import unittest

from data_pipeline.enrich_college_cards_metadata import (
    discover_card_links_from_html,
    extract_contact_info_from_pages,
    extract_fees_from_pages,
    extract_hostel_from_pages,
    parse_tnea_knowledge_base_facts,
    resolve_stage1_ownership_and_autonomous,
)
from data_pipeline.verify_college_metadata_from_websites import extract_visible_text_and_links
from services.college_data_service import verified_official_website


ROOT = Path(__file__).resolve().parent.parent
COLLEGE_INFO_PATH = ROOT / "data" / "processed" / "college_info.json"
WEBSITE_CP_PATH = ROOT / "data" / "processed" / "audits" / "website_verification_checkpoint.json"


def _mk_page(html_str: str, url: str) -> dict:
    parsed = extract_visible_text_and_links(html_str, url)
    return {"url": url, "ok": True, "status": 200, "blocked": False, "raw_html": html_str, **parsed}


class CollegeCardEnrichmentUnitTests(unittest.TestCase):
    """Test HTML link/contact/hostel/fee extraction and TNEA PDF Stage-1 classification."""

    def test_discovers_admission_contact_hostel_and_fee_links_same_institution(self):
        html_str = """
        <html>
          <body>
            <nav>
              <a href="https://admissions.psgtech.edu/">Admissions 2026</a>
              <a href="/contact-us">Contact Us</a>
              <a href="/campus/hostel">Hostel Facilities</a>
              <a href="/fee-structure">Fee Structure</a>
              <a href="https://www.shiksha.com/college/psg">Shiksha</a>
              <a href="/">Home</a>
            </nav>
          </body>
        </html>
        """
        links = discover_card_links_from_html(html_str, "https://www.psgtech.edu/")
        self.assertEqual(links.get("admission_website"), "https://admissions.psgtech.edu/")
        self.assertEqual(links.get("contact_page"), "https://www.psgtech.edu/contact-us")
        self.assertEqual(links.get("hostel_page"), "https://www.psgtech.edu/campus/hostel")
        self.assertEqual(links.get("fee_page"), "https://www.psgtech.edu/fee-structure")

    def test_extracts_contact_hostel_and_fees_without_placeholder_noise(self):
        contact_html = """
        <html>
          <body>
            <footer>
              <p>Contact Admissions: Phone: 044-22358491, +91 94447 65128</p>
              <p>Dummy placeholder: 012-3456789</p>
              <p>Email: admissions@examplecollege.edu.in, acadia@gmail.com</p>
            </footer>
          </body>
        </html>
        """
        hostel_html = """
        <html>
          <head><title>Hostel Facilities</title></head>
          <body>
            <p>Separate hostel facilities are available for boys hostel and girls hostel with mess. Annual hostel fee Rs. 75,000.</p>
          </body>
        </html>
        """
        fee_html = """
        <html>
          <head><title>Fee Structure</title></head>
          <body>
            <p>Annual Tuition Fee for B.E./B.Tech Government Quota: Rs. 55,000 per annum. Application fee Rs. 500.</p>
          </body>
        </html>
        """
        p_cnt = _mk_page(contact_html, "https://examplecollege.edu.in/contact-us")
        p_hst = _mk_page(hostel_html, "https://examplecollege.edu.in/hostel")
        p_fee = _mk_page(fee_html, "https://examplecollege.edu.in/fee-structure")

        contact_info, _ = extract_contact_info_from_pages([p_cnt], base_url="https://examplecollege.edu.in")
        self.assertIsNotNone(contact_info)
        self.assertIn("044-22358491", contact_info)
        self.assertIn("+91-94447-65128", contact_info)
        self.assertIn("admissions@examplecollege.edu.in", contact_info)
        self.assertNotIn("012-3456789", contact_info)
        self.assertNotIn("acadia@gmail.com", contact_info)

        hostel, _ = extract_hostel_from_pages([p_hst], hostel_page_url="https://examplecollege.edu.in/hostel")
        self.assertIsNotNone(hostel)
        self.assertTrue(hostel["available"])
        self.assertEqual(hostel["details"], "Available (Boys & Girls Hostel)")
        self.assertEqual(hostel["annual_hostel_fee"], "Rs. 75,000/yr")

        fees, _ = extract_fees_from_pages([p_fee], fee_page_url="https://examplecollege.edu.in/fee-structure")
        self.assertIsNotNone(fees)
        self.assertEqual(fees["annual_tuition_fee"], "Rs. 55,000/yr")

    def test_stage1_tnea_pdf_and_master_resolves_ownership_and_autonomous_100_percent(self):
        kb_facts = parse_tnea_knowledge_base_facts()
        self.assertEqual(kb_facts["central_gov_confirmed"], {"1321", "2343", "5012"})
        self.assertTrue(kb_facts["categories_confirmed"])

        resolved = resolve_stage1_ownership_and_autonomous(
            ["0001", "1013", "1321", "2005", "2006", "1413", "1102"],
            website_cp={},
            meta_cp={},
            ci_by_code={
                "1413": {"college_name": "Sri Venkateswaraa College Of Technology(Autonomous)"},
                "1102": {"college_name": "Bhajarang Engineering College"},
            },
            master_by_code={},
            tnea_2025_names={},
            kb_facts=kb_facts,
        )
        self.assertEqual(resolved["0001"]["ownership_type"], "University Department")
        self.assertIs(resolved["0001"]["is_autonomous"], True)
        self.assertEqual(resolved["1013"]["ownership_type"], "Constituent")
        self.assertEqual(resolved["1321"]["ownership_type"], "Central Government")
        self.assertEqual(resolved["2005"]["ownership_type"], "Government")
        self.assertEqual(resolved["2006"]["ownership_type"], "Government Aided")
        self.assertEqual(resolved["1413"]["ownership_type"], "Private")
        self.assertIs(resolved["1413"]["is_autonomous"], True)
        self.assertEqual(resolved["1102"]["ownership_type"], "Private")
        self.assertIs(resolved["1102"]["is_autonomous"], False)

    def test_zero_leakage_of_unresolved_urls_in_college_info(self):
        wcp = json.loads(WEBSITE_CP_PATH.read_text(encoding="utf-8"))
        unresolved = {k for k, v in wcp.items() if v.get("Verification_Status") not in ("MATCH", "UPDATED")}
        self.assertEqual(len(unresolved), 36)

        ci = json.loads(COLLEGE_INFO_PATH.read_text(encoding="utf-8"))
        for entry in ci["colleges"]:
            zcode = str(entry["college_code"]).strip().zfill(4)
            if zcode in unresolved or entry.get("website_verified") is False:
                self.assertIsNone(verified_official_website(entry))
                self.assertEqual(entry.get("official_website"), "Data Not Available")
                self.assertEqual(entry.get("admission_website"), "Data Not Available")
                self.assertEqual(entry.get("contact_page"), "Data Not Available")


if __name__ == "__main__":
    unittest.main()
