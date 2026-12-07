"""Focused tests for the question-first TNEA counselling flow."""

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import chatbot
from core.counselling_flow import (
    CollegeComparisonService,
    CollegeDetailsService,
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


if __name__ == "__main__":
    unittest.main()
