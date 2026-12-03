"""Structured college information, district intelligence, data quality audit,
and integrated recommendation/details/comparison services for Saathi TNEA.
"""

from datetime import datetime
import json
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

DATA_DIR = Path(__file__).resolve().parent
COLLEGE_INFO_FILE = DATA_DIR / "college_info.json"
DNA = "Data Not Available"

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


def get_nearby_districts(district: Optional[str]) -> List[str]:
    """Return genuinely adjacent Tamil Nadu districts (excluding self)."""
    if not district:
        return []
    return list(NEARBY_DISTRICTS.get(district, []))


def load_college_info(path: Optional[Path] = None) -> Dict[str, Dict]:
    """Load structured college_info.json keyed by TNEA college code."""
    target = path or COLLEGE_INFO_FILE
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "colleges" in data:
            return {str(c["college_code"]): c for c in data["colleges"] if c.get("college_code")}
        if isinstance(data, list):
            return {str(c["college_code"]): c for c in data if c.get("college_code")}
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items()}
    except Exception:
        return {}
    return {}


def _is_available(val) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return val.strip() not in {"", DNA, "N/A", "Unknown"}
    if isinstance(val, dict):
        return any(_is_available(v) for v in val.values())
    if isinstance(val, list):
        return len(val) > 0
    return True


def _format_fee_summary(fees) -> str:
    if not _is_available(fees):
        return DNA
    if isinstance(fees, dict):
        parts = []
        if _is_available(fees.get("annual_tuition_fee")):
            parts.append(str(fees["annual_tuition_fee"]))
        if _is_available(fees.get("notes")):
            parts.append(f"({fees['notes']})")
        return " ".join(parts) if parts else DNA
    return str(fees)


def _format_hostel_summary(hostel) -> str:
    if not _is_available(hostel):
        return DNA
    if isinstance(hostel, dict):
        avail = hostel.get("available")
        status = "Available" if avail is True else ("Not Available" if avail is False else DNA)
        fee = hostel.get("annual_hostel_fee")
        if _is_available(fee):
            return f"{status} ({fee})"
        return status
    return str(hostel)


def _format_placement_summary(plac) -> Tuple[str, str, str, str, str]:
    """Return (pct, avg_or_median, highest, recruiters, year_and_intern)."""
    if not isinstance(plac, dict) or not _is_available(plac):
        return DNA, DNA, DNA, DNA, DNA
    pct = str(plac.get("placement_percentage") or DNA)
    avg = str(plac.get("average_package") or plac.get("median_package") or DNA)
    if _is_available(plac.get("median_package")) and _is_available(plac.get("average_package")):
        avg = f"Avg: {plac['average_package']} | Median: {plac['median_package']}"
    elif _is_available(plac.get("median_package")) and not _is_available(plac.get("average_package")):
        avg = f"Median: {plac['median_package']}"
    high = str(plac.get("highest_package") or DNA)
    recs = plac.get("recruiters")
    rec_str = ", ".join(recs[:6]) if isinstance(recs, list) and recs else DNA
    yr = str(plac.get("academic_year") or DNA)
    return pct, avg, high, rec_str, yr


