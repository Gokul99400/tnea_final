"""Regression tests for CBSE marks collection, preliminary TNEA score, board separation, and Streamlit state."""

import sys
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import chatbot
from core.chatbot import (
    CBSE_PRELIMINARY_LIMITATIONS,
    calculate_preliminary_score,
    calculate_tnea_cutoff,
    extract_board,
    extract_stream,
    has_compatible_cutoff,
    new_state,
    process_message,
)
from core.counselling_flow import (
    CollegeDetailsService,
    CollegeRecommendationService,
    CounsellingFlowService,
    new_counselling_state,
)


class TestCBSECalculationAndValidation(unittest.TestCase):
    def test_preliminary_score_examples(self):
        self.assertEqual(calculate_preliminary_score(85, 78, 92), 170.0)
        self.assertEqual(calculate_preliminary_score(100, 100, 100), 200.0)
        self.assertEqual(calculate_preliminary_score(0, 0, 0), 0.0)
        self.assertEqual(calculate_preliminary_score(85.5, 78.5, 92.5), 171.0)
        self.assertEqual(calculate_preliminary_score(85.5, 78.25, 92), 170.625)

    def test_preliminary_score_with_different_maximums(self):
        # 42.5/50 -> 85/100, 39/50 -> 78/100, 46/50 -> 92/100 => 170
        self.assertEqual(
            calculate_preliminary_score(
                42.5, 39, 46,
                maths_max=50.0, physics_max=50.0, chemistry_max=50.0,
            ),
            170.0,
        )

    def test_preliminary_score_rejects_invalid_inputs(self):
        for bad_args in (
            (-5, 78, 92),
            (85, -1, 92),
            (85, 78, -0.5),
            (105, 78, 92),
            (85, 101, 92),
            (85, 78, 120),
            (None, 78, 92),
            (True, 78, 92),
        ):
            with self.subTest(bad_args=bad_args):
                with self.assertRaises(ValueError):
                    calculate_preliminary_score(*bad_args)

        with self.assertRaises(ValueError):
            calculate_preliminary_score(55, 40, 40, maths_max=50.0, physics_max=50.0, chemistry_max=50.0)
        with self.assertRaises(ValueError):
            calculate_preliminary_score(40, 40, 40, maths_max=0.0)

    def test_board_and_stream_are_separate(self):
        self.assertIsNone(extract_board("Vocational stream"))
        self.assertEqual(extract_stream("Vocational stream"), "Vocational")
        self.assertEqual(extract_board("CBSE"), "CBSE")
        self.assertEqual(extract_board("Tamil Nadu State Board"), "TN_STATE")
        self.assertEqual(extract_board("ICSE"), "ICSE")
        self.assertEqual(extract_board("Other recognized board"), "OTHER")


