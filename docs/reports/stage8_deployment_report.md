# Stage 8 Deployment Report

## Deployment status

Status: **READY WITH DOCUMENTED LIMITATIONS**

No public deployment URL was created. No cloud hosting or secret-manager credentials were available.

## Executed local smoke tests

- `startup_check.py`: core ready, recommendation ready, RAG ready, LLM unavailable.
- Streamlit production launcher: HTTP 200 on port 8511.
- Streamlit public `/_stcore/health` endpoint.
- Stage 8 tests: 5/5 passed.
- Stage 8/security/RAG targeted tests: 16/16 passed.
- RAG persisted counts: 202 vector, 202 lexical.
- RAG re-evaluation unchanged: Recall@5 91.01%, Recall@10 95.51%, MRR 79.95%, nDCG@10 79.25%, citation validity 100%.
- Final Docker build completed successfully.
- Final container returned HTTP 200 on `/_stcore/health`.
- Final container returned HTTP 200 for the public Streamlit page.
- Container persisted 202 Chroma chunks and 202 BM25 chunks.
- Container RAG query returned 3 citations and 5 retrieved chunks.
- Graceful stop returned container exit code 0.
- Final v3 image reused the Docker volume and returned 202/202 counts.
- Final v3 RAG query returned 3 citations.

## Configuration

- Entry point: `app.py`
- Launcher: `python start_production.py`
- Streamlit port: `PORT`
- Persistent data: `/data`
- Reranking: disabled

## Secret gate

No replacement OpenRouter credential was configured. LLM functionality is deliberately unavailable and must not block structured recommendations or RAG fallback.
