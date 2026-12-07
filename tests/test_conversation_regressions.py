"""Regression tests for conversation state, branch routing, and offline FAQs."""

import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import chatbot
from core.chatbot import (
    classify_query_intent,
    detect_intent,
    extract_branch,
    extract_branches,
    new_current_query,
    new_state,
    new_user_profile,
    process_current_query,
    process_message,
)


class ConversationRegressionTests(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        self.history = []

    def ask(self, message):
        response, self.history = process_message(message, self.state, self.history)
        return response

    def test_ece_then_petroleum_replaces_branch(self):
        self.state.update({"cutoff": 141.0, "category": "MBC"})
        first = self.ask("Show ECE colleges in Chennai.")
        self.assertIn("Branch:** ECE", first)

        response = self.ask("Show Petroleum Engineering colleges.")

        self.assertEqual(self.state["branch"], "PETROLEUM")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["cutoff"], 141.0)
        self.assertEqual(self.state["category"], "MBC")
        self.assertIn("Petroleum Engineering", response)
        self.assertNotIn("Electronics And Communication Engineering", response)

    def test_cse_then_ece_replaces_branch(self):
        self.state.update({"cutoff": 180.0, "category": "BC"})
        self.ask("Show CSE colleges in Chennai.")

        response = self.ask("Show ECE colleges.")

        self.assertEqual(self.state["branch"], "ECE")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertIn("Branch:** ECE", response)
        self.assertIn("Electronics And Communication Engineering", response)

    def test_chennai_then_coimbatore_replaces_district(self):
        self.state.update({"cutoff": 180.0, "category": "BC"})
        self.ask("Show CSE colleges in Chennai.")

        response = self.ask("Show colleges in Coimbatore.")

        self.assertEqual(self.state["district"], "Coimbatore")
        self.assertEqual(self.state["branch"], "CSE")
        self.assertIn("District:** Coimbatore", response)
        self.assertIn("| Coimbatore |", response)
        self.assertNotIn("| Chennai |", response)

    def test_mbc_then_bc_replaces_community(self):
        self.state.update({"cutoff": 180.0, "district": "Chennai", "branch": "ECE"})
        self.state["category"] = "MBC"
        self.ask("Show ECE colleges in Chennai.")

        response = self.ask("BC")

        self.assertEqual(self.state["category"], "BC")
        self.assertIn("Category:** Backward Class", response)
        self.assertNotIn("Most Backward Class", response)

    def test_unsupported_branch_clears_previous_branch(self):
        self.state.update({"cutoff": 180.0, "category": "MBC"})
        self.ask("Show ECE colleges in Chennai.")

        response = self.ask("Show Nuclear Engineering colleges.")

        self.assertIsNone(self.state["branch"])
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["cutoff"], 180.0)
        self.assertEqual(self.state["category"], "MBC")
        self.assertIn("Nuclear Engineering", response)
        self.assertIn("not available in the TNEA dataset", response)
        self.assertNotIn("Electronics And Communication Engineering", response)

        self.state["branch"] = "ECE"
        response = self.ask("Can I get Nuclear Engineering with 141?")
        self.assertIsNone(self.state["branch"])
        self.assertEqual(self.state["cutoff"], 141.0)
        self.assertIn("not available in the TNEA dataset", response)

    def test_branch_request_without_cutoff_returns_matching_colleges(self):
        response = self.ask("Show Petroleum Engineering colleges.")

        self.assertIsNone(self.state["cutoff"])
        self.assertEqual(self.state["branch"], "PETROLEUM")
        self.assertIn("Petroleum Engineering", response)
        self.assertNotIn("OpenRouter API key is not configured", response)

    def test_branch_request_uses_existing_cutoff(self):
        self.state.update({"cutoff": 180.0, "category": "MBC"})

        response = self.ask("Show ECE colleges.")

        self.assertEqual(self.state["cutoff"], 180.0)
        self.assertEqual(self.state["branch"], "ECE")
        self.assertIn("**Cutoff:** 180", response)
        self.assertIn("Electronics And Communication Engineering", response)

    def test_branch_update_preserves_cutoff_category_district(self):
        self.state.update({"cutoff": 141.0, "category": "MBC", "district": "Chennai"})
        response = self.ask("ECE")
        self.assertEqual(
            (self.state["cutoff"], self.state["category"], self.state["district"], self.state["branch"]),
            (141.0, "MBC", "Chennai", "ECE"),
        )
        self.assertIn("Branch:** ECE", response)

    def test_petroleum_branch_is_resolved_across_dataset_districts(self):
        districts = chatbot.branch_districts("PETROLEUM")
        self.assertTrue(districts)
        self.assertTrue(any(chatbot.branch_matches(r.get("branch"), "PETROLEUM") for r in chatbot.ALL_RECORDS))

    def test_history_messages_have_stable_unique_ids(self):
        _, history = process_message("What is TNEA?", new_state(), [])
        self.assertEqual(len(history), 2)
        self.assertNotEqual(history[0]["id"], history[1]["id"])

    def test_deduplication_does_not_merge_distinct_branches(self):
        records = [
            {"code": "1", "branch": "Branch A", "community": "BC", "year": "2025", "cutoff": 120.0,
             "district": "Chennai", "name": "College A"},
            {"code": "1", "branch": "Branch B", "community": "BC", "year": "2025", "cutoff": 110.0,
             "district": "Chennai", "name": "College A"},
            {"code": "1", "branch": "Branch A", "community": "BC", "year": "2025", "cutoff": 120.0,
             "district": "Chennai", "name": "College A"},
        ]
        state = {"cutoff": 130.0, "category": "BC", "district": "Chennai", "districts": [],
                 "branch": None, "branches": [], "ownership": None, "college_type": None, "autonomous": None}
        with patch.object(chatbot, "ALL_RECORDS", records):
            result = chatbot.filter_and_rank(state, limit=9999)
        self.assertEqual([r["branch"] for r in result], ["Branch A", "Branch B"])

    def test_general_question_after_recommendation_preserves_state(self):
        self.state.update({"cutoff": 160.0, "category": "BC"})
        self.ask("Show CSE colleges in Chennai.")
        previous = {
            key: self.state[key]
            for key in ("cutoff", "category", "district", "branch", "ownership")
        }

        with patch.object(chatbot, "ask_openrouter", side_effect=AssertionError("FAQ must be offline")):
            response = self.ask("What is TNEA?")

        self.assertIn("Tamil Nadu Engineering Admissions", response)
        self.assertEqual(
            {key: self.state[key] for key in previous},
            previous,
        )

    def test_multiple_filters_in_one_message(self):
        response = self.ask(
            "Show ECE colleges in Coimbatore for 141 cutoff BC government."
        )

        self.assertEqual(self.state["cutoff"], 141.0)
        self.assertEqual(self.state["category"], "BC")
        self.assertEqual(self.state["district"], "Coimbatore")
        self.assertEqual(self.state["branch"], "ECE")
        self.assertEqual(self.state["ownership"], "Government")
        self.assertIn("District:** Coimbatore", response)
        self.assertIn("Branch:** ECE", response)

    def test_branch_only_followup_retains_other_filters(self):
        self.ask("Show CSE colleges in Coimbatore for 190 cutoff BC government.")

        response = self.ask("ECE")

        self.assertEqual(self.state["cutoff"], 190.0)
        self.assertEqual(self.state["category"], "BC")
        self.assertEqual(self.state["district"], "Coimbatore")
        self.assertEqual(self.state["ownership"], "Government")
        self.assertEqual(self.state["branch"], "ECE")
        self.assertIn("Branch:** ECE", response)
        self.assertIn("Electronics And Communication Engineering", response)
        self.assertNotIn("Electronics Engineering (Vlsi Design And Technology)", response)
        self.assertNotIn("Electrical And Electronics Engineering", response)

    def test_petroleum_and_petrochemical_are_distinct(self):
        self.assertEqual(extract_branch("Petroleum Engineering"), "PETROLEUM")
        self.assertEqual(extract_branch("Petrochemical Engineering"), "PETROCHEMICAL")
        self.assertEqual(extract_branches("AI and Data Science"), ["AI_DS"])
        self.assertEqual(extract_branches("AI and ML"), ["CSE_AIML"])

        state = new_state()
        state.update({"cutoff": 180.0, "category": "MBC", "district": "Coimbatore"})
        petroleum, _ = process_message(
            "Show Petroleum Engineering colleges in Coimbatore.", state, []
        )
        self.assertEqual(state["branch"], "PETROLEUM")
        self.assertIn("Petroleum Engineering", petroleum)
        self.assertNotIn("Petro Chemical Technology", petroleum)

        petrochemical, _ = process_message(
            "Show Petrochemical Engineering colleges.", state, []
        )
        self.assertEqual(state["branch"], "PETROCHEMICAL")
        self.assertIn("Petro Chemical Technology", petrochemical)
        self.assertNotIn("Petroleum Engineering", petrochemical)

    def test_requested_branch_names_and_aliases(self):
        branches = {
            "Chemical Engineering": "CHEMICAL",
            "Computer Science Engineering": "CSE",
            "AI and ML": "CSE_AIML",
            "AI and Data Science": "AI_DS",
            "ECE": "ECE",
            "EEE": "EEE",
            "Mechanical": "MECH",
            "Civil": "CIVIL",
            "Biotechnology": "BIOTECH",
        }
        for phrase, canonical in branches.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(extract_branch(phrase), canonical)

    def test_basic_faq_answers_do_not_call_openrouter(self):
        questions = {
            "What is TNEA?": "Tamil Nadu Engineering Admissions",
            "How is cutoff calculated?": "Maths",
            "What is counselling?": "counselling",
            "What is choice filling?": "Choice filling",
            "What is seat allotment?": "Seat allotment",
        }
        with patch.object(chatbot, "ask_openrouter", side_effect=AssertionError("FAQ must be offline")):
            for question, expected in questions.items():
                with self.subTest(question=question):
                    response, _ = process_message(question, new_state(), [])
                    self.assertIn(expected.lower(), response.lower())
                    self.assertNotIn("API key is not configured", response)

    def test_branch_comparison_is_educational_not_college_lookup(self):
        self.state.update({"district": "Chennai", "branch": "ECE"})
        before = dict(self.state)
        with patch.object(chatbot, "ask_openrouter", return_value="Educational comparison.") as ask:
            response, _ = process_message("Is CSE better than ECE?", self.state, [])

        self.assertEqual(detect_intent("Is CSE better than ECE?"), "general")
        self.assertEqual(classify_query_intent("Is CSE better than ECE?"), "engineering_general")
        self.assertEqual(response, "Educational comparison.")
        ask.assert_called_once()
        self.assertEqual(self.state["branch"], before["branch"])
        self.assertEqual(self.state["district"], before["district"])

    def test_secondary_router_keeps_faq_offline_and_clears_unsupported_branch(self):
        profile = new_user_profile()
        query = new_current_query()
        profile.update({"cutoff": 141.0, "district": "Chennai", "branch": "ECE"})
        response, _ = process_current_query("What is TNEA?", profile, query, [])
        self.assertIn("Tamil Nadu Engineering Admissions", response)
        self.assertEqual(profile["branch"], "ECE")

        response, _ = process_current_query(
            "Show Nuclear Engineering colleges.", profile, query, []
        )
        self.assertIn("not available in the TNEA dataset", response)
        self.assertIsNone(profile["branch"])


if __name__ == "__main__":
    unittest.main()
