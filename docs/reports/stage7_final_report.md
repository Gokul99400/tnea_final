# Stage 7 Final Report

## Outcome

Stage 7 performed a repository, security, RAG, performance, and regression audit without rebuilding working functionality.

## Executed results

- Full unittest discovery: 232 tests passed.
- Chatbot harness: 1,200/1,200 passed.
- Conversation evaluation: 150 cases; intent accuracy 100%; entity exact-match proxy 90.91%.
- RAG rerun: Recall@5 91.01%, Recall@10 95.51%, MRR 79.95%, nDCG@10 79.25%, citation validity 100%.
- Stage 6 UI: 8/8 passed.
- Stage 7 security: 9/9 passed.
- Streamlit HTTP startup: 200.
- Dependency consistency: `pip check` found no broken requirements.

## Changes made

- Cleared the exposed local OpenRouter key.
- Added safe structured logging support.
- Removed full traceback logging from the conversational provider.
- Added explicit provider retry limit and bounded query input.
- Bounded RAG retrieval candidates and user query length.
- Added PDF page limits for marksheets and RAG ingestion.
- Added direct RAG dependencies to `requirements.txt`.
- Added Stage 7 security AppTests.

## Security

No additional exploitable vulnerability was reported by the dedicated security review. The previously exposed credential must be revoked externally.

## Data reliability

Local 2025 cutoffs remain explicitly unverified. Ownership/autonomous metadata remains limited. 2026 cutoff data remains unavailable. 2026 B.Arch. OCR material is excluded.

## Performance

Structured recommendations took 32.3 ms in the measured local run. BM25 retrieval took 3.55 ms, dense retrieval 107.64 ms, hybrid retrieval 61.46 ms. The cold embedding model load took 70.1355 s and query embedding took 23.414 s in the reported run.

## Release decision

Production deployment remains NO-GO until external key rotation and formal acceptance of official-data limitations. This stage does not claim that all vulnerabilities or production risks have been eliminated.