class CollegeDataQualityService:
    """Data quality, source tracking, freshness, and integrity checks."""

    @staticmethod
    def audit(
        all_records: List[Dict],
        college_info: Dict[str, Dict],
        raw_record_count: Optional[int] = None,
        max_age_days: int = 365,
    ) -> Dict:
        cutoff_codes = {str(r.get("code", "")).strip() for r in all_records if r.get("code")}
        info_codes = set(college_info.keys())

        invalid_codes = sorted(
            c for c in info_codes if not re.fullmatch(r"\d{1,6}", c) or c not in cutoff_codes
        )
        missing_info_codes = sorted(cutoff_codes - info_codes)

        # Detect raw duplicates by counting (code, branch, community, year)
        seen = set()
        dedup_collisions = 0
        for r in all_records:
            k = (r.get("code"), r.get("branch"), r.get("community"), r.get("year"))
            if k in seen:
                dedup_collisions += 1
            seen.add(k)

        verified_count = 0
        unverified_count = 0
        placement_count = 0
        fee_count = 0
        hostel_count = 0
        stale_records = []
        missing_fields = {
            "official_website": 0,
            "contact_details": 0,
            "ownership": 0,
            "autonomous_status": 0,
            "tuition_fees": 0,
            "hostel_availability": 0,
            "placement_statistics": 0,
        }
        district_anomalies = []
        now = datetime(2026, 12, 2)

        for code, entry in college_info.items():
            status = entry.get("verification_status", "unverified")
            if status in {"verified", "partial"}:
                verified_count += 1
            else:
                unverified_count += 1

            for field in missing_fields:
                if not _is_available(entry.get(field)):
                    missing_fields[field] += 1

            if _is_available(entry.get("placement_statistics")):
                placement_count += 1
            if _is_available(entry.get("tuition_fees")):
                fee_count += 1
            if _is_available(entry.get("hostel_availability")):
                hostel_count += 1

            vdate = entry.get("verification_date")
            if _is_available(vdate):
                try:
                    dt = datetime.strptime(str(vdate), "%Y-%m-%d")
                    if (now - dt).days > max_age_days:
                        stale_records.append(code)
                except ValueError:
                    stale_records.append(code)

            if entry.get("data_quality_note"):
                district_anomalies.append(f"{code}: {entry['data_quality_note']}")

        return {
            "total_colleges_cutoff_dataset": len(cutoff_codes),
            "total_colleges_info_db": len(info_codes),
            "raw_duplicates_removed_at_parse": (raw_record_count - len(all_records)) if raw_record_count else 0,
            "in_memory_duplicate_keys": dedup_collisions,
            "invalid_college_codes": invalid_codes,
            "missing_from_info_db": missing_info_codes,
            "verified_colleges": verified_count,
            "unverified_colleges": unverified_count,
            "colleges_with_placement_data": placement_count,
            "colleges_with_fee_info": fee_count,
            "colleges_with_hostel_info": hostel_count,
            "missing_field_counts": missing_fields,
            "stale_records": stale_records,
            "district_anomalies": district_anomalies,
        }


class CollegeDetailsService:
    """Enriched single-college profile formatter backed by college_info.json + data.txt."""

    @staticmethod
    def build_profile_markdown(
        code: str,
        cutoff_records: List[Dict],
        college_info: Dict[str, Dict],
        short_name_fn,
        community_display: Dict[str, str],
    ) -> str:
        if not cutoff_records and code not in college_info:
            return f"No records found for college code `{code}`."

        info = college_info.get(str(code), {})
        full_name = info.get("address") or (cutoff_records[0].get("name", "Unknown") if cutoff_records else "Unknown")
        name = info.get("college_name") or short_name_fn(full_name)
        district = info.get("district") or (cutoff_records[0].get("district", DNA) if cutoff_records else DNA)
        year = cutoff_records[0].get("year", "2025") if cutoff_records else "2025"

        ownership = info.get("ownership") if _is_available(info.get("ownership")) else DNA
        autonomous = info.get("autonomous_status") if _is_available(info.get("autonomous_status")) else DNA
        website = info.get("official_website") if _is_available(info.get("official_website")) else DNA
        contact = info.get("contact_details") if _is_available(info.get("contact_details")) else DNA
        fees = _format_fee_summary(info.get("tuition_fees"))
        hostel = _format_hostel_summary(info.get("hostel_availability"))
        pct, avg_pkg, high_pkg, recruiters, plac_yr = _format_placement_summary(info.get("placement_statistics"))
        plac_obj = info.get("placement_statistics") if isinstance(info.get("placement_statistics"), dict) else {}
        intern_info = str(plac_obj.get("internship_info") or DNA)

        sources = info.get("source_urls") or []
        v_date = info.get("verification_date") or DNA
        v_status = info.get("verification_status", "unverified")

        lines = [
            f"## 🏫 {name} (Code: `{code}`)",
            "",
            "| Attribute | Value |",
            "|:----------|:------|",
            f"| **College Code** | `{code}` |",
            f"| **Address** | {full_name} |",
            f"| **District** | {district} |",
            f"| **Ownership Type** | {ownership} |",
            f"| **Autonomous Status** | {autonomous} |",
            f"| **Official Website** | {website} |",
            f"| **Contact Info** | {contact} |",
            f"| **Tuition Fees** | {fees} |",
            f"| **Hostel** | {hostel} |",
            f"| **Placement Rate** | {pct} |",
            f"| **Average / Median Package** | {avg_pkg} |",
            f"| **Highest Package** | {high_pkg} |",
            f"| **Top Recruiters** | {recruiters} |",
            f"| **Internships** | {intern_info} |",
            f"| **Placement Year / Verification** | {plac_yr} (`{v_status}`, verified: {v_date}) |",
            "",
        ]
        if info.get("data_quality_note"):
            lines.append(f"> ⚠️ **Data Quality Note:** {info['data_quality_note']}\n")
        if sources:
            lines.append("**Verified Sources:** " + " | ".join(sources))
            lines.append("")

        if cutoff_records:
            lines += [
                "---",
                "",
                f"### 📚 Branch-wise Closing Cutoff Marks (TNEA {year})",
                "",
            ]
            branch_map: Dict[str, List] = {}
            for r in cutoff_records:
                branch_map.setdefault(r.get("branch", "Unknown"), []).append(r)

            for branch in sorted(branch_map.keys()):
                rows = branch_map[branch]
                lines.append(f"**{branch}**")
                lines.append("| Community | Closing Cutoff |")
                lines.append("|:----------|---------------:|")
                for row in sorted(rows, key=lambda x: x.get("community", "")):
                    co = row.get("cutoff")
                    comm = row.get("community", "?")
                    co_str = f"{co:g}" if co is not None else DNA
                    comm_d = community_display.get(comm, comm)
                    lines.append(f"| {comm_d} | {co_str} |")
                lines.append("")
        else:
            lines.append(f"*Branch cutoffs: {DNA}*")

        lines.append(
            f"> *Cutoff data is from TNEA {year}. Fields marked `{DNA}` are not verified in the local database.*"
        )
        return "\n".join(lines)


