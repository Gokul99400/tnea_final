# Stage 7 RAG Quality Report

## Baseline and current evaluation

| Metric | Previous baseline | Stage 7 rerun | Change |
|---|---:|---:|---:|
| Recall@5 | 91.01% | 91.01% | 0.00 |
| Recall@10 | 95.51% | 95.51% | 0.00 |
| MRR | 79.95% | 79.95% | 0.00 |
| nDCG@10 | 79.25% | 79.25% | 0.00 |
| Citation validity | 100% | 100% | 0.00 |

No significant retrieval-quality regression was found.

## Current additional metrics

- Routing accuracy: 77.78%.
- Citation coverage: 100%.
- Evidence fact coverage: 84.55%.
- Unsupported abstention rate: 26.67%.
- Admission-year filter accuracy: 88.89%.
- Persistent vector chunks: 202.
- Persistent lexical chunks: 202.

## Evidence integrity

- Citations resolve from actual retrieved chunk metadata.
- Invalid generated citation IDs are removed.
- Source verification status, admission year, page range, section, and URL remain attached to source records.
- Archived sources remain distinguishable.
- Live LLM answer quality was not tested because the local API key was cleared.
- RAG generation tests use mocks/offline fallback and are not treated as live answer quality.

## Remaining quality risks

- Unsupported questions still need stronger abstention calibration.
- Admission-year and historical query routing has measurable misses.
- 2026 B.Arch. source is OCR-required and not indexed.
- Some dataset evidence rows need review rather than fabricated page facts.
