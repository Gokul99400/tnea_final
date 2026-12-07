import unittest

from core.conversation_memory import ConversationStateManager


class ConversationStateTests(unittest.TestCase):
    def test_safe_field_update_preserves_other_preferences(self):
        state = {"category": "BC", "district": "Chennai", "cutoff": 180, "branches": ["CSE"], "branch": "CSE",
                 "recommendation_offset": 3, "last_recommendations": [{"code": "1"}]}
        manager = ConversationStateManager(state)
        changed = manager.set_field("district", "Coimbatore")
        self.assertTrue(changed)
        self.assertEqual(state["category"], "BC")
        self.assertEqual(state["cutoff"], 180)
        self.assertEqual(state["district"], "Coimbatore")
        self.assertEqual(state["recommendation_offset"], 0)

    def test_multiple_branch_update_preserves_single_legacy_branch(self):
        state = {"branches": [], "branch": None}
        manager = ConversationStateManager(state)
        manager.set_field("branches", ["CSE", "IT"])
        self.assertEqual(state["branches"], ["CSE", "IT"])
        self.assertEqual(state["branch"], "CSE, IT")

    def test_undo_restores_previous_preference(self):
        state = {"district": "Chennai", "branches": ["CSE"]}
        manager = ConversationStateManager(state)
        manager.set_field("district", "Coimbatore")
        self.assertTrue(manager.undo_last())
        self.assertEqual(state["district"], "Chennai")

    def test_skipped_is_distinct_from_unknown(self):
        state = {}
        manager = ConversationStateManager(state)
        manager.set_skipped("cutoff")
        metadata = state["_conversation_metadata"]["fields"]["cutoff"]
        self.assertEqual(metadata["status"], "skipped")
        self.assertIsNone(metadata["value"])


if __name__ == "__main__":
    unittest.main()
