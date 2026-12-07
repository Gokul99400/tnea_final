import unittest
from unittest.mock import patch

from core import chatbot


class RecommendationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.api_patcher = patch(
            "core.chatbot.ask_openrouter",
            side_effect=AssertionError("Live OpenRouter call forbidden in recommendation tests"),
        )
        self.api_patcher.start()

    def tearDown(self):
        self.api_patcher.stop()

    def test_bc_chennai_cse_response_uses_real_records(self):
        state = chatbot.new_state()
        response, _ = chatbot.process_message("180 BC CSE Chennai", state, [])
        self.assertIn("College Recommendations", response)
        self.assertIn("UNVERIFIED HISTORICAL DATASET", response)
        self.assertNotIn("Reach", response)
        self.assertNotIn("Safe", response)
        self.assertNotIn("Good Chance", response)

    def test_cbse_preliminary_score_is_not_compared(self):
        state = chatbot.new_state()
        state.update({
            "preliminary_unnormalized_score": 141.5,
            "cutoff": None,
            "cutoff_status": "preliminary_calculated",
            "category": "BC",
            "branch": "CSE",
            "branches": ["CSE"],
            "district": "Chennai",
            "districts": ["Chennai"],
        })
        response, _ = chatbot.build_tiered_response(state)
        self.assertIn("preliminary", response.lower())
        self.assertNotIn("difference", response.lower())

    def test_missing_community_asks_before_personalized_results(self):
        state = chatbot.new_state()
        state.update({"cutoff": 180, "branch": "CSE", "branches": ["CSE"]})
        response, _ = chatbot.process_message("180 CSE", state, [])
        self.assertIn("community", response.lower())
        self.assertNotIn("College Recommendations", response)

    def test_unsupported_branch_has_honest_response(self):
        state = chatbot.new_state()
        response, _ = chatbot.process_message(
            "180 BC Electronics and Telecommunication Engineering Chennai",
            state,
            [],
        )
        self.assertNotIn("Electronics And Communication Engineering", response)
        self.assertTrue(
            "unavailable" in response.lower()
            or "not available" in response.lower()
            or "couldn't find" in response.lower()
        )

    def test_unavailable_metadata_explanation_and_supported_filters_continue(self):
        state = chatbot.new_state()
        state.update({
            "cutoff": 180,
            "category": "BC",
            "district": "Chennai",
            "districts": ["Chennai"],
            "branch": "CSE",
            "branches": ["CSE"],
            "ownership": "Government",
        })
        unverified_info = {
            k: {**v, "ownership_verified": False}
            for k, v in chatbot.COLLEGE_INFO.items()
        }
        with patch.dict(chatbot.COLLEGE_INFO, unverified_info, clear=True):
            records = chatbot.filter_and_rank(state, limit=9999)
        self.assertTrue(records)

    def test_2026_is_not_replaced_by_2025(self):
        state = chatbot.new_state()
        response, _ = chatbot.process_message("2026 cutoff for CSE", state, [])
        self.assertIn("does not contain TNEA 2026", response)
        self.assertNotIn("TNEA 2025", response)

    def test_state_preserves_other_preferences_when_branch_changes(self):
        state = chatbot.new_state()
        chatbot.process_message("180 BC CSE Chennai", state, [])
        before = (state["cutoff"], state["category"], state["district"])
        response, _ = chatbot.process_message("Change my branch to ECE", state, [])
        self.assertEqual(before, (state["cutoff"], state["category"], state["district"]))
        self.assertIn("ECE", str(state["branch"]) or response)

    def test_ranked_results_are_deduplicated_by_code(self):
        state = chatbot.new_state()
        state.update({
            "cutoff": 180,
            "category": "BC",
            "district": "Chennai",
            "districts": ["Chennai"],
            "branch": "CSE",
            "branches": ["CSE"],
        })
        records = chatbot.filter_and_rank(state, limit=9999)
        codes = [str(record["code"]) for record in records]
        self.assertEqual(len(codes), len(set(codes)))


if __name__ == "__main__":
    unittest.main()
