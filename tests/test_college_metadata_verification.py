"""Unit tests for deterministic college metadata extraction and counselling filter integration."""

from __future__ import annotations

import unittest

from core import chatbot
from core.counselling_flow import CollegeRecommendationService as FlowRecService
from core.recommendation_engine import filter_by_verified_metadata, rank_colleges
from data_pipeline.verify_college_metadata_from_websites import (
    _is_blocked_response,
    extract_aicte_from_pages,
    extract_autonomous_from_pages,
    extract_minority_from_pages,
    extract_naac_from_pages,
    extract_nba_from_pages,
    extract_ownership_from_pages,
    extract_visible_text_and_links,
)


def _page_from_html(html: str, url: str = "https://example.edu.in", status: int = 200) -> dict:
    parsed = extract_visible_text_and_links(html, url)
    blocked = _is_blocked_response(status, html, parsed["body_text"])
    return {
        "url": url,
        "ok": (200 <= status < 400) and not blocked,
        "status": status,
        "blocked": blocked,
        **parsed,
    }


class MetadataExtractionTests(unittest.TestCase):
    """Verify deterministic HTML extraction without hallucination."""

    def test_extracts_autonomous_private_naac_nba_aicte_minority_from_html(self):
        html = """
        <html>
          <head><title>ABC College of Engineering | An Autonomous Institution</title></head>
          <body>
            <header>ABC College of Engineering - Approved by AICTE &amp; Affiliated to Anna University</header>
            <main>
              <p>A self-financing Telugu Minority Institution run by ABC Educational Trust.</p>
              <p>Accredited by NAAC with 'A+' Grade and accredited by NBA for CSE and ECE.</p>
            </main>
          </body>
        </html>
        """
        page = _page_from_html(html, "https://www.abce.edu.in")
        auto_status, is_auto, auto_ver, auto_ev, _ = extract_autonomous_from_pages(
            [page], ["ABC College of Engineering"], college_name="ABC College of Engineering", tnea_code="1999"
        )
        own_type, own_broad, own_ver, own_ev, _ = extract_ownership_from_pages(
            "1999", [page], ["ABC College of Engineering"]
        )
        naac, _ = extract_naac_from_pages([page], "ABC College of Engineering")
        nba, _ = extract_nba_from_pages([page], "ABC College of Engineering")
        aicte, _ = extract_aicte_from_pages([page], "ABC College of Engineering")
        minority, _ = extract_minority_from_pages([page], "ABC College of Engineering")

        self.assertEqual(auto_status, "Autonomous")
        self.assertIs(is_auto, True)
        self.assertTrue(auto_ver)
        self.assertIn("Autonomous", auto_ev or "")
        self.assertEqual(own_type, "Private")
        self.assertEqual(own_broad, "Private")
        self.assertTrue(own_ver)
        self.assertIn("self-financing", (own_ev or "").lower())
        self.assertEqual(naac, "A+")
        self.assertEqual(nba, "True")
        self.assertEqual(aicte, "True")
        self.assertEqual(minority, "Linguistic Minority")

    def test_extracts_government_aided_and_government_and_naac_prefix_grade(self):
        aided_html = """
        <html>
          <head><title>PSG College of Technology</title></head>
          <body>
            <p>A Government Aided Autonomous Institution affiliated to Anna University.</p>
            <p>NAAC A++ Grade | Approved by AICTE.</p>
          </body>
        </html>
        """
        aided_page = _page_from_html(aided_html, "https://www.psgtech.edu")
        own_type, own_broad, own_ver, _, _ = extract_ownership_from_pages("2006", [aided_page], ["PSG College of Technology (Autonomous)"])
        naac, _ = extract_naac_from_pages([aided_page], "PSG College of Technology")
        self.assertEqual(own_type, "Government Aided")
        self.assertEqual(own_broad, "Government Aided")
        self.assertTrue(own_ver)
        self.assertEqual(naac, "A++")

        govt_html = """
        <html>
          <head><title>Government College of Engineering, Salem</title></head>
          <body>
            <p>A State Government Engineering College affiliated to Anna University. A NAAC Grade institution.</p>
          </body>
        </html>
        """
        govt_page = _page_from_html(govt_html, "https://www.gcesalem.edu.in")
        g_type, g_broad, g_ver, _, _ = extract_ownership_from_pages("2615", [govt_page], ["Government College of Engineering (Autonomous)"])
        g_naac, _ = extract_naac_from_pages([govt_page], "Government College of Engineering")
        self.assertEqual(g_type, "Government")
        self.assertEqual(g_broad, "Government")
        self.assertTrue(g_ver)
        self.assertEqual(g_naac, "A")

    def test_guards_against_non_autonomous_and_robotics_and_aspirational_naac(self):
        html = """
        <html>
          <head><title>XYZ Institute of Technology</title></head>
          <body>
            <p>We are a non-autonomous self-financing college affiliated to Anna University.</p>
            <p>Our robotics lab works on autonomous vehicle and autonomous drone navigation.</p>
            <p>AICTE is an autonomous body. We are applying for NAAC A+ and applied for NBA.</p>
            <p>National Assessment and Accreditation Council (NAAC) was established in 1994 as an autonomous institution of the UGC.</p>
            <p>We strive to qualify as an autonomous institution in coming years.</p>
          </body>
        </html>
        """
        page = _page_from_html(html, "https://xyzit.edu.in")
        auto_status, is_auto, auto_ver, _, _ = extract_autonomous_from_pages(
            [page], ["XYZ Institute of Technology"], college_name="XYZ Institute of Technology", tnea_code="9991"
        )
        naac, _ = extract_naac_from_pages([page], "XYZ Institute of Technology")
        nba, _ = extract_nba_from_pages([page], "XYZ Institute of Technology")

        self.assertEqual(auto_status, "Non-Autonomous")
        self.assertIs(is_auto, False)
        self.assertTrue(auto_ver)
        self.assertEqual(naac, "Unknown")
        self.assertEqual(nba, "Unknown")

    def test_guards_against_sister_college_autonomous_and_aided_bleed(self):
        arch_html = """
        <html>
          <head><title>Rajalakshmi School of Architecture</title></head>
          <body>
            <p>Welcome to Rajalakshmi School of Architecture, Chennai. We offer five-year B.Arch undergraduate degree programmes approved by COA and affiliated to Anna University.</p>
            <p>Rajalakshmi Engineering College, an autonomous institution affiliated to Anna University, is our sister campus.</p>
          </body>
        </html>
        """
        arch_page = _page_from_html(arch_html, "https://www.rajalakshmi.org/rsa")
        auto_status, is_auto, _, _, _ = extract_autonomous_from_pages(
            [arch_page], ["Rajalakshmi School of Architecture"], college_name="Rajalakshmi School of Architecture", tnea_code="1132"
        )
        self.assertEqual(auto_status, "Non-Autonomous")
        self.assertIs(is_auto, False)

        jkkn_html = """
        <html>
          <head><title>JKKN College of Engineering and Technology</title></head>
          <body>
            <p>320 government-aided UG seats in Arts and Science campus.</p>
            <p>Managed by JKKN Educational Trust.</p>
          </body>
        </html>
        """
        jkkn_page = _page_from_html(jkkn_html, "https://engg.jkkn.ac.in")
        own_type, _, _, _, _ = extract_ownership_from_pages("2647", [jkkn_page], ["J K K Nataraja College of Engineering and Technology"])
        self.assertEqual(own_type, "Private")

    def test_zero_hallucinated_metadata_on_403_blocked_or_empty_site(self):
        blocked_html = "<html><head><title>Attention Required! | Cloudflare</title></head><body>403 Forbidden</body></html>"
        blocked_page = _page_from_html(blocked_html, "https://blocked-college.edu.in", status=403)
        self.assertTrue(blocked_page["blocked"])
        self.assertFalse(blocked_page["ok"])

        auto_status, is_auto, auto_ver, _, auto_src = extract_autonomous_from_pages(
            [blocked_page], ["Some Private College"], college_name="Some Private College", tnea_code="9992"
        )
        own_type, own_broad, own_ver, _, own_src = extract_ownership_from_pages(
            "9992", [blocked_page], ["Some Private College"]
        )
        naac, _ = extract_naac_from_pages([blocked_page], "Some Private College")
        nba, _ = extract_nba_from_pages([blocked_page], "Some Private College")
        aicte, _ = extract_aicte_from_pages([blocked_page], "Some Private College")

        self.assertFalse(auto_ver)
        self.assertIsNone(is_auto)
        self.assertEqual(auto_status, "Data Not Available")
        self.assertEqual(auto_src, "unverified")
        self.assertFalse(own_ver)
        self.assertEqual(own_type, "Unknown")
        self.assertEqual(own_broad, "Data Not Available")
        self.assertEqual(own_src, "unverified")
        self.assertEqual(naac, "Unknown")
        self.assertEqual(nba, "Unknown")
        self.assertEqual(aicte, "Unknown")