class TestCBSECounsellingFlow(unittest.TestCase):
    def setUp(self):
        self.flow = CounsellingFlowService()
        self.state = new_counselling_state()

    def _start_at_cbse(self):
        self.flow.start(self.state)
        r1 = self.flow.handle("I don't know", self.state)
        self.assertIn("Which board did you study under?", r1)
        self.assertIn("CBSE", r1)
        self.assertNotIn("Vocational", r1)
        self.assertEqual(self.state["cutoff_status"], "awaiting_board")

        r2 = self.flow.handle("CBSE", self.state)
        self.assertEqual(self.state["board"], "CBSE")
        self.assertIn("Do you know your official normalized TNEA cutoff mark?", r2)
        self.assertIn("cannot automatically be treated as the official normalized TNEA cutoff", r2)
        return r2

    def test_cbse_preliminary_flow_auto_continues_to_community_and_recommendations(self):
        self._start_at_cbse()
        r_choice = self.flow.handle("No, calculate my preliminary score using my raw marks.", self.state)
        self.assertIn("Mathematics", r_choice)
        self.assertEqual(self.state["cutoff_status"], "awaiting_mathematics")

        r_m = self.flow.handle("85", self.state)
        self.assertIn("Physics", r_m)
        self.assertEqual(self.state["cutoff_status"], "awaiting_physics")

        r_p = self.flow.handle("78", self.state)
        self.assertIn("Chemistry", r_p)
        self.assertEqual(self.state["cutoff_status"], "awaiting_chemistry")

        r_c = self.flow.handle("92", self.state)
        self.assertEqual(self.state["preliminary_unnormalized_score"], 170.0)
        self.assertIsNone(self.state["official_normalized_cutoff"])
        self.assertIsNone(self.state["cutoff"])
        self.assertEqual(self.state["cutoff_status"], "preliminary_calculated")
        self.assertFalse(has_compatible_cutoff(self.state))

        self.assertIn("170 / 200", r_c)
        self.assertIn("NOT your official normalized TNEA cutoff", r_c)
        self.assertIn("Official eligibility and counselling decisions", r_c)
        # Critical requirement: automatically proceeds to community question
        self.assertIn("community category", r_c.lower())
        self.assertEqual(self.state["awaiting"], "category")

        r_cat = self.flow.handle("BC", self.state)
        self.assertEqual(self.state["category"], "BC")
        self.assertEqual(self.state["community"], "BC")
        self.assertIn("district", r_cat.lower())

        r_dist = self.flow.handle("Chennai", self.state)
        self.assertEqual(self.state["district"], "Chennai")
        self.assertIn("branch", r_dist.lower())

        r_br = self.flow.handle("CSE and ECE", self.state)
        self.assertEqual(self.state["preferred_branches"], ["CSE", "ECE"])
        self.assertIn("type of college", r_br.lower())

        r_type = self.flow.handle("Any", self.state)
        self.assertIn("what matters most", r_type.lower())

        r_pref = self.flow.handle("Skip", self.state)
        self.assertIn("Your Counselling Profile", r_pref)
        self.assertIn("Preliminary unnormalized score: 170/200", r_pref)

        r_rec = self.flow.handle("Confirm and Find Colleges", self.state)
        self.assertIn("cannot yet be reliably calculated", r_rec)
        self.assertIn("preliminary unnormalized CBSE score", r_rec)
        self.assertNotIn("Closing cutoff − your cutoff:", r_rec)
        self.assertNotIn("Historical estimate: 🔵 Safe", r_rec)
        self.assertNotIn("Historical estimate: 🟢 Good", r_rec)

        # College details also must not compare preliminary score against cutoffs
        if self.state["recommendations"]:
            code = self.state["recommendations"][0]["code"]
            detail = CollegeDetailsService.render(code, self.state)
            self.assertNotIn("🟢 Good", detail)
            self.assertNotIn("🔵 Safe", detail)

    def test_cbse_identical_marks_100_and_0_sequentially(self):
        self._start_at_cbse()
        self.flow.handle("2", self.state)
        self.flow.handle("100", self.state)
        r_p = self.flow.handle("100", self.state)
        self.assertIn("Chemistry", r_p)
        r_c = self.flow.handle("100", self.state)
        self.assertEqual(self.state["preliminary_unnormalized_score"], 200.0)
        self.assertIn("200 / 200", r_c)
        self.assertIn("community category", r_c.lower())

        zero_state = new_counselling_state()
        self.flow.start(zero_state)
        self.flow.handle("I don't know", zero_state)
        self.flow.handle("CBSE", zero_state)
        self.flow.handle("2", zero_state)
        self.flow.handle("0", zero_state)
        self.flow.handle("0", zero_state)
        r_zero = self.flow.handle("0", zero_state)
        self.assertEqual(zero_state["preliminary_unnormalized_score"], 0.0)
        self.assertIn("0 / 200", r_zero)
        self.assertIn("community category", r_zero.lower())

    def test_cbse_official_normalized_cutoff_entry(self):
        self._start_at_cbse()
        r_opt1 = self.flow.handle("Yes, I know my official normalized cutoff.", self.state)
        self.assertEqual(self.state["cutoff_status"], "awaiting_official_cutoff")
        self.assertIn("out of 200", r_opt1)

        bad_neg = self.flow.handle("-5", self.state)
        self.assertIn("between 0 and 200", bad_neg)
        self.assertIsNone(self.state["official_normalized_cutoff"])

        r_val = self.flow.handle("182.5", self.state)
        self.assertEqual(self.state["official_normalized_cutoff"], 182.5)
        self.assertEqual(self.state["cutoff"], 182.5)
        self.assertIsNone(self.state["preliminary_unnormalized_score"])
        self.assertEqual(self.state["cutoff_status"], "official_cutoff_provided")
        self.assertTrue(has_compatible_cutoff(self.state))
        self.assertIn("community category", r_val.lower())

    def test_cbse_skip_and_return_later_for_official_cutoff(self):
        self._start_at_cbse()
        r_skip = self.flow.handle("Skip the cutoff calculation and continue counselling.", self.state)
        self.assertEqual(self.state["cutoff_status"], "skipped")
        self.assertIsNone(self.state["cutoff"])
        self.assertIn("community category", r_skip.lower())

        # Answer remaining preferences without repeating questions
        r_cat = self.flow.handle("MBC", self.state)
        self.assertIn("district", r_cat.lower())
        r_dist = self.flow.handle("Chennai", self.state)
        self.assertNotIn("community category", r_dist.lower())
        self.assertIn("branch", r_dist.lower())
        self.flow.handle("ECE", self.state)
        self.flow.handle("Any", self.state)
        r_conf = self.flow.handle("Skip", self.state)
        self.assertIn("Skipped", r_conf)

        r_rec = self.flow.handle("Confirm and Find Colleges", self.state)
        self.assertIn("cannot yet be reliably calculated", r_rec)
        self.assertTrue(self.state["recommendations"])

        # Student returns later and enters an official cutoff
        r_ask = self.flow.handle("enter official cutoff", self.state)
        self.assertIn("out of 200", r_ask)
        r_updated = self.flow.handle("175", self.state)
        self.assertEqual(self.state["official_normalized_cutoff"], 175.0)
        self.assertEqual(self.state["cutoff"], 175.0)
        self.assertEqual(self.state["category"], "MBC")
        self.assertEqual(self.state["district"], "Chennai")
        self.assertEqual(self.state["branch"], "ECE")
        self.assertIn("College recommendations", r_updated)
        self.assertIn("Closing cutoff − your cutoff:", r_updated)

    def test_natural_language_partial_marks_validation_and_correction(self):
        self._start_at_cbse()
        self.flow.handle("2", self.state)

        # Invalid inputs do not mutate state
        r_empty = self.flow.handle("   ", self.state)
        self.assertIn("Mathematics", r_empty)
        self.assertIsNone(self.state["marks"]["maths"])

        r_abc = self.flow.handle("abc", self.state)
        self.assertIn("valid number", r_abc.lower())

        r_neg = self.flow.handle("-5", self.state)
        self.assertIn("between 0 and 100", r_neg)

        r_over = self.flow.handle("105", self.state)
        self.assertIn("between 0 and 100", r_over)

        # Partial multi-subject extraction asks only for missing subject
        r_partial = self.flow.handle("Physics 78 and Chemistry 92", self.state)
        self.assertEqual(self.state["marks"]["physics"], 78.0)
        self.assertEqual(self.state["marks"]["chemistry"], 92.0)
        self.assertIsNone(self.state["marks"]["maths"])
        self.assertIn("Mathematics", r_partial)
        self.assertNotIn("Enter your Physics", r_partial)

        r_done = self.flow.handle("My Mathematics mark is 85", self.state)
        self.assertEqual(self.state["preliminary_unnormalized_score"], 170.0)
        self.assertIn("community category", r_done.lower())

        # Correcting a mark recalculates the preliminary score and preserves awaiting
        r_corr = self.flow.handle("Change Physics to 88", self.state)
        self.assertEqual(self.state["marks"]["physics"], 88.0)
        self.assertEqual(self.state["preliminary_unnormalized_score"], 175.0)
        self.assertIn("175 / 200", r_corr)
        self.assertIn("community category", r_corr.lower())

    def test_marks_with_custom_maximum_preserve_originals(self):
        self._start_at_cbse()
        self.flow.handle("2", self.state)
        # Reject exceeding declared max
        r_bad = self.flow.handle("55/50", self.state)
        self.assertIn("between 0 and 50", r_bad)
        self.assertIsNone(self.state["marks"]["maths"])

        self.flow.handle("42.5 out of 50", self.state)
        self.flow.handle("39/50", self.state)
        r_c = self.flow.handle("46 out of 50", self.state)
        self.assertEqual(self.state["original_marks"]["maths"], {"obtained": 42.5, "max": 50.0})
        self.assertEqual(self.state["original_marks"]["physics"], {"obtained": 39.0, "max": 50.0})
        self.assertEqual(self.state["original_marks"]["chemistry"], {"obtained": 46.0, "max": 50.0})
        self.assertEqual(self.state["preliminary_unnormalized_score"], 170.0)
        self.assertIn("170 / 200", r_c)

    def test_switching_boards_and_vocational_stream_separation(self):
        self._start_at_cbse()
        self.flow.handle("2", self.state)
        self.flow.handle("85", self.state)
        self.flow.handle("78", self.state)
        self.flow.handle("92", self.state)
        self.flow.handle("BC", self.state)
        self.assertEqual(self.state["preliminary_unnormalized_score"], 170.0)

        # Switch board to Tamil Nadu State Board -> clears old CBSE calculation data, preserves category
        r_sw = self.flow.handle("change board", self.state)
        self.assertIn("Which board did you study under?", r_sw)

        # Trying Vocational as a board records stream separately and still asks for board
        r_voc = self.flow.handle("Vocational stream", self.state)
        self.assertEqual(self.state["stream"], "Vocational")
        self.assertIn("educational stream", r_voc.lower())

        r_tn = self.flow.handle("Tamil Nadu State Board", self.state)
        self.assertEqual(self.state["board"], "Tamil Nadu State Board")
        self.assertIsNone(self.state["preliminary_unnormalized_score"])
        self.assertIsNone(self.state["marks"]["maths"])
        self.assertEqual(self.state["category"], "BC")
        self.assertIn("Mathematics", r_tn)

        # TN State Board calculation does NOT show CBSE limitations and skips already-answered category
        self.flow.handle("57", self.state)
        self.flow.handle("69", self.state)
        r_tn_done = self.flow.handle("70", self.state)
        self.assertEqual(self.state["cutoff"], 126.5)
        self.assertNotIn("CBSE", r_tn_done)
        self.assertNotIn("community category", r_tn_done.lower())
        self.assertIn("district", r_tn_done.lower())

    def test_icse_and_other_board_fallback(self):
        for board_name in ("ICSE", "Other recognized board"):
            with self.subTest(board_name=board_name):
                st = new_counselling_state()
                self.flow.start(st)
                self.flow.handle("I don't know", st)
                r_board = self.flow.handle(board_name, st)
                self.assertEqual(st["board"], board_name)
                self.assertIn("does not have verified calculation rules", r_board)
                r_skip = self.flow.handle("Skip", st)
                self.assertEqual(st["cutoff_status"], "skipped")
                self.assertIn("community category", r_skip.lower())

    def test_chatbot_freeform_cbse_flow_and_llm_isolation(self):
        st = new_state()
        history = []
        with patch.object(chatbot, "ask_openrouter", side_effect=AssertionError("Must not call LLM")):
            r1, history = process_message("I don't know my cutoff", st, history)
            self.assertIn("Which board did you study under?", r1)
            r2, history = process_message("CBSE", st, history)
            self.assertIn("Do you know your official normalized TNEA cutoff mark?", r2)
            r3, history = process_message("2", st, history)
            self.assertIn("Mathematics", r3)
            _, history = process_message("85", st, history)
            _, history = process_message("78", st, history)
            r4, history = process_message("92", st, history)
            self.assertEqual(st["preliminary_unnormalized_score"], 170.0)
            self.assertIsNone(st["official_normalized_cutoff"])
            self.assertIsNone(st["cutoff"])
            self.assertIn("170 / 200", r4)
            self.assertIn("NOT your official normalized TNEA cutoff", r4)
            self.assertIn("community category", r4.lower())


