# Saathi TNEA Stage 2 closure report

Generated: 2026-12-02.

## Acceptance status

**Stage 2 is ready to begin Stage 3 work**, but the college metadata and 2025 cutoff provenance remain explicitly unverified limitations. The project is not claimed production-ready.

## Exact measured issues and fixes

- PyMuPDF was missing from the active `.venv` despite `requirements.txt`; installed `PyMuPDF 1.28.2` and verified `fitz` compatibility.
- The missing dependency caused the PDF test import failure and the Streamlit render failures; focused PDF/AppTest and full suite reruns pass.
- Added explicit ownership/autonomous unavailable-data explanations in recommendation responses.
- Full unittest suite: **159 tests passed, 0 failed**.
- Harness: **1,200/1,200** classified with no unexplained zero results.
  - PASS_WITH_VERIFIED_RESULTS: 1092
  - PASS_WITH_UNAVAILABLE_METADATA_EXPLANATION: 89
  - PASS_WITH_VALID_NO_RESULTS: 19
  - UNEXPECTED_ZERO_RESULTS: 0
  - INCORRECT_RESULTS: 0
  - BRANCH_EXTRACTION_FAILURE: 0

## Data

- Raw records: 14,999; unique records: 14,169; duplicates removed: 830; conflicts: 0.
- College codes: 397; college-branch combinations: 3,135.
- Source and backup are byte-identical.
- 2025 cutoff records remain isolated; no 2026 records exist.
- Cutoff provenance: **UNVERIFIED HISTORICAL DATASET - ADMISSION YEAR 2025**.

## Branch mapping

- 79 branch IDs and 107 raw strings.
- 61 of 63 audited titles have dataset coverage; ETE and B.Arch. are correctly out-of-scope.

## Remaining limitations

- 397 colleges need independent official ownership/autonomous/institution-type verification.
- Record-by-record 2025 cutoff provenance is unresolved.
- School/academic equivalence labels remain NEEDS VERIFICATION where evidence is unavailable.