class CounsellingMetadataFilterTests(unittest.TestCase):
    """Verify counselling_flow and recommendation_engine filters use ownership_type and is_autonomous."""

    def setUp(self):
        self.records = [
            {"code": "0001", "name": "CEG Anna Univ", "district": "Chennai", "branch": "CSE", "community": "BC", "year": "2025", "cutoff": 199.0},
            {"code": "2005", "name": "GCT Coimbatore", "district": "Coimbatore", "branch": "CSE", "community": "BC", "year": "2025", "cutoff": 195.0},
            {"code": "2006", "name": "PSG Tech", "district": "Coimbatore", "branch": "CSE", "community": "BC", "year": "2025", "cutoff": 198.0},
            {"code": "1013", "name": "UCE Villupuram", "district": "Viluppuram", "branch": "CSE", "community": "BC", "year": "2025", "cutoff": 160.0},
            {"code": "1315", "name": "SSN College", "district": "Chengalpattu", "branch": "CSE", "community": "BC", "year": "2025", "cutoff": 197.0},
            {"code": "1106", "name": "Jaya Engineering", "district": "Thiruvallur", "branch": "CSE", "community": "BC", "year": "2025", "cutoff": 150.0},
        ]
        self.info_db = {
            "0001": {"ownership": "Government", "ownership_type": "University Department", "ownership_verified": True, "autonomous_status": "Autonomous", "is_autonomous": True, "autonomous_status_verified": True},
            "2005": {"ownership": "Government", "ownership_type": "Government", "ownership_verified": True, "autonomous_status": "Autonomous", "is_autonomous": True, "autonomous_status_verified": True},
            "2006": {"ownership": "Government Aided", "ownership_type": "Government Aided", "ownership_verified": True, "autonomous_status": "Autonomous", "is_autonomous": True, "autonomous_status_verified": True},
            "1013": {"ownership": "Government", "ownership_type": "Constituent", "ownership_verified": True, "autonomous_status": "Non-Autonomous", "is_autonomous": False, "autonomous_status_verified": True},
            "1315": {"ownership": "Private", "ownership_type": "Private", "ownership_verified": True, "autonomous_status": "Autonomous", "is_autonomous": True, "autonomous_status_verified": True},
            "1106": {"ownership": "Private", "ownership_type": "Private", "ownership_verified": True, "autonomous_status": "Non-Autonomous", "is_autonomous": False, "autonomous_status_verified": True},
        }

    def test_recommendation_engine_filters_government_aided_private_and_autonomous(self):
        gov = filter_by_verified_metadata(self.records, self.info_db, ownership="Government")
        self.assertEqual({r["code"] for r in gov["records"]}, {"0001", "2005", "1013"})

        aided = filter_by_verified_metadata(self.records, self.info_db, ownership="Government Aided")
        self.assertEqual({r["code"] for r in aided["records"]}, {"2006"})

        priv = filter_by_verified_metadata(self.records, self.info_db, ownership="Private")
        self.assertEqual({r["code"] for r in priv["records"]}, {"1315", "1106"})

        auto = filter_by_verified_metadata(self.records, self.info_db, autonomous=True)
        self.assertEqual({r["code"] for r in auto["records"]}, {"0001", "2005", "2006", "1315"})

        non_auto = filter_by_verified_metadata(self.records, self.info_db, autonomous=False)
        self.assertEqual({r["code"] for r in non_auto["records"]}, {"1013", "1106"})

        ranked = rank_colleges(
            priv["records"],
            {"cutoff": 198, "cutoff_type": "official_normalized", "community": "BC", "ownership": "Private", "autonomous": True},
            self.info_db,
            ["CSE"],
            [],
        )
        self.assertEqual(ranked[0]["code"], "1315")
        self.assertEqual(ranked[0]["ownership"], "Private")
        self.assertIs(ranked[0]["autonomous"], True)

    def test_counselling_flow_guided_college_type_matching(self):
        gov_matched = [r["code"] for r in self.records if FlowRecService._matches_guided_college_type(r, "Government", self.info_db)]
        self.assertEqual(gov_matched, ["0001", "2005", "1013"])

        non_auto_matched = [r["code"] for r in self.records if FlowRecService._matches_guided_college_type(r, "Non-Autonomous", self.info_db)]
        self.assertEqual(non_auto_matched, ["1013", "1106"])

        auto_matched = [r["code"] for r in self.records if FlowRecService._matches_guided_college_type(r, "Autonomous", self.info_db)]
        self.assertEqual(auto_matched, ["0001", "2005", "2006", "1315"])

        priv_matched = [r["code"] for r in self.records if FlowRecService._matches_guided_college_type(r, "Private", self.info_db)]
        self.assertEqual(priv_matched, ["1315", "1106"])

        # Ensure live chatbot COLLEGE_INFO has verified ownership/autonomous entries once integrated
        self.assertEqual(len(chatbot.COLLEGE_INFO), 397)


if __name__ == "__main__":
    unittest.main()
