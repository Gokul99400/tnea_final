"""
test_query_engine.py — Comprehensive Test Suite for TNEA Saarthi Query Engine
"""

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chatbot
from chatbot import (
    new_state,
    new_user_profile,
    new_current_query,
    process_message,
    extract_district,
    extract_districts,
    extract_branch,
    extract_branches,
    extract_target_college_query,
    calculate_tnea_cutoff,
    DISTRICTS,
    ALL_RECORDS,
)


class TestQueryEngine(unittest.TestCase):

    def setUp(self):
        self.state = new_state()
        self.profile = new_user_profile()

    # -------------------------------------------------------------
    # 1. 38 DISTRICTS RECOGNITION
    # -------------------------------------------------------------
    def test_38_districts_recognized(self):
        """Verify all 38 districts in Tamil Nadu are recognized and normalized."""
        expected_38_districts = {
            "Ariyalur", "Chengalpattu", "Chennai", "Coimbatore", "Cuddalore",
            "Dharmapuri", "Dindigul", "Erode", "Kallakurichi", "Kancheepuram",
            "Kanniyakumari", "Karur", "Krishnagiri", "Madurai", "Mayiladuthurai",
            "Nagapattinam", "Namakkal", "Perambalur", "Pudukkottai", "Ramanathapuram",
            "Ranipet", "Salem", "Sivagangai", "Tenkasi", "Thanjavur", "The Nilgiris",
            "Theni", "Thoothukudi", "Tiruchirappalli", "Tirunelveli", "Tirupathur",
            "Tiruppur", "Tiruvallur", "Tiruvannamalai", "Tiruvarur", "Vellore",
            "Viluppuram", "Virudhunagar",
        }
        recognized = set(DISTRICTS)
        for dist in expected_38_districts:
            self.assertIn(dist, recognized, f"District {dist} not found in DISTRICTS list.")
            extracted = extract_district(f"List engineering colleges in {dist}.")
            self.assertEqual(extracted, dist, f"Failed to extract district {dist}")

    # -------------------------------------------------------------
    # 2. 10 CRITICAL REGRESSION TESTS (Section 28)
    # -------------------------------------------------------------
    def test_regression_1_district_only(self):
        """Test 1: List engineering colleges in Viluppuram."""
        resp, _ = process_message("List engineering colleges in Viluppuram.", self.state, [])
        dbg = self.state.get("_debug_info", {})
        self.assertEqual(self.state["district"], "Viluppuram")
        self.assertIsNone(self.state.get("branch"))
        self.assertNotIn("check the college name", resp.lower())

    def test_regression_2_district_branch(self):
        """Test 2: Show CSE colleges in Viluppuram."""
        resp, _ = process_message("Show CSE colleges in Viluppuram.", self.state, [])
        dbg = self.state.get("_debug_info", {})
        self.assertEqual(self.state["district"], "Viluppuram")
        self.assertEqual(self.state["branch"], "CSE")

    def test_regression_3_district_branch_eligibility(self):
        """Test 3: Which CSE colleges can I get in Viluppuram with 155 MBC?"""
        resp, _ = process_message("Which CSE colleges can I get in Viluppuram with 155 MBC?", self.state, [])
        dbg = self.state.get("_debug_info", {})
        self.assertEqual(self.state["district"], "Viluppuram")
        self.assertEqual(self.state["branch"], "CSE")
        self.assertEqual(self.state["cutoff"], 155.0)
        self.assertEqual(self.state["category"], "MBC")
        self.assertIsNone(self.state.get("selected_college"))

    def test_regression_4_college_eligibility(self):
        """Test 4: Can I get RIT with 120?"""
        resp, _ = process_message("Can I get RIT with 120?", self.state, [])
        dbg = self.state.get("_debug_info", {})
        self.assertEqual(self.state.get("selected_college"), "1432")

    def test_regression_5_college_branches_only(self):
        """Test 5: Show all branches in RIT."""
        resp, _ = process_message("Show all branches in RIT.", self.state, [])
        self.assertIn("1432", resp)
        self.assertIn("Rajalakshmi", resp)

    def test_regression_6_no_state_leakage(self):
        """Test 6: Show Petrochemical colleges in Ranipet. Then: Now show CSE colleges in Viluppuram."""
        history = []
        _, history = process_message("Show Petrochemical colleges in Ranipet.", self.state, history)
        self.assertEqual(self.state["district"], "Ranipet")
        self.assertEqual(self.state["branch"], "PETROCHEM")

        _, history = process_message("Now show CSE colleges in Viluppuram.", self.state, history)
        self.assertEqual(self.state["district"], "Viluppuram")
        self.assertEqual(self.state["branch"], "CSE")

    def test_regression_7_multiple_branches(self):
        """Test 7: Show CSE and ECE colleges in Viluppuram."""
        resp, _ = process_message("Show CSE and ECE colleges in Viluppuram.", self.state, [])
        branches = extract_branches("Show CSE and ECE colleges in Viluppuram.")
        self.assertEqual(branches, ["CSE", "ECE"])

    def test_regression_8_all_branches_eligibility(self):
        """Test 8: Which colleges can I get in Viluppuram with 155 MBC?"""
        resp, _ = process_message("Which colleges can I get in Viluppuram with 155 MBC?", self.state, [])
        self.assertEqual(self.state["district"], "Viluppuram")
        self.assertIsNone(self.state.get("branch"))
        self.assertEqual(self.state["cutoff"], 155.0)

    def test_regression_9_cutoff_formula(self):
        """Test 9: What is my TNEA cutoff if Maths is 57, Physics is 69 and Chemistry is 70?"""
        cutoff = calculate_tnea_cutoff(57, 69, 70)
        self.assertEqual(cutoff, 126.5)

    def test_regression_10_general_tnea_question(self):
        """Test 10: What is TNEA?"""
        resp, _ = process_message("What is TNEA?", self.state, [])
        self.assertTrue(len(resp) > 20)

    # -------------------------------------------------------------
    # 3. MULTI-DISTRICT TEST (Section 15)
    # -------------------------------------------------------------
    def test_multi_district_extraction(self):
        dists = extract_districts("Show engineering colleges in Viluppuram and Kallakurichi.")
        self.assertEqual(dists, ["Viluppuram", "Kallakurichi"])

    # -------------------------------------------------------------
    # 4. BRANCH ABBREVIATIONS TEST (Section 5)
    # -------------------------------------------------------------
    def test_branch_abbreviations(self):
        test_cases = [
            ("CSE", "CSE"),
            ("ECE", "ECE"),
            ("EEE", "EEE"),
            ("IT", "IT"),
            ("MECH", "MECH"),
            ("Mechanical", "MECH"),
            ("Civil", "CIVIL"),
            ("AI&DS", "AI & DS"),
            ("AIDS", "AI & DS"),
            ("AIML", "AI & ML"),
            ("Agriculture", "AGRI"),
            ("Industrial Engineering", "INDENG"),
            ("Petrochemical", "PETROCHEM"),
        ]
        for user_inp, expected in test_cases:
            b = extract_branch(user_inp)
            self.assertEqual(b, expected, f"Failed for input: {user_inp}")


if __name__ == "__main__":
    unittest.main()
