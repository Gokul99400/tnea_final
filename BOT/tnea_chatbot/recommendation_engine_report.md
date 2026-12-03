# Stage 3 recommendation engine report

Generated: 2026-12-02.

## Architecture

`recommendation_engine.py` is the centralized deterministic profile-validation, filtering, ranking, deduplication, and response-formatting service. `chatbot.filter_and_rank()` delegates to this module and preserves the existing chatbot state architecture.

## Verification

- Full unittest suite: **178 tests passed**.
- 1,200-query harness: **1,200 passed, 0 failed**.
- Branch, community, district, admission-year, metadata, and CBSE safeguards have executable tests.
- Real recommendation examples and scenario verification are stored in the generated CSV files.

## Ranking and cutoff safety

Ranking uses exact branch and district preferences, compatible historical cutoff difference, and only verified ownership/autonomous metadata. Missing metadata adds no score. No admission probability or guarantee is calculated. Historical comparisons use the local 2025 dataset with an explicit unverified provenance disclosure.

## Remaining limitations

- Ownership and autonomous status are not independently verified for every college.
- The 2025 cutoff provenance is not officially established.
- 2026 cutoff records are unavailable.
- This implementation is not claimed production-ready.
