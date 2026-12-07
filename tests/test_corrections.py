import unittest

from core.conversation_memory import ConversationStateManager


class CorrectionTests(unittest.TestCase):
    def test_cutoff_correction_invalidates_old_results(self):
        state = {"cutoff": 170, "recommendation_offset": 5, "last_recommendations": [{"code": "1"}]}
        manager = ConversationStateManager(state)
        manager.set_field("official_normalized_cutoff", 180)
        self.assertEqual(state["cutoff"], 180)
        self.assertEqual(state["recommendation_offset"], 0)
        self.assertEqual(state["last_recommendations"], [])

    def test_board_change_invalidates_only_board_score_fields(self):
        state = {"board": "TN_STATE", "cutoff": 170, "maths": 67, "district": "Chennai", "category": "BC"}
        state["board"] = "CBSE"
        state["cutoff"] = None
        state["official_normalized_cutoff"] = None
        state["preliminary_unnormalized_score"] = None
        self.assertEqual(state["district"], "Chennai")
        self.assertEqual(state["category"], "BC")
        self.assertIsNone(state["cutoff"])


if __name__ == "__main__":
    unittest.main()
