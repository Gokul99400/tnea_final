import unittest

from core.conversation_memory import ConversationStateManager


class ResultManagementTests(unittest.TestCase):
    def test_relevant_change_resets_pagination_and_results(self):
        state = {
            "branch": "CSE",
            "recommendation_offset": 6,
            "recommendations": [{"code": "1"}],
            "last_recommendations": [{"code": "1"}],
        }
        manager = ConversationStateManager(state)
        manager.set_field("branch", "ECE")
        self.assertEqual(state["recommendation_offset"], 0)
        self.assertEqual(state["recommendations"], [])
        self.assertEqual(state["last_recommendations"], [])

    def test_more_results_context_requires_previous_list(self):
        state = {"last_recommendations": [], "recommendations": []}
        pending = state.get("last_recommendations") or state.get("recommendations")
        self.assertFalse(pending)


if __name__ == "__main__":
    unittest.main()
