import unittest

from core import chatbot
from core import recommendation_engine as engine


class RecommendationEngineTests(unittest.TestCase):
    def setUp(self):
        self.records = chatbot.ALL_RECORDS
        self.community = "BC"

    def profile(self, **overrides):
        profile = {
            "cutoff": 180,
            "cutoff_type": "official_normalized",
            "community": "BC",
            "district_preferences": ["Chennai"],
            "branch_preferences": ["CSE"],
            "ownership": None,
            "autonomous": None,
            "admission_year": "2025",
            "priorities": [],
        }
        profile.update(overrides)
        return profile

    def test_official_profile_bc_chennai_cse(self):
        profile = self.profile()
        candidates = engine.filter_by_admission_year(self.records, "2025")
        candidates = engine.filter_by_district(candidates, ["Chennai"], chatbot.district_matches)
        candidates = engine.filter_by_branch(candidates, ["CSE"], chatbot.branch_matches)
        candidates = engine.filter_by_community(candidates, "BC")
        ranked = engine.rank_colleges(
            candidates, profile, chatbot.COLLEGE_INFO, ["CSE"], ["Chennai"],
            branch_matches=chatbot.branch_matches,
        )
        self.assertTrue(ranked)
        self.assertTrue(all(row["community"] == "BC" for row in ranked))
        self.assertTrue(all(row["district"] == "Chennai" for row in ranked))
        self.assertTrue(all(row["admission_year"] == "2025" for row in ranked))
        self.assertTrue(all(chatbot.branch_matches(row["dataset_branch"], "CSE") for row in ranked))

    def test_mbc_coimbatore_ece(self):
        profile = self.profile(
            community="MBC",
            district_preferences=["Coimbatore"],
            branch_preferences=["ECE"],
        )
        candidates = engine.filter_by_admission_year(self.records, "2025")
        candidates = engine.filter_by_district(candidates, ["Coimbatore"], chatbot.district_matches)
        candidates = engine.filter_by_branch(candidates, ["ECE"], chatbot.branch_matches)
        candidates = engine.filter_by_community(candidates, "MBC")
        ranked = engine.rank_colleges(
            candidates, profile, chatbot.COLLEGE_INFO, ["ECE"], ["Coimbatore"],
            branch_matches=chatbot.branch_matches,
        )
        self.assertTrue(ranked)
        self.assertTrue(all(row["community"] == "MBC" for row in ranked))
        self.assertTrue(all(row["district"] == "Coimbatore" for row in ranked))

    def test_multiple_branch_and_district_preferences_preserved(self):
        profile = self.profile(
            district_preferences=["Chennai", "Coimbatore"],
            branch_preferences=["CSE", "CSE_AIML", "IT"],
        )
        candidates = engine.filter_by_admission_year(self.records, "2025")
        candidates = engine.filter_by_district(candidates, ["Chennai", "Coimbatore"], chatbot.district_matches)
        candidates = engine.filter_by_branch(candidates, ["CSE", "CSE_AIML", "IT"], chatbot.branch_matches)
        candidates = engine.filter_by_community(candidates, "BC")
        ranked = engine.rank_colleges(
            candidates, profile, chatbot.COLLEGE_INFO,
            ["CSE", "CSE_AIML", "IT"], ["Chennai", "Coimbatore"],
            branch_matches=chatbot.branch_matches,
        )
        self.assertTrue(ranked)

    def test_cutoff_difference_and_limitations(self):
        self.assertEqual(engine.calculate_cutoff_difference(180, 175), 5)
        self.assertEqual(engine.calculate_cutoff_difference(170, 175), -5)
        profile = self.profile(cutoff_type="preliminary")
        response = engine.build_recommendation_response(profile, [])
        self.assertIn("No Exact Matches Found", response)

    def test_missing_community_is_not_defaulted_to_oc(self):
        validation = engine.validate_student_profile({"cutoff": 180, "cutoff_type": "official_normalized"})
        self.assertFalse(validation["valid"])
        self.assertIn("Community", " ".join(validation["errors"]))
        profile = {"cutoff": 180, "cutoff_type": "official_normalized", "community": None}
        self.assertIn("No Recommendations", engine.build_recommendation_response(profile, []))

    def test_unknown_metadata_is_not_false(self):
        candidates = [{"code": "1101", "branch": "Computer Science And Engineering", "community": "BC", "year": "2025", "cutoff": 180}]
        result = engine.filter_by_verified_metadata(
            candidates,
            {"1101": {"verification_status": "unverified", "source_urls": [], "ownership": "Government"}},
            ownership="Government",
            autonomous=None,
        )
        self.assertTrue(result["unavailable_ownership"])
        self.assertEqual(result["records"], [])

    def test_unavailable_admission_year_returns_no_records(self):
        candidates = engine.filter_by_admission_year(chatbot.ALL_RECORDS, "2026")
        self.assertEqual(candidates, [])

    def test_unsupported_branch_is_not_substituted(self):
        result = engine.resolve_branch_preferences(
            ["Electronics and Telecommunication Engineering"],
            chatbot.branch_matches,
            chatbot.ALL_RECORDS,
        )
        self.assertFalse(result["valid"])
        self.assertEqual(result["unsupported"], ["Electronics and Telecommunication Engineering"])

    def test_deduplicate_by_college_code_for_selected_records(self):
        duplicates = [
            {"code": "100", "name": "A", "district": "Chennai", "branch": "Computer Science And Engineering", "community": "BC", "year": "2025", "cutoff": 180},
            {"code": "100", "name": "A", "district": "Chennai", "branch": "Computer Science And Engineering", "community": "BC", "year": "2025", "cutoff": 180},
        ]
        ranked = engine.rank_colleges(
            duplicates,
            self.profile(),
            {},
            ["CSE"],
            ["Chennai"],
            branch_matches=chatbot.branch_matches,
        )
        self.assertEqual(len(ranked), 1)

    def test_preliminary_score_never_produces_difference(self):
        profile = self.profile(cutoff_type="preliminary", cutoff=141.5)
        validation = engine.validate_student_profile(profile)
        self.assertIsNone(validation["cutoff"])
        self.assertEqual(validation["cutoff_type"], "preliminary")

    def test_stable_ranking(self):
        profile = self.profile()
        candidates = engine.filter_by_admission_year(chatbot.ALL_RECORDS, "2025")
        candidates = engine.filter_by_district(candidates, ["Chennai"], chatbot.district_matches)
        candidates = engine.filter_by_branch(candidates, ["CSE"], chatbot.branch_matches)
        candidates = engine.filter_by_community(candidates, "BC")
        first = engine.rank_colleges(candidates, profile, chatbot.COLLEGE_INFO, ["CSE"], ["Chennai"], branch_matches=chatbot.branch_matches)
        second = engine.rank_colleges(candidates, profile, chatbot.COLLEGE_INFO, ["CSE"], ["Chennai"], branch_matches=chatbot.branch_matches)
        self.assertEqual([row["code"] for row in first], [row["code"] for row in second])


if __name__ == "__main__":
    unittest.main()
