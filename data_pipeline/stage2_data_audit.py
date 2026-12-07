"""Generate Stage 2 data-quality artifacts without modifying source datasets."""

from __future__ import annotations

import collections
import csv
import hashlib
import json
import math
import re
import shutil
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config.settings import (
    AUDITS_DATA_DIR,
    COLLEGE_INFO_PATH,
    COLLEGE_MASTER_PATH,
    DEFAULT_CLEANED_DATA_FILE,
    DEFAULT_RAW_DATA_FILE,
    PROCESSED_DATA_DIR,
    PROJECT_ROOT,
)

ROOT = PROJECT_ROOT
SOURCE = DEFAULT_RAW_DATA_FILE
BACKUP = DEFAULT_RAW_DATA_FILE.with_name("data_original_backup.txt")
SEPARATOR = "---"
SOURCE_URL_UNAVAILABLE = "Unavailable: source URL is not recorded in data.txt"


def split_source(text: str) -> list[str]:
    return re.split(r"\r?\n-{3,}\r?\n", text)


def parse_fields(chunk: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in chunk.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        result[key.strip()] = value.strip()
    return result


def normalized(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> dict:
    source_bytes = SOURCE.read_bytes()
    raw_text = source_bytes.decode("utf-8-sig")
    raw_hash = hashlib.sha256(source_bytes).hexdigest()
    if BACKUP.exists():
        backup_hash = hashlib.sha256(BACKUP.read_bytes()).hexdigest()
        source_bytes_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
        if backup_hash != source_bytes_hash:
            raise RuntimeError("Existing source backup does not match data.txt; refusing to overwrite it.")
    else:
        shutil.copy2(SOURCE, BACKUP)

    chunks = split_source(raw_text)
    records: list[dict] = []
    row_chunks: list[tuple[int, str, dict]] = []
    source_line = 1
    for chunk_index, chunk in enumerate(chunks, start=1):
        f = parse_fields(chunk)
        if not f.get("College Code"):
            source_line += chunk.count("\n") + 1
            continue
        raw_cutoff = f.get("Closing Cutoff Mark", "")
        try:
            cutoff = float(raw_cutoff) if raw_cutoff else None
        except (ValueError, TypeError):
            cutoff = None
        record = {
            "source_record_index": len(records) + 1,
            "source_chunk_index": chunk_index,
            "source_line": source_line,
            "college_code": f.get("College Code", ""),
            "college_name_location": f.get("College Name and Location", ""),
            "district": f.get("District", ""),
            "branch": f.get("Branch", ""),
            "branch_code": f.get("Branch Code", ""),
            "year": f.get("Admission Year", ""),
            "community": f.get("Community", ""),
            "cutoff_raw": raw_cutoff,
            "cutoff": cutoff,
            "fields": f,
        }
        records.append(record)
        row_chunks.append((chunk_index, chunk, record))
        source_line += chunk.count("\n") + 1

    primary_keys = ["college_code", "branch", "community", "year"]
    exact_keys: dict[tuple, dict] = {}
    key_cutoffs: dict[tuple, dict[Any, list[dict]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    exact_duplicates: list[dict] = []
    cleaning_log: list[dict] = []
    kept_chunk_indexes: set[int] = set()
    normalized_rows: list[dict] = []

    for rec, (chunk_index, chunk, _) in zip(records, row_chunks):
        identity = tuple(normalized(rec[k]) for k in primary_keys)
        cutoff_identity = rec["cutoff"] if rec["cutoff"] is not None else normalized(rec["cutoff_raw"])
        exact_key = identity + (cutoff_identity,)
        key_cutoffs[identity][cutoff_identity].append(rec)
        if exact_key in exact_keys:
            first = exact_keys[exact_key]
            exact_duplicates.append({
                "College Code": rec["college_code"],
                "Branch Name": rec["branch"],
                "Community": rec["community"],
                "Admission Year": rec["year"],
                "Closing Cutoff": rec["cutoff_raw"],
                "First Source Record Index": first["source_record_index"],
                "Duplicate Source Record Index": rec["source_record_index"],
                "First Source Line": first["source_line"],
                "Duplicate Source Line": rec["source_line"],
                "Source File": SOURCE.name,
            })
            cleaning_log.append({
                "Operation": "REMOVE_EXACT_DUPLICATE_FROM_DERIVATIVE",
                "Source Record Index": rec["source_record_index"],
                "Source Line": rec["source_line"],
                "Retained Record Index": first["source_record_index"],
                "Key": " | ".join(str(rec[k]) for k in primary_keys),
                "Cutoff": rec["cutoff_raw"],
                "Source File": SOURCE.name,
                "Result": "Removed from data_cleaned.txt only; source is preserved",
            })
        else:
            exact_keys[exact_key] = rec
            kept_chunk_indexes.add(chunk_index)

        normalized_rows.append({
            "Source Record Index": rec["source_record_index"],
            "College Code Raw": rec["college_code"],
            "College Code Normalized": normalized(rec["college_code"]),
            "College Name and Location Raw": rec["college_name_location"],
            "District Raw": rec["district"],
            "District Normalized": normalized(rec["district"]),
            "Branch Raw": rec["branch"],
            "Branch Normalized": normalized(rec["branch"]),
            "Community Raw": rec["community"],
            "Community Normalized": normalized(rec["community"]).upper(),
            "Admission Year Raw": rec["year"],
            "Admission Year Normalized": normalized(rec["year"]),
            "Closing Cutoff Raw": rec["cutoff_raw"],
            "Closing Cutoff Numeric": rec["cutoff"],
        })

    conflicts: list[dict] = []
    conflicting_keys = {key for key, values in key_cutoffs.items() if len(values) > 1}
    for identity in conflicting_keys:
        for values in key_cutoffs[identity].values():
            for rec in values:
                conflicts.append({
                    "College Code": rec["college_code"], "Branch Name": rec["branch"],
                    "Community": rec["community"], "Admission Year": rec["year"],
                    "Closing Cutoff": rec["cutoff_raw"], "Source Record Index": rec["source_record_index"],
                    "Source Line": rec["source_line"], "Source File": SOURCE.name,
                })

    # Preserve all non-record preamble chunks and every retained original record chunk.
    cleaned_chunks = []
    for chunk_index, chunk in enumerate(chunks, start=1):
        if chunk_index not in {idx for idx, _, _ in row_chunks} or chunk_index in kept_chunk_indexes:
            cleaned_chunks.append(chunk)
    cleaned_text = "\n---\n".join(cleaned_chunks).rstrip() + "\n"
    DEFAULT_CLEANED_DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_CLEANED_DATA_FILE.write_text(cleaned_text, encoding="utf-8")

    cleaned_rows = []
    for chunk in split_source(cleaned_text):
        fields = parse_fields(chunk)
        if not fields.get("College Code"):
            continue
        try:
            cutoff_identity = float(fields.get("Closing Cutoff Mark", ""))
        except (ValueError, TypeError):
            cutoff_identity = "INVALID:" + fields.get("Closing Cutoff Mark", "")
        cleaned_rows.append(tuple(normalized(fields.get(k, "")) for k in [
            "College Code", "Branch", "Community", "Admission Year"
        ]) + (cutoff_identity,))
    derivative_equivalent = set(cleaned_rows) == set(exact_keys) and len(cleaned_rows) == len(exact_keys)
    if not derivative_equivalent:
        raise RuntimeError("Cleaned derivative failed exact source-key equivalence checks.")

    # Load the existing college enrichment as an unverified local source, not as official proof.
    info_path = COLLEGE_INFO_PATH
    info = {}
    if info_path.exists():
        payload = json.loads(info_path.read_text(encoding="utf-8"))
        info = {str(c.get("college_code", "")): c for c in payload.get("colleges", [])}

    by_code: dict[str, list[dict]] = collections.defaultdict(list)
    branches_by_code: dict[str, set[str]] = collections.defaultdict(set)
    name_to_codes: dict[str, set[str]] = collections.defaultdict(set)
    code_to_names: dict[str, set[str]] = collections.defaultdict(set)
    for rec in records:
        code = rec["college_code"]
        by_code[code].append(rec)
        branches_by_code[code].add(rec["branch"])
        code_to_names[code].add(rec["college_name_location"])
        name_to_codes[normalized(rec["college_name_location"])].add(code)

    master_rows = []
    verification_rows = []
    for code, recs in sorted(by_code.items(), key=lambda item: (not item[0].isdigit(), int(item[0]) if item[0].isdigit() else item[0])):
        source_rec = recs[0]
        enrichment = info.get(code, {})
        source_urls = enrichment.get("source_urls") or ([enrichment.get("official_website")] if enrichment.get("official_website") else [])
        source_urls = [str(u) for u in source_urls if u]
        conflict_name = len(code_to_names[code]) > 1
        name_code_collision = len(name_to_codes[normalized(source_rec["college_name_location"])]) > 1
        data_status = "CONFLICTING INFORMATION" if conflict_name else "DATASET ONLY"
        master_rows.append({
            "College Code": code,
            "College Name": enrichment.get("college_name") or source_rec["college_name_location"],
            "Dataset College Name and Location": source_rec["college_name_location"],
            "District": source_rec["district"],
            "Address": enrichment.get("address") or "Unavailable as a separate field in data.txt",
            "Ownership": enrichment.get("ownership") or "Data Not Available",
            "Autonomous Status": enrichment.get("autonomous_status") or "Data Not Available",
            "Institution Type": enrichment.get("institution_type") or "Data Not Available",
            "Available Branches": "; ".join(sorted(branches_by_code[code], key=str.casefold)),
            "Data Source": "data.txt" + ("; college_info.json (local enrichment; not independently verified)" if enrichment else ""),
            "Source URL": "; ".join(source_urls) if source_urls else "Unavailable",
            "Admission Year": "; ".join(sorted({r["year"] for r in recs})),
            "Last Verified Date": "Unavailable: no independent verification performed by this audit",
            "Verification Status": data_status,
            "Same Normalized Name Has Multiple Codes": "Yes" if name_code_collision else "No",
        })
        verification_rows.append({
            "College Code": code,
            "Dataset Name and Location": source_rec["college_name_location"],
            "Dataset District": source_rec["district"],
            "Local JSON Ownership": enrichment.get("ownership") or "Data Not Available",
            "Local JSON Autonomous Status": enrichment.get("autonomous_status") or "Data Not Available",
            "Local JSON Verification Claim": enrichment.get("verification_status") or "Unavailable",
            "Local JSON Verification Date": enrichment.get("verification_date") or "Unavailable",
            "Source URLs Recorded Locally": "; ".join(source_urls) if source_urls else "Unavailable",
            "Audit Verification Status": "DATASET ONLY",
            "Findings": "Local source fields were recorded; college details were not independently confirmed against official sources in this audit run.",
            "Code Has Multiple Names": "Yes" if conflict_name else "No",
            "Normalized Name Has Multiple Codes": "Yes" if name_code_collision else "No",
        })

    valid_communities = {"OC", "BC", "BCM", "MBC", "SC", "SCA", "ST"}
    cutoff_quality = []
    cutoff_missing = []
    year_summary: dict[str, list[float]] = collections.defaultdict(list)
    community_counts: collections.Counter = collections.Counter()
    for rec in records:
        cutoff = rec["cutoff"]
        issues = []
        if not rec["college_code"]: issues.append("missing_college_code")
        if not rec["branch"]: issues.append("missing_branch")
        if not rec["community"]: issues.append("missing_community")
        if not rec["year"]: issues.append("missing_admission_year")
        if not rec["district"]: issues.append("missing_district")
        if not rec["cutoff_raw"]:
            issues.append("missing_cutoff")
        elif cutoff is None:
            issues.append("invalid_cutoff_non_numeric")
        elif not math.isfinite(cutoff):
            issues.append("invalid_cutoff_non_finite")
        elif not 0 <= cutoff <= 200:
            issues.append("cutoff_out_of_range")
        elif cutoff == 0:
            issues.append("zero_cutoff_review")
        if rec["community"] and rec["community"].upper() not in valid_communities:
            issues.append("invalid_community")
        if not rec["cutoff_raw"]:
            cutoff_missing.append({
                "College Code": rec["college_code"], "Branch": rec["branch"],
                "Community": rec["community"], "Admission Year": rec["year"],
                "Raw Cutoff": rec["cutoff_raw"], "Source Record Index": rec["source_record_index"],
                "Source File": SOURCE.name,
            })
        if cutoff is not None and math.isfinite(cutoff) and 0 <= cutoff <= 200:
            year_summary[rec["year"]].append(cutoff)
        community_counts[rec["community"] or "Missing"] += 1
        cutoff_quality.append({
            "Source Record Index": rec["source_record_index"],
            "College Code": rec["college_code"], "College Name and Location": rec["college_name_location"],
            "District": rec["district"], "Branch": rec["branch"], "Community": rec["community"],
            "Admission Year": rec["year"], "Raw Closing Cutoff": rec["cutoff_raw"],
            "Numeric Closing Cutoff": cutoff,
            "Status": "PASS" if not issues else "NEEDS REVIEW",
            "Issues": "; ".join(issues) if issues else "None",
            "Source URL": SOURCE_URL_UNAVAILABLE,
        })

    AUDITS_DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)
    write_csv(AUDITS_DATA_DIR / "duplicate_records.csv", exact_duplicates, ["College Code", "Branch Name", "Community", "Admission Year", "Closing Cutoff", "First Source Record Index", "Duplicate Source Record Index", "First Source Line", "Duplicate Source Line", "Source File"])
    write_csv(AUDITS_DATA_DIR / "conflicting_duplicates.csv", conflicts, ["College Code", "Branch Name", "Community", "Admission Year", "Closing Cutoff", "Source Record Index", "Source Line", "Source File"])
    write_csv(AUDITS_DATA_DIR / "cleaning_log.csv", cleaning_log, ["Operation", "Source Record Index", "Source Line", "Retained Record Index", "Key", "Cutoff", "Source File", "Result"])
    write_csv(PROCESSED_DATA_DIR / "data_normalized.csv", normalized_rows, list(normalized_rows[0]) if normalized_rows else [])
    write_csv(COLLEGE_MASTER_PATH, master_rows, list(master_rows[0]) if master_rows else [])
    write_csv(AUDITS_DATA_DIR / "college_verification_report.csv", verification_rows, list(verification_rows[0]) if verification_rows else [])
    write_csv(AUDITS_DATA_DIR / "cutoff_data_quality_report.csv", cutoff_quality, list(cutoff_quality[0]) if cutoff_quality else [])
    write_csv(AUDITS_DATA_DIR / "cutoff_conflicts.csv", conflicts, ["College Code", "Branch Name", "Community", "Admission Year", "Closing Cutoff", "Source Record Index", "Source Line", "Source File"])
    write_csv(AUDITS_DATA_DIR / "cutoff_missing_records.csv", cutoff_missing, ["College Code", "Branch", "Community", "Admission Year", "Raw Cutoff", "Source Record Index", "Source File"])

    year_rows = [{
        "Admission Year": year, "Valid Cutoff Record Count": len(values),
        "Minimum Cutoff": min(values) if values else "",
        "Maximum Cutoff": max(values) if values else "",
        "Source URL": SOURCE_URL_UNAVAILABLE,
    } for year, values in sorted(year_summary.items())]
    write_csv(AUDITS_DATA_DIR / "cutoff_year_summary.csv", year_rows, ["Admission Year", "Valid Cutoff Record Count", "Minimum Cutoff", "Maximum Cutoff", "Source URL"])
    write_csv(AUDITS_DATA_DIR / "cutoff_community_summary.csv", [
        {"Community": c, "Record Count": n, "Admission Years": "; ".join(sorted({r['year'] for r in records if r['community'] == c})), "Source URL": SOURCE_URL_UNAVAILABLE}
        for c, n in sorted(community_counts.items())
    ], ["Community", "Record Count", "Admission Years", "Source URL"])

    exact_unique = len(exact_keys)
    summary = {
        "source_file": SOURCE.name,
        "source_sha256": raw_hash,
        "backup_sha256": hashlib.sha256(BACKUP.read_bytes()).hexdigest(),
        "raw_records": len(records),
        "exact_duplicate_records_removed_from_derivative": len(exact_duplicates),
        "unique_records_after_exact_deduplication": exact_unique,
        "conflicting_duplicate_key_count": len(conflicting_keys),
        "conflicting_duplicate_record_count": len(conflicts),
        "unique_college_codes": len(by_code),
        "unique_college_names_and_locations": len({normalized(r['college_name_location']) for r in records}),
        "unique_college_branch_combinations": len({(r['college_code'], r['branch']) for r in records}),
        "distinct_raw_branch_names": len({r['branch'] for r in records if r['branch']}),
        "admission_year_counts": {k: sum(1 for r in records if r['year'] == k) for k in sorted({r['year'] for r in records})},
        "community_counts": dict(sorted(community_counts.items())),
        "missing_field_counts": {
            field: sum(not r[value] for r in records)
            for field, value in [("college_code", "college_code"), ("college_name", "college_name_location"), ("branch", "branch"), ("district", "district"), ("cutoff", "cutoff_raw"), ("admission_year", "year"), ("community", "community")]
        },
        "invalid_cutoff_records": sum("invalid_cutoff" in row["Issues"] or "cutoff_out_of_range" in row["Issues"] for row in cutoff_quality),
        "zero_cutoff_records": sum(r["cutoff"] == 0 for r in records if r["cutoff"] is not None),
        "exact_duplicate_cutoff_records": len(exact_duplicates),
        "cleaned_dataset_records": exact_unique,
        "cleaned_derivative_equivalence_check": "PASS",
        "preserved_college_branch_community_year_cutoff_rows": len(cleaned_rows),
        "cleaned_dataset_sha256": hashlib.sha256(DEFAULT_CLEANED_DATA_FILE.read_bytes()).hexdigest(),
    }
    report_path = ROOT / "docs" / "reports" / "stage2_baseline_report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        "# Stage 2 baseline and data integrity report\n\n"
        "Generated programmatically from `data.txt`; the source was not modified. Raw field values remain in the source and normalized values are stored separately in `data_normalized.csv`.\n\n"
        "```json\n" + json.dumps(summary, indent=2, ensure_ascii=False) + "\n```\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary


if __name__ == "__main__":
    main()

