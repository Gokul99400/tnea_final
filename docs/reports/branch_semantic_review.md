# TNEA Branch Semantic Review

Audit basis: raw branch names, unique college codes, districts, admission year, community and closing cutoffs from `data.txt`; the `BRANCH_MAP`/`_RAW_BRANCH_TO_ID` search behavior; and the generated coverage and college mapping reports. `data.txt` was left unchanged. A matching title string is technical evidence for routing, not proof of curriculum equivalence.

## Split programme titles

| Raw programme title(s) | Search ID | Distinct college codes | Decision |
|---|---|---:|---|
| Environmental Engineering | `ENV` | 1: `2768` | Exact title kept separate; equivalence with Environmental Science & Technology needs official verification. |
| Environmental Science & Technology | `ENV_SCIENCE_TECH` | 1: `1322` | Exact title kept separate; equivalence with Environmental Engineering needs official verification. |
| Computer Science and Engineering (Internet of Things) | `CSE_IOT` | 9 | Kept separate from the combined programme; equivalence needs official verification. |
| Computer Science and Engineering (Internet of Things and Cyber Security Including Block Chain Technology) | `CSE_IOT_CYBER` | 1: `2726` | Separate identifier; equivalence needs official verification. |
| CSE-named AI/ML titles: full title, `(Ss)`, and `(Ai And Machine Learning)` | `CSE_AIML` | 125 | Preserved as CSE-named variants. |
| Artificial Intelligence and Machine Learning | `AIML_STANDALONE` | 13 | Separate from CSE(AI/ML); equivalence needs official verification. |
| Bio Technology and Bio Technology (Ss) | `BIOTECH` | 42 | Separate from industrial and biochemical titles. |
| Industrial Bio Technology and Industrial Bio Technology (Ss) | `INDUSTRIAL_BIOTECH` | 3: `2`, `2005`, `4974` | Separate; equivalence needs official verification. |
| Bio Technology And Bio Chemical Engineering | `BIOTECH_BIOCHEM` | 1: `2769` | Separate; equivalence needs official verification. |
| Chemical Engineering and Chemical Engineering (Ss) | `CHEMICAL` | 27 | Separate from electrochemical title. |
| Chemical And Electro Chemical Engineering (Ss) | `CHEM_ELECTROCHEM` | 1: `5012` | Separate; equivalence needs official verification. |
| Industrial Engineering | `INDUSTRIAL` | 1: `1` | Separate from management title. |
| Industrial Engineering And Management | `INDUSTRIAL_MANAGEMENT` | 1: `4949` | Separate; equivalence needs official verification. |
| Civil Engineering and Civil Engineering (Ss) | `CIVIL` | 215 | Core Civil titles. |
| Civil And Structutural Engineering (source spelling retained) | `CIVIL_STRUCTURAL` | 1: `5` | Separate; source spelling is not silently corrected and equivalence needs verification. |
| Civil Engineering (Tamil Medium) | `CIVIL_TAMIL` | 11 | Exact search ID; included by parent Civil filter. Delivery equivalence needs verification. |
| Petroleum Engineering | `PETROLEUM` | 4 | Separate from Petroleum Engineering and Technology. |
| Petroleum Engineering And Technology (Ss) | `PETROLEUM_TECH` | 1: `2` | Separate; equivalence needs official verification. |
| Robotics And Automation | `ROBOTICS_AUTOMATION` | 27 | Separate from Robotics And Artificial Intelligence. |
| Robotics And Artificial Intelligence | `ROBOTICS_AI` | 2 | Separate; equivalence needs official verification. |
| Computer Science And Engineering (core) | `CSE` | 383 | Core CSE filter remains separate from programme specializations. |
| Computer Science And Design | `CSD` | 11 | Separate programme identifier. |
| Cyber Security (standalone title) | `CYBER_STANDALONE` | 3: `1422`, `2609`, `2611` | Separate from the CSE Cyber Security title. |
| Computer Science And Engineering (Cyber Security) | `CSE_CYBER` | 125 | Separate from standalone Cyber Security. |
| Automobile Engineering titles | `AUTOMOBILE` | 22 | Separate from Mechanical Engineering (Automobile). |
| Mechanical Engineering (Automobile) | `MECH_AUTOMOBILE` | 2: `1219`, `3011` | Separate; equivalence needs verification. |
| Manufacturing Engineering | `MANUFACTURING` | 2 | Separate from Mechanical Engineering (Manufacturing). |
| Mechanical Engineering (Manufacturing) | `MECH_MANUFACTURING` | 1: `5` | Separate; equivalence needs verification. |


## Delivery variants and parent filters

The source labels `Mechanical Engineering (Tamil Medium)` (13 colleges), `Mechanical Engineering (Sandwich) (Ss)` (1 college), and `Civil Engineering (Tamil Medium)` (11 colleges) have dedicated identifiers for exact searches. The parent Mechanical and Civil filters include their corresponding variants. Automobile and Manufacturing variants are excluded from the Mechanical parent. Original labels remain in recommendation records and mapping reports.

The remaining `(Ss)` source strings are preserved in `college_branch_mapping.csv`. They remain grouped with their base identifier only where the local source has no extra specialization name; this describes routing and does not certify curricular equivalence.

## Regression corrections

- Question 343 now expects `AEROSPACE` for â€œAerospace Engineering colleges in Chennai?â€; the parserâ€™s `AEROSPACE` result was correct.
- Question 959 is marked as an academic-field comparison with manual review. Bare â€œData Scienceâ€ no longer maps to `CSE_DS`; explicit â€œCSE (Data Science)â€ still does. A search for unspecified Data Science programmes requests clarification between `AI_DS` and `CSE_DS`.
- Bare â€œCyber Securityâ€ now maps to the standalone source title. CSE-named Cyber Security remains separately searchable.

## Data checks and limits

`branch_coverage_report.csv` contains 63 audited titles and their unique college-code sets. `college_branch_mapping.csv` preserves each college code, district, raw branch name and matching type. TNEA record fields retain admission year, community and cutoff; actual result filtering uses those records. The reportâ€™s codes and counts are based on the local dataset, not an official curriculum-equivalence source.

The in-memory parser now removes only exact duplicate rows across college, branch, community, year and cutoff. Different communities, years, or cutoffs are retained. The known 830 duplicate rows in the supplied data have identical cutoffs; no source records were changed.

Regression suites and the 1,200-question harness still need execution in an environment with Python. No passing test result is claimed here.







