import unittest

from core.followup_resolver import resolve_follow_up


class FollowUpResolutionTests(unittest.TestCase):
    def test_what_about_preserves_and_changes_district(self):
        state = {"category": "BC", "cutoff": 178, "branches": ["CSE"], "last_recommendations": []}
        result = resolve_follow_up("What about Coimbatore?", state)
        self.assertEqual(result.kind, "district_change")
        self.assertEqual(result.updates["district"], "Coimbatore")

    def test_more_requires_previous_results(self):
        result = resolve_follow_up("Show more", {})
        self.assertEqual(result.kind, "clarification")

    def test_compare_first_two_resolves_indices(self):
        state = {"last_recommendations": [{"code": "1"}, {"code": "2"}]}
        result = resolve_follow_up("Compare the first two", state)
        self.assertEqual(result.kind, "compare_indices")
        self.assertEqual(result.updates["indices"], [1, 2])

    def test_explain_second_requires_previous_list(self):
        result = resolve_follow_up("Explain the second college", {})
        self.assertEqual(result.kind, "clarification")

    def test_branch_correction(self):
        result = resolve_follow_up("Change CSE to AI and ML", {"last_recommendations": []})
        self.assertEqual(result.kind, "branch_change")


if __name__ == "__main__":
    unittest.main()
