"""
test_cutoff.py  —  Unit and Integration Tests for TNEA Cutoff Calculation
"""

import sys
from pathlib import Path
import unittest

# Ensure root directory is importable
sys.path.insert(0, str(Path(__file__).resolve().parent))

from chatbot import (
    calculate_tnea_cutoff,
    validate_tnea_marks,
    extract_pcm_marks,
    extract_cutoff,
    new_state,
    process_message,
)


class TestTNEACutoffCalculation(unittest.TestCase):

    def test_official_formula_examples(self):
        # Maths = 57, Physics = 69, Chemistry = 70 -> 57 + 34.5 + 35 = 126.5
        self.assertEqual(calculate_tnea_cutoff(57, 69, 70), 126.5)

        # Max marks: 100, 100, 100 -> 200
        self.assertEqual(calculate_tnea_cutoff(100, 100, 100), 200.0)

        # Min marks: 0, 0, 0 -> 0
        self.assertEqual(calculate_tnea_cutoff(0, 0, 0), 0.0)

        # Decimal marks: 57.5, 69.5, 70.5 -> 57.5 + 34.75 + 35.25 = 127.5
        self.assertEqual(calculate_tnea_cutoff(57.5, 69.5, 70.5), 127.5)

    def test_input_validation_out_of_range(self):
        # Maths > 100
        with self.assertRaises(ValueError) as ctx:
            calculate_tnea_cutoff(105, 69, 70)
        self.assertIn("Mathematics mark", str(ctx.exception))

        # Maths < 0
        with self.assertRaises(ValueError) as ctx:
            calculate_tnea_cutoff(-5, 69, 70)
        self.assertIn("Mathematics mark", str(ctx.exception))

        # Physics > 100
        with self.assertRaises(ValueError) as ctx:
            calculate_tnea_cutoff(57, 105, 70)
        self.assertIn("Physics mark", str(ctx.exception))

        # Physics < 0
        with self.assertRaises(ValueError) as ctx:
            calculate_tnea_cutoff(57, -5, 70)
        self.assertIn("Physics mark", str(ctx.exception))

        # Chemistry > 100
        with self.assertRaises(ValueError) as ctx:
            calculate_tnea_cutoff(57, 69, 120)
        self.assertIn("Chemistry mark", str(ctx.exception))

        # Chemistry < 0
        with self.assertRaises(ValueError) as ctx:
            calculate_tnea_cutoff(57, 69, -10)
        self.assertIn("Chemistry mark", str(ctx.exception))

    def test_validate_tnea_marks_helper(self):
        is_valid, msg = validate_tnea_marks(57, 69, 70)
        self.assertTrue(is_valid)
        self.assertEqual(msg, "")

        is_valid, msg = validate_tnea_marks(105, -5, 120)
        self.assertFalse(is_valid)
        self.assertIn("Mathematics", msg)
        self.assertIn("Physics", msg)
        self.assertIn("Chemistry", msg)

    def test_extract_pcm_marks(self):
        # Keyed format
        res = extract_pcm_marks("Maths = 57, Physics = 69, Chemistry = 70")
        self.assertEqual(res["maths"], 57)
        self.assertEqual(res["physics"], 69)
        self.assertEqual(res["chemistry"], 70)

        # Positional format
        res = extract_pcm_marks("My marks are 57 69 70")
        self.assertEqual(res["maths"], 57)
        self.assertEqual(res["physics"], 69)
        self.assertEqual(res["chemistry"], 70)

    def test_chatbot_pcm_flow(self):
        state = new_state()
        chat_history = []

        # Step 1: User provides marks
        prompt = "My Maths mark is 57, Physics is 69, Chemistry is 70."
        resp, history = process_message(prompt, state, chat_history)

        self.assertEqual(state["maths"], 57)
        self.assertEqual(state["physics"], 69)
        self.assertEqual(state["chemistry"], 70)
        self.assertEqual(state["cutoff"], 126.5)

        self.assertIn("126.5", resp)
        self.assertIn("200", resp)
        self.assertNotIn("65.33", resp)
        self.assertNotIn("/ 3", resp)

        # Step 2: User asks "What is my cutoff?"
        resp_cutoff, history = process_message("What is my cutoff?", state, history)
        self.assertIn("126.5", resp_cutoff)

        # Step 3: User asks college eligibility with saved cutoff
        resp_elig, _ = process_message("Can I get RIT with 126.5?", state, history)
        self.assertIn("126.5", resp_elig)
        self.assertIn("Rajalakshmi Institute Of Technology", resp_elig)

    def test_chatbot_invalid_marks(self):
        state = new_state()
        resp, _ = process_message("Maths = 105, Physics = 69, Chemistry = 70", state, [])
        self.assertIn("Invalid Marks", resp)
        self.assertIn("105", resp)
        self.assertIsNone(state["cutoff"])


if __name__ == "__main__":
    unittest.main()
