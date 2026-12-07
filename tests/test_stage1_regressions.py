"""Stage 1 comprehensive regression tests covering branches, districts, state,
unsupported info queries, duplicates, API reliability, and conversations A-J.
"""

import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import chatbot
from core.chatbot import (
    ALL_RECORDS,
    branch_matches,
    check_college_eligibility,
    detect_intent,
    district_matches,
    extract_branches,
    extract_districts,
    filter_and_rank,
    find_by_code,
    format_college_detail,
    new_state,
    parse_records,
    process_message,
)


class Stage1BranchAndDistrictTests(unittest.TestCase):
    def test_ece_does_not_match_eee_or_medical_electronics(self):
        self.assertFalse(branch_matches("Electrical And Electronics Engineering", "ECE"))
        self.assertFalse(branch_matches("Electrical And Electronics Engineering (Ss)", "ECE"))
        self.assertFalse(branch_matches("Medical Electronics Engineering", "ECE"))
        self.assertTrue(branch_matches("Electronics And Communication Engineering", "ECE"))
        self.assertFalse(branch_matches("Electronics Engineering (Vlsi Design And Technology)", "ECE"))
        self.assertTrue(branch_matches("Electronics Engineering (Vlsi Design And Technology)", "VLSI"))
        self.assertFalse(branch_matches("Bio Technology And Bio Chemical Engineering", "CHEMICAL"))

    def test_branch_switching_examples(self):
        # 1. ECE -> EEE
        st = new_state()
        st.update({"cutoff": 180.0, "category": "BC"})
        r1, h = process_message("Show ECE colleges.", st, [])
        self.assertEqual(st["branch"], "ECE")
        r2, h = process_message("Show EEE colleges.", st, h)
        self.assertEqual(st["branch"], "EEE")
        self.assertIn("Electrical And Electronics", r2)
        self.assertNotIn("Electronics And Communication", r2)

        # 2. ECE -> Medical Electronics
        r3, h = process_message("Show Medical Electronics colleges.", st, h)
        self.assertEqual(st["branch"], "MED_ELECTRONICS")
        self.assertNotIn("Electronics And Communication", r3)

        # 3. ECE -> Petroleum Engineering
        st2 = new_state()
        st2.update({"cutoff": 190.0, "category": "OC"})
        _, h2 = process_message("Show ECE colleges.", st2, [])
        r4, h2 = process_message("Show Petroleum Engineering colleges.", st2, h2)
        self.assertEqual(st2["branch"], "PETROLEUM")
        self.assertIn("Petroleum Engineering", r4)
        self.assertNotIn("Petro Chemical", r4)

        # 4. Petroleum -> Petrochemical
        r5, _ = process_message("Show Petrochemical Engineering colleges.", st2, h2)
        self.assertEqual(st2["branch"], "PETROCHEMICAL")
        self.assertIn("Petro Chemical Technology", r5)
        self.assertNotIn("Petroleum Engineering", r5)

        # 5. CSE -> ECE
        st3 = new_state()
        st3.update({"cutoff": 185.0, "category": "BC", "district": "Chennai"})
        _, h3 = process_message("Show CSE colleges.", st3, [])
        r6, _ = process_message("Show ECE colleges.", st3, h3)
        self.assertEqual(st3["branch"], "ECE")
        self.assertIn("Electronics And Communication", r6)

    def test_unsupported_and_newly_mapped_and_misspelled_branches(self):
        # 6. ECE -> B.Arch (unsupported)
        st = new_state()
        st.update({"cutoff": 180.0, "category": "BC", "district": "Chennai"})
        _, h = process_message("Show ECE colleges.", st, [])
        r_barch, _ = process_message("Show B.Arch colleges.", st, h)
        self.assertIsNone(st["branch"])
        self.assertIn("not available in the TNEA dataset", r_barch)
        self.assertNotIn("Electronics And Communication", r_barch)

        # 7. ECE -> Metallurgical Engineering (now mapped & supported in dataset)
        st2 = new_state()
        _, h2 = process_message("Show ECE colleges.", st2, [])
        r_met, _ = process_message("Show Metallurgical Engineering colleges.", st2, h2)
        self.assertEqual(st2["branch"], "METALLURGY")
        self.assertIn("Metallurgical Engineering", r_met)

        # 8. ECE -> misspelled Petroleum Engineering (suggest & confirm, never reuse ECE)
        st3 = new_state()
        _, h3 = process_message("Show ECE colleges.", st3, [])
        r_pet_typo, _ = process_message("Show Petrolium Engineering colleges.", st3, h3)
        self.assertIsNone(st3["branch"])
        self.assertIn("Petroleum Engineering", r_pet_typo)
        self.assertIn("Did you mean", r_pet_typo)

        # 9. CSE -> misspelled Computer Science
        st4 = new_state()
        _, h4 = process_message("Show CSE colleges.", st4, [])
        r_cse_typo, _ = process_message("160 BC Computr Science Chennai", st4, h4)
        self.assertIsNone(st4["branch"])
        self.assertIn("Did you mean", r_cse_typo)
        self.assertIn("CSE", r_cse_typo)

    def test_ambiguous_branch_asks_for_confirmation(self):
        st = new_state()
        resp, _ = process_message("Show AI colleges.", st, [])
        self.assertIsNone(st["branch"])
        self.assertIn("AI_DS", resp)
        self.assertIn("CSE_AIML", resp)

        st2 = new_state()
        resp2, _ = process_message("Show petro colleges.", st2, [])
        self.assertIsNone(st2["branch"])
        self.assertIn("PETROLEUM", resp2)
        self.assertIn("PETROCHEMICAL", resp2)

    def test_district_matches_rejects_unknown_and_supports_fuzzy_and_unsupported(self):
        self.assertFalse(district_matches("Chennai", "Bangalore"))
        self.assertFalse(district_matches("UnknownCity", "Chennai"))
        self.assertTrue(district_matches("Chennai", "Any"))

        self.assertEqual(extract_districts("160 BC CSE Coimbator"), ["Coimbatore"])

        st = new_state()
        _, h = process_message("Show CSE colleges in Chennai.", st, [])
        resp, _ = process_message("Show colleges in Bangalore.", st, h)
        self.assertIsNone(st["district"])
        self.assertIn("not one of the 38 Tamil Nadu districts", resp)
        self.assertNotIn("Madras", resp)


