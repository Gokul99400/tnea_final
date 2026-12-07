"""Domain constants shared across Saathi TNEA modules."""

from __future__ import annotations

from typing import Dict, List


COMMUNITIES = ("OC", "BC", "BCM", "MBC", "SC", "SCA", "ST")
CANONICAL_COMMUNITIES = set(COMMUNITIES)

COMMUNITY_DISPLAY: Dict[str, str] = {
    "OC": "Open Category (OC)",
    "BC": "Backward Class (BC)",
    "BCM": "Backward Class Muslim (BCM)",
    "MBC": "Most Backward Class / MBC/DNC",
    "SC": "Scheduled Caste (SC)",
    "SCA": "SC Arunthathiyar (SCA)",
    "ST": "Scheduled Tribe (ST)",
}

DNA = "Data Not Available"
PROVENANCE_2025 = "UNVERIFIED HISTORICAL DATASET - ADMISSION YEAR 2025"

BROCHURE_2026_URL = "https://static.tneaonline.org/docs/2_Information_Brochure_2026.pdf"
SCHEDULE_2026_URL = "https://static.tneaonline.org/docs/TNEA_Tentative_Schedule_2026.pdf"
TNEA_PORTAL_URL = "https://www.tneaonline.org/"
ACTIVE_ELIGIBILITY_YEAR = 2026

