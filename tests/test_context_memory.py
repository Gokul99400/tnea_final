import unittest

from core.conversation_memory import ConversationStateManager


class ContextMemoryTests(unittest.TestCase):
    def test_recent_context_is_bounded(self):
        state = {}
        manager = ConversationStateManager(state)
        for index in range(30):
            manager.record_message("user", f"message {index}")
        context = state["_conversation_metadata"]["context_window"]
        self.assertEqual(len(context), 10)

    def test_profile_summary_has_known_preferences(self):
        state = {"category": "BC", "district": "Chennai", "cutoff": 178}
        manager = ConversationStateManager(state)
        summary = manager.profile_summary()
        self.assertEqual(summary["community"], "BC")
        self.assertEqual(summary["district"], "Chennai")


if __name__ == "__main__":
    unittest.main()