class Stage1CommunityAndStateTests(unittest.TestCase):
    def test_no_silent_oc_mutation_and_state_only_updates_offline(self):
        with patch.object(chatbot, "ask_openrouter", side_effect=AssertionError("Must stay offline")):
            # My cutoff is 141 -> asks for category, does not mutate to OC
            st = new_state()
            r1, h = process_message("My cutoff is 141.", st, [])
            self.assertEqual(st["cutoff"], 141.0)
            self.assertIsNone(st["category"])
            self.assertIn("community category", r1.lower())

            # Pure numeric cutoff -> asks for category, does not mutate to OC
            st_num = new_state()
            r_num, _ = process_message("160", st_num, [])
            self.assertEqual(st_num["cutoff"], 160.0)
            self.assertIsNone(st_num["category"])
            self.assertIn("community category", r_num.lower())

            # filter_and_rank refuses personalized cutoff comparison without category
            self.assertEqual(filter_and_rank(st_num), [])

            # My community is MBC -> Change it to BC (offline, no OpenRouter)
            st2 = new_state()
            r2, h2 = process_message("My community is MBC.", st2, [])
            self.assertEqual(st2["category"], "MBC")
            self.assertIn("cutoff", r2.lower())
            r3, h2 = process_message("Change it to BC.", st2, h2)
            self.assertEqual(st2["category"], "BC")
            self.assertIn("Backward Class", r3)

            # 160 MBC -> Change my cutoff to 170 (re-runs without district/branch!)
            st3 = new_state()
            r4, h3 = process_message("160 MBC", st3, [])
            self.assertEqual(st3["cutoff"], 160.0)
            self.assertEqual(st3["category"], "MBC")
            self.assertIn("College Recommendations", r4)
            r5, h3 = process_message("Change my cutoff to 170.", st3, h3)
            self.assertEqual(st3["cutoff"], 170.0)
            self.assertEqual(st3["category"], "MBC")
            self.assertIn("**Cutoff:** 170", r5)

            # Show ECE colleges -> community change retains ECE
            st4 = new_state()
            _, h4 = process_message("Show ECE colleges.", st4, [])
            r6, _ = process_message("BC", st4, h4)
            self.assertEqual(st4["branch"], "ECE")
            self.assertEqual(st4["category"], "BC")
            self.assertIn("Backward Class", r6)

    def test_college_eligibility_does_not_assume_oc_when_category_missing(self):
        st = new_state()
        st["cutoff"] = 160.0
        resp, code = check_college_eligibility("Can I get RIT with 160?", st)
        self.assertEqual(code, "1432")
        self.assertIsNone(st["category"])
        self.assertIn("community category", resp.lower())
        self.assertNotIn("Verdict:", resp)


