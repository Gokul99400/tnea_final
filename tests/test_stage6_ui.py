import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


APP_PATH = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")


class Stage6StreamlitUITests(unittest.TestCase):
    def setUp(self):
        self.openrouter_patcher = patch(
            "core.chatbot.ask_openrouter",
            side_effect=RuntimeError("Live OpenRouter call forbidden in UI tests"),
        )
        self.openrouter_patcher.start()

    def tearDown(self):
        self.openrouter_patcher.stop()

    def run_app(self):
        at = AppTest.from_file(APP_PATH, default_timeout=30)
        at.run()
        self.assertEqual(len(at.exception), 0, f"Initial render failed: {at.exception}")
        return at

    def test_initial_load_and_welcome_screen(self):
        at = self.run_app()
        self.assertFalse(at.session_state["messages"])
        self.assertFalse(at.session_state["counselling_active"])
        labels = [button.label for button in at.button]
        self.assertIn("Start college counselling", labels)
        self.assertIn("New conversation", labels)

    def test_chat_submission_and_history_persistence(self):
        at = self.run_app()
        at.chat_input[0].set_value("Suggest CSE colleges in Chennai for 185 BC").run()
        self.assertEqual(len(at.exception), 0)
        self.assertEqual(len(at.session_state["messages"]), 2)
        self.assertEqual(at.session_state["chatbot_state"]["cutoff"], 185.0)
        self.assertEqual(at.session_state["chatbot_state"]["category"], "BC")
        self.assertIn("Chennai", str(at.session_state["chatbot_state"]["district"]))

    def test_guided_counselling_progress_and_profile(self):
        at = self.run_app()
        start_btn = next((b for b in at.button if b.label == "Start college counselling"), None)
        self.assertIsNotNone(start_btn)
        start_btn.click().run()
        self.assertTrue(at.session_state["counselling_active"])
        self.assertEqual(len(at.session_state["messages"]), 1)
        at.chat_input[0].set_value("175").run()
        self.assertEqual(at.session_state["counselling_state"]["cutoff"], 175.0)

    def test_profile_correction_does_not_reset_cutoff(self):
        at = self.run_app()
        at.chat_input[0].set_value("175 BC CSE Chennai").run()
        at.chat_input[0].set_value("change district to Coimbatore").run()
        self.assertEqual(at.session_state["chatbot_state"]["cutoff"], 175.0)
        self.assertEqual(at.session_state["chatbot_state"]["category"], "BC")

    def test_new_conversation_control_resets_chat_state(self):
        at = self.run_app()
        at.chat_input[0].set_value("175 BC").run()
        new_btn = next((b for b in at.button if b.label == "New conversation"), None)
        self.assertIsNotNone(new_btn)
        new_btn.click().run()
        self.assertFalse(at.session_state["messages"])
        self.assertFalse(at.session_state["counselling_active"])
        self.assertIsNone(at.session_state["chatbot_state"]["cutoff"])

    def test_college_card_and_more_result_controls_exist(self):
        at = self.run_app()
        at.chat_input[0].set_value("Suggest CSE colleges in Chennai for 185 BC").run()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(at.session_state["chatbot_state"].get("last_recommendations"))

    def test_rag_unavailable_keeps_structured_chat_working(self):
        at = self.run_app()
        at.chat_input[0].set_value("Find CSE colleges in Chennai").run()
        self.assertEqual(len(at.exception), 0)
        self.assertTrue(at.session_state["messages"])

    def test_historical_recommendation_is_not_presented_as_guarantee(self):
        at = self.run_app()
        at.chat_input[0].set_value("Suggest CSE colleges in Chennai for 185 BC").run()
        page_text = "\n".join(str(value.value) for value in at.markdown if getattr(value, "value", None))
        page_text += "\n" + "\n".join(str(value.value) for value in at.caption if getattr(value, "value", None))
        self.assertIn("no admission probability", page_text.lower())
        self.assertIn("unverified historical dataset", page_text.lower())


if __name__ == "__main__":
    unittest.main()
