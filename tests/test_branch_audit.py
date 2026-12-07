"""Automated tests for TNEA College & Engineering Branch Coverage Audit."""

import csv
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data_pipeline import branch_audit
from core import chatbot


class BranchAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.audit_result = branch_audit.run_audit(write_files=False)
        cls.by_branch = {
            row["Standardized Branch"]: row for row in cls.audit_result["coverage_rows"]
        }

    def test_exact_branch_matching_counts(self):
        self.assertEqual(self.by_branch["Computer Science and Engineering (CSE)"]["Status"], "PRESENT")
        self.assertEqual(self.by_branch["Computer Science and Engineering (CSE)"]["Unique College Count"], 383)
        self.assertEqual(self.by_branch["Information Technology (IT)"]["Status"], "PRESENT")
        self.assertEqual(self.by_branch["Information Technology (IT)"]["Unique College Count"], 277)
        self.assertEqual(self.by_branch["Electronics and Communication Engineering (ECE)"]["Unique College Count"], 371)

    def test_abbreviation_matching_in_chatbot_and_audit(self):
        self.assertEqual(chatbot.extract_branch("CSE"), "CSE")
        self.assertEqual(chatbot.extract_branch("IT"), "IT")
        self.assertEqual(chatbot.extract_branch("ECE"), "ECE")
        self.assertEqual(chatbot.extract_branch("EEE"), "EEE")
        self.assertEqual(chatbot.extract_branch("AI & DS"), "AI_DS")
        self.assertEqual(chatbot.extract_branch("AIML"), "CSE_AIML")
        self.assertEqual(chatbot.extract_branch("CSBS"), "CSBS")
        self.assertEqual(chatbot.extract_branch("CCE"), "CCE")
        self.assertEqual(chatbot.extract_branch("VLSI"), "VLSI")
        self.assertEqual(chatbot.extract_branch("ICE"), "ICE")

    def test_alternative_branch_name_matching(self):
        self.assertEqual(self.by_branch["Medical Electronics"]["Status"], "PRESENT - ALTERNATE NAME")
        self.assertEqual(self.by_branch["Medical Electronics"]["Unique College Count"], 6)
        self.assertEqual(self.by_branch["Geo-Informatics"]["Status"], "PRESENT - ALTERNATE NAME")
        self.assertEqual(self.by_branch["Geo-Informatics"]["Unique College Count"], 3)
        self.assertEqual(self.by_branch["Petrochemical Technology"]["Status"], "PRESENT - ALTERNATE NAME")
        self.assertEqual(self.by_branch["Petrochemical Technology"]["Unique College Count"], 6)
        self.assertEqual(self.by_branch["Printing and Packaging Technology"]["Status"], "PRESENT - ALTERNATE NAME")
        self.assertEqual(self.by_branch["Printing and Packaging Technology"]["Unique College Count"], 1)
        self.assertEqual(self.by_branch["Printing and Packaging Technology"]["Matching College Codes"], "1")

    def test_specialization_separation_in_audit(self):
        # Strictly distinct branches in audit coverage table (never merged)
        cse_aiml = self.by_branch["Computer Science and Engineering (Artificial Intelligence and Machine Learning)"]
        cse_ds = self.by_branch["Computer Science and Engineering (Data Science)"]
        aids = self.by_branch["Artificial Intelligence and Data Science (AI & DS)"]
        vlsi = self.by_branch["Electronics Engineering (VLSI Design and Technology)"]
        ece = self.by_branch["Electronics and Communication Engineering (ECE)"]
        med_elec = self.by_branch["Medical Electronics"]
        eie = self.by_branch["Electronics and Instrumentation Engineering (EIE)"]

        self.assertNotEqual(cse_aiml["Unique College Count"], self.by_branch["Computer Science and Engineering (CSE)"]["Unique College Count"])
        self.assertEqual(cse_ds["Unique College Count"], 6)
        self.assertEqual(aids["Unique College Count"], 314)
        self.assertEqual(vlsi["Unique College Count"], 25)
        self.assertEqual(ece["Unique College Count"], 371)
        self.assertEqual(med_elec["Unique College Count"], 6)
        self.assertEqual(eie["Unique College Count"], 17)
        self.assertEqual(self.by_branch["Aerospace Engineering"]["Unique College Count"], 4)
        self.assertEqual(self.by_branch["Aeronautical Engineering"]["Unique College Count"], 35)

    def test_duplicate_detection_and_unique_college_counting(self):
        metrics = self.audit_result["metrics"]
        self.assertEqual(metrics["raw_records"], 14999)
        self.assertEqual(metrics["unique_records"], 14169)
        self.assertEqual(metrics["duplicate_records"], 830)
        self.assertEqual(metrics["unique_college_codes"], 397)
        self.assertEqual(metrics["unique_college_branch_combinations"], 3135)
        self.assertEqual(len(self.audit_result["duplicates"]), 830)

    def test_missing_and_unmapped_or_conflated_branch_detection(self):
        metrics = self.audit_result["metrics"]
        self.assertEqual(metrics["audited_branches_total"], 63)
        self.assertEqual(metrics["audited_branches_found"], 61)
        self.assertEqual(metrics["audited_branches_missing_or_outside_scope"], 2)
        self.assertEqual(metrics["exact_duplicate_records"], 830)
        self.assertEqual(metrics["conflicting_duplicate_records"], 0)
        self.assertEqual(
            self.by_branch["Electronics and Telecommunication Engineering"]["Status"],
            "NOT FOUND",
        )
        self.assertEqual(
            self.by_branch["Electronics and Telecommunication Engineering"]["Unique College Count"],
            0,
        )
        # Technical mapping coverage is complete; Stage 2.2 separately lists title equivalence needing verification.
        self.assertEqual(metrics["strictly_unrecognized_raw_branches"], 0)
        self.assertEqual(metrics["conflated_or_missing_key_raw_branches"], 0)

    def test_district_and_college_code_extraction(self):
        self.assertEqual(chatbot.extract_district("colleges in Villupuram"), "Viluppuram")
        self.assertIsNone(chatbot.extract_district("colleges in Atlantis"))
        self.assertEqual(chatbot.extract_college_code("college code 2347"), "2347")
        self.assertTrue(len(chatbot.find_by_code("1")) > 0)
        self.assertTrue(len(chatbot.find_by_code("3")) > 0)

    def test_barch_outside_scope_and_bplan_present(self):
        barch = self.by_branch["Bachelor of Architecture (B.Arch.)"]
        bplan = self.by_branch["Bachelor of Planning (B.Plan.)"]
        self.assertEqual(barch["Status"], "OUTSIDE SCOPE")
        self.assertEqual(barch["Unique College Count"], 0)
        self.assertIn("NATA", barch["Verification Notes"])

        self.assertEqual(bplan["Status"], "PRESENT")
        self.assertEqual(bplan["Unique College Count"], 1)
        self.assertEqual(bplan["Matching College Codes"], "3")

    def test_generated_audit_files_exist_and_match_counts(self):
        audits_dir = branch_audit.AUDITS_DIR
        expected_csvs = {
            audits_dir / "branch_coverage_report.csv": 63,
            branch_audit.COLLEGE_BRANCH_MAPPING_PATH: 3135,
            audits_dir / "missing_branches.csv": 2,
            audits_dir / "duplicate_records.csv": 830,
            audits_dir / "conflicting_duplicates.csv": 0,
            audits_dir / "unmapped_branches.csv": 0,
        }
        for fpath, expected_rows in expected_csvs.items():
            self.assertTrue(fpath.is_file(), f"Missing generated audit file: {fpath.name}")
            with fpath.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), expected_rows, f"Unexpected row count in {fpath.name}")
        self.assertTrue((branch_audit.BASE_DIR / "docs" / "reports" / "branch_audit_summary.md").is_file())