class Stage1UnsupportedInfoAndRoutingTests(unittest.TestCase):
    def test_unsupported_info_queries_blocked_offline(self):
        with patch.object(chatbot, "ask_openrouter", side_effect=AssertionError("Must stay offline")):
            pure_queries = [
                ("What are the tuition fees for SSN College?", "tuition fees"),
                ("Which colleges have hostel facilities?", "hostel"),
                ("Which colleges in Coimbatore have best placements for CSE?", "placement"),
                ("How many seats are available in CEG for 7.5% government school quota?", "seat"),
                ("When is TNEA 2025 counselling starting?", "counselling dates"),
            ]
            for q, keyword in pure_queries:
                with self.subTest(q=q):
                    resp, _ = process_message(q, new_state(), [])
                    self.assertIn("don't have verified data", resp.lower())
                    self.assertIn(keyword, resp.lower())
                    self.assertNotIn("| # | College |", resp)

    def test_combined_supported_search_and_hostel_separates_both(self):
        resp, _ = process_message("Show CSE colleges in Chennai with hostel facilities.", new_state(), [])
        self.assertIn("Unverified Criteria Notice", resp)
        self.assertIn("not** verified or used to filter/rank", resp)
        self.assertIn("Top Colleges — Chennai", resp)

    def test_routing_fixes_more_about_ssn_and_which_is_better_and_why(self):
        self.assertEqual(detect_intent("Tell me more about SSN"), "college_details")
        r_ssn, _ = process_message("Tell me more about SSN", new_state(), [])
        self.assertIn("1315", r_ssn)
        self.assertIn("Sri Sivasubramaniya Nadar", r_ssn)

        self.assertEqual(detect_intent("Which is better PSG or CIT?"), "compare")
        r_cmp, _ = process_message("Which is better PSG or CIT?", new_state(), [])
        self.assertIn("College Comparison", r_cmp)
        self.assertIn("2006", r_cmp)

        st = new_state()
        _, h = process_message("Show CSE colleges in Chennai.", st, [])
        r_why, _ = process_message("why this college?", st, h)
        self.assertIn("Why was", r_why)
        self.assertIn("OC closing cutoff", r_why)


