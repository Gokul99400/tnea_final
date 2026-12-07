import unittest

from core.entity_extractor import extract_entities


class EntityExtractorTests(unittest.TestCase):
    def test_multi_entity_message(self):
        result = extract_entities("My cutoff is 178, I am BC, want CSE in Chennai")
        entities = result.entities
        self.assertEqual(entities["cutoff"].value, 178)
        self.assertEqual(entities["community"].value, "BC")
        self.assertIn("CSE", entities["branches"].value)
        self.assertEqual(entities["district"].value, "Chennai")

    def test_pcm_marks_and_board(self):
        result = extract_entities("I am CBSE. Maths 67, Physics 78 and Chemistry 71")
        self.assertEqual(result.entities["board"].value, "CBSE")
        self.assertEqual(result.entities["maths"].value, 67)
        self.assertEqual(result.entities["physics"].value, 78)
        self.assertEqual(result.entities["chemistry"].value, 71)

    def test_mbc_dnc_and_autonomous(self):
        result = extract_entities("I am MBC/DNC and only want autonomous colleges")
        self.assertEqual(result.entities["community"].value, "MBC")
        self.assertEqual(result.entities["autonomous"].value, True)

    def test_admission_year(self):
        result = extract_entities("Show 2025 historical cutoff data")
        self.assertEqual(result.entities["admission_year"].value, "2025")

    def test_college_code_not_treated_as_cutoff(self):
        result = extract_entities("College code 2347")
        self.assertIn("college_code", result.entities)
        self.assertNotIn("cutoff", result.entities)


if __name__ == "__main__":
    unittest.main()