class TestSubjectExtractionAndCutoffMismatch(unittest.TestCase):
    def test_all_required_subject_formats_and_abbreviations(self):
        cases = [
            ("my maths 67,c is 71,p is 78", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("Maths 67, P 78, C 71", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("M=67, P=78, C=71", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("Mathematics 67, Physics 78, Chemistry 71", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("My physics is 78", {"maths": None, "physics": 78.0, "chemistry": None}),
            ("Chemistry 71 and Maths 67", {"maths": 67.0, "physics": None, "chemistry": 71.0}),
            ("Physics 78, Chemistry 71, Maths 67", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("My maths is 67, physics is 78, chemistry is 71.", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("Mathematics: 67, Chemistry: 71, Physics: 78.", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("I scored 67 in maths, 78 in physics and 71 in chemistry.", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
            ("math 67, phys 78, che 71", {"maths": 67.0, "physics": 78.0, "chemistry": 71.0}),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(chatbot.extract_pcm_marks(text), expected)

    def test_single_letter_context_guard_does_not_confuse_codes_or_community(self):
        for non_pcm in (
            "college code 2347",
            "160 BC CSE Chennai",
            "Show colleges in P.S.G. with 180",
            "OC 175 ECE",
            "P 78",
        ):
            with self.subTest(non_pcm=non_pcm):
                self.assertEqual(
                    chatbot.extract_pcm_marks(non_pcm),
                    {"maths": None, "physics": None, "chemistry": None},
                )
        # In active mark context, space-separated single letter is accepted
        active = chatbot.extract_pcm_marks_with_max("P 78", allow_single_letter_space=True)
        self.assertEqual(active["physics"], (78.0, 100.0))

    def test_official_cutoff_prompt_detects_raw_marks_mismatch_and_calculates_141_5(self):
        flow = CounsellingFlowService()
        state = new_counselling_state()
        flow.start(state)
        flow.handle("I don't know", state)
        flow.handle("CBSE", state)
        r_yes = flow.handle("Yes, I know my official normalized cutoff.", state)
        self.assertIn("out of 200", r_yes)
        self.assertEqual(state["awaiting"], "official_cutoff")

        # Exact bug reproduction input
        r_mismatch = flow.handle("my maths 67,c is 71,p is 78", state)
        self.assertEqual(state["marks"], {"maths": 67.0, "physics": 78.0, "chemistry": 71.0})
        self.assertIsNone(state["official_normalized_cutoff"])
        self.assertIsNone(state["cutoff"])
        self.assertEqual(state["awaiting"], "cutoff_mismatch_choice")
        self.assertNotIn("Enter your Physics mark", r_mismatch)
        self.assertIn("Mathematics: 67/100", r_mismatch)
        self.assertIn("Physics: 78/100", r_mismatch)
        self.assertIn("Chemistry: 71/100", r_mismatch)
        self.assertIn("raw subject marks, not your official normalized TNEA cutoff", r_mismatch)

        # Student chooses Option 1: Calculate preliminary score
        r_prelim = flow.handle("Calculate preliminary score.", state)
        self.assertEqual(state["preliminary_unnormalized_score"], 141.5)
        self.assertIsNone(state["official_normalized_cutoff"])
        self.assertIsNone(state["cutoff"])
        self.assertEqual(state["cutoff_status"], "preliminary_calculated")
        self.assertIn("141.5/200", r_prelim)
        self.assertIn("must not be directly compared with normalized historical closing cutoffs", r_prelim)
        self.assertIn("community category", r_prelim.lower())
        self.assertEqual(state["awaiting"], "category")

    def test_mismatch_choice_option_2_official_and_option_3_skip(self):
        flow = CounsellingFlowService()
        # Option 2: Enter official normalized cutoff
        st_opt2 = new_counselling_state()
        flow.start(st_opt2)
        flow.handle("I don't know", st_opt2)
        flow.handle("CBSE", st_opt2)
        flow.handle("Yes, I know my official normalized cutoff.", st_opt2)
        flow.handle("M=67, P=78, C=71", st_opt2)
        r_ask_off = flow.handle("Enter official normalized cutoff.", st_opt2)
        self.assertEqual(st_opt2["awaiting"], "official_cutoff")
        self.assertIn("out of 200", r_ask_off)
        r_saved = flow.handle("175.5", st_opt2)
        self.assertEqual(st_opt2["official_normalized_cutoff"], 175.5)
        self.assertEqual(st_opt2["cutoff"], 175.5)
        self.assertEqual(st_opt2["cutoff_status"], "official_cutoff_provided")
        self.assertIn("community category", r_saved.lower())

        # Option 3: Skip cutoff and continue counselling
        st_opt3 = new_counselling_state()
        flow.start(st_opt3)
        flow.handle("I don't know", st_opt3)
        flow.handle("CBSE", st_opt3)
        flow.handle("Yes, I know my official normalized cutoff.", st_opt3)
        flow.handle("Maths 67, P 78, C 71", st_opt3)
        r_skip = flow.handle("Skip cutoff and continue counselling.", st_opt3)
        self.assertEqual(st_opt3["cutoff_status"], "skipped")
        self.assertIsNone(st_opt3["official_normalized_cutoff"])
        self.assertIsNone(st_opt3["cutoff"])
        self.assertIn("community category", r_skip.lower())

    def test_partial_marks_at_official_cutoff_and_mark_entry_preserve_previous_marks(self):
        flow = CounsellingFlowService()
        st = new_counselling_state()
        flow.start(st)
        flow.handle("I don't know", st)
        flow.handle("CBSE", st)
        flow.handle("Yes, I know my official normalized cutoff.", st)

        r1 = flow.handle("My physics is 78", st)
        self.assertEqual(st["marks"]["physics"], 78.0)
        self.assertIn("Physics: 78/100", r1)
        self.assertIsNone(st["official_normalized_cutoff"])

        r2 = flow.handle("Chemistry 71 and Maths 67", st)
        self.assertEqual(st["marks"], {"maths": 67.0, "physics": 78.0, "chemistry": 71.0})
        self.assertEqual(st["awaiting"], "cutoff_mismatch_choice")
        self.assertIn("Mathematics: 67/100", r2)
        self.assertIn("Physics: 78/100", r2)
        self.assertIn("Chemistry: 71/100", r2)

        # Also test direct Option 2 mark collection with partial inputs
        st_direct = new_counselling_state()
        flow.start(st_direct)
        flow.handle("I don't know", st_direct)
        flow.handle("CBSE", st_direct)
        flow.handle("No, calculate my preliminary score using my raw marks.", st_direct)
        r_p = flow.handle("My physics is 78", st_direct)
        self.assertEqual(st_direct["marks"]["physics"], 78.0)
        self.assertIn("Mathematics", r_p)
        r_done = flow.handle("Chemistry 71 and Maths 67", st_direct)
        self.assertEqual(st_direct["preliminary_unnormalized_score"], 141.5)
        self.assertIn("141.5/200", r_done)
        self.assertIn("community category", r_done.lower())

    def test_chatbot_freeform_official_cutoff_mismatch_flow(self):
        st = new_state()
        history = []
        with patch.object(chatbot, "ask_openrouter", side_effect=AssertionError("Must not call LLM")):
            _, history = process_message("I don't know my cutoff", st, history)
            _, history = process_message("CBSE", st, history)
            _, history = process_message("1", st, history)
            r_mm, history = process_message("my maths 67,c is 71,p is 78", st, history)
            self.assertEqual(st["_awaiting_field"], "cutoff_mismatch_choice")
            self.assertIsNone(st["official_normalized_cutoff"])
            self.assertIn("Physics: 78/100", r_mm)
            r_pre, history = process_message("1", st, history)
            self.assertEqual(st["preliminary_unnormalized_score"], 141.5)
            self.assertIsNone(st["official_normalized_cutoff"])
            self.assertIn("141.5/200", r_pre)
            self.assertIn("community category", r_pre.lower())


class TestStreamlitAppSessionAndReruns(unittest.TestCase):
    def test_streamlit_official_cutoff_mismatch_flow_via_buttons(self):
        app_path = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")
        at = AppTest.from_file(app_path, default_timeout=15).run()
        self.assertFalse(at.exception)

        next(b for b in at.button if "Start college counselling" in b.label).click().run()
        at.button(key="counselling-option-cutoff-1").click().run()
        at.button(key="counselling-option-board-1").click().run()
        at.button(key="counselling-option-cbse_cutoff_choice-0").click().run()
        self.assertEqual(at.session_state["counselling_state"]["awaiting"], "official_cutoff")

        at.chat_input[0].set_value("my maths 67,c is 71,p is 78").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["counselling_state"]["awaiting"], "cutoff_mismatch_choice")
        self.assertIsNone(at.session_state["counselling_state"]["official_normalized_cutoff"])

        at.button(key="counselling-option-cutoff_mismatch_choice-0").click().run()
        self.assertFalse(at.exception)
        c_state = at.session_state["counselling_state"]
        self.assertEqual(c_state["preliminary_unnormalized_score"], 141.5)
        self.assertIsNone(c_state["official_normalized_cutoff"])
        self.assertEqual(c_state["awaiting"], "category")

    def test_streamlit_cbse_flow_persists_across_reruns_and_resets_cleanly(self):
        app_path = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")
        at = AppTest.from_file(app_path, default_timeout=15).run()
        self.assertFalse(at.exception)

        # Start counselling
        start_btn = next(b for b in at.button if "Start college counselling" in b.label)
        start_btn.click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state["counselling_active"])

        # Click "I don't know"
        at.button(key="counselling-option-cutoff-1").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["counselling_state"]["awaiting"], "board")

        # Click "CBSE"
        at.button(key="counselling-option-board-1").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["counselling_state"]["board"], "CBSE")
        self.assertEqual(at.session_state["counselling_state"]["awaiting"], "cbse_cutoff_choice")

        # Click Option 2: calculate preliminary score
        at.button(key="counselling-option-cbse_cutoff_choice-1").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["counselling_state"]["awaiting"], "maths")

        # Enter Maths, Physics, Chemistry via chat input across reruns
        for val in ("85", "78", "92"):
            at.chat_input[0].set_value(val).run()
            self.assertFalse(at.exception)

        c_state = at.session_state["counselling_state"]
        self.assertEqual(c_state["preliminary_unnormalized_score"], 170.0)
        self.assertIsNone(c_state["official_normalized_cutoff"])
        self.assertIsNone(c_state["cutoff"])
        self.assertEqual(c_state["cutoff_status"], "preliminary_calculated")
        self.assertEqual(c_state["awaiting"], "category")
        self.assertIn("community category", at.session_state["messages"][-1]["content"].lower())

        # Restart counselling: old marks must NOT leak into new session
        at.button(key="sidebar-restart").click().run()
        self.assertFalse(at.exception)
        new_c = at.session_state["counselling_state"]
        self.assertIsNone(new_c["preliminary_unnormalized_score"])
        self.assertIsNone(new_c["marks"]["maths"])
        self.assertIsNone(at.session_state["user_profile"]["preliminary_unnormalized_score"])


if __name__ == "__main__":
    unittest.main()