class Stage1DatasetAndApiTests(unittest.TestCase):
    def test_duplicate_records_deduplicated_in_parsing(self):
        self.assertEqual(len(ALL_RECORDS), 14169)
        recs_1504 = find_by_code("1504")
        detail = format_college_detail(recs_1504)
        bio_section = detail.split("**Bio Technology**")[1].split("\n\n")[0]
        self.assertEqual(bio_section.count("Backward Class (BC)"), 1)

        dup_text = (
            "College Code: 9999\nCollege Name and Location: Test College\n"
            "District: Chennai\nBranch: Computer Science\nAdmission Year: 2025\n"
            "Community: OC\nClosing Cutoff Mark: 180\n---\n"
            "College Code: 9999\nCollege Name and Location: Test College\n"
            "District: Chennai\nBranch: Computer Science\nAdmission Year: 2025\n"
            "Community: OC\nClosing Cutoff Mark: 180\n"
        )
        self.assertEqual(len(parse_records(dup_text)), 1)

    def test_dedup_preserves_community_year_and_cutoff_variants(self):
        def record(community, year, cutoff):
            return (
                "College Code: 9998\nCollege Name and Location: Variant College\n"
                "District: Chennai\nBranch: Computer Science\n"
                f"Admission Year: {year}\nCommunity: {community}\n"
                f"Closing Cutoff Mark: {cutoff}\n"
            )

        source = "---\n".join([
            record("OC", "2025", 180),
            record("BC", "2025", 180),
            record("OC", "2024", 180),
            record("OC", "2025", 181),
            record("OC", "2025", 180),  # exact duplicate of the first record
        ])
        parsed = parse_records(source)
        self.assertEqual(len(parsed), 4)
        self.assertEqual(
            {(row["community"], row["year"], row["cutoff"]) for row in parsed},
            {("OC", "2025", 180.0), ("BC", "2025", 180.0), ("OC", "2024", 180.0), ("OC", "2025", 181.0)},
        )

    def test_no_results_alternative_labels_are_not_hardcoded_reach(self):
        st = new_state()
        st.update({"cutoff": 141.0, "category": "BC", "district": "Coimbatore", "branch": "ECE", "ownership": "Government"})
        resp, _ = chatbot.build_tiered_response(st)
        self.assertIn("No Exact Matches Found", resp)
        # Eligible TN-wide alternative (cutoff 136 <= 141) must NOT be labeled Reach
        self.assertNotIn("| 136 | Reach |", resp)

    def test_missing_api_key_and_mocked_api_errors(self):
        orig_client = chatbot.client
        try:
            chatbot.client = None
            resp_no_key = chatbot.ask_openrouter("Is CSE better than ECE?", new_state(), "ctx", [])
            self.assertIn("OpenRouter API key is not configured", resp_no_key)

            mock_client = MagicMock()
            # Timeout error
            mock_client.chat.completions.create.side_effect = TimeoutError("Connection timeout")
            chatbot.client = mock_client
            self.assertIn("timed out", chatbot.ask_openrouter("hi", new_state(), "ctx", []).lower())
            self.assertEqual(mock_client.chat.completions.create.call_args.kwargs["timeout"], chatbot.OPENROUTER_TIMEOUT)

            # 429 rate limit
            mock_client.chat.completions.create.side_effect = RuntimeError("429 Too Many Requests")
            self.assertIn("Rate limit", chatbot.ask_openrouter("hi", new_state(), "ctx", []))

            # 401 auth error
            mock_client.chat.completions.create.side_effect = RuntimeError("401 Invalid API key")
            self.assertIn("API key error", chatbot.ask_openrouter("hi", new_state(), "ctx", []))

            # Malformed empty choices / None content
            mock_client.chat.completions.create.side_effect = None
            mock_client.chat.completions.create.return_value = SimpleNamespace(choices=[])
            self.assertIn("empty response", chatbot.ask_openrouter("hi", new_state(), "ctx", []).lower())

            mock_client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=None))]
            )
            self.assertIn("couldn't generate", chatbot.ask_openrouter("hi", new_state(), "ctx", []).lower())
        finally:
            chatbot.client = orig_client