class Stage21SpecializationSeparationTests(unittest.TestCase):
    """Verify every branch extracts independently AND recommendation engine returns exact colleges."""

    def _matched_codes_and_branches(self, branch_id: str, cutoff: float = 200.0, category: str = "OC", district: str = None):
        st = chatbot.new_state()
        st.update({"cutoff": cutoff, "category": category, "branch": branch_id, "district": district})
        recs = chatbot.filter_and_rank(st, limit=9999)
        return {r["code"] for r in recs}, {r["branch"] for r in recs}

    def test_cse_specialization_separation(self):
        self.assertEqual(chatbot.extract_branch("CSE (AI & ML)"), "CSE_AIML")
        self.assertEqual(chatbot.extract_branch("Computer Science and Engineering (AI and ML)"), "CSE_AIML")
        self.assertEqual(chatbot.extract_branch("Computer Science And Engineering (Ai And Machine Learning)"), "CSE_AIML")
        self.assertEqual(chatbot.extract_branch("CSE (Data Science)"), "CSE_DS")
        self.assertEqual(chatbot.extract_branch("CSE (Cyber Security)"), "CSE_CYBER")
        self.assertEqual(chatbot.extract_branch("Cyber Security"), "CYBER_STANDALONE")
        self.assertEqual(chatbot.extract_branch("CSE (IoT)"), "CSE_IOT")
        self.assertEqual(chatbot.extract_branch("CSE (Internet of Things and Cyber Security Including Block Chain Technology)"), "CSE_IOT_CYBER")
        self.assertEqual(chatbot.extract_branch("Computer Science and Engineering (Internet of Things and Cyber Security Including Block Chain Technology)"), "CSE_IOT_CYBER")
        self.assertEqual(chatbot.extract_branch("Artificial Intelligence And Machine Learning"), "AIML_STANDALONE")
        self.assertIsNone(chatbot.extract_branch("Data Science"))
        self.assertTrue(chatbot._is_branch_comparison_question("Is Data Science better than CSE in 2025?"))

        cse_codes, cse_raw = self._matched_codes_and_branches("CSE")
        aiml_codes, aiml_raw = self._matched_codes_and_branches("CSE_AIML")
        ds_codes, ds_raw = self._matched_codes_and_branches("CSE_DS")
        cyber_codes, cyber_raw = self._matched_codes_and_branches("CSE_CYBER")
        cyber_standalone_codes, cyber_standalone_raw = self._matched_codes_and_branches("CYBER_STANDALONE")
        iot_codes, iot_raw = self._matched_codes_and_branches("CSE_IOT")
        iot_cyber_codes, iot_cyber_raw = self._matched_codes_and_branches("CSE_IOT_CYBER")
        standalone_aiml_codes, standalone_aiml_raw = self._matched_codes_and_branches("AIML_STANDALONE")
        aids_codes, aids_raw = self._matched_codes_and_branches("AI_DS")

        self.assertEqual(cse_raw, {"Computer Science And Engineering", "Computer Science And Engineering (Ss)"})
        self.assertTrue(aiml_raw.isdisjoint(cse_raw))
        self.assertEqual(ds_raw, {"Computer Science And Engineering (Data Science)"})
        self.assertTrue(ds_raw.isdisjoint(aids_raw))
        self.assertEqual(cyber_raw, {"Computer Science And Engineering (Cyber Security)"})
        self.assertEqual(cyber_standalone_raw, {"Cyber Security"})
        self.assertEqual(cyber_standalone_codes, {"1422", "2609", "2611"})
        self.assertEqual(iot_raw, {"Computer Science And Engineering (Internet Of Things)"})
        self.assertEqual(iot_cyber_raw, {"Computer Science And Engineering (Internet Of Things And Cyber Security Including Block Chain Technology)"})
        self.assertEqual(iot_codes, {"1322", "1419", "2611", "2613", "2707", "2715", "2718", "4917", "5904"})
        self.assertEqual(iot_cyber_codes, {"2726"})
        self.assertEqual(standalone_aiml_raw, {"Artificial Intelligence And Machine Learning"})
        self.assertEqual(standalone_aiml_codes, {"1112", "1210", "1211", "1216", "1217", "1317", "1408", "2702", "2708", "2711", "2726", "2727", "3021"})
        self.assertTrue(len(ds_codes) == 6)
        self.assertTrue(len(iot_codes) == 9)
        self.assertTrue(len(aiml_codes) > 100)
        self.assertTrue(len(cyber_codes) > 100)

    def test_ece_vlsi_eie_ice_med_electronics_separation(self):
        self.assertEqual(chatbot.extract_branch("VLSI"), "VLSI")
        self.assertEqual(chatbot.extract_branch("Electronics Engineering (VLSI Design and Technology)"), "VLSI")
        self.assertEqual(chatbot.extract_branch("ICE"), "ICE")
        self.assertEqual(chatbot.extract_branch("Instrumentation and Control Engineering"), "ICE")
        self.assertEqual(chatbot.extract_branch("Medical Electronics"), "MED_ELECTRONICS")

        ece_codes, ece_raw = self._matched_codes_and_branches("ECE")
        vlsi_codes, vlsi_raw = self._matched_codes_and_branches("VLSI")
        eie_codes, eie_raw = self._matched_codes_and_branches("EIE")
        ice_codes, ice_raw = self._matched_codes_and_branches("ICE")
        med_codes, med_raw = self._matched_codes_and_branches("MED_ELECTRONICS")

        self.assertEqual(ece_raw, {"Electronics And Communication Engineering", "Electronics And Communication Engineering (Ss)"})
        self.assertEqual(vlsi_raw, {"Electronics Engineering (Vlsi Design And Technology)", "Electronics Engineering (Vlsi Design And Technology) (Ss)"})
        self.assertEqual(eie_raw, {"Electronics And Instrumentation Engineering"})
        self.assertEqual(ice_raw, {"Instrumentation And Control Engineering", "Instrumentation And Control Engineering (Ss)"})
        self.assertEqual(med_raw, {"Medical Electronics Engineering"})
        self.assertTrue(len(vlsi_codes) == 25)
        self.assertTrue(len(ice_codes) == 6)
        self.assertTrue(len(med_codes) == 6)
        self.assertTrue(len(ece_codes) > 300)
        self.assertTrue(len(eie_codes) >= 15)

    def test_bio_aero_textile_mech_separation(self):
        self.assertEqual(chatbot.extract_branch("Biotechnology"), "BIOTECH")
        self.assertEqual(chatbot.extract_branch("Industrial Bio Technology"), "INDUSTRIAL_BIOTECH")
        self.assertEqual(chatbot.extract_branch("Bio Technology And Bio Chemical Engineering"), "BIOTECH_BIOCHEM")
        self.assertEqual(chatbot.extract_branch("Biomedical Engineering"), "BIOMED")
        self.assertEqual(chatbot.extract_branch("Aerospace Engineering"), "AEROSPACE")
        self.assertEqual(chatbot.extract_branch("Aeronautical Engineering"), "AERONAUTICAL")
        self.assertEqual(chatbot.extract_branch("Fashion Technology"), "FASHION")
        self.assertEqual(chatbot.extract_branch("Handloom and Textile Technology"), "HANDLOOM_TEXTILE")
        self.assertEqual(chatbot.extract_branch("Textile Technology"), "TEXTILE")
        self.assertEqual(chatbot.extract_branch("Automobile Engineering"), "AUTOMOBILE")
        self.assertEqual(chatbot.extract_branch("Mechanical Engineering (Automobile)"), "MECH_AUTOMOBILE")
        self.assertEqual(chatbot.extract_branch("Manufacturing Engineering"), "MANUFACTURING")
        self.assertEqual(chatbot.extract_branch("Mechanical Engineering (Manufacturing)"), "MECH_MANUFACTURING")
        self.assertEqual(chatbot.extract_branch("Mechanical Engineering (Tamil Medium)"), "MECH_TAMIL")
        self.assertEqual(chatbot.extract_branch("Mechanical Engineering (Sandwich)"), "MECH_SANDWICH")
        self.assertEqual(chatbot.extract_branch("Civil Engineering (Tamil Medium)"), "CIVIL_TAMIL")

        biotech_codes, biotech_raw = self._matched_codes_and_branches("BIOTECH")
        industrial_biotech_codes, industrial_biotech_raw = self._matched_codes_and_branches("INDUSTRIAL_BIOTECH")
        biochem_codes, biochem_raw = self._matched_codes_and_branches("BIOTECH_BIOCHEM")
        biomed_codes, biomed_raw = self._matched_codes_and_branches("BIOMED")
        aero_codes, aero_raw = self._matched_codes_and_branches("AERONAUTICAL")
        space_codes, space_raw = self._matched_codes_and_branches("AEROSPACE")
        tex_codes, tex_raw = self._matched_codes_and_branches("TEXTILE")
        fash_codes, fash_raw = self._matched_codes_and_branches("FASHION")
        hand_codes, hand_raw = self._matched_codes_and_branches("HANDLOOM_TEXTILE")
        mech_codes, mech_raw = self._matched_codes_and_branches("MECH")
        auto_codes, auto_raw = self._matched_codes_and_branches("AUTOMOBILE")
        mech_auto_codes, mech_auto_raw = self._matched_codes_and_branches("MECH_AUTOMOBILE")
        mfg_codes, mfg_raw = self._matched_codes_and_branches("MANUFACTURING")
        mech_mfg_codes, mech_mfg_raw = self._matched_codes_and_branches("MECH_MANUFACTURING")

        self.assertTrue(biotech_raw.isdisjoint(biomed_raw))
        self.assertEqual(industrial_biotech_codes, {"2", "2005", "4974"})
        self.assertEqual(industrial_biotech_raw, {"Industrial Bio Technology", "Industrial Bio Technology (Ss)"})
        self.assertEqual(biochem_codes, {"2769"})
        self.assertEqual(biochem_raw, {"Bio Technology And Bio Chemical Engineering"})
        self.assertEqual(space_raw, {"Aerospace Engineering"})
        self.assertEqual(aero_raw, {"Aeronautical Engineering"})
        self.assertEqual(fash_raw, {"Fashion Technology", "Fashion Technology (Ss)"})
        self.assertEqual(hand_raw, {"Handloom And Textile Technology"})
        self.assertEqual(tex_raw, {"Textile Technology", "Textile Technology (Ss)"})
        self.assertNotIn("Mechanical Engineering (Automobile)", auto_raw)
        self.assertNotIn("Mechanical Engineering (Automobile)", mech_raw)
        self.assertEqual(mech_auto_raw, {"Mechanical Engineering (Automobile)"})
        self.assertEqual(mech_auto_codes, {"1219", "3011"})
        self.assertNotIn("Mechanical Engineering (Manufacturing)", mfg_raw)
        self.assertNotIn("Mechanical Engineering (Manufacturing)", mech_raw)
        self.assertEqual(mech_mfg_raw, {"Mechanical Engineering (Manufacturing)"})
        self.assertEqual(mech_mfg_codes, {"5"})
        self.assertTrue(chatbot.branch_matches("Mechanical Engineering (Tamil Medium)", "MECH"))
        self.assertTrue(chatbot.branch_matches("Mechanical Engineering (Sandwich) (Ss)", "MECH"))
        self.assertFalse(chatbot.branch_matches("Mechanical Engineering (Automobile)", "MECH"))
        self.assertFalse(chatbot.branch_matches("Mechanical Engineering (Manufacturing)", "MECH"))
        self.assertEqual(self._matched_codes_and_branches("MECH_TAMIL")[0], {"1", "1013", "1015", "2707", "3011", "3016", "3018", "3019", "3021", "4023", "4024", "5017", "5022"})
        self.assertEqual(self._matched_codes_and_branches("MECH_SANDWICH")[0], {"2006"})
        self.assertEqual(space_codes, {"1306", "1311", "2726", "2768"})
        self.assertEqual(hand_codes, {"2343"})
        self.assertEqual(mfg_codes, {"1", "1321"})
        self.assertTrue(len(biotech_codes) > 30 and len(biomed_codes) > 70)
        self.assertTrue(len(aero_codes) >= 30 and len(tex_codes) >= 8 and len(fash_codes) >= 8 and len(auto_codes) >= 20 and len(mech_codes) > 300)

    def test_dataset_spelling_variations_and_multiple_and_switching(self):
        self.assertEqual(chatbot.extract_branch("Computer Science And Bussiness System"), "CSBS")
        self.assertEqual(chatbot.extract_branch("Civil And Structutural Engineering"), "CIVIL_STRUCTURAL")
        self.assertEqual(chatbot.extract_branch("Agriculture"), "AGRICULTURAL")
        self.assertEqual(chatbot.extract_branch("Agricultural Engineering"), "AGRICULTURAL")

        # Multiple distinct branches extracted & preserved cleanly
        multi = chatbot.extract_branches("Show CSE and CSE (AI & ML) and VLSI colleges")
        self.assertEqual(multi, ["CSE", "CSE_AIML", "VLSI"])

        # End-to-end switching: VLSI -> ECE -> Medical Electronics
        st = chatbot.new_state()
        st.update({"cutoff": 195.0, "category": "OC"})
        r_vlsi, h = chatbot.process_message("Show VLSI colleges in Chennai.", st, [])
        self.assertEqual(st["branch"], "VLSI")
        self.assertIn("Vlsi Design And Technology", r_vlsi)
        self.assertNotIn("Electronics And Communication Engineering |", r_vlsi)

        r_ece, h = chatbot.process_message("Show ECE colleges in Chennai.", st, h)
        self.assertEqual(st["branch"], "ECE")
        self.assertNotIn("Vlsi Design", r_ece)

        r_med, _ = chatbot.process_message("Show Medical Electronics colleges in Any district.", st, h)
        self.assertEqual(st["branch"], "MED_ELECTRONICS")
        self.assertIn("Medical Electronics Engineering", r_med)
        self.assertNotIn("Electronics And Communication Engineering", r_med)

    def test_semantically_distinct_raw_programmes_filter_as_exact_sets(self):
        cases = {
            "CSE_IOT_CYBER": ("Computer Science And Engineering (Internet Of Things And Cyber Security Including Block Chain Technology)", {"2726"}),
            "AIML_STANDALONE": ("Artificial Intelligence And Machine Learning", {"1112", "1210", "1211", "1216", "1217", "1317", "1408", "2702", "2708", "2711", "2726", "2727", "3021"}),
            "INDUSTRIAL_BIOTECH": ({"Industrial Bio Technology", "Industrial Bio Technology (Ss)"}, {"2", "2005", "4974"}),
            "BIOTECH_BIOCHEM": ("Bio Technology And Bio Chemical Engineering", {"2769"}),
            "CHEM_ELECTROCHEM": ("Chemical And Electro Chemical Engineering (Ss)", {"5012"}),
            "INDUSTRIAL_MANAGEMENT": ("Industrial Engineering And Management", {"4949"}),
            "CIVIL_STRUCTURAL": ("Civil And Structutural Engineering", {"5"}),
            "PETROLEUM_TECH": ("Petroleum Engineering And Technology (Ss)", {"2"}),
            "ENV": ("Environmental Engineering", {"2768"}),
            "ENV_SCIENCE_TECH": ("Environmental Science & Technology", {"1322"}),
        }
        for branch_id, (raw_name, expected_codes) in cases.items():
            with self.subTest(branch=branch_id):
                records = [
                    row for row in chatbot.filter_and_rank(
                        {"branch": branch_id, "category": "OC", "cutoff": 200}, limit=9999
                    )
                ]
                self.assertTrue(records)
                self.assertEqual({str(row["code"]) for row in records}, expected_codes)
                self.assertEqual({row["branch"] for row in records}, raw_name if isinstance(raw_name, set) else {raw_name})
                self.assertTrue(all(row.get("district") and row.get("year") == "2025" for row in records))
                self.assertTrue(all(row.get("community") == "OC" and row.get("cutoff") is not None for row in records))

    def test_unsupported_and_zero_result_branches_never_fallback(self):
        # Unsupported TELECOMM (0 rows in dataset) must NOT fall back to ECE
        st = chatbot.new_state()
        st.update({"cutoff": 180.0, "category": "BC", "branch": "ECE"})
        r_tel, _ = chatbot.process_message("Show Electronics and Telecommunication Engineering colleges.", st, [])
        self.assertIsNone(st["branch"])
        self.assertTrue("couldn't find an exact branch match" in r_tel.lower() or "not available" in r_tel.lower())
        self.assertNotIn("Electronics And Communication Engineering |", r_tel)

        # Valid branch with zero results in a rural district does not leak previous branch
        st2 = chatbot.new_state()
        st2.update({"cutoff": 190.0, "category": "OC", "district": "Ariyalur"})
        r_zero, _ = chatbot.process_message("Show Aerospace Engineering colleges in Ariyalur.", st2, [])
        self.assertTrue("Ariyalur" in r_zero and ("couldn't find" in r_zero.lower() or "no " in r_zero.lower() or "coimbatore" in r_zero.lower()))

    def test_admission_year_is_filtered_and_unavailable_year_is_not_substituted(self):
        self.assertEqual(chatbot.extract_admission_year("CSE colleges for TNEA 2025"), "2025")
        self.assertEqual(chatbot.extract_admission_year("2026 cutoff for CSE"), "2026")
        response, _ = chatbot.process_message("2026 cutoff for CSE", chatbot.new_state(), [])
        self.assertIn("does not contain TNEA 2026", response)
        self.assertNotIn("historical TNEA 2025", response)
        self.assertIsNone(chatbot.extract_admission_year("What is TNEA?"))
        state = {"branch": "CSE", "category": "OC", "cutoff": 200, "admission_year": "2025"}
        records = chatbot.filter_and_rank(state, limit=9999)
        self.assertTrue(records)
        self.assertEqual({str(row["year"]) for row in records}, {"2025"})

        profile = chatbot.new_user_profile()
        query = chatbot.new_current_query()
        response, _ = chatbot.process_current_query("Show CSE colleges for TNEA 2026", profile, query, [])
        self.assertIn("does not contain TNEA 2026 closing cutoffs", response)
        self.assertNotIn("| CSE |", response)



if __name__ == "__main__":
    unittest.main()



