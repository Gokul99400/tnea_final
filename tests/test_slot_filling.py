import unittest

from core.slot_filling import missing_slots, next_slot


class SlotFillingTests(unittest.TestCase):
    def test_general_question_has_no_slots(self):
        self.assertEqual(missing_slots("GENERAL_TNEA_QUESTION", {}), [])

    def test_recommendation_prioritizes_cutoff(self):
        missing = missing_slots("COLLEGE_SEARCH", {})
        self.assertEqual(missing, ["cutoff", "community", "branch"])

    def test_already_supplied_slots_are_not_reasked(self):
        state = {
            "cutoff": 178,
            "category": "BC",
            "branches": ["CSE"],
            "district": "Chennai",
        }
        self.assertEqual(missing_slots("COLLEGE_SEARCH", state), [])

    def test_skipped_cutoff_not_reasked_as_missing(self):
        state = {"cutoff_status": "skipped", "category": "BC", "branches": ["CSE"]}
        self.assertEqual(next_slot("COLLEGE_SEARCH", state), None)


if __name__ == "__main__":
    unittest.main()
