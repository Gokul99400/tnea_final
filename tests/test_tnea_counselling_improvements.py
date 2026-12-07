import json
import unittest
from pathlib import Path
from unittest.mock import patch

from core import chatbot
from core import recommendation_engine as engine
from services.college_data_service import CollegeComparisonService as DataComparisonService
from services.college_data_service import CollegeDetailsService as DataDetailsService
from services.college_data_service import (
    verified_college_metadata,
    verified_college_page,
    verified_official_website,
)
from core.counselling_flow import (
    CollegeComparisonService,
    CollegeDetailsService,
    QueryRouter,
    new_counselling_state,
)
from core.entity_extractor import extract_entities


BOT_DIR = Path(__file__).resolve().parent.parent
COLLEGE_INFO_PATH = BOT_DIR / "data" / "processed" / "college_info.json"


class TNEACounsellingImprovementsTests(unittest.TestCase):
    def setUp(self):
        self.openrouter_patcher = patch(
            "core.chatbot.ask_openrouter",
            side_effect=RuntimeError("Live OpenRouter call forbidden in deterministic tests"),
        )
        self.openrouter_patcher.start()

    def tearDown(self):
        self.openrouter_patcher.stop()

    @staticmethod
    def _chat(msg: str, state: dict, history: list | None = None) -> str:
        hist = history if history is not None else []
        reply, updated_hist = chatbot.process_message(msg, state, hist)
        if history is not None:
            history[:] = updated_hist
        return reply

    def test_01_cutoff_memory_preserved_across_turns(self):
        state = chatbot.new_state()
        history: list = []
        r1 = self._chat("My cutoff is 150.", state, history)
        self.assertEqual(state["cutoff"], 150.0)
        self.assertIn("community", r1.lower())

        self._chat("OC", state, history)
        self.assertEqual(state["cutoff"], 150.0)
        self._chat("Chennai", state, history)
        self.assertEqual(state["cutoff"], 150.0)
        self._chat("Biotechnology", state, history)
        self.assertEqual(state["cutoff"], 150.0)

    def test_02_community_memory_preserved_across_turns(self):
        state = chatbot.new_state()
        history: list = []
        self._chat("My cutoff is 175.", state, history)
        self._chat("BC", state, history)
        self.assertEqual(state["category"], "BC")

        self._chat("Chennai", state, history)
        self.assertEqual(state["category"], "BC")
        self._chat("Biotechnology", state, history)
        self.assertEqual(state["category"], "BC")

    def test_03_district_memory_preserved_across_turns(self):
        state = chatbot.new_state()
        history: list = []
        self._chat("My cutoff is 180.", state, history)
        self._chat("OC", state, history)
        self._chat("Chennai", state, history)
        self.assertEqual(state["district"], "Chennai")

        self._chat("Biotechnology", state, history)
        self.assertEqual(state["district"], "Chennai")
        self._chat("college 1", state, history)
        self.assertEqual(state["district"], "Chennai")

    def test_04_biotechnology_selection_returns_matching_colleges(self):
        state = chatbot.new_state()
        history: list = []
        self._chat("My cutoff is 150.", state, history)
        self._chat("OC", state, history)
        self._chat("Chennai", state, history)
        response = self._chat("Biotechnology", state, history)

        self.assertEqual(state["branch"], "BIOTECH")
        self.assertTrue(state["last_recommendations"], "Expected Chennai Biotechnology recommendations")
        self.assertIn("Biotechnology", response)
        for rec in state["last_recommendations"]:
            self.assertEqual(rec["district"], "Chennai")
            self.assertTrue(
                chatbot.branch_matches(rec["branch"], "BIOTECH"),
                f"Expected Bio Technology branch, got {rec['branch']}",
            )

    def test_05_bio_and_biotech_alias_recognition(self):
        for alias in ("Bio", "Biotech", "Biotechnology", "bio tech"):
            self.assertEqual(chatbot.extract_branch(alias), "BIOTECH", f"Failed alias in chatbot: {alias}")
            result = extract_entities(alias)
            self.assertEqual(result.entities["branches"].value, ["BIOTECH"], f"Failed alias in entity_extractor: {alias}")

        state = chatbot.new_state()
        self._chat("170 OC Chennai Biotech", state)
        self.assertEqual(state["branch"], "BIOTECH")
        self.assertTrue(state["last_recommendations"])
        self.assertTrue(all(chatbot.branch_matches(r["branch"], "BIOTECH") for r in state["last_recommendations"]))

    def test_06_no_unrelated_branch_recommendations_for_biotechnology(self):
        state = chatbot.new_state()
        self._chat("185 OC Chennai Biotechnology", state)
        recs = state["last_recommendations"]
        self.assertTrue(recs)
        unrelated_markers = ("COMPUTER SCIENCE", "MECHANICAL", "ELECTRONICS AND COMMUNICATION", "CIVIL")
        for rec in recs:
            branch_upper = str(rec.get("branch", "")).upper()
            self.assertTrue(chatbot.branch_matches(branch_upper, "BIOTECH"))
            for bad in unrelated_markers:
                self.assertNotIn(bad, branch_upper)

    def test_07_select_college_by_displayed_number_and_ordinal(self):
        state = chatbot.new_state()
        history: list = []
        self._chat("185 OC Chennai CSE", state, history)
        recs = state["last_recommendations"]
        self.assertGreaterEqual(len(recs), 5, "Expected at least 5 CSE recommendations in Chennai")

        expected_first_code = str(recs[0]["code"])
        expected_second_code = str(recs[1]["code"])
        expected_fifth_code = str(recs[4]["code"])

        r1 = self._chat("college 1", state, history)
        self.assertEqual(state["selected_college"], expected_first_code)
        self.assertIn(expected_first_code, r1)

        r2 = self._chat("second college", state, history)
        self.assertEqual(state["selected_college"], expected_second_code)
        self.assertIn(expected_second_code, r2)

        r5 = self._chat("college 5", state, history)
        self.assertEqual(state["selected_college"], expected_fifth_code)
        self.assertIn(expected_fifth_code, r5)
        self.assertEqual(state["cutoff"], 185.0)
        self.assertEqual(state["category"], "OC")
        self.assertEqual(state["branch"], "CSE")

        c_state = new_counselling_state()
        c_state["recommendations"] = recs
        self.assertEqual(QueryRouter.recommendation_index("college 2", c_state), 2)
        self.assertEqual(QueryRouter.recommendation_index("second college", c_state), 2)

    def test_08_change_district_preserves_cutoff_community_and_branch(self):
        state = chatbot.new_state()
        history: list = []
        self._chat("180 OC Chennai Biotechnology", state, history)
        self.assertEqual(state["cutoff"], 180.0)
        self.assertEqual(state["category"], "OC")
        self.assertEqual(state["district"], "Chennai")
        self.assertEqual(state["branch"], "BIOTECH")

        self._chat("Coimbatore", state, history)
        self.assertEqual(state["cutoff"], 180.0)
        self.assertEqual(state["category"], "OC")
        self.assertEqual(state["branch"], "BIOTECH")
        self.assertEqual(state["district"], "Coimbatore")
        self.assertTrue(state["last_recommendations"])
        for rec in state["last_recommendations"]:
            self.assertEqual(rec["district"], "Coimbatore")
            self.assertTrue(chatbot.branch_matches(rec["branch"], "BIOTECH"))

        self._chat("engineering colleges in Chennai", state, history)
        self.assertEqual(state["branch"], "BIOTECH")
        self.assertEqual(state["district"], "Chennai")

    def test_09_change_branch_preserves_other_filters(self):
        state = chatbot.new_state()
        history: list = []
        self._chat("180 BC Chennai Biotechnology", state, history)
        self.assertEqual(state["branch"], "BIOTECH")

        self._chat("change branch to CSE", state, history)
        self.assertEqual(state["cutoff"], 180.0)
        self.assertEqual(state["category"], "BC")
        self.assertEqual(state["district"], "Chennai")
        self.assertEqual(state["branch"], "CSE")
        self.assertTrue(state["last_recommendations"])
        self.assertTrue(all(chatbot.branch_matches(r["branch"], "CSE") for r in state["last_recommendations"]))

    def test_10_official_website_lookup_by_college_code(self):
        with COLLEGE_INFO_PATH.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
        by_code = {str(entry["college_code"]): entry for entry in payload.get("colleges", []) if isinstance(entry, dict)}

        required_fields = {
            "college_code",
            "college_name",
            "official_website",
            "admission_website",
            "contact_page",
            "ownership",
            "autonomous_status",
            "website_verified",
        }
        ceg = by_code.get("1", {})
        self.assertTrue(required_fields.issubset(set(ceg.keys())))
        self.assertEqual(ceg["college_code"], "1")
        self.assertTrue(ceg["website_verified"])
        self.assertIn("annauniv.edu", ceg["official_website"])

        detail_md = DataDetailsService.build_profile_markdown(
            "1",
            chatbot.find_by_code("1"),
            chatbot.COLLEGE_INFO,
            chatbot._short_name,
            chatbot.COMMUNITY_DISPLAY,
        )
        self.assertIn("Visit Official Website", detail_md)
        self.assertIn("annauniv.edu", detail_md)

        counselling_md = CollegeDetailsService.render("1", {"cutoff": 195, "category": "OC"})
        self.assertIn("Visit Official Website", counselling_md)
        self.assertIn("annauniv.edu", counselling_md)

    def test_metadata_and_college_pages_require_field_level_evidence(self):
        record = {
            "official_website": "https://college.example.edu",
            "website_verified": True,
            "website_verification_sources": ["https://unrelated.example.com/source"],
            "admission_website": "https://college.example.edu/admissions",
            "ownership": "Government",
        }
        self.assertIsNone(verified_official_website(record))
        self.assertIsNone(verified_college_page(record, "admission_website"))
        self.assertIsNone(verified_college_metadata(record, "ownership"))

        record["website_verification_sources"] = ["https://www.college.example.edu/about"]
        record["ownership_verified"] = True
        self.assertEqual(verified_official_website(record), "https://college.example.edu")
        self.assertEqual(
            verified_college_page(record, "admission_website"),
            "https://college.example.edu/admissions",
        )
        self.assertEqual(verified_college_metadata(record, "ownership"), "Government")

    def test_11_unverified_website_shows_safe_fallback_never_invents_url(self):
        unverified_codes = [
            code for code, entry in chatbot.COLLEGE_INFO.items()
            if isinstance(entry, dict)
            and not entry.get("website_verified")
            and entry.get("verification_status") != "VERIFIED"
        ]
        self.assertTrue(unverified_codes, "Expected unverified subset to test safe fallback behavior")
        target_code = unverified_codes[0]

        detail_md = DataDetailsService.build_profile_markdown(
            target_code,
            chatbot.find_by_code(target_code),
            chatbot.COLLEGE_INFO,
            chatbot._short_name,
            chatbot.COMMUNITY_DISPLAY,
        )
        self.assertIn("Official website not verified", detail_md)

        counselling_md = CollegeDetailsService.render(target_code, {"cutoff": 150, "category": "OC"})
        self.assertIn("Official website not verified", counselling_md)

    def test_12_compare_up_to_four_colleges(self):
        comp_md = CollegeComparisonService.render(["1", "2006", "1315", "2702"], {"category": "OC", "branch": "CSE"})
        self.assertIn("College comparison", comp_md)
        self.assertIn("Official website", comp_md)
        self.assertIn("psgtech.edu", comp_md)
        self.assertIn("ssn.edu.in", comp_md)

        data_comp_md = DataComparisonService.compare_multiple(
            ["1", "2006", "1315", "2702"],
            chatbot.find_by_code,
            chatbot.COLLEGE_INFO,
            chatbot._short_name,
            chatbot.COMMUNITY_DISPLAY,
            chatbot.BRANCH_MAP,
        )
        self.assertIn("Comparison", data_comp_md)
        self.assertIn("ceg.annauniv.edu", data_comp_md)
        self.assertIn("psgtech.edu", data_comp_md)

    def test_13_recommendation_engine_compatibility(self):
        profile = {
            "cutoff": 180.0,
            "cutoff_type": "official_normalized",
            "community": "OC",
            "district_preferences": ["Chennai"],
            "branch_preferences": ["BIOTECH"],
            "ownership": None,
            "autonomous": None,
            "admission_year": "2025",
            "priorities": [],
        }
        candidates = engine.filter_by_admission_year(chatbot.ALL_RECORDS, "2025")
        candidates = engine.filter_by_district(candidates, ["Chennai"], chatbot.district_matches)
        candidates = engine.filter_by_branch(candidates, ["BIOTECH"], chatbot.branch_matches)
        candidates = engine.filter_by_community(candidates, "OC")
        ranked = engine.rank_colleges(
            candidates,
            profile,
            chatbot.COLLEGE_INFO,
            ["BIOTECH"],
            ["Chennai"],
            branch_matches=chatbot.branch_matches,
        )
        self.assertTrue(ranked)
        self.assertIn("official_website", ranked[0])
        self.assertIn("website_verified", ranked[0])
        md = engine.build_recommendation_response(profile, ranked)
        self.assertIn("College Recommendations", md)
        self.assertIn("Biotechnology", md)
        self.assertIn("Official Website", md)


if __name__ == "__main__":
    unittest.main()
