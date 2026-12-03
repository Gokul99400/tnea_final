# TNEA College and Engineering Branch Coverage Audit Summary

**Audit Date:** 2026-12-02
**Mode:** Stage 2.2 Semantic Separation Review (`data.txt` preserved unmodified)

## 1. Dataset Overview & Count Verification

- **Primary Data Source:** `data.txt` (lines formatted as key-value blocks; no `Branch Code` column exists in the raw schema)
- **Total Raw Records (`data.txt`):** `14,999`
- **Total Unique Deduplicated Records:** `14,169`
- **Duplicate Records Detected (`(code, branch, community, year)`):** `830` (`830` exact identical cutoffs, `0` conflicting cutoffs)
- **Total Unique College Codes:** `397`
- **Total Unique College Names:** `397` (`0` codes with multiple spellings)
- **Total Unique Raw Branch Strings (`data.txt`):** `107`
- **Total Unique `(College Code, Raw Branch)` Combinations:** `3,135`
- **Records Missing Branch Code Field:** `14,999` (raw schema omits Branch Code)
- **Records Missing District:** `0` (1 verified district anomaly: College Code `5010` labeled `Kanniyakumari` while address states `Madurai District 625019`)

## 2. 63-Title Coverage Summary

- **Total Audited Branches:** `63`
- **Branches Present (Exact or Alternate Name):** `61`
- **Branches Missing or Outside Scope:** `2`

| Category | Branch | Status | Unique College Count |
|:--|:--|:--|--:|
| Computer Science & IT Streams | Computer Science and Engineering (CSE) | PRESENT | 383 |
| Computer Science & IT Streams | Information Technology (IT) | PRESENT | 277 |
| Computer Science & IT Streams | Artificial Intelligence and Data Science (AI & DS) | PRESENT | 314 |
| Computer Science & IT Streams | Computer Science and Engineering (Artificial Intelligence and Machine Learning) | PRESENT | 125 |
| Computer Science & IT Streams | Artificial Intelligence and Machine Learning (standalone title) | PRESENT | 13 |
| Computer Science & IT Streams | Computer Science and Engineering (Cyber Security) | PRESENT | 125 |
| Computer Science & IT Streams | Cyber Security (standalone title) | PRESENT | 3 |
| Computer Science & IT Streams | Computer Science and Engineering (Internet of Things) | PRESENT | 9 |
| Computer Science & IT Streams | CSE (Internet of Things, Cyber Security and Blockchain) | PRESENT | 1 |
| Computer Science & IT Streams | Computer Science and Engineering (Data Science) | PRESENT | 6 |
| Computer Science & IT Streams | Computer Science and Business Systems (CSBS) | PRESENT | 69 |
| Computer Science & IT Streams | Computer and Communication Engineering (CCE) | PRESENT | 9 |
| Electronics, Electrical & Instrumentation Streams | Electronics and Communication Engineering (ECE) | PRESENT | 371 |
| Electronics, Electrical & Instrumentation Streams | Electrical and Electronics Engineering (EEE) | PRESENT | 307 |
| Electronics, Electrical & Instrumentation Streams | Electronics and Instrumentation Engineering (EIE) | PRESENT | 17 |
| Electronics, Electrical & Instrumentation Streams | Instrumentation and Control Engineering (ICE) | PRESENT | 6 |
| Electronics, Electrical & Instrumentation Streams | Electronics Engineering (VLSI Design and Technology) | PRESENT | 25 |
| Electronics, Electrical & Instrumentation Streams | Electronics and Telecommunication Engineering | NOT FOUND | 0 |
| Electronics, Electrical & Instrumentation Streams | Medical Electronics | PRESENT - ALTERNATE NAME | 6 |
| Mechanical, Automobile & Aerospace Streams | Mechanical Engineering | PRESENT | 331 |
| Mechanical, Automobile & Aerospace Streams | Mechanical Engineering (Tamil Medium) | PRESENT | 13 |
| Mechanical, Automobile & Aerospace Streams | Mechanical Engineering (Sandwich) (Ss) | PRESENT | 1 |
| Mechanical, Automobile & Aerospace Streams | Mechatronics Engineering | PRESENT | 32 |
| Mechanical, Automobile & Aerospace Streams | Robotics and Automation | PRESENT | 27 |
| Mechanical, Automobile & Aerospace Streams | Automobile Engineering | PRESENT | 22 |
| Mechanical, Automobile & Aerospace Streams | Mechanical Engineering (Automobile) | PRESENT | 2 |
| Mechanical, Automobile & Aerospace Streams | Aeronautical Engineering | PRESENT | 35 |
| Mechanical, Automobile & Aerospace Streams | Aerospace Engineering | PRESENT | 4 |
| Mechanical, Automobile & Aerospace Streams | Production Engineering | PRESENT | 3 |
| Mechanical, Automobile & Aerospace Streams | Manufacturing Engineering | PRESENT | 2 |
| Mechanical, Automobile & Aerospace Streams | Mechanical Engineering (Manufacturing) | PRESENT | 1 |
| Mechanical, Automobile & Aerospace Streams | Industrial Engineering | PRESENT | 1 |
| Mechanical, Automobile & Aerospace Streams | Industrial Engineering and Management | PRESENT | 1 |
| Mechanical, Automobile & Aerospace Streams | Marine Engineering | PRESENT | 2 |
| Civil & Architecture Streams | Civil Engineering | PRESENT | 215 |
| Civil & Architecture Streams | Civil Engineering (Tamil Medium) | PRESENT | 11 |
| Civil & Architecture Streams | Environmental Engineering | PRESENT | 1 |
| Civil & Architecture Streams | Environmental Science & Technology | PRESENT | 1 |
| Civil & Architecture Streams | Civil and Structural Engineering (dataset spelling: Structutural) | PRESENT - ALTERNATE NAME | 1 |
| Civil & Architecture Streams | Geo-Informatics | PRESENT - ALTERNATE NAME | 3 |
| Civil & Architecture Streams | Bachelor of Architecture (B.Arch.) | OUTSIDE SCOPE | 0 |
| Civil & Architecture Streams | Bachelor of Planning (B.Plan.) | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Biotechnology | PRESENT | 42 |
| Chemical, Bio & Textile Streams | Industrial Biotechnology | PRESENT | 3 |
| Chemical, Bio & Textile Streams | Biotechnology and Biochemical Engineering | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Biomedical Engineering | PRESENT | 97 |
| Chemical, Bio & Textile Streams | Chemical Engineering | PRESENT | 27 |
| Chemical, Bio & Textile Streams | Chemical and Electrochemical Engineering | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Pharmaceutical Technology | PRESENT | 9 |
| Chemical, Bio & Textile Streams | Food Technology | PRESENT | 18 |
| Chemical, Bio & Textile Streams | Petroleum Engineering | PRESENT | 4 |
| Chemical, Bio & Textile Streams | Petroleum Engineering and Technology | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Petrochemical Technology | PRESENT - ALTERNATE NAME | 6 |
| Chemical, Bio & Textile Streams | Agricultural Engineering | PRESENT | 51 |
| Chemical, Bio & Textile Streams | Textile Technology | PRESENT | 9 |
| Chemical, Bio & Textile Streams | Fashion Technology | PRESENT | 9 |
| Chemical, Bio & Textile Streams | Leather Technology | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Ceramic Technology | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Rubber and Plastic Technology | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Printing and Packaging Technology | PRESENT - ALTERNATE NAME | 1 |
| Chemical, Bio & Textile Streams | Material Science and Engineering | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Mining Engineering | PRESENT | 1 |
| Chemical, Bio & Textile Streams | Handloom and Textile Technology | PRESENT | 1 |

