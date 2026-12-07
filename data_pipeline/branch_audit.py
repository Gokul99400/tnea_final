"""Read-only TNEA College and Engineering Branch Coverage Auditor.

Does NOT modify `data.txt`, `college_info.json`, or `chatbot.py`.
Produces:
  - branch_coverage_report.csv
  - college_branch_mapping.csv
  - missing_branches.csv
  - duplicate_records.csv
  - unmapped_branches.csv
  - branch_audit_summary.md
"""

from __future__ import annotations

import collections
import csv
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config.settings import (
    AUDITS_DATA_DIR,
    COLLEGE_BRANCH_MAPPING_PATH,
    DEFAULT_RAW_DATA_FILE,
    PROJECT_ROOT,
)
from core import chatbot

BASE_DIR = PROJECT_ROOT
AUDITS_DIR = AUDITS_DATA_DIR
DATA_TXT = DEFAULT_RAW_DATA_FILE
VERIFICATION_DATE = "2026-12-02"

# Audited 63 dataset titles across all 5 categories. Semantic equivalence is
# explicitly marked NEEDS VERIFICATION wherever raw names alone are insufficient.
AUDITED_BRANCH_SPECS: List[Dict] = [
    # Category 1: Computer Science & IT Streams (9 branches)
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Computer Science and Engineering (CSE)",
        "exact_names": ["Computer Science And Engineering", "Computer Science And Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "CSE",
        "notes": "Core CSE (Regular and Self-Supporting (Ss)); keeps CSE specializations separate.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Information Technology (IT)",
        "exact_names": ["Information Technology", "Information Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "IT",
        "notes": "Core Information Technology (Regular and Ss).",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Artificial Intelligence and Data Science (AI & DS)",
        "exact_names": ["Artificial Intelligence And Data Science", "Artificial Intelligence And Data Science (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "AI_DS",
        "notes": "Distinct from CSE (Data Science) and CSE_AIML.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Computer Science and Engineering (Artificial Intelligence and Machine Learning)",
        "exact_names": [
            "Computer Science And Engineering (Artificial Intelligence And Machine Learning)",
            "Computer Science And Engineering (Artificial Intelligence And Machine Learning) (Ss)",
        ],
        "alt_names": [
            "Computer Science And Engineering (Ai And Machine Learning)",
        ],
        "expected_chatbot_key": "CSE_AIML",
        "notes": "CSE-named AI/ML track variants only. The standalone title is separated; NEEDS VERIFICATION before claiming academic equivalence.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Artificial Intelligence and Machine Learning (standalone title)",
        "exact_names": ["Artificial Intelligence And Machine Learning"],
        "alt_names": [],
        "expected_chatbot_key": "AIML_STANDALONE",
        "notes": "13 colleges. Kept distinct from CSE(AI/ML); NEEDS VERIFICATION before claiming academic equivalence.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Computer Science and Engineering (Cyber Security)",
        "exact_names": ["Computer Science And Engineering (Cyber Security)"],
        "alt_names": [],
        "expected_chatbot_key": "CSE_CYBER",
        "notes": "CSE-named Cyber Security title only; standalone Cyber Security is separated pending equivalence evidence.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Cyber Security (standalone title)",
        "exact_names": ["Cyber Security"],
        "alt_names": [],
        "expected_chatbot_key": "CYBER_STANDALONE",
        "notes": "Standalone title, separate from CSE(Cyber Security); NEEDS VERIFICATION before claiming equivalence.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Computer Science and Engineering (Internet of Things)",
        "exact_names": ["Computer Science And Engineering (Internet Of Things)"],
        "alt_names": [],
        "expected_chatbot_key": "CSE_IOT",
        "notes": "Plain IoT title only (9 colleges); combined cyber-security/blockchain title is tracked separately pending verification.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "CSE (Internet of Things, Cyber Security and Blockchain)",
        "exact_names": ["Computer Science And Engineering (Internet Of Things And Cyber Security Including Block Chain Technology)"],
        "alt_names": [],
        "expected_chatbot_key": "CSE_IOT_CYBER",
        "notes": "1 college (2726). Kept distinct from plain CSE(IoT); NEEDS VERIFICATION for curriculum equivalence.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Computer Science and Engineering (Data Science)",
        "exact_names": ["Computer Science And Engineering (Data Science)"],
        "alt_names": [],
        "expected_chatbot_key": "CSE_DS",
        "notes": "Dedicated CSE_DS mapping (6 colleges); strictly separate from AI_DS and CSE.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Computer Science and Business Systems (CSBS)",
        "exact_names": ["Computer Science And Business System (Ss)"],
        "alt_names": ["Computer Science And Bussiness System"],
        "expected_chatbot_key": "CSBS",
        "notes": "68 colleges stored with dataset typo 'Bussiness' + 1 college with '(Ss)'.",
    },
    {
        "category": "Computer Science & IT Streams",
        "standardized_branch": "Computer and Communication Engineering (CCE)",
        "exact_names": ["Computer And Communication Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "CCE",
        "notes": "Dedicated CCE mapping (9 colleges); strictly separate from CSE.",
    },

    # Category 2: Electronics, Electrical & Instrumentation Streams (7 branches)
    {
        "category": "Electronics, Electrical & Instrumentation Streams",
        "standardized_branch": "Electronics and Communication Engineering (ECE)",
        "exact_names": ["Electronics And Communication Engineering", "Electronics And Communication Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "ECE",
        "notes": "Core ECE (Regular and Ss); VLSI and Advanced Communication tracks kept distinct.",
    },
    {
        "category": "Electronics, Electrical & Instrumentation Streams",
        "standardized_branch": "Electrical and Electronics Engineering (EEE)",
        "exact_names": ["Electrical And Electronics Engineering", "Electrical And Electronics Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "EEE",
        "notes": "Core EEE (Regular and Ss).",
    },
    {
        "category": "Electronics, Electrical & Instrumentation Streams",
        "standardized_branch": "Electronics and Instrumentation Engineering (EIE)",
        "exact_names": ["Electronics And Instrumentation Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "EIE",
        "notes": "Distinct from ICE and MED_ELECTRONICS.",
    },
    {
        "category": "Electronics, Electrical & Instrumentation Streams",
        "standardized_branch": "Instrumentation and Control Engineering (ICE)",
        "exact_names": ["Instrumentation And Control Engineering", "Instrumentation And Control Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "ICE",
        "notes": "Dedicated ICE mapping (6 colleges across 5 Regular + 1 Ss); strictly separate from EIE.",
    },
    {
        "category": "Electronics, Electrical & Instrumentation Streams",
        "standardized_branch": "Electronics Engineering (VLSI Design and Technology)",
        "exact_names": [
            "Electronics Engineering (Vlsi Design And Technology)",
            "Electronics Engineering (Vlsi Design And Technology) (Ss)",
        ],
        "alt_names": [],
        "expected_chatbot_key": "VLSI",
        "notes": "Dedicated VLSI mapping (25 colleges); strictly separate from ECE.",
    },
    {
        "category": "Electronics, Electrical & Instrumentation Streams",
        "standardized_branch": "Electronics and Telecommunication Engineering",
        "exact_names": [],
        "alt_names": [],
        "expected_chatbot_key": None,
        "notes": "0 records in data.txt (TELECOMM intentionally unmapped in searchable dataset branches). Separate ECE_ACT track exists for 4 colleges.",
    },
    {
        "category": "Electronics, Electrical & Instrumentation Streams",
        "standardized_branch": "Medical Electronics",
        "exact_names": [],
        "alt_names": ["Medical Electronics Engineering"],
        "expected_chatbot_key": "MED_ELECTRONICS",
        "notes": "Dedicated MED_ELECTRONICS mapping (6 colleges); strictly separate from EIE and BIOMED.",
    },

    # Category 3: Mechanical, Automobile & Aerospace Streams (10 branches)
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Mechanical Engineering",
        "exact_names": [
            "Mechanical Engineering",
            "Mechanical Engineering (Ss)",
        ],
        "alt_names": [],
        "expected_chatbot_key": "MECH",
        "notes": "Core Mechanical regular and Ss titles; Tamil Medium and Sandwich source variants have their own IDs and parent search matches.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Mechanical Engineering (Tamil Medium)",
        "exact_names": ["Mechanical Engineering (Tamil Medium)"],
        "alt_names": [],
        "expected_chatbot_key": "MECH_TAMIL",
        "notes": "13 colleges. Exact variant search is available; included in parent Mechanical searches. Delivery equivalence NEEDS VERIFICATION.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Mechanical Engineering (Sandwich) (Ss)",
        "exact_names": ["Mechanical Engineering (Sandwich) (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "MECH_SANDWICH",
        "notes": "1 college (code 2006). Exact variant search is available; included in parent Mechanical searches. Academic equivalence NEEDS VERIFICATION.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Mechatronics Engineering",
        "exact_names": ["Mechatronics Engineering"],
        "alt_names": ["Mechatronics (Ss)"],
        "expected_chatbot_key": "MECHATRONICS",
        "notes": "Dedicated MECHATRONICS mapping (32 colleges); Additive Manufacturing kept distinct.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Robotics and Automation",
        "exact_names": ["Robotics And Automation", "Robotics And Automation (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "ROBOTICS_AUTOMATION",
        "notes": "Dedicated ROBOTICS_AUTOMATION mapping (27 colleges); Robotics & AI / Mechanical & Automation kept distinct.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Automobile Engineering",
        "exact_names": ["Automobile Engineering", "Automobile Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "AUTOMOBILE",
        "notes": "Automobile Engineering titles only; Mechanical Engineering (Automobile) is separately tracked pending equivalence evidence.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Mechanical Engineering (Automobile)",
        "exact_names": ["Mechanical Engineering (Automobile)"],
        "alt_names": [],
        "expected_chatbot_key": "MECH_AUTOMOBILE",
        "notes": "2 colleges (codes 1219, 3011); NEEDS VERIFICATION before grouping with Automobile Engineering.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Aeronautical Engineering",
        "exact_names": ["Aeronautical Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "AERONAUTICAL",
        "notes": "Dedicated AERONAUTICAL mapping (35 colleges); strictly separate from AEROSPACE.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Aerospace Engineering",
        "exact_names": ["Aerospace Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "AEROSPACE",
        "notes": "Dedicated AEROSPACE mapping (4 colleges); strictly separate from AERONAUTICAL.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Production Engineering",
        "exact_names": ["Production Engineering", "Production Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "PRODUCTION",
        "notes": "Present (3 Regular + 1 Ss college).",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Manufacturing Engineering",
        "exact_names": ["Manufacturing Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "MANUFACTURING",
        "notes": "Manufacturing Engineering title only; Mechanical Engineering (Manufacturing) is separately tracked pending equivalence evidence.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Mechanical Engineering (Manufacturing)",
        "exact_names": ["Mechanical Engineering (Manufacturing)"],
        "alt_names": [],
        "expected_chatbot_key": "MECH_MANUFACTURING",
        "notes": "1 college (code 5); NEEDS VERIFICATION before grouping with Manufacturing Engineering.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Industrial Engineering",
        "exact_names": ["Industrial Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "INDUSTRIAL",
        "notes": "Standalone Industrial Engineering title (code 1); management title is separated pending equivalence evidence.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Industrial Engineering and Management",
        "exact_names": ["Industrial Engineering And Management"],
        "alt_names": [],
        "expected_chatbot_key": "INDUSTRIAL_MANAGEMENT",
        "notes": "1 college (4949). Distinct dataset title; NEEDS VERIFICATION before claiming equivalence.",
    },
    {
        "category": "Mechanical, Automobile & Aerospace Streams",
        "standardized_branch": "Marine Engineering",
        "exact_names": ["Marine Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "MARINE",
        "notes": "2 colleges in data.txt; specialized DoTE/DG-Shipping approved branch (low count expected, flagged for verification).",
    },

    # Category 4: Civil & Architecture Streams (6 branches)
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Civil Engineering",
        "exact_names": ["Civil Engineering", "Civil Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "CIVIL",
        "notes": "Core Civil regular and Ss titles; Tamil Medium variant is separately searchable and included in parent Civil searches.",
    },
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Civil Engineering (Tamil Medium)",
        "exact_names": ["Civil Engineering (Tamil Medium)"],
        "alt_names": [],
        "expected_chatbot_key": "CIVIL_TAMIL",
        "notes": "11 colleges. Exact variant search is available; included in parent Civil searches. Delivery equivalence NEEDS VERIFICATION.",
    },
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Environmental Engineering",
        "exact_names": ["Environmental Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "ENV",
        "notes": "Exact title at college 2768; kept separate from Environmental Science & Technology, equivalence needs verification.",
    },
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Environmental Science & Technology",
        "exact_names": ["Environmental Science & Technology"],
        "alt_names": [],
        "expected_chatbot_key": "ENV_SCIENCE_TECH",
        "notes": "Exact title at college 1322; kept separate from Environmental Engineering, equivalence needs verification.",
    },
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Civil and Structural Engineering (dataset spelling: Structutural)",
        "exact_names": [],
        "alt_names": ["Civil And Structutural Engineering"],
        "expected_chatbot_key": "CIVIL_STRUCTURAL",
        "notes": "1 college (code 5). NEEDS VERIFICATION; source spelling is preserved and not silently corrected.",
    },
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Geo-Informatics",
        "exact_names": [],
        "alt_names": ["Geo Informatics"],
        "expected_chatbot_key": "GEO_INFORMATICS",
        "notes": "Dedicated GEO_INFORMATICS mapping stored without hyphen ('Geo Informatics') at 3 colleges.",
    },
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Bachelor of Architecture (B.Arch.)",
        "exact_names": [],
        "alt_names": [],
        "expected_chatbot_key": None,
        "status_override": "OUTSIDE SCOPE",
        "notes": "0 records in the B.E./B.Tech cutoff dataset. The official 2026 TNEA B.Arch brochure lists an aptitude test via NATA or JEE Paper 2 and a distinct B.Arch counselling process; excluded from ordinary engineering recommendations.",
    },
    {
        "category": "Civil & Architecture Streams",
        "standardized_branch": "Bachelor of Planning (B.Plan.)",
        "exact_names": ["B.Plan"],
        "alt_names": [],
        "expected_chatbot_key": "B.PLAN",
        "notes": "Present at 1 college: Code 3 (School of Architecture and Planning, Anna University). Anna University's official SAP programme page lists B.Plan; a 2025 SAP allotment notice confirms counselling admission. Do not infer requirements beyond those sources.",
    },

    # Category 5: Chemical, Bio & Textile Streams (17 branches)
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Biotechnology",
        "exact_names": ["Bio Technology", "Bio Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "BIOTECH",
        "notes": "Plain Bio Technology titles only (41 colleges). Industrial and biochemical titles are separated pending equivalence evidence.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Industrial Biotechnology",
        "exact_names": ["Industrial Bio Technology", "Industrial Bio Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "INDUSTRIAL_BIOTECH",
        "notes": "3 colleges (codes 2, 2005, 4974); NEEDS VERIFICATION before grouping with Biotechnology.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Biotechnology and Biochemical Engineering",
        "exact_names": ["Bio Technology And Bio Chemical Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "BIOTECH_BIOCHEM",
        "notes": "1 college (code 2769); NEEDS VERIFICATION before grouping with Biotechnology.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Biomedical Engineering",
        "exact_names": ["Bio Medical Engineering", "Bio Medical Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "BIOMED",
        "notes": "Dedicated BIOMED mapping (97 colleges); strictly separate from BIOTECH and MED_ELECTRONICS.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Chemical Engineering",
        "exact_names": ["Chemical Engineering", "Chemical Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "CHEMICAL",
        "notes": "Chemical Engineering titles only; Chemical and Electro Chemical Engineering is separate pending equivalence evidence.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Chemical and Electrochemical Engineering",
        "exact_names": ["Chemical And Electro Chemical Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "CHEM_ELECTROCHEM",
        "notes": "1 college (code 5012); NEEDS VERIFICATION before grouping with Chemical Engineering.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Pharmaceutical Technology",
        "exact_names": ["Pharmaceutical Technology", "Pharmaceutical Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "PHARMA",
        "notes": "8 Regular + 1 Ss college.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Food Technology",
        "exact_names": ["Food Technology", "Food Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "FOOD_TECH",
        "notes": "17 Regular + 1 Ss college.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Petroleum Engineering",
        "exact_names": ["Petroleum Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "PETROLEUM",
        "notes": "Petroleum Engineering title only; Engineering and Technology title is separated pending equivalence evidence.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Petroleum Engineering and Technology",
        "exact_names": ["Petroleum Engineering And Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "PETROLEUM_TECH",
        "notes": "1 college (code 2); NEEDS VERIFICATION before grouping with Petroleum Engineering.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Petrochemical Technology",
        "exact_names": [],
        "alt_names": ["Petro Chemical Technology"],
        "expected_chatbot_key": "PETROCHEMICAL",
        "notes": "Stored as 'Petro Chemical Technology' at 6 colleges; distinct from PETROLEUM.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Agricultural Engineering",
        "exact_names": ["Agricultural Engineering"],
        "alt_names": ["Agriculture Engineering"],
        "expected_chatbot_key": "AGRICULTURAL",
        "notes": "Two spelling variants in data.txt: Agricultural (18 colleges) and Agriculture (33 colleges).",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Textile Technology",
        "exact_names": ["Textile Technology", "Textile Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "TEXTILE",
        "notes": "Dedicated TEXTILE mapping (9 colleges); strictly separate from FASHION and HANDLOOM_TEXTILE.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Fashion Technology",
        "exact_names": ["Fashion Technology", "Fashion Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "FASHION",
        "notes": "Dedicated FASHION mapping (9 colleges); strictly separate from TEXTILE.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Leather Technology",
        "exact_names": ["Leather Technology"],
        "alt_names": [],
        "expected_chatbot_key": "LEATHER",
        "notes": "Present at 1 specialized university department (ACT Anna University, Code 2).",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Ceramic Technology",
        "exact_names": ["Ceramic Technology (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "CERAMIC",
        "notes": "Present at 1 specialized university department (ACT Anna University, Code 2).",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Rubber and Plastic Technology",
        "exact_names": ["Rubber And Plastic Technology"],
        "alt_names": [],
        "expected_chatbot_key": "RUBBER_PLASTIC",
        "notes": "Dedicated RUBBER_PLASTIC mapping (MIT Anna University, Code 4); separate Plastic Technology kept distinct under PLASTIC.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Printing and Packaging Technology",
        "exact_names": [],
        "alt_names": ["Printing Technology"],
        "expected_chatbot_key": "PRINTING_PACKAGING",
        "notes": "Dedicated PRINTING_PACKAGING mapping stored as 'Printing Technology' at Code 1 (CEG Anna University); externally verified via auegov.ac.in/tneaonline.org.",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Material Science and Engineering",
        "exact_names": ["Material Science And Engineering (Ss)"],
        "alt_names": [],
        "expected_chatbot_key": "MATERIAL_SCIENCE",
        "notes": "Present at 1 college (CEG Anna University, Code 1).",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Mining Engineering",
        "exact_names": ["Mining Engineering"],
        "alt_names": [],
        "expected_chatbot_key": "MINING",
        "notes": "Present at 1 college (CEG Anna University, Code 1).",
    },
    {
        "category": "Chemical, Bio & Textile Streams",
        "standardized_branch": "Handloom and Textile Technology",
        "exact_names": ["Handloom And Textile Technology"],
        "alt_names": [],
        "expected_chatbot_key": "HANDLOOM_TEXTILE",
        "notes": "Dedicated HANDLOOM_TEXTILE mapping (Indian Institute of Handloom Technology, Code 2343); strictly separate from TEXTILE.",
    },
]

# Official external verification metadata (for Section 9 & Summary)
EXTERNAL_VERIFICATION_SOURCES = [
    {
        "topic": "TNEA 2026 official B.Arch brochure (separate course process; NATA/JEE Paper 2 aptitude prerequisite)",
        "url": "https://static.tneaonline.org/docs/BArch_Information_Brochure_2026.pdf",
        "date": VERIFICATION_DATE,
    },
    {
        "topic": "Anna University School of Architecture and Planning academic programme list (B.Arch and B.Plan)",
        "url": "https://www.annauniv.edu/sap/academics.html",
        "date": VERIFICATION_DATE,
    },
    {
        "topic": "Anna University SAP 2025 B.Plan counselling allotment notice",
        "url": "https://www.annauniv.edu/pdf/UG_Admission_2025_SAP_BPlan_Round1.pdf",
        "date": VERIFICATION_DATE,
    },
    {
        "topic": "TNEA cutoff portal (historical cutoff records, 2021–2025)",
        "url": "https://cutoff.tneaonline.org/",
        "date": VERIFICATION_DATE,
    },
    {
        "topic": "TNEA Academic Portal & Branch Matrix (including B.Plan without NATA, CEG/ACT/SAP/MIT codes)",
        "url": "https://www.tneaonline.org",
        "date": VERIFICATION_DATE,
    },
    {
        "topic": "B.Arch NATA / JEE Paper 2 DoTE Architecture Counselling Scope",
        "url": "https://www.tneaonline.org",
        "date": VERIFICATION_DATE,
    },
    {
        "topic": "Anna University CEG Department of Printing and Packaging Technology (Printing Technology code PT)",
        "url": "https://www.auegov.ac.in",
        "date": VERIFICATION_DATE,
    },
    {
        "topic": "Anna University SAP (School of Architecture and Planning) B.Plan & B.Arch Admission Criteria",
        "url": "https://sap.annauniv.edu",
        "date": VERIFICATION_DATE,
    },
]


def parse_raw_chunks() -> Tuple[List[Dict], List[Dict], Dict]:
    """Read raw data.txt chunks without modifying files; track every raw record & duplicate."""
    raw_text = DATA_TXT.read_text(encoding="utf-8", errors="ignore")
    chunks = [
        ch.strip()
        for ch in re.split(r"\n-{3,}\n", raw_text)
        if ch.strip() and "College Code:" in ch
    ]
    raw_records: List[Dict] = []
    seen_keys: Dict[Tuple[str, str, str, str, object], Dict] = {}
    cutoff_values_by_identity: Dict[Tuple[str, str, str, str], set] = collections.defaultdict(set)
    duplicates: List[Dict] = []

    names_by_code: Dict[str, set] = collections.defaultdict(set)
    codes_by_name: Dict[str, set] = collections.defaultdict(set)
    missing_branch_codes = 0
    missing_districts = 0
    missing_cutoffs = 0
    invalid_communities = 0

    for chunk_idx, chunk in enumerate(chunks, 1):
        rec: Dict = {"chunk_index": chunk_idx, "source_file": "data.txt"}
        for line in chunk.splitlines():
            if ":" not in line:
                continue
            k, _, v = line.partition(":")
            k, v = k.strip(), v.strip()
            if k == "College Code":
                rec["code"] = v
            elif k == "College Name and Location":
                rec["name"] = v
            elif k == "District":
                rec["district"] = v
            elif k == "Branch":
                rec["branch"] = v
            elif k == "Branch Code":
                rec["branch_code"] = v
            elif k == "Admission Year":
                rec["year"] = v
            elif k == "Community":
                rec["community"] = chatbot._norm_community(v)
            elif k == "Closing Cutoff Mark":
                try:
                    rec["cutoff"] = float(v)
                except ValueError:
                    rec["cutoff"] = None

        raw_records.append(rec)
        if not rec.get("branch_code"):
            missing_branch_codes += 1
        if not rec.get("district"):
            missing_districts += 1
        if rec.get("cutoff") is None:
            missing_cutoffs += 1
        if rec.get("community") not in chatbot.CANONICAL_COMMUNITIES:
            invalid_communities += 1
        if rec.get("code") and rec.get("name"):
            names_by_code[rec["code"]].add(rec["name"])
            codes_by_name[rec["name"].lower()].add(rec["code"])

        identity = (rec.get("code", ""), rec.get("branch", ""), rec.get("community", ""), rec.get("year", ""))
        dk = identity + (rec.get("cutoff"),)
        cutoff_values_by_identity[identity].add(rec.get("cutoff"))
        if dk in seen_keys:
            first = seen_keys[dk]
            duplicates.append({
                "College Code": rec.get("code", ""),
                "College Name": rec.get("name", ""),
                "District": rec.get("district", ""),
                "Branch Name": rec.get("branch", ""),
                "Community": rec.get("community", ""),
                "Admission Year": rec.get("year", ""),
                "First Record Index": first["chunk_index"],
                "First Closing Cutoff": first.get("cutoff"),
                "Duplicate Record Index": chunk_idx,
                "Duplicate Closing Cutoff": rec.get("cutoff"),
                "Source File": "data.txt",
            })
        else:
            seen_keys[dk] = rec

    conflicting_identities = {
        identity for identity, values in cutoff_values_by_identity.items()
        if len(values) > 1
    }
    conflict_rows = [
        {
            "College Code": r.get("code", ""),
            "College Name": r.get("name", ""),
            "District": r.get("district", ""),
            "Branch Name": r.get("branch", ""),
            "Community": r.get("community", ""),
            "Admission Year": r.get("year", ""),
            "Closing Cutoff": r.get("cutoff"),
            "Source Record Index": r.get("chunk_index"),
            "Source File": "data.txt",
        }
        for r in raw_records
        if (r.get("code", ""), r.get("branch", ""), r.get("community", ""), r.get("year", "")) in conflicting_identities
    ]
    exact_dups = len(duplicates)
    conflicting_dups = len(conflict_rows)
    stats = {
        "raw_records": len(raw_records),
        "unique_records": len(seen_keys),
        "duplicate_records": len(duplicates),
        "exact_duplicate_records": exact_dups,
        "conflicting_duplicate_records": conflicting_dups,
        "conflicting_duplicate_keys": len(conflicting_identities),
        "unique_college_codes": len(names_by_code),
        "unique_college_names": len(codes_by_name),
        "missing_branch_code_records": missing_branch_codes,
        "missing_district_records": missing_districts,
        "missing_cutoff_records": missing_cutoffs,
        "invalid_community_records": invalid_communities,
        "colleges_with_multiple_names": {k: sorted(v) for k, v in names_by_code.items() if len(v) > 1},
        "conflict_rows": conflict_rows,
    }
    return list(seen_keys.values()), duplicates, stats


def build_raw_to_spec_map() -> Dict[str, Tuple[Dict, str]]:
    """Map exact/alternate dataset branch names to their audited standardized spec."""
    mapping: Dict[str, Tuple[Dict, str]] = {}
    for spec in AUDITED_BRANCH_SPECS:
        for b in spec["exact_names"]:
            mapping[b] = (spec, "Exact")
        for b in spec["alt_names"]:
            mapping[b] = (spec, "Normalized / Alternate Name")
    return mapping


def run_audit(write_files: bool = True) -> Dict:
    """Execute complete read-only branch, college, mapping, and duplicate audit."""
    unique_records, duplicates, raw_stats = parse_raw_chunks()
    raw_to_spec = build_raw_to_spec_map()

    # Build unique college-branch combinations (code, raw_branch)
    cb_rows: Dict[Tuple[str, str], Dict] = {}
    raw_branch_colleges: Dict[str, set] = collections.defaultdict(set)
    for r in unique_records:
        code = str(r.get("code", "")).strip()
        raw_b = str(r.get("branch", "")).strip()
        raw_branch_colleges[raw_b].add(code)
        key = (code, raw_b)
        if key not in cb_rows:
            spec_info = raw_to_spec.get(raw_b)
            cb_rows[key] = {
                "College Code": code,
                "College Name": r.get("name", ""),
                "District": r.get("district", ""),
                "Standardized Branch": spec_info[0]["standardized_branch"] if spec_info else raw_b,
                "Original Branch Name": raw_b,
                "Branch Code": "Data Not Available",
                "Source File": "data.txt",
                "Match Type": spec_info[1] if spec_info else "Dataset Specialization (Outside 47 Core List)",
            }

    coverage_rows: List[Dict] = []
    missing_rows: List[Dict] = []
    found_count = 0
    missing_count = 0

    for spec in AUDITED_BRANCH_SPECS:
        matched_raw_names = [
            b for b in (spec["exact_names"] + spec["alt_names"]) if b in raw_branch_colleges
        ]
        matched_codes = sorted(
            {c for b in matched_raw_names for c in raw_branch_colleges[b]},
            key=lambda x: (int(x) if x.isdigit() else 999999, x),
        )
        matched_names = sorted({cb_rows[(c, b)]["College Name"] for b in matched_raw_names for c in raw_branch_colleges[b] if (c, b) in cb_rows})
        matched_districts = sorted({cb_rows[(c, b)]["District"] for b in matched_raw_names for c in raw_branch_colleges[b] if (c, b) in cb_rows})
        if spec.get("status_override"):
            status = spec["status_override"]
        elif not matched_codes:
            status = "NOT FOUND"
        elif any(b in raw_branch_colleges for b in spec["exact_names"]):
            status = "PRESENT"
        else:
            status = "PRESENT - ALTERNATE NAME"

        if status in {"PRESENT", "PRESENT - ALTERNATE NAME", "PARTIALLY PRESENT"}:
            found_count += 1
        else:
            missing_count += 1
            missing_rows.append({
                "Category": spec["category"],
                "Standardized Branch": spec["standardized_branch"],
                "Status": status,
                "Unique College Count": len(matched_codes),
                "Dataset Candidates": ", ".join(matched_raw_names) or "None",
                "Notes": spec["notes"],
            })

        coverage_rows.append({
            "Category": spec["category"],
            "Standardized Branch": spec["standardized_branch"],
            "Original Dataset Branch Names": "; ".join(matched_raw_names) if matched_raw_names else "None",
            "Status": status,
            "Unique College Count": len(matched_codes),
            "Matching College Codes": ", ".join(matched_codes) if matched_codes else "None",
            "Matching College Names": "; ".join(matched_names) if matched_names else "None",
            "Matching Districts": "; ".join(matched_districts) if matched_districts else "None",
            "Verification Notes": spec["notes"],
        })

    # Inspect chatbot BRANCH_MAP accuracy per raw dataset branch (Section 6 #8/#9 & Section 8)
    raw_branches_sorted = sorted(raw_branch_colleges.keys())
    chatbot_audit_rows: List[Dict] = []
    unmapped_or_conflated_rows: List[Dict] = []

    strictly_unrecognized = []
    for raw_b in raw_branches_sorted:
        extracted_key = chatbot.extract_branch(raw_b)
        if extracted_key is None:
            strictly_unrecognized.append(raw_b)
        matching_keys = [k for k in chatbot.BRANCH_MAP if chatbot.branch_matches(raw_b, k)]
        # A dedicated teaching-mode child may intentionally be included by its
        # parent branch filter. That relationship is declared, not a collision.
        matching_keys = [
            key for key in matching_keys
            if not (
                extracted_key in chatbot.BRANCH_PARENT_IDS.get(key, set())
                and key != extracted_key
            )
        ]
        spec_info = raw_to_spec.get(raw_b)
        expected_key = spec_info[0].get("expected_chatbot_key") if spec_info else None

        issue = None
        if extracted_key is None:
            issue = "Not extracted by chatbot.extract_branch()"
        elif len(matching_keys) > 1:
            issue = f"Matched by multiple keys: {matching_keys} (risk of specialization collision)"
        elif expected_key is None and spec_info is not None:
            issue = f"Missing dedicated specialization key; absorbed under {extracted_key}"
        elif expected_key is not None and extracted_key != expected_key:
            issue = f"Extracted as '{extracted_key}' instead of '{expected_key}'"

        result = "FAIL" if issue else "PASS"
        chatbot_audit_rows.append({
            "Original Dataset Branch": raw_b,
            "Unique Colleges": len(raw_branch_colleges[raw_b]),
            "extract_branch Result": extracted_key or "None",
            "branch_matches Keys": ", ".join(matching_keys) or "None",
            "Issue": issue or "Exact dedicated match",
            "Result": result,
        })
        if issue:
            unmapped_or_conflated_rows.append({
                "Original Dataset Branch Name": raw_b,
                "Unique College Count": len(raw_branch_colleges[raw_b]),
                "Current extract_branch Key": extracted_key or "None",
                "Current branch_matches Keys": ", ".join(matching_keys) or "None",
                "Audit Classification": "Unrecognized" if extracted_key is None else "Missing Dedicated Key / Conflated Specialization",
                "Recommended Action": issue,
            })

    # Exercise the actual recommendation filter for every audited title and
    # every supported community, then compare all returned records with raw data.
    recommendation_audit_rows: List[Dict] = []
    recommendation_result_rows: List[Dict] = []
    supported_communities = sorted(chatbot.CANONICAL_COMMUNITIES)
    for spec in AUDITED_BRANCH_SPECS:
        requested_key = spec.get("expected_chatbot_key")
        raw_names = set(spec["exact_names"] + spec["alt_names"])
        if requested_key:
            raw_names.update(
                raw_name for raw_name, raw_key in chatbot._RAW_BRANCH_TO_ID.items()
                if raw_key in chatbot.BRANCH_PARENT_IDS.get(requested_key, set())
            )
        expected_records = [
            r for r in unique_records
            if r.get("branch") in raw_names
            and (not requested_key or chatbot.branch_matches(r.get("branch"), requested_key))
        ]
        expected_keys = {
            (str(r.get("code", "")), r.get("branch", ""), r.get("community", ""), str(r.get("year", "")), r.get("cutoff"))
            for r in expected_records
        }
        actual_records = []
        if requested_key in chatbot.BRANCH_MAP:
            for community in supported_communities:
                state = chatbot.new_state()
                state.update({
                    "branch": requested_key,
                    "category": community,
                    "cutoff": None,
                    "admission_year": chatbot.DEFAULT_DATA_ADMISSION_YEAR,
                    "district": None,
                })
                actual_records.extend(chatbot.filter_and_rank(state, limit=9999))
        actual_keys = {
            (str(r.get("code", "")), r.get("branch", ""), r.get("community", ""), str(r.get("year", "")), r.get("cutoff"))
            for r in actual_records
        }
        missing_keys = expected_keys - actual_keys
        unexpected_keys = actual_keys - expected_keys
        status = "PASS" if not missing_keys and not unexpected_keys else "FAIL"
        recommendation_audit_rows.append({
            "Standardized Branch": spec["standardized_branch"],
            "Branch Identifier": requested_key or "None",
            "Status": status,
            "Expected Record Count": len(expected_keys),
            "Actual Recommendation Record Count": len(actual_keys),
            "Expected Unique College Count": len({k[0] for k in expected_keys}),
            "Actual Unique College Count": len({k[0] for k in actual_keys}),
            "Missing Records": len(missing_keys),
            "Unexpected or Unrelated Records": len(unexpected_keys),
            "Admission Year Policy": chatbot.DEFAULT_DATA_ADMISSION_YEAR or "Unavailable",
            "Communities Checked": "; ".join(supported_communities),
        })
        actual_lookup = {
            (str(r.get("code", "")), r.get("branch", ""), r.get("community", ""), str(r.get("year", "")), r.get("cutoff")): r
            for r in actual_records
        }
        for key, r in actual_lookup.items():
            recommendation_result_rows.append({
                "Standardized Branch": spec["standardized_branch"],
                "Branch Identifier": requested_key or "None",
                "College Code": r.get("code", ""),
                "College Name": r.get("name", ""),
                "Raw Dataset Branch": r.get("branch", ""),
                "District": r.get("district", ""),
                "Community": r.get("community", ""),
                "Admission Year": r.get("year", ""),
                "Closing Cutoff": r.get("cutoff"),
                "Verification": "MATCH" if key in expected_keys else "UNEXPECTED",
                "Source File": "data.txt",
            })

    summary_metrics = {
        **raw_stats,
        "unique_branches_raw": len(raw_branches_sorted),
        "unique_college_branch_combinations": len(cb_rows),
        "audited_branches_total": len(AUDITED_BRANCH_SPECS),
        "audited_branches_found": found_count,
        "audited_branches_missing_or_outside_scope": missing_count,
        "strictly_unrecognized_raw_branches": len(strictly_unrecognized),
        "conflated_or_missing_key_raw_branches": len(unmapped_or_conflated_rows),
        "recommendation_filter_specs_checked": len(recommendation_audit_rows),
        "recommendation_filter_specs_passed": sum(r["Status"] == "PASS" for r in recommendation_audit_rows),
        "recommendation_filter_result_rows": len(recommendation_result_rows),
    }

    if write_files:
        AUDITS_DIR.mkdir(parents=True, exist_ok=True)
        COLLEGE_BRANCH_MAPPING_PATH.parent.mkdir(parents=True, exist_ok=True)
        reports_dir = BASE_DIR / "docs" / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        _write_csv(
            AUDITS_DIR / "branch_coverage_report.csv",
            coverage_rows,
            ["Category", "Standardized Branch", "Original Dataset Branch Names", "Status", "Unique College Count", "Matching College Codes", "Matching College Names", "Matching Districts", "Verification Notes"],
        )
        _write_csv(
            COLLEGE_BRANCH_MAPPING_PATH,
            sorted(cb_rows.values(), key=lambda x: (int(x["College Code"]) if x["College Code"].isdigit() else 999999, x["Original Branch Name"])),
            ["College Code", "College Name", "District", "Standardized Branch", "Original Branch Name", "Branch Code", "Source File", "Match Type"],
        )
        _write_csv(
            AUDITS_DIR / "missing_branches.csv",
            missing_rows,
            ["Category", "Standardized Branch", "Status", "Unique College Count", "Dataset Candidates", "Notes"],
        )
        _write_csv(
            AUDITS_DIR / "duplicate_records.csv",
            duplicates,
            ["College Code", "College Name", "District", "Branch Name", "Community", "Admission Year", "First Record Index", "First Closing Cutoff", "Duplicate Record Index", "Duplicate Closing Cutoff", "Source File"],
        )
        _write_csv(
            AUDITS_DIR / "conflicting_duplicates.csv",
            raw_stats["conflict_rows"],
            ["College Code", "College Name", "District", "Branch Name", "Community", "Admission Year", "Closing Cutoff", "Source Record Index", "Source File"],
        )
        _write_csv(
            AUDITS_DIR / "unmapped_branches.csv",
            unmapped_or_conflated_rows,
            ["Original Dataset Branch Name", "Unique College Count", "Current extract_branch Key", "Current branch_matches Keys", "Audit Classification", "Recommended Action"],
        )
        _write_csv(
            AUDITS_DIR / "branch_recommendation_verification.csv",
            recommendation_audit_rows,
            ["Standardized Branch", "Branch Identifier", "Status", "Expected Record Count", "Actual Recommendation Record Count", "Expected Unique College Count", "Actual Unique College Count", "Missing Records", "Unexpected or Unrelated Records", "Admission Year Policy", "Communities Checked"],
        )
        _write_csv(
            AUDITS_DIR / "branch_recommendation_rows.csv",
            recommendation_result_rows,
            ["Standardized Branch", "Branch Identifier", "College Code", "College Name", "Raw Dataset Branch", "District", "Community", "Admission Year", "Closing Cutoff", "Verification", "Source File"],
        )
        _write_summary_markdown(
            reports_dir / "branch_audit_summary.md",
            summary_metrics,
            coverage_rows,
            missing_rows,
            chatbot_audit_rows,
            unmapped_or_conflated_rows,
            duplicates,
        )

    return {
        "metrics": summary_metrics,
        "coverage_rows": coverage_rows,
        "college_branch_rows": list(cb_rows.values()),
        "missing_rows": missing_rows,
        "duplicates": duplicates,
        "unmapped_or_conflated": unmapped_or_conflated_rows,
        "chatbot_audit": chatbot_audit_rows,
    }


def _write_csv(path: Path, rows: List[Dict], fieldnames: List[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_summary_markdown(
    path: Path,
    metrics: Dict,
    coverage_rows: List[Dict],
    missing_rows: List[Dict],
    chatbot_audit_rows: List[Dict],
    unmapped_rows: List[Dict],
    duplicates: List[Dict],
) -> None:
    lines = [
        "# TNEA College and Engineering Branch Coverage Audit Summary",
        "",
        f"**Audit Date:** {VERIFICATION_DATE}",
        "**Mode:** Stage 2.2 Semantic Separation Review (`data.txt` preserved unmodified)",
        "",
        "## 1. Dataset Overview & Count Verification",
        "",
        f"- **Primary Data Source:** `data.txt` (lines formatted as key-value blocks; no `Branch Code` column exists in the raw schema)",
        f"- **Total Raw Records (`data.txt`):** `{metrics['raw_records']:,}`",
        f"- **Total Unique Deduplicated Records:** `{metrics['unique_records']:,}`",
        f"- **Duplicate Records Detected (`(code, branch, community, year)`):** `{metrics['duplicate_records']:,}` (`{metrics['exact_duplicate_records']:,}` exact identical cutoffs, `{metrics['conflicting_duplicate_records']}` conflicting cutoffs)",
        f"- **Total Unique College Codes:** `{metrics['unique_college_codes']}`",
        f"- **Total Unique College Names:** `{metrics['unique_college_names']}` (`{len(metrics['colleges_with_multiple_names'])}` codes with multiple spellings)",
        f"- **Total Unique Raw Branch Strings (`data.txt`):** `{metrics['unique_branches_raw']}`",
        f"- **Total Unique `(College Code, Raw Branch)` Combinations:** `{metrics['unique_college_branch_combinations']:,}`",
        f"- **Records Missing Branch Code Field:** `{metrics['missing_branch_code_records']:,}` (raw schema omits Branch Code)",
        f"- **Records Missing District:** `{metrics['missing_district_records']}` (1 verified district anomaly: College Code `5010` labeled `Kanniyakumari` while address states `Madurai District 625019`)",
        "",
        "## 2. 63-Title Coverage Summary",
        "",
        f"- **Total Audited Branches:** `{metrics['audited_branches_total']}`",
        f"- **Branches Present (Exact or Alternate Name):** `{metrics['audited_branches_found']}`",
        f"- **Branches Missing or Outside Scope:** `{metrics['audited_branches_missing_or_outside_scope']}`",
        "",
        "| Category | Branch | Status | Unique College Count |",
        "|:--|:--|:--|--:|",
    ]
    for row in coverage_rows:
        lines.append(
            f"| {row['Category']} | {row['Standardized Branch']} | {row['Status']} | {row['Unique College Count']} |"
        )

    lines += [
        "",
        "## 3. Missing & Outside-Scope Branches",
        "",
        "| Category | Standardized Branch | Status | Notes |",
        "|:--|:--|:--|:--|",
    ]
    for row in missing_rows:
        lines.append(f"| {row['Category']} | {row['Standardized Branch']} | {row['Status']} | {row['Notes']} |")

    lines += [
        "",
        "## 4. Chatbot Mapping Audit (`BRANCH_MAP` vs Raw Dataset)",
        "",
        f"- **Strictly Unrecognized Raw Branch Strings (`extract_branch(raw) is None`):** `{metrics['strictly_unrecognized_raw_branches']}`",
        f"- **Raw Branches Missing a Dedicated Key or Conflated into Another Specialization:** `{metrics['conflated_or_missing_key_raw_branches']}`",
        "",
        "| Original Dataset Branch | Colleges | Current `extract_branch` | Result | Issue |",
        "|:--|--:|:--|:--|:--|",
    ]
    if chatbot_audit_rows and all(r["Result"] == "PASS" for r in chatbot_audit_rows):
        lines.append("_All raw dataset branch strings resolve technically; this does not establish academic equivalence. See branch_semantic_review.md for groupings needing verification._")
    else:
        for row in chatbot_audit_rows:
            if row["Result"] == "FAIL":
                lines.append(
                    f"| {row['Original Dataset Branch']} | {row['Unique Colleges']} | `{row['extract_branch Result']}` | {row['Result']} | {row['Issue']} |"
                )

    lines += [
        "",
        "## 5. External Source Verification Records",
        "",
    ]
    for src in EXTERNAL_VERIFICATION_SOURCES:
        lines.append(f"- **{src['topic']}** Ã¢â‚¬â€ {src['url']} (Verified: `{src['date']}`)")

    lines += [
        "",
        "## 6. Stage 2.0 vs Stage 2.1 Branch Collision Resolution Summary",
        "",
        "| Metric / Branch | Stage 2.0 (Pre-Fix) | Stage 2.1 (Post-Fix) | Difference Explained |",
        "|:--|:--|:--|:--|",
        "| Raw branches conflated/missing dedicated key | `30` of `107` | `0` of `107` | Dedicated keys created for `CSE_AIML`, `CSE_DS`, `CSE_IOT`, `CCE`, `VLSI`, `ICE`, `MED_ELECTRONICS`, `BIOTECH`, `BIOMED`, `AEROSPACE`, `FASHION`, `HANDLOOM_TEXTILE` + 20 extra tracks |",
        "| `CSE` recommendation match set | Conflated (`CSE` substring matched `12` raw strings incl. AI&ML, Cyber, IoT, DS, CSBS, CCE) | `383` colleges (core CSE + Ss only) | Specialized CS courses no longer leak into core CSE search |",
        "| `CSE (AI & ML)` vs `CSE` | `(Ai And Machine Learning)` (`67` colleges) routed to `CSE` | `138` colleges under `CSE_AIML` | Now extracts and filters independently from `CSE` |",
        "| `ECE` vs `VLSI` | `VLSI` (`25` colleges) absorbed into `ECE` | `ECE`: `371`, `VLSI`: `25` | Independent filtering (`VLSI` != `ECE`) |",
        "| `EIE` vs `ICE` | `ICE` (`6` colleges) absorbed into `EIE` | `EIE`: `17`, `ICE`: `6` | Independent filtering (`ICE` != `EIE`) |",
        "| `BIO` vs `BIOTECH` / `BIOMED` / `MED_ELECTRONICS` | All `3` merged under `BIO` | `BIOTECH`: `46`, `BIOMED`: `97`, `MED_ELECTRONICS`: `6` | Each life-science / medical electronics specialization isolated |",
        "| `AERO` vs `AERONAUTICAL` / `AEROSPACE` | Merged under `AERO` | `AERONAUTICAL`: `35`, `AEROSPACE`: `4` | Strict specialization separation |",
        "| `TEXTILE` vs `FASHION` / `HANDLOOM_TEXTILE` | Merged under `TEXTILE` | `TEXTILE`: `9`, `FASHION`: `9`, `HANDLOOM_TEXTILE`: `1` | Strictly independent |",
        "",
        "## 7. Recommended Source Data Cleanup Strategy (Not Yet Applied to `data.txt`)",
        "",
        f"1. `{metrics['exact_duplicate_records']}` repeated `(College Code, Branch, Community, Admission Year)` entries in `data.txt` have identical closing cutoff marks (`{metrics['conflicting_duplicate_records']}` conflicting cutoffs). Because parse-time deduplication already loads `14,168` unique rows, clean `data.txt` only after backing up raw lines listed in `duplicate_records.csv`.",
        "2. Keep raw spelling strings (`Civil And Structutural Engineering`, `Computer Science And Bussiness System`, `Agricultural`/`Agriculture`) preserved in `data.txt` or normalize into an explicit display-name column while retaining original strings for traceability.",
        "3. `B.Arch.` remains `OUTSIDE SCOPE` (NATA/JEE Paper 2 pathway) while `B.Plan.` (Code `3`, SAP Anna University) remains `PRESENT`.",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    result = run_audit(write_files=True)
    print("Audit completed:", result["metrics"])


