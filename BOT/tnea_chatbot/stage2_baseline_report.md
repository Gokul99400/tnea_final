# Stage 2 baseline and data integrity report

Generated programmatically from `data.txt`; the source was not modified. Raw field values remain in the source and normalized values are stored separately in `data_normalized.csv`.

```json
{
  "source_file": "data.txt",
  "source_sha256": "29f05a526e61bd44476f50acfded7aa2b206210610b19287572a066890c2362f",
  "backup_sha256": "29f05a526e61bd44476f50acfded7aa2b206210610b19287572a066890c2362f",
  "raw_records": 14999,
  "exact_duplicate_records_removed_from_derivative": 830,
  "unique_records_after_exact_deduplication": 14169,
  "conflicting_duplicate_key_count": 0,
  "conflicting_duplicate_record_count": 0,
  "unique_college_codes": 397,
  "unique_college_names_and_locations": 397,
  "unique_college_branch_combinations": 3135,
  "distinct_raw_branch_names": 107,
  "admission_year_counts": {
    "2025": 14999
  },
  "community_counts": {
    "BC": 2671,
    "BCM": 2042,
    "MBC": 2653,
    "OC": 3309,
    "SC": 2524,
    "SCA": 1315,
    "ST": 485
  },
  "missing_field_counts": {
    "college_code": 0,
    "college_name": 0,
    "branch": 0,
    "district": 0,
    "cutoff": 0,
    "admission_year": 0,
    "community": 0
  },
  "invalid_cutoff_records": 0,
  "zero_cutoff_records": 0,
  "exact_duplicate_cutoff_records": 830,
  "cleaned_dataset_records": 14169,
  "cleaned_derivative_equivalence_check": "PASS",
  "preserved_college_branch_community_year_cutoff_rows": 14169,
  "cleaned_dataset_sha256": "f627c95582ce9c6559e4c93563db5b03e2624a9ae3f4764c0de1bdb787ee9718"
}
```