## 3. Missing & Outside-Scope Branches

| Category | Standardized Branch | Status | Notes |
|:--|:--|:--|:--|
| Electronics, Electrical & Instrumentation Streams | Electronics and Telecommunication Engineering | NOT FOUND | 0 records in data.txt (TELECOMM intentionally unmapped in searchable dataset branches). Separate ECE_ACT track exists for 4 colleges. |
| Civil & Architecture Streams | Bachelor of Architecture (B.Arch.) | OUTSIDE SCOPE | 0 records in the B.E./B.Tech cutoff dataset. The official 2026 TNEA B.Arch brochure lists an aptitude test via NATA or JEE Paper 2 and a distinct B.Arch counselling process; excluded from ordinary engineering recommendations. |

## 4. Chatbot Mapping Audit (`BRANCH_MAP` vs Raw Dataset)

- **Strictly Unrecognized Raw Branch Strings (`extract_branch(raw) is None`):** `0`
- **Raw Branches Missing a Dedicated Key or Conflated into Another Specialization:** `0`

| Original Dataset Branch | Colleges | Current `extract_branch` | Result | Issue |
|:--|--:|:--|:--|:--|
_All raw dataset branch strings resolve technically; this does not establish academic equivalence. See branch_semantic_review.md for groupings needing verification._

## 5. External Source Verification Records