class CollegeComparisonService:
    """Compare 2 or 3 colleges side-by-side using college_info.json + data.txt."""

    @staticmethod
    def compare_multiple(
        codes: List[str],
        find_by_code_fn,
        college_info: Dict[str, Dict],
        short_name_fn,
        community_display: Dict[str, str],
        branch_map: Dict,
        branch_filter: Optional[str] = None,
    ) -> str:
        cols = []
        for code in codes[:3]:
            recs = find_by_code_fn(code)
            info = college_info.get(str(code), {})
            if not recs and not info:
                continue
            name = info.get("college_name") or (short_name_fn(recs[0].get("name", code)) if recs else code)
            cols.append((str(code), name, recs, info))

        if len(cols) < 2:
            return "Could not load verified records for at least two colleges to compare."

        headers = " | ".join(name for _, name, _, _ in cols)
        sep = "|".join(":--------" for _ in cols)
        lines = [
            "## 🔍 College Comparison",
            "",
            f"| Feature | {headers} |",
            f"|:--------|{sep}|",
            "| **College Code** | " + " | ".join(f"`{c}`" for c, _, _, _ in cols) + " |",
            "| **District** | " + " | ".join(str(i.get("district") or (r[0].get("district", DNA) if r else DNA)) for _, _, r, i in cols) + " |",
            "| **Ownership** | " + " | ".join(str(i.get("ownership") or DNA) for _, _, _, i in cols) + " |",
            "| **Autonomous** | " + " | ".join(str(i.get("autonomous_status") or DNA) for _, _, _, i in cols) + " |",
            "| **Website** | " + " | ".join(str(i.get("official_website") or DNA) for _, _, _, i in cols) + " |",
            "| **Tuition Fees** | " + " | ".join(_format_fee_summary(i.get("tuition_fees")) for _, _, _, i in cols) + " |",
            "| **Hostel** | " + " | ".join(_format_hostel_summary(i.get("hostel_availability")) for _, _, _, i in cols) + " |",
            "| **Placements** | " + " | ".join(_format_placement_summary(i.get("placement_statistics"))[0] for _, _, _, i in cols) + " |",
            "| **Avg / Median Pkg** | " + " | ".join(_format_placement_summary(i.get("placement_statistics"))[1] for _, _, _, i in cols) + " |",
            "| **Highest Package** | " + " | ".join(_format_placement_summary(i.get("placement_statistics"))[2] for _, _, _, i in cols) + " |",
            "| **Branches Offered** | " + " | ".join(str(len({x.get('branch') for x in r})) for _, _, r, _ in cols) + " |",
            "",
        ]

        all_branches = sorted({x.get("branch") for _, _, r, _ in cols for x in r if x.get("branch")})
        if branch_filter:
            entry = branch_map.get(branch_filter, {})
            exact_raw = entry.get("exact_raw")
            if exact_raw:
                allowed = {x.strip().lower() for x in exact_raw}
                all_branches = [b for b in all_branches if b.strip().lower() in allowed]
            else:
                kws = entry.get("data", [branch_filter.lower()])
                all_branches = [b for b in all_branches if any(kw in b.lower() for kw in kws)]

        def cutoff_map(recs):
            m: Dict[str, Dict[str, Optional[float]]] = {}
            for r in recs:
                m.setdefault(r.get("branch", ""), {})[r.get("community", "")] = r.get("cutoff")
            return m

        cmaps = [cutoff_map(r) for _, _, r, _ in cols]
        if all_branches:
            lines += [
                "### Cutoff Comparison (TNEA 2025)",
                "",
                f"| Branch (Community) | {headers} |",
                "|:-------------------|" + "|".join("----------:" for _ in cols) + "|",
            ]
            for branch in all_branches[:15]:
                for comm in ["OC", "BC", "MBC", "SC", "BCM", "SCA", "ST"]:
                    vals = [cm.get(branch, {}).get(comm) for cm in cmaps]
                    if any(v is not None for v in vals):
                        val_strs = " | ".join(f"{v:g}" if v is not None else "—" for v in vals)
                        comm_d = community_display.get(comm, comm)
                        lines.append(f"| {branch} ({comm_d}) | {val_strs} |")

        lines += [
            "",
            f"> *Fields marked `{DNA}` are not verified in the local database. Historical TNEA 2025 cutoffs are estimates, not guarantees.*",
        ]
        return "\n".join(lines)


