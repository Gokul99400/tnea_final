"""
test_viluppuram_bug.py  —  Test suite for Viluppuram CSE eligibility search bug fix
"""

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from chatbot import (
    new_state,
    process_message,
    extract_target_college_query,
    is_college_eligibility_query,
    detect_intent,
    extract_district,
    extract_branch,
    extract_cutoff,
    extract_category,
)


class TestViluppuramBugFix(unittest.TestCase):

    def test_target_college_query_does_not_extract_district(self):
        # District names must NEVER be extracted as target college names
        self.assertIsNone(extract_target_college_query("Which CSE colleges can I get in Viluppuram with 155 MBC?"))
        self.assertIsNone(extract_target_college_query("colleges in Viluppuram"))
        self.assertIsNone(extract_target_college_query("Show CSE colleges in Villupuram for 155 MBC"))
        self.assertIsNone(extract_target_college_query("List engineering colleges in Viluppuram"))

    def test_target_college_query_extracts_actual_colleges(self):
        # Actual college names / codes / acronyms MUST be extracted correctly
        self.assertEqual(extract_target_college_query("Can I get RIT with 120?"), "RIT")
        self.assertEqual(extract_target_college_query("Can I get admission in SVCE with 175?"), "SVCE")
        self.assertEqual(extract_target_college_query("college code 1432"), "1432")

    def test_10_variations(self):
        variations = [
            "Which CSE colleges can I get in Viluppuram with 155 MBC?",
            "Which CSE colleges can I get in Villupuram with 155 MBC?",
            "I have 155 cutoff and MBC. What CSE colleges are available in Viluppuram?",
            "Show CSE colleges in Viluppuram for 155 MBC.",
            "155 MBC CSE colleges in Viluppuram",
            "Can I get CSE in Viluppuram with 155 MBC?",
            "Viluppuram CSE colleges for MBC 155",
            "Which computer science colleges can I get in Viluppuram with 155?",
            "Give me CSE options in Villupuram.",
            "Show all CSE colleges in Viluppuram.",
        ]

        print("\n" + "="*70)
        print("  TESTING 10 VILUPPURAM VARIATIONS")
        print("="*70)

        for i, query in enumerate(variations, 1):
            state = new_state()
            resp, history = process_message(query, state, [])
            
            dbg = state.get("_debug_info", {})
            print(f"\nQuery {i}: {query}")
            print(f"  Extracted Intent : {dbg.get('Intent')}")
            print(f"  College          : {dbg.get('College')}")
            print(f"  District         : {dbg.get('District')}")
            print(f"  Branch           : {dbg.get('Branch')}")
            print(f"  Cutoff           : {dbg.get('Cutoff')}")
            print(f"  Category         : {dbg.get('Category')}")
            print(f"  Active Filters   : {dbg.get('Active filters')}")
            print(f"  Result Count     : {dbg.get('Result count')}")

            # Assertions
            self.assertNotIn("check the college name", resp.lower())
            self.assertNotIn("i couldn't find in viluppuram", resp.lower())
            self.assertEqual(state["district"], "Viluppuram")
            self.assertEqual(state["branch"], "CSE")
            self.assertIsNone(state["selected_college"])

    def test_district_only_search(self):
        state = new_state()
        query = "List engineering colleges in Viluppuram."
        resp, _ = process_message(query, state, [])
        dbg = state.get("_debug_info", {})
        
        print("\n" + "="*70)
        print(f"District-Only Query: {query}")
        print(f"  Intent: {dbg.get('Intent')}")
        print(f"  District: {dbg.get('District')}, Branch: {dbg.get('Branch')}")
        print("="*70)

        self.assertEqual(state["district"], "Viluppuram")
        self.assertIsNone(state["branch"])
        self.assertIsNone(state["selected_college"])

    def test_college_specific_search(self):
        state = new_state()
        query = "Can I get RIT with 120?"
        resp, _ = process_message(query, state, [])
        dbg = state.get("_debug_info", {})

        print("\n" + "="*70)
        print(f"College-Specific Query: {query}")
        print(f"  Intent: {dbg.get('Intent')}")
        print(f"  College Code: {state.get('selected_college')}")
        print("="*70)

        self.assertEqual(state["selected_college"], "1432")

    def test_state_leakage(self):
        state = new_state()
        chat_history = []

        # Previous turns
        _, chat_history = process_message("My cutoff is 155", state, chat_history)
        _, chat_history = process_message("I am MBC", state, chat_history)
        _, chat_history = process_message("I want Petrochemical", state, chat_history)
        _, chat_history = process_message("Show colleges in Ranipet", state, chat_history)

        self.assertEqual(state["district"], "Ranipet")
        self.assertEqual(state["branch"], "PETROCHEM")

        # New query
        new_query = "Which CSE colleges can I get in Viluppuram with 155 MBC?"
        resp, _ = process_message(new_query, state, chat_history)

        self.assertEqual(state["district"], "Viluppuram")
        self.assertEqual(state["branch"], "CSE")
        self.assertEqual(state["cutoff"], 155.0)
        self.assertEqual(state["category"], "MBC")

        # Neither Ranipet nor Petrochemical remains in state
        self.assertNotEqual(state["district"], "Ranipet")
        self.assertNotEqual(state["branch"], "PETROCHEM")


if __name__ == "__main__":
    unittest.main()