# Structured community-wise minimum PCM average (%) verified from
# TNEA 2026 Information Brochure, Page 2 (PDF Page 3), Section 3.
COMMUNITY_MIN_PCM_2026: Dict[str, Dict[str, object]] = {
    "OC": {
        "official_label": "General Category (Open Competition / OC)",
        "min_percent": 45.0,
        "display_percent": "45.00%",
        "brochure_page": 2,
        "pdf_page": 3,
        "section": "Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    },
    "BC": {
        "official_label": "Backward Class (BC)",
        "min_percent": 40.0,
        "display_percent": "40.00%",
        "brochure_page": 2,
        "pdf_page": 3,
        "section": "Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    },
    "BCM": {
        "official_label": "Backward Class Muslim (BCM)",
        "min_percent": 40.0,
        "display_percent": "40.00%",
        "brochure_page": 2,
        "pdf_page": 3,
        "section": "Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    },
    "MBC": {
        "official_label": "MBC & DNC (Most Backward Class & Denotified Communities)",
        "min_percent": 40.0,
        "display_percent": "40.00%",
        "brochure_page": 2,
        "pdf_page": 3,
        "section": "Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    },
    "SC": {
        "official_label": "Scheduled Caste (SC)",
        "min_percent": 40.0,
        "display_percent": "40.00%",
        "brochure_page": 2,
        "pdf_page": 3,
        "section": "Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    },
    "SCA": {
        "official_label": "Scheduled Caste Arunthathiyars (SCA)",
        "min_percent": 40.0,
        "display_percent": "40.00%",
        "brochure_page": 2,
        "pdf_page": 3,
        "section": "Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    },
    "ST": {
        "official_label": "Scheduled Tribes (ST)",
        "min_percent": 40.0,
        "display_percent": "40.00%",
        "brochure_page": 2,
        "pdf_page": 3,
        "section": "Section 3 – Eligibility Rules (Qualifying Examinations and Eligibility)",
    },
}

# Verified Tamil Nadu district adjacency map (canonical 38 districts)
NEARBY_DISTRICTS: Dict[str, List[str]] = {
    "Ariyalur": ["Perambalur", "Cuddalore", "Thanjavur", "Tiruchirappalli"],
    "Chengalpattu": ["Chennai", "Kancheepuram", "Tiruvannamalai", "Viluppuram"],
    "Chennai": ["Chengalpattu", "Tiruvallur", "Kancheepuram"],
    "Coimbatore": ["Tiruppur", "Erode", "The Nilgiris", "Dindigul"],
    "Cuddalore": ["Viluppuram", "Kallakurichi", "Perambalur", "Ariyalur", "Mayiladuthurai"],
    "Dharmapuri": ["Krishnagiri", "Salem", "Tiruvannamalai", "Tirupathur"],
    "Dindigul": ["Madurai", "Theni", "Karur", "Tiruchirappalli", "Tiruppur", "Coimbatore"],
    "Erode": ["Coimbatore", "Tiruppur", "Salem", "Namakkal", "Karur", "The Nilgiris"],
    "Kallakurichi": ["Viluppuram", "Cuddalore", "Salem", "Tiruvannamalai", "Perambalur"],
    "Kancheepuram": ["Chennai", "Chengalpattu", "Tiruvallur", "Ranipet", "Tiruvannamalai"],
    "Kanniyakumari": ["Tirunelveli", "Tenkasi"],
    "Karur": ["Tiruchirappalli", "Namakkal", "Erode", "Tiruppur", "Dindigul"],
    "Krishnagiri": ["Dharmapuri", "Tirupathur", "Vellore"],
    "Madurai": ["Dindigul", "Theni", "Virudhunagar", "Sivagangai", "Tiruchirappalli"],
    "Mayiladuthurai": ["Cuddalore", "Tiruvarur", "Thanjavur", "Nagapattinam"],
    "Nagapattinam": ["Mayiladuthurai", "Tiruvarur", "Thanjavur"],
    "Namakkal": ["Salem", "Erode", "Karur", "Tiruchirappalli"],
    "Perambalur": ["Ariyalur", "Tiruchirappalli", "Salem", "Kallakurichi", "Cuddalore"],
    "Pudukkottai": ["Tiruchirappalli", "Thanjavur", "Sivagangai", "Ramanathapuram"],
    "Ramanathapuram": ["Sivagangai", "Pudukkottai", "Virudhunagar", "Thoothukudi"],
    "Ranipet": ["Vellore", "Tiruvallur", "Kancheepuram", "Tiruvannamalai"],
    "Salem": ["Dharmapuri", "Erode", "Namakkal", "Tiruchirappalli", "Perambalur", "Kallakurichi"],
    "Sivagangai": ["Madurai", "Pudukkottai", "Ramanathapuram", "Virudhunagar", "Tiruchirappalli"],
    "Tenkasi": ["Tirunelveli", "Virudhunagar", "Thoothukudi", "Kanniyakumari"],
    "Thanjavur": ["Tiruchirappalli", "Ariyalur", "Mayiladuthurai", "Tiruvarur", "Pudukkottai"],
    "The Nilgiris": ["Coimbatore", "Erode"],
    "Theni": ["Dindigul", "Madurai", "Virudhunagar"],
    "Thoothukudi": ["Tirunelveli", "Virudhunagar", "Ramanathapuram", "Tenkasi"],
    "Tiruchirappalli": ["Perambalur", "Ariyalur", "Thanjavur", "Pudukkottai", "Dindigul", "Karur", "Namakkal", "Salem"],
    "Tirunelveli": ["Tenkasi", "Thoothukudi", "Kanniyakumari", "Virudhunagar"],
    "Tirupathur": ["Vellore", "Krishnagiri", "Dharmapuri", "Tiruvannamalai"],
    "Tiruppur": ["Coimbatore", "Erode", "Karur", "Dindigul"],
    "Tiruvallur": ["Chennai", "Kancheepuram", "Ranipet", "Vellore"],
    "Tiruvannamalai": ["Vellore", "Ranipet", "Kancheepuram", "Chengalpattu", "Viluppuram", "Kallakurichi", "Dharmapuri", "Tirupathur"],
    "Tiruvarur": ["Thanjavur", "Mayiladuthurai", "Nagapattinam"],
    "Vellore": ["Ranipet", "Tirupathur", "Tiruvannamalai", "Tiruvallur"],
    "Viluppuram": ["Chengalpattu", "Tiruvannamalai", "Kallakurichi", "Cuddalore"],
    "Virudhunagar": ["Madurai", "Sivagangai", "Ramanathapuram", "Thoothukudi", "Tirunelveli", "Tenkasi", "Theni"],
}

# PDF and OCR processing limits
MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_PDF_PAGES = 100
OCR_DPI = 280
LOW_OCR_CONFIDENCE = 0.60
VERY_LOW_OCR_CONFIDENCE = 0.35
