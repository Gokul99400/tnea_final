import unittest

from core import chatbot
from core.conversation_router import route_conversation
from core.entity_extractor import extract_entities


class ChemicalEngineeringAndLocationRegressionTests(unittest.TestCase):
    def test_01_exact_chemical_engineering_recognition(self):
        self.assertEqual(chatbot.extract_branch("Chemical Engineering"), "CHEMICAL")
        self.assertEqual(chatbot.extract_branches("Chemical Engineering"), ["CHEMICAL"])
        self.assertIsNone(chatbot.extract_unsupported_branch_request("List colleges for Chemical Engineering"))
        ee = extract_entities("List out colleges for Chemical Engineering in Chennai").entities
        self.assertEqual(ee["branches"].value, ["CHEMICAL"])
        self.assertEqual(ee["district"].value, "Chennai")

    def test_02_chemical_engineering_aliases_and_department_suffixes(self):
        aliases = [
            "Chemical Engineering",
            "Chemical Engineer",
            "Chemical Engineering Department",
            "Chemical Engineering Dept",
            "Chemical Engg",
            "Chemical Eng.",
            "Chemical",
            "chemical engg department",
            "List out colleges for Chemical Engineering department in Chennai.",
            "List out colleges for Chemical Engineering dept in Chennai.",
        ]
        for text in aliases:
            with self.subTest(text=text):
                self.assertEqual(chatbot.extract_branch(text), "CHEMICAL")
                self.assertEqual(chatbot.extract_branches(text), ["CHEMICAL"])
                self.assertIsNone(chatbot.extract_unsupported_branch_request(text))
                ee = extract_entities(text).entities
                self.assertIn("CHEMICAL", ee["branches"].value)

        routed = route_conversation("Chemical Engineering Dept")
        self.assertEqual(routed.intent, "BRANCH_SELECTION")

    def test_03_chemical_engineering_spelling_errors(self):
        typos = [
            "chemcical enginerring",
            "chemical enginerring",
            "chemcical enginerring colleges in chennai",
            "chemical enginerring colleges in chennai",
            "chemcial engg",
            "chemcal engineering",
        ]
        for text in typos:
            with self.subTest(text=text):
                self.assertEqual(chatbot.extract_branch(text), "CHEMICAL")
                self.assertEqual(chatbot.extract_branches(text), ["CHEMICAL"])
                self.assertIsNone(chatbot.extract_unsupported_branch_request(text))
                ee = extract_entities(text).entities
                self.assertIn("CHEMICAL", ee["branches"].value)

    def test_04_chennai_exact_matching_and_no_district_confusion(self):
        for text in ("Chennai", "chennai district", "colleges in Chennai"):
            with self.subTest(text=text):
                self.assertEqual(chatbot.extract_districts(text), ["Chennai"])
                self.assertEqual(chatbot.extract_district(text), "Chennai")
                self.assertIsNone(chatbot.extract_unsupported_district_request(text))

        self.assertEqual(chatbot.normalize_district("Chennai"), "Chennai")
        self.assertEqual(chatbot.normalize_district("chennai district"), "Chennai")
        self.assertTrue(chatbot.district_matches("Chennai", "Chennai"))
        self.assertFalse(chatbot.district_matches("Tiruvallur", "Chennai"))
        self.assertFalse(chatbot.district_matches("Chengalpattu", "Chennai"))

    def test_05_chennai_typo_handling(self):
        for text in ("Chenamial", "Chenna", "Chenai", "colleges in Chenamial", "colleges in Chenai"):
            with self.subTest(text=text):
                self.assertEqual(chatbot.extract_districts(text), ["Chennai"])
                self.assertEqual(chatbot.extract_district(text), "Chennai")
                self.assertIsNone(chatbot.extract_unsupported_district_request(text))
                ee = extract_entities(text).entities
                self.assertEqual(ee["district"].value, "Chennai")

        self.assertEqual(chatbot.normalize_district("Chenamial"), "Chennai")
        self.assertEqual(chatbot.normalize_district("Chenna"), "Chennai")
        self.assertEqual(chatbot.normalize_district("Chenai"), "Chennai")

    def test_06_07_08_09_full_conversation_state_preservation_and_empty_diagnosis(self):
        state = chatbot.new_state()
        history = []

        # Turn 1: PCM marks (Physics and Chemistry intentionally out of order)
        r1, history = chatbot.process_message(
            "My maths is 71, chemistry is 69, physics is 88.",
            state,
            history,
        )
        self.assertEqual(state["maths"], 71.0)
        self.assertEqual(state["physics"], 88.0)
        self.assertEqual(state["chemistry"], 69.0)
        self.assertEqual(state["cutoff"], 149.5)
        self.assertFalse(state.get("branches"))
        self.assertIn("149.5", r1)

        # Turn 2: Request Chemical Engineering department in Chennai
        r2, history = chatbot.process_message(
            "List out colleges for Chemical Engineering department in Chennai.",
            state,
            history,
        )
        self.assertEqual(state["cutoff"], 149.5)
        self.assertEqual(state["branch"], "CHEMICAL")
        self.assertEqual(state["branches"], ["CHEMICAL"])
        self.assertEqual(state["district"], "Chennai")
        self.assertEqual(state["districts"], ["Chennai"])
        self.assertNotIn("not available in the TNEA dataset", r2)
        self.assertIn("Chemical Engineering", r2)
        self.assertIn("community", r2.lower())

        # Turn 3: District confirmation / typo ("Chenamial" or "Chennai") must NOT clear branch or cutoff
        r3, history = chatbot.process_message("Chenamial", state, history)
        self.assertEqual(state["cutoff"], 149.5)
        self.assertEqual(state["branch"], "CHEMICAL")
        self.assertEqual(state["branches"], ["CHEMICAL"])
        self.assertEqual(state["district"], "Chennai")
        self.assertEqual(state["districts"], ["Chennai"])
        self.assertIn("Chemical Engineering", r3)

        # Turn 4: Community BC -> applies all 4 filters honestly
        r4, history = chatbot.process_message("BC", state, history)
        self.assertEqual(state["cutoff"], 149.5)
        self.assertEqual(state["category"], "BC")
        self.assertEqual(state["branch"], "CHEMICAL")
        self.assertEqual(state["district"], "Chennai")
        self.assertIn("No Exact Matches Found", r4)
        self.assertIn("Chemical Engineering", r4)
        self.assertIn("Chennai", r4)
        self.assertIn("174", r4)
        self.assertIn("191", r4)
        self.assertNotIn("not available in the TNEA dataset", r4)

        # Turn 5: Broaden district ("any district") -> returns real eligible BC Chemical Engineering colleges
        r5, history = chatbot.process_message("any district", state, history)
        self.assertEqual(state["cutoff"], 149.5)
        self.assertEqual(state["category"], "BC")
        self.assertEqual(state["branch"], "CHEMICAL")
        self.assertIsNone(state["district"])
        self.assertIn("Chemical Engineering", r5)
        self.assertTrue(state["last_recommendations"])
        codes = [row["code"] for row in state["last_recommendations"]]
        self.assertEqual(len(codes), len(set(codes)))
        for row in state["last_recommendations"]:
            self.assertIn("Chemical Engineering", row["dataset_branch"])
            self.assertEqual(row["community"], "BC")
            self.assertLessEqual(row["historical_cutoff"], 149.5)

    def test_10_dataset_identifier_mapping_is_exact(self):
        raw_branches = {
            r.get("branch")
            for r in chatbot.ALL_RECORDS
            if chatbot.branch_matches(r.get("branch"), "CHEMICAL")
        }
        self.assertEqual(raw_branches, {"Chemical Engineering", "Chemical Engineering (Ss)"})
        self.assertIn("Chennai", chatbot.branch_districts("CHEMICAL"))

    def test_11_actual_filtering_and_deduplication(self):
        state = chatbot.new_state()
        state.update({"cutoff": 149.5, "category": "BC", "branch": "CHEMICAL", "branches": ["CHEMICAL"]})
        recs = chatbot.filter_and_rank(state, limit=50)
        self.assertTrue(recs)
        self.assertTrue(all(r["historical_cutoff"] <= 149.5 for r in recs))
        self.assertTrue(all(r["community"] == "BC" for r in recs))
        self.assertTrue(all("Chemical Engineering" in r["dataset_branch"] for r in recs))
        seen = set()
        for r in recs:
            key = (r["code"], r["dataset_branch"].casefold(), r["community"], r["year"], r["historical_cutoff"])
            self.assertNotIn(key, seen)
            seen.add(key)

    def test_12_empty_result_diagnosis_when_district_has_no_branch(self):
        state = chatbot.new_state()
        state.update({"cutoff": 180.0, "category": "BC", "branch": "CHEMICAL", "branches": ["CHEMICAL"]})
        # Ariyalur has no Chemical Engineering in the dataset
        resp, _ = chatbot.process_message("Ariyalur", state, [])
        self.assertIn("Chemical Engineering", resp)
        self.assertIn("recognized", resp.lower())
        self.assertIn("broaden the district search", resp.lower())

    def test_13_unsupported_branch_handling(self):
        state = chatbot.new_state()
        state.update({"cutoff": 180.0, "category": "BC", "branch": "CHEMICAL", "branches": ["CHEMICAL"]})
        resp, _ = chatbot.process_message("Show Nuclear Engineering colleges.", state, [])
        self.assertIsNone(state["branch"])
        self.assertIn("Nuclear Engineering", resp)
        self.assertIn("not available in the TNEA dataset", resp)

    def test_14_ambiguous_branch_handling(self):
        for query, expected_a, expected_b in (
            ("Show AI colleges.", "AI_DS", "CSE_AIML"),
            ("Show petro colleges.", "PETROLEUM", "PETROCHEMICAL"),
            ("Show Data Science colleges.", "AI_DS", "CSE_DS"),
        ):
            with self.subTest(query=query):
                state = chatbot.new_state()
                resp, _ = chatbot.process_message(query, state, [])
                self.assertIsNone(state["branch"])
                self.assertIn(expected_a, resp)
                self.assertIn(expected_b, resp)

    def test_15_cutoff_calculation_validation_and_missing_marks(self):
        self.assertEqual(chatbot.calculate_tnea_cutoff(71, 88, 69), 149.5)
        with self.assertRaises(ValueError):
            chatbot.calculate_tnea_cutoff(101, 88, 69)
        with self.assertRaises(ValueError):
            chatbot.calculate_tnea_cutoff(71, -1, 69)
        with self.assertRaises(ValueError):
            chatbot.calculate_tnea_cutoff(71, 88, 120)

        # Missing marks asked individually before cutoff computation
        state = chatbot.new_state()
        r1, h = chatbot.process_message("My maths is 71", state, [])
        self.assertIsNone(state["cutoff"])
        self.assertIn("Physics", r1)

        r2, h = chatbot.process_message("88", state, h)
        self.assertIsNone(state["cutoff"])
        self.assertIn("Chemistry", r2)

        r3, h = chatbot.process_message("69", state, h)
        self.assertEqual(state["maths"], 71.0)
        self.assertEqual(state["physics"], 88.0)
        self.assertEqual(state["chemistry"], 69.0)
        self.assertEqual(state["cutoff"], 149.5)
        self.assertIn("149.5", r3)

        # Invalid mark > 100 in prompt rejected
        st_bad = chatbot.new_state()
        r_bad, _ = chatbot.process_message("My maths is 105, physics is 88, chemistry is 69.", st_bad, [])
        self.assertIsNone(st_bad["cutoff"])
        self.assertIn("Invalid Marks", r_bad)


if __name__ == "__main__":
    unittest.main()
