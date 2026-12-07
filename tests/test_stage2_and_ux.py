"""Comprehensive Stage 2 (Data Enrichment & Accuracy) and Stage 9 (20 UX Scenarios + Frontend AppTest) tests."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import chatbot
from services.college_data_service import (
    DNA,
    NEARBY_DISTRICTS,
    CollegeComparisonService as EnrichedComparisonService,
    CollegeDataQualityService,
    CollegeDetailsService as EnrichedDetailsService,
    CollegeRecommendationService as EnrichedRecommendationHelper,
    get_nearby_districts,
)
from core.counselling_flow import (
    CollegeComparisonService,
    CollegeDetailsService,
    CollegeRecommendationService,
    CounsellingFlowService,
    new_counselling_state,
)


class Stage9TwentyScenariosTests(unittest.TestCase):
    """Test all 20 required end-to-end UX & counselling scenarios offline."""

    def setUp(self):
        self.api_patcher = patch("core.chatbot.ask_openrouter", side_effect=AssertionError("Live OpenRouter call forbidden in tests"))
        self.api_patcher.start()

    def tearDown(self):
        self.api_patcher.stop()

    def test_01_dont_know_cutoff_never_repeats_and_explains_formula(self):
        state = chatbot.new_state()
        history = []
        r1, history = chatbot.process_message("Start counselling", state, history)
        self.assertIn("cutoff", r1.lower())
        r2, history = chatbot.process_message("I don't know how to calculate it", state, history)
        self.assertIn("Mathematics + (Physics / 2) + (Chemistry / 2)", r2)
        self.assertTrue("170/200" in r2 or "170 / 200" in r2)
        self.assertIn("board", r2.lower())

        # CounsellingFlowService also must not repeat the cutoff question
        cflow = CounsellingFlowService()
        cstate = new_counselling_state()
        cflow.start(cstate)
        cr = cflow.handle("I don't know how to calculate it", cstate)
        self.assertIn("170/200", cr)
        self.assertEqual(cstate["awaiting"], "board")

    def test_02_all_three_marks_at_once(self):
        state = chatbot.new_state()
        r, _ = chatbot.process_message("Maths 85, Physics 90, Chemistry 80", state, [])
        self.assertEqual(state["cutoff"], 170.0)
        self.assertIn("170", r)

    def test_03_only_maths_then_sequential_physics_chemistry(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("Start counselling", state, history)
        _, history = chatbot.process_message("I don't know", state, history)
        r_board, history = chatbot.process_message("Tamil Nadu State Board", state, history)
        self.assertIn("Mathematics", r_board)
        r_p, history = chatbot.process_message("85", state, history)
        self.assertIn("Physics", r_p)
        r_c, history = chatbot.process_message("90", state, history)
        self.assertIn("Chemistry", r_c)
        r_done, history = chatbot.process_message("80", state, history)
        self.assertEqual(state["cutoff"], 170.0)
        self.assertIn("170", r_done)
        self.assertIn("community", r_done.lower())

    def test_04_invalid_marks_rejected_safely(self):
        state = chatbot.new_state()
        r1, _ = chatbot.process_message("My marks are Maths 105, Physics 90, Chemistry 80", state, [])
        self.assertIsNone(state["cutoff"])
        self.assertTrue("0" in r1 and "100" in r1)

        r2, _ = chatbot.process_message("Maths -5, Physics 90, Chemistry 80", state, [])
        self.assertIsNone(state["cutoff"])
        self.assertTrue("between 0 and 100" in r2.lower() or "out of range" in r2.lower() or "valid" in r2.lower())

    def test_05_already_know_cutoff(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("Start counselling", state, history)
        r, history = chatbot.process_message("I already know my cutoff: 176.5", state, history)
        self.assertEqual(state["cutoff"], 176.5)
        self.assertIn("community", r.lower())

    def test_06_all_seven_communities_including_mbc_dnc(self):
        cases = {
            "OC": "OC",
            "BC": "BC",
            "BCM": "BCM",
            "MBC/DNC": "MBC",
            "SC": "SC",
            "SCA": "SCA",
            "ST": "ST",
        }
        for raw, expected in cases.items():
            self.assertEqual(chatbot.extract_category(f"My community is {raw}"), expected)
        # Ensure MBC/DNC never collapses to BC or BCM
        self.assertEqual(chatbot.extract_category("MBC/DNC"), "MBC")

    def test_07_08_09_change_category_district_branch_preserve_others(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("170 MBC CSE Chennai", state, history)
        self.assertEqual((state["cutoff"], state["category"], state["district"]), (170.0, "MBC", "Chennai"))
        self.assertTrue(chatbot.branch_matches("Computer Science And Engineering", state["branch"]))
        _, history = chatbot.process_message("Change my category to BC", state, history)
        self.assertEqual((state["cutoff"], state["category"], state["district"]), (170.0, "BC", "Chennai"))
        self.assertTrue(chatbot.branch_matches("Computer Science And Engineering", state["branch"]))
        _, history = chatbot.process_message("Coimbatore", state, history)
        self.assertEqual((state["cutoff"], state["category"], state["district"]), (170.0, "BC", "Coimbatore"))
        _, history = chatbot.process_message("ECE", state, history)
        self.assertEqual((state["cutoff"], state["category"], state["district"]), (170.0, "BC", "Coimbatore"))
        self.assertTrue(chatbot.branch_matches("Electronics And Communication Engineering", state["branch"]))

    def test_10_and_11_any_district_and_any_branch(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("Start counselling", state, history)
        _, history = chatbot.process_message("165", state, history)
        _, history = chatbot.process_message("BC", state, history)
        r_branch, history = chatbot.process_message("Any district", state, history)
        self.assertIsNone(state["district"])
        self.assertTrue(state["_district_set"])
        self.assertIn("branch", r_branch.lower())
        r_type, history = chatbot.process_message("Any branch", state, history)
        self.assertIsNone(state["branch"])
        self.assertTrue(state["_branch_set"])
        self.assertIn("college type", r_type.lower())

    def test_12_and_13_multiple_priorities_and_skip(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("Start counselling", state, history)
        _, history = chatbot.process_message("165", state, history)
        _, history = chatbot.process_message("BC", state, history)
        _, history = chatbot.process_message("Chennai", state, history)
        _, history = chatbot.process_message("CSE", state, history)
        r_pri, history = chatbot.process_message("Skip", state, history)
        self.assertIn("priorit", r_pri.lower())
        r_conf, history = chatbot.process_message("Placements, Hostel facilities, Affordable fees", state, history)
        self.assertIn("Placement opportunities", state["priorities"])
        self.assertIn("Hostel facilities", state["priorities"])
        self.assertIn("Affordable fees", state["priorities"])
        self.assertIn("Confirm and Find Colleges", r_conf)

    def test_14_restart_counselling(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("165 BC Chennai CSE", state, history)
        r, history = chatbot.process_message("Start Again", state, history)
        self.assertIsNone(state["cutoff"])
        self.assertIsNone(state["category"])
        self.assertIsNone(state["district"])
        self.assertTrue(state["_guided_mode"])
        self.assertIn("cutoff", r.lower())

    def test_15_and_16_and_17_recommend_select_by_number_profile_and_edit_after(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("Start counselling", state, history)
        _, history = chatbot.process_message("198", state, history)
        _, history = chatbot.process_message("OC", state, history)
        _, history = chatbot.process_message("Chennai", state, history)
        _, history = chatbot.process_message("CSE", state, history)
        _, history = chatbot.process_message("Any", state, history)
        _, history = chatbot.process_message("Skip", state, history)
        r_recs, history = chatbot.process_message("Confirm and Find Colleges", state, history)
        self.assertLessEqual(len([line for line in r_recs.splitlines() if line.startswith("### ")]), 3)
        self.assertIn("more", r_recs.lower())

        # Scenario 15 & 16: Select college #1 -> Detailed profile
        r_det, history = chatbot.process_message("1", state, history)
        self.assertIn("College Code", r_det)
        self.assertIn("Placement", r_det)

        # Scenario 17: Change one preference after recommendations without losing others
        r_edit, history = chatbot.process_message("Change my branch", state, history)
        self.assertIn("branch", r_edit.lower())
        _, history = chatbot.process_message("Information Technology", state, history)
        self.assertEqual(state["cutoff"], 198.0)
        self.assertEqual(state["category"], "OC")
        self.assertEqual(state["district"], "Chennai")
        self.assertTrue(chatbot.branch_matches("Information Technology", state["branch"]))

    def test_18_marksheet_text_upload_parsing(self):
        sample = """
        TAMIL NADU HIGHER SECONDARY CERTIFICATE
        MATHEMATICS : 92
        PHYSICS     : 88
        CHEMISTRY   : 84
        """
        parsed = chatbot.parse_marksheet_text(sample)
        self.assertEqual(parsed, {"maths": 92.0, "physics": 88.0, "chemistry": 84.0})
        self.assertEqual(chatbot.calculate_tnea_cutoff(**parsed), 178.0)

    def test_19_cbse_and_icse_board_normalization(self):
        # Without topper marks, must NOT treat raw CBSE marks blindly as final score
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("Start counselling", state, history)
        _, history = chatbot.process_message("I don't know", state, history)
        r, history = chatbot.process_message("CBSE", state, history)
        self.assertEqual(state["board"], "CBSE")
        self.assertIn("normaliz", r.lower())
        self.assertIsNone(state["cutoff"])

        # With board toppers provided, formula computes (mark / topper) * 100
        norm_cutoff, details = chatbot.calculate_board_normalized_cutoff(
            maths=90, physics=85, chemistry=80,
            maths_topper=95, physics_topper=95, chemistry_topper=90,
        )
        expected = round((90 / 95 * 100) + 0.5 * (85 / 95 * 100) + 0.5 * (80 / 90 * 100), 2)
        self.assertEqual(norm_cutoff, expected)
        self.assertIn("maths", details)

    def test_20_vocational_stream_rules(self):
        state = chatbot.new_state()
        history = []
        _, history = chatbot.process_message("Start counselling", state, history)
        _, history = chatbot.process_message("I don't know", state, history)
        r_voc, history = chatbot.process_message("Vocational stream", state, history)
        self.assertEqual(state["board"], "VOCATIONAL")
        self.assertIn("vocational", r_voc.lower())
        r_score, history = chatbot.process_message("80 and 92", state, history)
        self.assertEqual(state["cutoff"], 172.0)
        self.assertIn("172", r_score)


class Stage2DataEnrichmentAndQualityTests(unittest.TestCase):
    """Verify Stage 2 college enrichment, verified classification, nearby districts, and audit metrics."""

    def test_nearby_districts_cover_all_38_and_are_genuinely_adjacent(self):
        self.assertEqual(len(NEARBY_DISTRICTS), 38)
        for dist, neighbors in NEARBY_DISTRICTS.items():
            self.assertIn(dist, chatbot.DISTRICTS)
            self.assertTrue(2 <= len(neighbors) <= 9, f"{dist} neighbor count unexpected: {len(neighbors)}")
            self.assertNotIn(dist, neighbors)
            for nb in neighbors:
                self.assertIn(nb, chatbot.DISTRICTS)
        self.assertEqual(get_nearby_districts("Chennai"), ["Chengalpattu", "Tiruvallur", "Kancheepuram"])

        # CounsellingFlowService uses genuine nearby districts rather than all 38 districts
        flow = CounsellingFlowService()
        cstate = new_counselling_state()
        flow.start(cstate)
        flow.handle("180", cstate)
        flow.handle("BC", cstate)
        r = flow.handle("Nearby districts to Chennai", cstate)
        self.assertEqual(cstate["nearby_districts"], ["Chengalpattu", "Tiruvallur", "Kancheepuram"])
        self.assertIn("branch", r.lower())
        results = CollegeRecommendationService.find(cstate)
        districts_seen = {row.get("district") for row in results}
        self.assertTrue(districts_seen.issubset({"Chengalpattu", "Tiruvallur", "Kancheepuram"}))

    def test_data_quality_audit_metrics_and_no_duplicates_or_invalid_codes(self):
        audit = CollegeDataQualityService.audit(
            chatbot.ALL_RECORDS,
            chatbot.COLLEGE_INFO,
            raw_record_count=chatbot.RAW_RECORD_COUNT,
        )
        self.assertEqual(audit["total_colleges_cutoff_dataset"], 397)
        self.assertEqual(audit["total_colleges_info_db"], 397)
        self.assertEqual(audit["raw_duplicates_removed_at_parse"], 830)
        self.assertEqual(audit["in_memory_duplicate_keys"], 0)
        self.assertEqual(audit["invalid_college_codes"], [])
        self.assertEqual(audit["missing_from_info_db"], [])
        self.assertEqual(audit["verified_colleges"], 397)
        self.assertEqual(audit["unverified_colleges"], 0)
        self.assertEqual(audit["colleges_with_placement_data"], 15)
        self.assertEqual(audit["colleges_with_fee_info"], 84)
        self.assertEqual(audit["colleges_with_hostel_info"], 265)
        self.assertEqual(audit["stale_records"], [])
        self.assertTrue(any("5010" in note for note in audit["district_anomalies"]))

    def test_verified_classification_does_not_infer_from_college_name(self):
        # Verified official website + TNEA metadata for CEG (1)
        ceg_own = EnrichedRecommendationHelper.get_verified_ownership("1", chatbot.COLLEGE_INFO)
        ceg_auto = EnrichedRecommendationHelper.get_verified_autonomous("1", chatbot.COLLEGE_INFO)
        self.assertEqual(ceg_own, "University Department")
        self.assertIs(ceg_auto, True)

        # A verified website alone does not make unverified institutional metadata verified.
        synthetic = {
            "9999": {
                "official_website": "https://example.edu.in",
                "website_verified": True,
                "ownership": "Government",
                "ownership_verified": False,
                "autonomous_status": "Autonomous",
                "autonomous_status_verified": False,
            }
        }
        self.assertIsNone(EnrichedRecommendationHelper.get_verified_ownership("9999", synthetic))
        self.assertIsNone(EnrichedRecommendationHelper.get_verified_autonomous("9999", synthetic))

        # Unverified-website college 1102 gets Stage 1 TNEA ownership, while keeping website_verified=False
        self.assertEqual(EnrichedRecommendationHelper.get_verified_ownership("1102", chatbot.COLLEGE_INFO), "Private")
        self.assertFalse(chatbot.COLLEGE_INFO["1102"]["website_verified"])
        self.assertEqual(chatbot.COLLEGE_INFO["1102"]["official_website"], DNA)

    def test_unavailable_type_metadata_never_suggests_unrelated_branches(self):
        state = chatbot.new_state()
        state.update({
            "cutoff": 175,
            "category": "BC",
            "district": "Chennai",
            "branch": "CSE",
            "ownership": "Autonomous",
            "autonomous": True,
        })

        unverified_info = {
            k: {**v, "ownership_verified": False, "autonomous_status_verified": False}
            for k, v in chatbot.COLLEGE_INFO.items()
        }
        with patch.dict(chatbot.COLLEGE_INFO, unverified_info, clear=True):
            response, records = chatbot.build_tiered_response(state)

        self.assertEqual(records, [])
        self.assertIn("Verified metadata limitation", response)
        self.assertIn("remove the ownership/autonomous filter", response)
        self.assertIn("Branch:** CSE", response)
        self.assertNotIn("Available branches in", response)
        self.assertNotIn("Rubber And Plastic Technology", response)

    def test_unavailable_type_metadata_general_browse_preserves_filter(self):
        state = chatbot.new_state()
        state.update({"district": "Madurai", "branch": "CSE", "ownership": "Self Financing"})

        response = chatbot.build_general_recommendation_response([], state)

        self.assertIn("verified ownership/autonomous data is unavailable", response)
        self.assertIn("district **Madurai**", response)
        self.assertIn("remove the ownership/autonomous filter", response)
        self.assertNotIn("Top Colleges", response)

    def test_details_and_comparison_integrate_verified_and_unverified_records(self):
        # Verified college code 1 (CEG) & 2006 (PSG) & 1315 (SSN)
        det_ceg = CollegeDetailsService.render("1", {"cutoff": 195, "category": "BC"})
        self.assertIn("**Ownership type:** University Department", det_ceg)
        self.assertIn("**Autonomous status:** Autonomous", det_ceg)
        self.assertIn("ceg.annauniv.edu", det_ceg)
        self.assertIn("Data not available", det_ceg)  # missing lab/library remain explicit

        comp = CollegeComparisonService.render(["1", "2006", "1315"], {"branch": "CSE", "category": "OC"})
        self.assertIn("College comparison", comp)
        self.assertIn("ceg.annauniv.edu", comp)
        self.assertIn("psgtech.edu", comp)
        self.assertIn("ssn.edu.in", comp)

        # Direct college_data_service helpers
        self.assertIn("College Code", EnrichedDetailsService.build_profile_markdown(
            "1", chatbot.find_by_code("1"), chatbot.COLLEGE_INFO, chatbot._short_name, chatbot.COMMUNITY_DISPLAY
        ))
        self.assertIn("College Comparison", EnrichedComparisonService.compare_multiple(
            ["1", "2006", "1315"], chatbot.find_by_code, chatbot.COLLEGE_INFO,
            chatbot._short_name, chatbot.COMMUNITY_DISPLAY, chatbot.BRANCH_MAP, branch_filter="CSE"
        ))


class FrontendStreamlitAppTests(unittest.TestCase):
    """Run headless UI tests against app.py via streamlit.testing.v1.AppTest."""

    def setUp(self):
        self.api_patcher = patch("core.chatbot.ask_openrouter", side_effect=AssertionError("Live OpenRouter call forbidden in AppTest"))
        self.api_patcher.start()

    def tearDown(self):
        self.api_patcher.stop()

    def test_app_welcome_guided_flow_and_progress_no_duplicates(self):
        from streamlit.testing.v1 import AppTest

        app_path = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        self.assertEqual(len(at.exception), 0, f"Initial render failed: {at.exception}")

        # Start college counselling button
        start_btn = next((b for b in at.button if "Start college counselling" in b.label), None)
        self.assertIsNotNone(start_btn)
        start_btn.click()
        at.run()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(at.session_state["counselling_active"])
        self.assertEqual(len(at.session_state["messages"]), 1)

        # Enter cutoff via chat input
        at.chat_input[0].set_value("175").run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(at.session_state["counselling_state"]["cutoff"], 175.0)
        # User + assistant messages appended cleanly (1 opening + 2 new = 3)
        self.assertEqual(len(at.session_state["messages"]), 3)

    def test_app_free_chat_preserves_parameters(self):
        from streamlit.testing.v1 import AppTest

        app_path = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")
        at = AppTest.from_file(app_path, default_timeout=15)
        at.run()
        at.chat_input[0].set_value("Suggest CSE colleges in Chennai for 185 BC").run()
        self.assertEqual(len(at.exception), 0)
        state = at.session_state["chatbot_state"]
        self.assertEqual(state["cutoff"], 185.0)
        self.assertEqual(state["category"], "BC")
        self.assertEqual(state["district"], "Chennai")
        self.assertEqual(len(at.session_state["messages"]), 2)


if __name__ == "__main__":
    unittest.main()