class CollegeRecommendationService:
    """Verified classification & priority-matching helpers for recommendations."""

    @staticmethod
    def get_verified_ownership(code: str, college_info: Dict[str, Dict]) -> Optional[str]:
        entry = college_info.get(str(code), {})
        if entry.get("verification_status") not in {"verified", "partial"} or not entry.get("source_urls"):
            return None
        val = entry.get("ownership")
        if _is_available(val):
            # Map "Private" -> "Self Financing" internally when needed, or return exact
            return str(val)
        return None

    @staticmethod
    def get_verified_autonomous(code: str, college_info: Dict[str, Dict]) -> Optional[bool]:
        entry = college_info.get(str(code), {})
        if entry.get("verification_status") not in {"verified", "partial"} or not entry.get("source_urls"):
            return None
        val = entry.get("autonomous_status")
        if val == "Autonomous":
            return True
        if val == "Non-Autonomous":
            return False
        return None

    @staticmethod
    def priority_match_notes(code: str, priorities: List[str], college_info: Dict[str, Dict]) -> List[str]:
        """Return ONLY verified matches for student priorities — never fabricate support."""
        if not priorities or "No specific preference" in priorities:
            return []
        info = college_info.get(str(code), {})
        notes: List[str] = []
        for p in priorities:
            p_l = p.lower()
            if "hostel" in p_l:
                h = info.get("hostel_availability")
                if isinstance(h, dict) and h.get("available") is True:
                    notes.append("Hostel verified")
            elif "fee" in p_l:
                if _is_available(info.get("tuition_fees")):
                    notes.append(f"Fees: {_format_fee_summary(info.get('tuition_fees'))}")
            elif "placement" in p_l:
                pct, avg, _, _, yr = _format_placement_summary(info.get("placement_statistics"))
                if pct != DNA or avg != DNA:
                    notes.append(f"Placements ({yr}): {pct}, {avg}")
            elif "internship" in p_l:
                plac = info.get("placement_statistics")
                if isinstance(plac, dict) and _is_available(plac.get("internship_info")):
                    notes.append("Internship support verified")
        return notes
