import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from core import chatbot
from core.counselling_flow import CounsellingFlowService, new_counselling_state
from core.eligibility_engine import (
    BROCHURE_2026_PATH,
    BROCHURE_2026_URL,
    COMMUNITY_MIN_PCM_2026,
    verify_brochure_rules_from_pdf,
)


APP_PATH = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")


class TNEAEligibilityAssistantTests(unittest.TestCase):
    def setUp(self):
        self.openrouter_patcher = patch(
            "core.chatbot.ask_openrouter",
            side_effect=RuntimeError("Live OpenRouter call forbidden in deterministic eligibility tests"),
        )
        self.openrouter_patcher.start()

    def tearDown(self):
        self.openrouter_patcher.stop()

    @staticmethod
    def _chat(msg: str, state: dict, history: list | None = None) -> tuple[str, list]:
        hist = history if history is not None else []
        reply, updated = chatbot.process_message(msg, state, hist)
        if history is not None:
            history[:] = updated
        return reply, updated

    def test_01_failed_mathematics_eligibility_and_followup(self):
        state = chatbot.new_state()
        history: list = []
        reply, updated = self._chat("I failed Mathematics in Class 12. Can I apply for TNEA?", state, history)

        self.assertIn("not yet satisfied", reply.lower())
        self.assertIn("have you passed the mathematics supplementary examination", reply.lower())
        self.assertIn("TNEA 2026 Information Brochure", reply)
        self.assertIn(BROCHURE_2026_URL, reply)
        self.assertEqual(state["eligibility_profile"]["subject_results"]["maths"], "FAIL")
        self.assertTrue(updated[-1].get("rag_evidence"))

        reply2, _ = self._chat("Yes, I passed.", state, history)
        self.assertIn("before the tnea application deadline", reply2.lower())
        self.assertIn("pcm average", reply2.lower())
        self.assertEqual(state["eligibility_profile"]["supplementary_status"], "PASSED")
        self.assertEqual(state["eligibility_profile"]["subject_results"]["maths"], "PASS")

    def test_02_failed_physics_eligibility(self):
        state = chatbot.new_state()
        reply, _ = self._chat("I failed Physics. Am I eligible?", state)

        self.assertIn("physics", reply.lower())
        self.assertIn("have you passed the physics supplementary examination", reply.lower())
        self.assertIn("Section 3", reply)
        self.assertIn(BROCHURE_2026_URL, reply)

    def test_03_supplementary_examination_passed_and_before_deadline(self):
        state = chatbot.new_state()
        history: list = []
        r1, _ = self._chat("I passed supplementary Mathematics. Can I apply?", state, history)
        self.assertIn("on or before the last date", r1.lower())
        self.assertIn("supplementary result was published before the tnea application deadline", r1.lower())
        self.assertIn("Supplementary Counseling", r1)

        r2, _ = self._chat("Yes, before the deadline. My community is BC and PCM average is 72%.", state, history)
        self.assertIn("72%", r2)
        self.assertIn("40.00%", r2)
        self.assertIn("TNEA 2026 Information Brochure", r2)

    def test_04_supplementary_examination_after_application_deadline(self):
        state = chatbot.new_state()
        r1, _ = self._chat("What happens if I pass after the application deadline?", state)
        self.assertIn("after the last date of submission of online application shall not be considered", r1.lower())
        self.assertIn("supplementary counseling", r1.lower())
        self.assertIn("05.06.2026", r1)

        # Conversation memory after failed maths -> yes passed -> after deadline
        state2 = chatbot.new_state()
        hist2: list = []
        self._chat("I failed Mathematics in 12th. Can I apply for TNEA?", state2, hist2)
        self._chat("Yes, I passed.", state2, hist2)
        r2, _ = self._chat("It was published after the deadline.", state2, hist2)
        self.assertIn("shall not be considered", r2.lower())
        self.assertIn("TNEA 2026 Tentative Counselling Schedule", r2)

    def test_05_community_wise_pcm_average_verified_against_brochure_pdf(self):
        self.assertTrue(BROCHURE_2026_PATH.exists())
        checks = verify_brochure_rules_from_pdf()
        self.assertTrue(all(checks.values()), f"PDF verification failed: {checks}")

        self.assertEqual(COMMUNITY_MIN_PCM_2026["OC"]["min_percent"], 45.0)
        for cat in ("BC", "BCM", "MBC", "SC", "SCA", "ST"):
            self.assertEqual(COMMUNITY_MIN_PCM_2026[cat]["min_percent"], 40.0)

        state = chatbot.new_state()
        r_oc, _ = self._chat("What is the minimum PCM average for OC?", state)
        self.assertIn("45.00%", r_oc)

        r_bc, _ = self._chat("What is the minimum PCM average for BC?", state)
        self.assertIn("40.00%", r_bc)

        r_mbc, _ = self._chat("Is there a separate eligibility requirement for MBC?", state)
        self.assertIn("40.00%", r_mbc)
        self.assertIn("no separate pcm percentage", r_mbc.lower())
        self.assertIsNone(state["category"])  # general rule lookup must not mutate college-filter community

    def test_06_overall_hsc_fail_cannot_apply_even_with_high_pcm(self):
        state = chatbot.new_state()
        r1, _ = self._chat("Can I apply if my overall HSC result is FAIL?", state)
        self.assertIn("fail", r1.lower())
        self.assertIn("have you passed the qualifying subjects through a supplementary examination", r1.lower())
        self.assertIn(BROCHURE_2026_URL, r1)

        # Ensure high PCM % does not override overall FAIL
        state2 = chatbot.new_state()
        r2, _ = self._chat("My PCM average is 85% but overall HSC result is FAIL. Am I eligible for TNEA?", state2)
        self.assertIn("not satisfied", r2.lower())
        self.assertNotIn("you are eligible", r2.lower())

    def test_07_cbse_eligibility_query_uses_official_brochure(self):
        state = chatbot.new_state()
        reply, _ = self._chat("What are the eligibility requirements for CBSE students?", state)

        self.assertIn("CBSE", reply)
        self.assertIn("45.00%", reply)
        self.assertIn("40.00%", reply)
        self.assertIn("normalised marks will not be considered", reply.lower())
        self.assertIn("national level", reply.lower())
        self.assertIn("Section 6(a)(ii)", reply)
        self.assertIn(BROCHURE_2026_URL, reply)

    def test_08_missing_student_information_and_existing_memory_preserved(self):
        state = chatbot.new_state()
        history: list = []
        # Pre-existing college filter context
        self._chat("180 OC Chennai Biotechnology", state, history)
        self.assertEqual(state["category"], "OC")

        r1, _ = self._chat("Am I eligible for TNEA?", state, history)
        self.assertIn("OC", r1)  # reuses remembered community from session
        self.assertIn("Class 12 / HSC overall result", r1)
        self.assertIn("Education board", r1)
        self.assertNotIn("Community category (OC", r1)  # does not ask again for already-known OC
        # Must preserve existing recommendation memory
        self.assertEqual(state["cutoff"], 180.0)
        self.assertEqual(state["branch"], "BIOTECH")

    def test_09_official_source_citation_fields_present(self):
        state = chatbot.new_state()
        reply, hist = self._chat("Can I apply after supplementary results?", state)
        for token in (
            "TNEA 2026 Information Brochure",
            "Admission Year: 2026",
            "Page ",
            "Section ",
            "Relevant rule:",
            BROCHURE_2026_URL,
        ):
            self.assertIn(token, reply)
        self.assertTrue(hist[-1].get("rag_evidence"))

        # Also works seamlessly inside guided CounsellingFlowService without losing awaiting slot
        c_state = new_counselling_state()
        flow = CounsellingFlowService()
        flow.start(c_state)
        c_reply = flow.handle("What is the minimum PCM average for OC?", c_state)
        self.assertIn("45.00%", c_reply)
        self.assertIn("TNEA 2026 Information Brochure", c_reply)
        self.assertEqual(c_state["awaiting"], "cutoff")

    def test_10_admission_year_specific_rules_and_streamlit_ui_integration(self):
        state = chatbot.new_state()
        r_future, _ = self._chat("What are the eligibility rules for TNEA 2027?", state)
        self.assertIn("2027", r_future)
        self.assertIn("cannot be verified", r_future.lower())
        self.assertIn("TNEA 2026", r_future)

        # Streamlit UI integration test
        at = AppTest.from_file(APP_PATH, default_timeout=30)
        at.run()
        self.assertEqual(len(at.exception), 0)

        at.chat_input[0].set_value("I failed Mathematics in 12th. Can I apply for TNEA?").run()
        self.assertEqual(len(at.exception), 0)
        self.assertIn("supplementary", at.session_state["messages"][-1]["content"].lower())
        self.assertTrue(at.session_state["messages"][-1].get("rag_evidence"))

        at.chat_input[0].set_value("Yes, I passed.").run()
        self.assertEqual(len(at.exception), 0)
        self.assertIn("before the tnea application deadline", at.session_state["messages"][-1]["content"].lower())


if __name__ == "__main__":
    unittest.main()