class Stage1MandatoryConversationsTests(unittest.TestCase):
    def test_mandatory_conversations_a_through_j(self):
        with patch.object(chatbot, "ask_openrouter", return_value="[MOCK_EDUCATIONAL_ANSWER]") as mock_llm:
            # A. Cutoff 141 -> Chennai -> MBC -> ECE -> Petroleum
            st_a, h_a = new_state(), []
            r, h_a = process_message("My cutoff is 141.", st_a, h_a)
            self.assertEqual(st_a["cutoff"], 141.0)
            self.assertIsNone(st_a["category"])
            r, h_a = process_message("Chennai", st_a, h_a)
            self.assertEqual(st_a["district"], "Chennai")
            self.assertIsNone(st_a["category"])
            r, h_a = process_message("MBC", st_a, h_a)
            self.assertEqual(st_a["category"], "MBC")
            self.assertIn("College Recommendations", r)
            r, h_a = process_message("Show ECE colleges.", st_a, h_a)
            self.assertEqual(st_a["branch"], "ECE")
            r, h_a = process_message("Show Petroleum Engineering colleges.", st_a, h_a)
            self.assertEqual(st_a["branch"], "PETROLEUM")
            self.assertEqual(st_a["district"], "Chennai")
            self.assertEqual(st_a["cutoff"], 141.0)
            self.assertEqual(st_a["category"], "MBC")

            # B. CSE Chennai -> Change district to Coimbatore
            st_b, h_b = new_state(), []
            _, h_b = process_message("Show CSE colleges in Chennai.", st_b, h_b)
            r_b, _ = process_message("Change my district to Coimbatore.", st_b, h_b)
            self.assertEqual(st_b["district"], "Coimbatore")
            self.assertEqual(st_b["branch"], "CSE")
            self.assertIn("Top Colleges — Coimbatore", r_b)

            # C. MBC -> Change community to BC
            st_c, h_c = new_state(), []
            _, h_c = process_message("My community is MBC.", st_c, h_c)
            r_c, _ = process_message("Change it to BC.", st_c, h_c)
            self.assertEqual(st_c["category"], "BC")
            self.assertIn("Backward Class", r_c)

            # D. ECE -> B.Arch
            st_d, h_d = new_state(), []
            _, h_d = process_message("Show ECE colleges.", st_d, h_d)
            r_d, _ = process_message("Show B.Arch colleges.", st_d, h_d)
            self.assertIsNone(st_d["branch"])
            self.assertIn("not available in the TNEA dataset", r_d)

            # E. CSE Chennai -> Ask about hostel facilities
            st_e, h_e = new_state(), []
            _, h_e = process_message("Show CSE colleges in Chennai.", st_e, h_e)
            r_e, _ = process_message("Do these colleges have hostel facilities?", st_e, h_e)
            self.assertIn("don't have verified data", r_e.lower())
            self.assertNotIn("| # | College |", r_e)

            # F. Coimbatore CSE -> Ask about placement statistics
            st_f, h_f = new_state(), []
            _, h_f = process_message("Show Coimbatore CSE colleges.", st_f, h_f)
            r_f, _ = process_message("Which colleges have the best placement statistics?", st_f, h_f)
            self.assertIn("don't have verified data", r_f.lower())
            self.assertNotIn("| # | College |", r_f)

            # G. Cutoff only -> Community change -> Updated recommendations
            st_g, h_g = new_state(), []
            r_g1, h_g = process_message("My cutoff is 160.", st_g, h_g)
            self.assertIn("community category", r_g1.lower())
            r_g2, h_g = process_message("MBC", st_g, h_g)
            self.assertIn("**Category:** Most Backward Class", r_g2)
            r_g3, _ = process_message("Change it to BC.", st_g, h_g)
            self.assertIn("**Category:** Backward Class", r_g3)

            # H. ECE -> Is CSE better than ECE?
            st_h, h_h = new_state(), []
            _, h_h = process_message("Show ECE colleges.", st_h, h_h)
            r_h, _ = process_message("Is CSE better than ECE?", st_h, h_h)
            self.assertEqual(st_h["branch"], "ECE")
            self.assertEqual(r_h, "[MOCK_EDUCATIONAL_ANSWER]")
            mock_llm.assert_called_once()

            # I. CSE and ECE -> Check both branches
            st_i = new_state()
            r_i, _ = process_message("Show CSE and ECE colleges in Chennai.", st_i, [])
            self.assertEqual(st_i["branches"], ["CSE", "ECE"])
            self.assertIn("CSE, ECE", r_i)
            self.assertIn("Electronics And Communication", r_i)

            # J. Chennai and Coimbatore -> Check both districts
            st_j = new_state()
            r_j, _ = process_message("Show CSE colleges in Chennai and Coimbatore.", st_j, [])
            self.assertEqual(st_j["districts"], ["Chennai", "Coimbatore"])
            self.assertIn("Chennai, Coimbatore", r_j)
            self.assertIn("| Chennai |", r_j)
            self.assertIn("| Coimbatore |", r_j)


if __name__ == "__main__":
    unittest.main()
