# Stage 7 Performance Report

## Runtime

- OS: Windows 11, build 10.0.26300
- Python: 3.13.5
- Virtual environment: project `.venv`
- Streamlit: 1.68.0
- ChromaDB: 1.5.9
- Sentence Transformers: 6.3.0

## Actual measurements

| Operation | Actual result |
|---|---:|
| Chatbot module import | 2.4198 s |
| Structured recommendation query | 32.3 ms |
| Initial embedding availability check/model load | 70.1355 s, embedding available |
| Query embedding | 23.414 s cold/labeled run |
| Dense Chroma retrieval | 107.64 ms |
| BM25 lexical retrieval | 3.55 ms |
| Hybrid retrieval | 61.46 ms |
| Python tracemalloc peak for embedding check | 899.03 MB |
| 1,200-case harness average | 78.56 ms/question |
| Streamlit HTTP readiness | HTTP 200 |

The embedding cold-load time is significant and should remain cached. Subsequent model calls use the loaded/cached object. Query embedding in this measured run remained slow, so it is reported as a cold/initial runtime measurement rather than a steady-state SLA.

## Cache and resource status

- RAG service/model instances are reused where possible.
- ChromaDB and lexical connections are persistent.
- Chroma index count: 202.
- Lexical index count: 202.
- Retrieval candidates are bounded by `RAG_MAX_RETRIEVAL_CANDIDATES=20`.
- Query text is bounded by `RAG_MAX_QUERY_CHARS=2000`.
- Marksheets are bounded to 15 MB.
- Marksheet PDFs are bounded to 100 pages.
- RAG ingestion PDFs are bounded to 150 pages.
- OpenRouter retries: 0 explicitly configured.

## Optimization applied

- Added direct RAG dependencies to `requirements.txt`.
- Added explicit provider retry disabling and timeout configuration.
- Bounded RAG candidate and input sizes.
- Bounded marksheet and ingestion page counts.
- Replaced full provider exception logging with safe event codes.

## Remaining performance risks

- Cold embedding model load is resource-intensive.
- The measured tracemalloc peak is not a complete RSS process measurement.
- Streamlit startup duration was verified by HTTP readiness but not independently timed end-to-end.
