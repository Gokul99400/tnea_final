# Saathi TNEA Chatbot — Complete Stage 2 Report

Generated: 2026-12-02. The source dataset `data.txt` and the question dataset `tnea_questions_dataset.csv` were preserved. A byte-identical backup of `data.txt` is in `data_original_backup.txt`.

## 1. Dataset baseline and integrity

An independent parse of `data.txt` found 14,999 raw records, 14,169 exact unique records, 830 exact duplicate rows, and zero conflicting duplicate keys. There are 397 college codes, 397 distinct college name/location strings, 3,135 college/branch combinations, and 107 raw branch strings. Every record is for admission year 2025. The seven observed communities are BC, BCM, MBC, OC, SC, SCA, and ST. No required field is missing; no cutoff is nonnumeric, zero, or outside 0–200. Cutoffs range from 77.5 to 200.

The earlier 14,998/14,168 totals omitted the first data record because its chunk also contained the file header. The parser now retains that record. Exact duplicate removal is confined to the derived `data_cleaned.txt`; the source remains byte-identical to its backup. The cleaned file was checked against source keys including college, branch, community, year, and cutoff.

Detailed outputs: [stage2_baseline_report.md](stage2_baseline_report.md), [data_normalized.csv](data_normalized.csv), [duplicate_records.csv](duplicate_records.csv), [conflicting_duplicates.csv](conflicting_duplicates.csv), [cleaning_log.csv](cleaning_log.csv), [cutoff_data_quality_report.csv](cutoff_data_quality_report.csv), [cutoff_year_summary.csv](cutoff_year_summary.csv), and [cutoff_community_summary.csv](cutoff_community_summary.csv).

`data.txt` contains no source URL or official provenance marker. Its internal consistency has been audited; record-by-record equivalence to an official TNEA download has not been established. There is no 2026 cutoff data in the dataset. Queries asking for an unavailable year return an explicit no-data response rather than silently using 2025.

## 2. Branch mapping and coverage

The chatbot retains dedicated branch identifiers for mapped programmes and variants; `BRANCH_MAP` currently contains **79 identifiers** covering all 107 raw branch strings. The technical mapping audit reports zero unmapped or conflated raw strings. This is a software mapping result, not proof of academic equivalence.

The audit checked 63 requested and related titles: 61 have dataset coverage; Electronics and Telecommunication Engineering is absent from searchable branches, and B.Arch. is outside the ordinary B.E./B.Tech. cutoff dataset. B.Plan. is present. Branch coverage includes college codes, names, districts, source titles, and match notes in [branch_coverage_report.csv](branch_coverage_report.csv); the complete raw-name-to-ID listing is in [college_branch_mapping.csv](college_branch_mapping.csv). The audit summary is [branch_audit_summary.md](branch_audit_summary.md).

Specialization titles that may represent distinct programmes remain separate identifiers, including CSE IoT versus combined IoT/Cyber/Blockchain; CSE AI/ML versus standalone AI/ML; Biotechnology versus Industrial Biotechnology and Biochemical Engineering; Chemical versus Electrochemical Engineering; Industrial Engineering versus Industrial Engineering and Management; Civil versus Structural; Petroleum Engineering versus Petroleum Engineering and Technology; Robotics/Automation versus Robotics/AI; and Mechanical variants (Tamil Medium, Sandwich, Automobile, Manufacturing). Their academic equivalence is **NEEDS VERIFICATION** unless supported by authoritative evidence. Original raw branch strings and variants remain available in outputs and recommendation rows. Review [branch_semantic_review.md](branch_semantic_review.md).

## 3. Recommendation filter validation

The audit exercised the actual `filter_and_rank()` path for all 63 audited titles across all seven community values and compared college code, raw branch, community, year, and cutoff with the source-derived expected set. It generated [branch_recommendation_verification.csv](branch_recommendation_verification.csv) and [branch_recommendation_rows.csv](branch_recommendation_rows.csv). The 61 in-scope, present titles passed; the two absent/out-of-scope titles are recorded as non-passing because there are no eligible source records. No recommendation fallback substitutes a related specialization for an unsupported or empty branch request.

## 4. College master and verification limits

[college_master.csv](college_master.csv) contains one row per college code, dataset name/location, district, available branches, year, and any locally recorded enrichment. [college_verification_report.csv](college_verification_report.csv) marks every college **DATASET ONLY**: this run did not independently verify all 397 institutions against their official sites. Ownership/autonomous recommendations require locally recorded verification status and source URLs; the engine no longer infers these values from a college name. Unverified status is treated as unavailable, not as a negative claim.

Official scope references: [Anna University SAP academic programmes](https://www.annauniv.edu/sap/academics.html) lists B.Arch. and B.Plan. as separate programmes; the [2025 SAP B.Plan. allotment](https://www.annauniv.edu/pdf/UG_Admission_2025_SAP_BPlan_Round1.pdf) documents a separate counselling allotment; the [2026 TNEA B.Arch. brochure](https://static.tneaonline.org/docs/BArch_Information_Brochure_2026.pdf) describes the separate architecture admission path. The [TNEA cutoff portal](https://cutoff.tneaonline.org/) advertises historical cutoff years 2021–2025, but the local `data.txt` lacks provenance tying its records to that portal.

## 5. Regression mismatch decisions

- Question 343 (“Aerospace Engineering colleges in Chennai?”) remains mapped to Aerospace Engineering; the historical Aeronautical label was incorrect for the query.
- Question 959 (“Is Data Science better than CSE in 2025?”) remains a general academic comparison, not a college lookup for CSE (Data Science) or AI & Data Science.
- IoT/Cyber/Blockchain combined titles now resolve to their dedicated combined identifier. Regression tests cover these and distinct specialization variants.

## 6. Tests and harness

`python -m unittest discover -q` ran 124 tests after correcting the stale 14,168 assertion. The full suite did **not** pass: three Streamlit/AppTest cases failed and two tests errored because `pymupdf` is absent from the active `.venv`, despite being listed in `requirements.txt`. The focused branch and dataset suites passed (31 tests). The full suite needs the declared dependency installed before the app and PDF paths can be verified.

The 1,200-query harness completed and saved [stage2_harness_results.csv](stage2_harness_results.csv): 1,152 passed (96.0%), 48 failed with zero results. All 48 are ownership/autonomous dependent queries: 6 ownership, 6 autonomous, and 36 advanced multi-condition questions. These failures follow the deliberate verified-metadata safeguard: the local college enrichment is not independently validated, so the engine does not guess. They are unresolved data coverage, not branch extraction mismatches. Core branch, branch+district, branch comparison, cutoff, cutoff+branch, cutoff+branch+district, and district harness categories each scored 100%.

## 7. Implementation and remaining work

The loader prefers the cleaned derivative, retains raw record counts, and deduplicates without merging different communities, admission years, or cutoff values. Search supports explicit year filtering and avoids category fallback to OC. The branch audit is reproducible with `branch_audit.py`; the data audit is reproducible with `stage2_data_audit.py`.

Remaining limitations are explicit: independently verify college enrichment and official cutoff provenance; add later-year cutoff records when available; install the declared PDF dependency and rerun the full suite; and resolve the 48 harness misses by supplying verified ownership/autonomous metadata or preserving an unavailable response. No unsupported college status or official source URL was invented.
