"""Focused tests for the question-first TNEA counselling flow."""

import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import chatbot
from core.counselling_flow import (
    CollegeComparisonService,
    CollegeDetailsService,
    CollegeRecommendationService,
    CounsellingFlowService,
    new_counselling_state,
    progress,
    start_request,
)


class CounsellingFlowTests(unittest.TestCase):
    def setUp(self):
        self.flow = CounsellingFlowService()
        self.state = new_counselling_state()

    def test_question_first_flow_selects_details_and_compares(self):
        self.assertIn("Welcome", self.flow.start(self.state))
        prompts = [
            ("141", "community category"),
            ("MBC/DNC", "district"),
            ("Chennai", "branch"),
            ("ECE", "type of college"),
            ("Any", "what matters most"),
        ]
        for answer, expected_prompt in prompts:
            response = self.flow.handle(answer, self.state)
            self.assertIn(expected_prompt, response.lower())

        follow_up = self.flow.handle("Placement opportunities", self.state)
        self.assertIn("Any other priorities", follow_up)
        follow_up = self.flow.handle("Hostel facilities", self.state)
        self.assertIn("Any other priorities", follow_up)
        confirmation = self.flow.handle("Done", self.state)
        self.assertIn("Your Counselling Profile", confirmation)
        response = self.flow.handle("Confirm and Find Colleges", self.state)
        self.assertLessEqual(len(response.split("### ")), 4)
        self.assertIn("Which college would you like to know more about?", response)
        self.assertEqual(self.state["category"], "MBC")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["branch"], "ECE")
        self.assertEqual(
            self.state["preferences"],
            ["Placement opportunities", "Hostel facilities"],
        )
        self.assertLessEqual(len(self.state["recommendations"]), len(chatbot.ALL_RECORDS))
        self.assertEqual(progress(self.state), (6, 6))
        if self.state["recommendations"]:
            selected_index = min(2, len(self.state["recommendations"]))
            detail = self.flow.handle(f"Tell me more about college {selected_index}", self.state)
            self.assertIn("College profile", detail)
            self.assertIn("Historical closing cutoff", detail)
            self.assertIn("Data not available", detail)
            self.assertEqual(
                self.state["selected_college"],
                self.state["recommendations"][selected_index - 1]["code"],
            )
            if selected_index > 1:
                comparison = self.flow.handle("Compare it with college 1", self.state)
                self.assertIn("College comparison", comparison)

    def test_invalid_cutoff_and_category_do_not_overwrite_existing_context(self):
        self.flow.start(self.state)
        self.assertIn("valid TNEA cutoff", self.flow.handle("201", self.state))
        self.assertIn("valid TNEA cutoff", self.flow.handle("-1", self.state))
        self.assertIsNone(self.state["cutoff"])
        self.assertIn("cutoff mark", self.flow.handle("not a number", self.state))
        self.flow.handle("141", self.state)
        self.assertIn("couldn't identify that category", self.flow.handle("unknown", self.state).lower())
        self.assertIsNone(self.state["category"])
        self.flow.handle("BC", self.state)
        self.flow.handle("Chennai", self.state)
        self.flow.handle("ECE", self.state)
        self.flow.handle("Any", self.state)
        self.flow.handle("Skip", self.state)
        self.assertEqual(self.state["cutoff"], 141.0)
        self.assertEqual(self.state["category"], "BC")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["branch"], "ECE")
        self.assertEqual(self.state["college_type"], "Any")

    def test_duplicate_and_preference_changes_preserve_other_fields(self):
        self.flow.start(self.state)
        self.flow.handle("141", self.state)
        duplicate = self.flow.handle("141", self.state)
        self.assertIn("community category", duplicate.lower())
        self.flow.handle("MBC", self.state)
        self.flow.handle("Chennai", self.state)
        self.flow.handle("ECE", self.state)
        self.flow.handle("Any", self.state)
        self.flow.handle("Skip", self.state)
        self.flow.handle("change preferences", self.state)
        prompt = self.flow.handle("branch", self.state)
        self.assertIn("branch", prompt.lower())
        confirmation = self.flow.handle("CSE", self.state)
        self.assertIn("Your Counselling Profile", confirmation)
        response = self.flow.handle("Confirm and Find Colleges", self.state)
        self.assertEqual(self.state["branch"], "CSE")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["category"], "MBC")
        self.assertIn("College recommendations", response)

    def test_details_and_comparison_show_only_dataset_backed_values(self):
        from services.college_data_service import verified_official_website

        verified_code = chatbot.ALL_RECORDS[0]["code"]
        details = CollegeDetailsService.render(verified_code, self.state)
        self.assertIn("College code", details)
        self.assertIn("Placement percentage:** Data not available", details)
        if verified_official_website(chatbot.COLLEGE_INFO.get(verified_code, {})):
            self.assertIn("Visit Official Website", details)
        else:
            self.assertIn("Official website:** Official website not verified", details)

        unverified_code = next(
            row["code"]
            for row in chatbot.ALL_RECORDS
            if not verified_official_website(chatbot.COLLEGE_INFO.get(row["code"], {}))
        )
        unverified_details = CollegeDetailsService.render(unverified_code, self.state)
        self.assertIn("Official website:** Official website not verified", unverified_details)

        codes = list(dict.fromkeys(row["code"] for row in chatbot.ALL_RECORDS))
        if len(codes) >= 2:
            comparison = CollegeComparisonService.render(codes[:2], self.state)
            self.assertIn("Data not available", comparison)
            self.assertIn("Average placement", comparison)
            self.assertNotIn("Average placement | 0", comparison)

    def test_start_request_detection_is_specific(self):
        self.assertTrue(start_request("I need engineering college recommendations"))
        self.assertFalse(start_request("Explain the TNEA counselling process"))

    def test_unsupported_branch_and_college_lookup_are_explicit(self):
        self.flow.start(self.state)
        self.flow.handle("141", self.state)
        self.flow.handle("MBC", self.state)
        self.flow.handle("Chennai", self.state)
        response = self.flow.handle("Nuclear Engineering", self.state)
        self.assertIn("not available", response)
        self.assertIsNone(self.state["branch"])

        self.state.update({
            "district": "Any",
            "branch": "Any",
            "college_type": "Any",
            "preferences": [],
        })
        self.state["awaiting"] = None
        self.state["recommendations"] = [{"code": "2347"}]
        self.assertIn("couldn't find", self.flow.handle("college code 99999", self.state).lower())

    def test_cutoff_calculation_and_board_normalization_limits(self):
        self.flow.start(self.state)
        self.flow.handle("I don't know", self.state)
        board_prompt = self.flow.handle("Tamil Nadu State Board", self.state)
        self.assertIn("Mathematics mark", board_prompt)
        self.flow.handle("57", self.state)
        self.flow.handle("69", self.state)
        response = self.flow.handle("70", self.state)
        self.assertEqual(self.state["cutoff"], 126.5)
        self.assertIn("126.5/200", response)
        self.assertIn("community category", response.lower())

        other_board = new_counselling_state()
        self.flow.start(other_board)
        self.flow.handle("I don't know", other_board)
        response = self.flow.handle("CBSE", other_board)
        self.assertIn("does not have the required official maxima", response)
        self.assertEqual(other_board["cutoff"], None)

    def test_confirm_phrases_do_not_restart_counselling_flow(self):
        self.assertFalse(start_request("Confirm and Find Colleges"))
        self.assertFalse(start_request("confirm and find colleges!"))
        self.assertFalse(start_request("Confirm and recommend engineering colleges"))
        self.assertFalse(start_request("Confirm"))
        self.assertTrue(start_request("Recommend engineering colleges"))

    def test_counselling_flow_service_accepts_any_nil_and_confirm_aliases(self):
        self.flow.start(self.state)
        self.flow.handle("I don't know", self.state)
        self.flow.handle("Tamil Nadu State Board", self.state)
        self.flow.handle("57", self.state)
        self.flow.handle("69", self.state)
        self.flow.handle("81", self.state)
        self.flow.handle("OC", self.state)
        self.flow.handle("Chennai", self.state)
        self.flow.handle("ECE", self.state)

        after_any = self.flow.handle("Any", self.state)
        self.assertEqual(self.state["college_type"], "Any")
        self.assertEqual(self.state["awaiting"], "preferences")
        self.assertNotIn("Any preference for College Type", after_any)

        after_nil = self.flow.handle("nil", self.state)
        self.assertEqual(self.state["preferences"], [])
        self.assertEqual(self.state["awaiting"], "confirmation")
        self.assertIn("Your Counselling Profile", after_nil)
        self.assertIn("**Priorities:** No specific preference", after_nil)

        after_confirm = self.flow.handle("Confirm and Find Colleges", self.state)
        self.assertEqual(progress(self.state), (6, 6))
        self.assertEqual(self.state["cutoff"], 132.0)
        self.assertEqual(self.state["category"], "OC")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["branch"], "ECE")
        self.assertEqual(self.state["college_type"], "Any")
        self.assertEqual(self.state["preferences"], [])
        self.assertIsNone(self.state["awaiting"])
        self.assertTrue(self.state["complete"])
        self.assertNotIn("0 of 6", after_confirm)
        self.assertNotIn("What is your TNEA cutoff mark?", after_confirm)
        self.assertTrue(
            "recommendations" in after_confirm.lower()
            or "no exact match" in after_confirm.lower()
        )

    def test_reproduced_transcript_end_to_end_regression(self):
        turns = [
            "Help me calculate my cutoff",
            "Tamil Nadu State Board",
            "57",
            "69",
            "81",
            "OC",
            "Chennai",
            "ECE",
            "Any",
            "nil",
            "Confirm and Find Colleges",
        ]

        state = chatbot.new_state()
        history = []
        responses = []
        with patch(
            "core.chatbot.ask_openrouter",
            side_effect=AssertionError("LLM should not be called during guided flow"),
        ):
            for user_msg in turns:
                reply, history = chatbot.process_message(user_msg, state, history)
                responses.append((user_msg, reply))

        # Turn 9 ("Any"): advances immediately to Priorities without repeating College Type.
        self.assertNotIn("Any preference for College Type", responses[8][1])
        self.assertIn("priorities", responses[8][1].lower())

        # Turn 10 ("nil"): advances immediately to Confirmation without repeating Priorities.
        self.assertNotIn("Select any priorities", responses[9][1])
        self.assertIn("Your Counselling Profile", responses[9][1])

        # Turn 11 ("Confirm and Find Colleges"): preserves all 6 fields and recommends colleges.
        final_reply = responses[10][1]
        prog = chatbot.compute_counselling_progress(state)
        self.assertEqual(prog["completed_count"], 6)
        self.assertEqual(state.get("cutoff"), 132.0)
        self.assertEqual(state.get("category"), "OC")
        self.assertEqual(state.get("district"), "Chennai")
        self.assertEqual(state.get("branch"), "ECE")
        self.assertEqual(state.get("college_type"), "Any")
        self.assertEqual(state.get("priorities"), ["No specific preference"])
        self.assertTrue(state.get("_confirmed"))
        self.assertNotIn("0 of 6", final_reply)
        self.assertNotIn("What is your TNEA cutoff mark?", final_reply)
        self.assertTrue(
            "College Recommendations" in final_reply
            or "No Exact Matches Found" in final_reply
        )

        # Verify the same 11-turn flow through Streamlit AppTest session handling.
        from streamlit.testing.v1 import AppTest

        app_path = Path(__file__).resolve().parent.parent / "frontend" / "app.py"
        at = AppTest.from_file(str(app_path), default_timeout=20)
        with patch(
            "core.chatbot.ask_openrouter",
            side_effect=AssertionError("LLM should not be called during guided flow"),
        ):
            at.run()
            for user_msg in turns:
                at.chat_input[0].set_value(user_msg).run()

        self.assertFalse(at.exception)
        ui_messages = ["\n".join(el.value for el in m.markdown) for m in at.chat_message]
        self.assertGreaterEqual(len(ui_messages), len(turns) * 2)
        ui_final = ui_messages[-1]
        raw_ui_final = at.session_state["messages"][-1]["content"]
        ui_state = at.session_state["chatbot_state"]
        self.assertFalse(at.session_state["counselling_active"])
        self.assertEqual(ui_state.get("cutoff"), 132.0)
        self.assertEqual(ui_state.get("category"), "OC")
        self.assertEqual(ui_state.get("district"), "Chennai")
        self.assertEqual(ui_state.get("branch"), "ECE")
        self.assertEqual(ui_state.get("college_type"), "Any")
        self.assertEqual(ui_state.get("priorities"), ["No specific preference"])
        self.assertTrue(ui_state.get("_confirmed"))
        self.assertNotIn("0 of 6", raw_ui_final)
        self.assertNotIn("What is your TNEA cutoff mark?", raw_ui_final)
        self.assertTrue(
            "College Recommendations" in raw_ui_final
            or "No Exact Matches Found" in raw_ui_final
        )
        self.assertTrue(
            "structured cards below" in ui_final
            or "No Exact Matches Found" in ui_final
        )

    def test_part_a_help_calculate_cutoff_government_nil_preserves_college_type(self):
        self.flow.start(self.state)
        board_prompt = self.flow.handle("Help me calculate my cutoff", self.state)
        self.assertEqual(self.state["awaiting"], "board")
        self.assertIn("Which board did you study under", board_prompt)

        self.flow.handle("Tamil Nadu State Board", self.state)
        self.flow.handle("57", self.state)
        self.flow.handle("69", self.state)
        self.flow.handle("81", self.state)
        self.assertEqual(self.state["cutoff"], 132.0)

        self.flow.handle("OC", self.state)
        self.flow.handle("Chennai", self.state)
        self.flow.handle("ECE", self.state)
        self.flow.handle("Government", self.state)
        self.assertEqual(self.state["college_type"], "Government")
        self.assertEqual(self.state["awaiting"], "preferences")

        after_nil = self.flow.handle("nil", self.state)
        self.assertEqual(self.state["preferences"], [])
        # Regression check: "nil" at Priorities must NEVER overwrite college_type to "Any"
        self.assertEqual(self.state["college_type"], "Government")
        self.assertEqual(self.state["awaiting"], "confirmation")
        self.assertIn("**College Type:** Government", after_nil)
        self.assertIn("**Priorities:** No specific preference", after_nil)

        after_confirm = self.flow.handle("Confirm and Find Colleges", self.state)
        self.assertEqual(progress(self.state), (6, 6))
        self.assertTrue(self.state["complete"])
        self.assertEqual(self.state["stage"], "RECOMMENDED")
        self.assertIsNotNone(self.state["last_profile"])
        self.assertIsNone(self.state["awaiting"])
        self.assertIn("No Exact Matches Found", after_confirm)

    def test_part_b_zero_match_tiered_fallback_chennai_government_ece_132(self):
        # 1. Verify strict guided filtering returns 0 Government Chennai ECE colleges at cutoff 132 (never leaks Private colleges)
        self.state.update({
            "started": True,
            "cutoff": 132.0,
            "cutoff_status": "official_cutoff_provided",
            "category": "OC",
            "district": "Chennai",
            "branch": "ECE",
            "college_type": "Government",
            "preferences": [],
            "complete": True,
        })
        self.assertEqual(CollegeRecommendationService.find(self.state), [])

        fallback_reply = CollegeRecommendationService.render(self.state)
        self.assertTrue(self.state["fallback_used"])
        self.assertIn("No Exact Matches Found", fallback_reply)
        self.assertIn("Government", fallback_reply)
        self.assertIn("Tier 1", fallback_reply)
        self.assertIn("Tier 2", fallback_reply)
        self.assertIn("Chengalpattu, Tiruvallur, Kancheepuram", fallback_reply)
        self.assertIn("Show Private ECE in Chennai", fallback_reply)
        self.assertIn("Expand to nearby districts", fallback_reply)
        self.assertIn("Show other branches at 132", fallback_reply)
        # Ensure real verified college codes and verified websites appear (never invented links)
        self.assertIn("1407", fallback_reply)
        self.assertIn("https://", fallback_reply)

        # 2. Verify identical strictness & fallback via chatbot.process_message
        cb_state = chatbot.new_state()
        history = []
        turns = [
            "Help me calculate my cutoff",
            "Tamil Nadu State Board",
            "57",
            "69",
            "81",
            "OC",
            "Chennai",
            "ECE",
            "Government",
            "nil",
            "Confirm and Find Colleges",
        ]
        with patch(
            "core.chatbot.ask_openrouter",
            side_effect=AssertionError("LLM should not be called"),
        ):
            for msg in turns:
                reply, history = chatbot.process_message(msg, cb_state, history)

        self.assertTrue(cb_state.get("fallback_used"))
        self.assertIn("No Exact Matches Found", reply)
        self.assertIn("Tier 1", reply)
        self.assertIn("Tier 2", reply)
        self.assertIn("Show Private ECE in Chennai", reply)
        self.assertIn("Expand to nearby districts", reply)
        self.assertIn("Show other branches at 132", reply)

    def test_part_c_post_recommendation_refinements_multi_turn(self):
        # 1. Multi-turn refinement on CounsellingFlowService
        self.flow.start(self.state)
        for msg in [
            "132",
            "OC",
            "Chennai",
            "ECE",
            "Government",
            "nil",
            "Confirm and Find Colleges",
        ]:
            self.flow.handle(msg, self.state)

        step1 = self.flow.handle("Show Private ECE in Chennai", self.state)
        self.assertEqual(self.state["college_type"], "Private")
        self.assertEqual(self.state["cutoff"], 132.0)
        self.assertEqual(self.state["category"], "OC")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["branch"], "ECE")
        self.assertIn("1407", step1)
        self.assertIn("Expand to nearby districts", step1)
        self.assertIn("Show other branches at 132", step1)
        self.assertIn("Edit Preferences", step1)

        step2 = self.flow.handle("Expand to nearby districts", self.state)
        self.assertEqual(
            self.state["nearby_districts"],
            ["Chennai", "Chengalpattu", "Tiruvallur", "Kancheepuram"],
        )
        self.assertEqual(self.state["district"], "Nearby Chennai")
        self.assertIn("Expanded Search", step2)
        self.assertIn("Chengalpattu", step2)
        self.assertIn("Show other branches at 132", step2)

        step3 = self.flow.handle("Show other branches at 132", self.state)
        self.assertEqual(self.state["branch"], "Any")
        self.assertEqual(self.state["preferred_branches"], [])
        self.assertIn("Other Eligible Branches", step3)
        self.assertNotIn("Trichy", step3)
        self.assertNotIn("3820", step3)
        self.assertIn("Edit Preferences", step3)
        self.assertIn("Start Again", step3)

        # 2. Multi-turn refinement on chatbot.process_message (parity check for Repro D bugs)
        cb_state = chatbot.new_state()
        history = []
        with patch(
            "core.chatbot.ask_openrouter",
            side_effect=AssertionError("LLM should not be called during refinements"),
        ):
            for msg in [
                "Help me calculate my cutoff",
                "Tamil Nadu State Board",
                "57",
                "69",
                "81",
                "OC",
                "Chennai",
                "ECE",
                "Government",
                "nil",
                "Confirm and Find Colleges",
            ]:
                _, history = chatbot.process_message(msg, cb_state, history)

            cb_priv, history = chatbot.process_message("Show Private ECE in Chennai", cb_state, history)
            self.assertEqual(cb_state["college_type"], "Private")
            self.assertEqual(cb_state["cutoff"], 132.0)
            self.assertIn("1407", cb_priv)

            cb_nearby, history = chatbot.process_message("Expand to nearby districts", cb_state, history)
            self.assertEqual(
                cb_state["districts"],
                ["Chennai", "Chengalpattu", "Tiruvallur", "Kancheepuram"],
            )
            self.assertEqual(cb_state["district"], "Nearby Chennai")
            self.assertIn("Expanded Search", cb_nearby)

            cb_branches, history = chatbot.process_message("Show other branches at 132", cb_state, history)
            self.assertEqual(cb_state["branch"], "Any")
            self.assertNotIn("Trichy", cb_branches)
            self.assertNotIn("3820", cb_branches)
            self.assertIn("Other Eligible Branches", cb_branches)

        # 3. Direct nearby/branch relaxation straight from Government 0-match fallback
        direct_state = new_counselling_state()
        self.flow.start(direct_state)
        for msg in ["132", "OC", "Chennai", "ECE", "Government", "nil", "Confirm and Find Colleges"]:
            self.flow.handle(msg, direct_state)
        direct_nearby = self.flow.handle("Expand to nearby districts", direct_state)
        self.assertIn("Expanded Search", direct_nearby)
        self.assertGreater(len(direct_state["recommendations"]), 0)

    def test_part_b_and_c_streamlit_apptest_end_to_end(self):
        from streamlit.testing.v1 import AppTest

        app_path = Path(__file__).resolve().parent.parent / "frontend" / "app.py"
        at = AppTest.from_file(str(app_path), default_timeout=20)
        turns = [
            "Help me calculate my cutoff",
            "Tamil Nadu State Board",
            "57",
            "69",
            "81",
            "OC",
            "Chennai",
            "ECE",
            "Government",
            "nil",
            "Confirm and Find Colleges",
            "Show Private ECE in Chennai",
            "Expand to nearby districts",
            "Show other branches at 132",
        ]
        with patch(
            "core.chatbot.ask_openrouter",
            side_effect=AssertionError("LLM should not be called during guided flow or refinements"),
        ):
            at.run()
            for user_msg in turns:
                at.chat_input[0].set_value(user_msg).run()

        self.assertFalse(at.exception)
        raw_msgs = [m["content"] for m in at.session_state["messages"] if m["role"] == "assistant"]
        # Turn 11 (Confirm with Government): Tiered Zero-Match Fallback
        confirm_msg = raw_msgs[-4]
        self.assertIn("No Exact Matches Found", confirm_msg)
        self.assertIn("Tier 1", confirm_msg)
        self.assertIn("Tier 2", confirm_msg)

        # Turn 12: Show Private ECE in Chennai
        priv_msg = raw_msgs[-3]
        self.assertIn("1407", priv_msg)
        self.assertEqual(at.session_state["chatbot_state"]["college_type"], "Private")

        # Turn 13: Expand to nearby districts
        nearby_msg = raw_msgs[-2]
        self.assertIn("Expanded Search", nearby_msg)
        self.assertEqual(
            at.session_state["chatbot_state"]["districts"],
            ["Chennai", "Chengalpattu", "Tiruvallur", "Kancheepuram"],
        )

        # Turn 14: Show other branches at 132
        branch_msg = raw_msgs[-1]
        self.assertIn("Other Eligible Branches", branch_msg)
        self.assertNotIn("Trichy", branch_msg)
        self.assertNotIn("3820", branch_msg)

    def test_tier4_fallback_when_tiers_1_to_3_are_empty(self):
        self.state.update({
            "started": True,
            "cutoff": 50.0,
            "cutoff_status": "official_cutoff_provided",
            "category": "OC",
            "district": "Ariyalur",
            "branch": "Aeronautical Engineering",
            "college_type": "Government",
            "preferences": [],
            "complete": True,
        })
        reply = CollegeRecommendationService.render(self.state)
        self.assertTrue(self.state["fallback_used"])
        self.assertEqual(self.state["fallback_tier"], 4)
        self.assertIn("Tier 4", reply)
        self.assertIn("marks compared to your 50 cutoff", reply)


if __name__ == "__main__":
    unittest.main()