- **TNEA 2026 official B.Arch brochure (separate course process; NATA/JEE Paper 2 aptitude prerequisite)** Ã¢â‚¬â€ https://static.tneaonline.org/docs/BArch_Information_Brochure_2026.pdf (Verified: `2026-12-02`)
- **Anna University School of Architecture and Planning academic programme list (B.Arch and B.Plan)** Ã¢â‚¬â€ https://www.annauniv.edu/sap/academics.html (Verified: `2026-12-02`)
- **Anna University SAP 2025 B.Plan counselling allotment notice** Ã¢â‚¬â€ https://www.annauniv.edu/pdf/UG_Admission_2025_SAP_BPlan_Round1.pdf (Verified: `2026-12-02`)
- **TNEA cutoff portal (historical cutoff records, 2021–2025)** Ã¢â‚¬â€ https://cutoff.tneaonline.org/ (Verified: `2026-12-02`)
- **TNEA Academic Portal & Branch Matrix (including B.Plan without NATA, CEG/ACT/SAP/MIT codes)** Ã¢â‚¬â€ https://www.tneaonline.org (Verified: `2026-12-02`)
- **B.Arch NATA / JEE Paper 2 DoTE Architecture Counselling Scope** Ã¢â‚¬â€ https://www.tneaonline.org (Verified: `2026-12-02`)
- **Anna University CEG Department of Printing and Packaging Technology (Printing Technology code PT)** Ã¢â‚¬â€ https://www.auegov.ac.in (Verified: `2026-12-02`)
- **Anna University SAP (School of Architecture and Planning) B.Plan & B.Arch Admission Criteria** Ã¢â‚¬â€ https://sap.annauniv.edu (Verified: `2026-12-02`)

## 6. Stage 2.0 vs Stage 2.1 Branch Collision Resolution Summary

| Metric / Branch | Stage 2.0 (Pre-Fix) | Stage 2.1 (Post-Fix) | Difference Explained |
|:--|:--|:--|:--|
| Raw branches conflated/missing dedicated key | `30` of `107` | `0` of `107` | Dedicated keys created for `CSE_AIML`, `CSE_DS`, `CSE_IOT`, `CCE`, `VLSI`, `ICE`, `MED_ELECTRONICS`, `BIOTECH`, `BIOMED`, `AEROSPACE`, `FASHION`, `HANDLOOM_TEXTILE` + 20 extra tracks |
| `CSE` recommendation match set | Conflated (`CSE` substring matched `12` raw strings incl. AI&ML, Cyber, IoT, DS, CSBS, CCE) | `383` colleges (core CSE + Ss only) | Specialized CS courses no longer leak into core CSE search |
| `CSE (AI & ML)` vs `CSE` | `(Ai And Machine Learning)` (`67` colleges) routed to `CSE` | `138` colleges under `CSE_AIML` | Now extracts and filters independently from `CSE` |
| `ECE` vs `VLSI` | `VLSI` (`25` colleges) absorbed into `ECE` | `ECE`: `371`, `VLSI`: `25` | Independent filtering (`VLSI` != `ECE`) |
| `EIE` vs `ICE` | `ICE` (`6` colleges) absorbed into `EIE` | `EIE`: `17`, `ICE`: `6` | Independent filtering (`ICE` != `EIE`) |
| `BIO` vs `BIOTECH` / `BIOMED` / `MED_ELECTRONICS` | All `3` merged under `BIO` | `BIOTECH`: `46`, `BIOMED`: `97`, `MED_ELECTRONICS`: `6` | Each life-science / medical electronics specialization isolated |
| `AERO` vs `AERONAUTICAL` / `AEROSPACE` | Merged under `AERO` | `AERONAUTICAL`: `35`, `AEROSPACE`: `4` | Strict specialization separation |
| `TEXTILE` vs `FASHION` / `HANDLOOM_TEXTILE` | Merged under `TEXTILE` | `TEXTILE`: `9`, `FASHION`: `9`, `HANDLOOM_TEXTILE`: `1` | Strictly independent |

## 7. Recommended Source Data Cleanup Strategy (Not Yet Applied to `data.txt`)

1. `830` repeated `(College Code, Branch, Community, Admission Year)` entries in `data.txt` have identical closing cutoff marks (`0` conflicting cutoffs). Because parse-time deduplication already loads `14,168` unique rows, clean `data.txt` only after backing up raw lines listed in `duplicate_records.csv`.
2. Keep raw spelling strings (`Civil And Structutural Engineering`, `Computer Science And Bussiness System`, `Agricultural`/`Agriculture`) preserved in `data.txt` or normalize into an explicit display-name column while retaining original strings for traceability.
3. `B.Arch.` remains `OUTSIDE SCOPE` (NATA/JEE Paper 2 pathway) while `B.Plan.` (Code `3`, SAP Anna University) remains `PRESENT`.