# Saathi TNEA Stage 5 RAG Implementation Report

## Summary

Stage 5 completed the existing RAG implementation and connected it to Stage 4 conversational intelligence. This report describes actual executed ingestion, storage, evaluation, and regression results.

## Existing work reused

- Existing RAG package and all module interfaces under `rag/`.
- Existing PyMuPDF and multi-format parser.
- Existing section-aware chunking, E5 embedding service, ChromaDB, SQLite FTS5, RRF retrieval, citation formatting, and OpenRouter generator.
- Existing Stage 4 conversation state/router and structured recommendation/cutoff engine.

## New changes

- Added a concrete `RAGKnowledgeService` adapter to `knowledge_service.py`.
- Wired policy, eligibility, counselling, document, and follow-up intents to RAG in `chatbot.py`.
- Preserved exact college and exact cutoff routing on structured services.
- Added expandable RAG evidence rendering in `app.py`.
- Added/activated RAG unit tests and offline evaluation deliverables.

## Source documents

The manifest contains 11 records:

- 5 active 2026 TNEA documents: `OFFICIALLY_VERIFIED`
- 6 historical/Anna University documents: `ARCHIVED`
- `tnea_2026_barch_brochure` is officially labeled but OCR-required and is not indexed.

The 2025 counselling procedure filename contains `2024`, but the manifest and state preserve the admission year as 2025. No filename discrepancy was silently used to change admission-year metadata.

The TNEA 2026 B.Arch. PDF has low embedded-text quality (34 pages, 33 low-text pages), so it remains `OCR_REQUIRED` and excluded until OCR is provided.

## Ingestion

- Chunking: 400 characters, 60-character overlap, 480-token model limit.
- Indexed chunks: 202.
- Vector chunks: 202.
- Lexical chunks: 202.
- SHA-256 duplicate detection: implemented and verified by incremental ingestion.
- Incremental state: `storage/ingestion_state.json`.
- Stable chunk IDs, page ranges, headings, sections, and source metadata are preserved.
- Empty/corrupt text is blocked; OCR-required PDFs are not indexed.

## Embedding and vector storage

- Model: `intfloat/multilingual-e5-small`
- E5 query prefix: `query: `
- E5 document prefix: `passage: `
- Verified output dimension: 384
- Batch generation: supported
- Model caching: supported by one loaded model instance
- ChromaDB collection: `saathi_tnea_knowledge`
- Persistent storage: `storage/chroma`
- Restart persistence: verified
- Metadata and year/status filtering: implemented
- CrossEncoder reranking: disabled by default

## Retrieval

- Dense vector retrieval: active
- BM25 SQLite FTS5 lexical retrieval: active
- Reciprocal Rank Fusion: active
- Candidate deduplication: active
- Admission-year filtering: active
- Exact cutoff and college queries: not sent to vector retrieval

## Stage 4 integration

The RAG service is called through `knowledge_service.py` for factual Stage 4 policy/document/procedure/follow-up intents. Exact college searches and cutoff calculations continue to use the structured recommendation/cutoff services.

## Citations

- Citation validation: 100% valid in the offline evaluation.
- All generated citations are resolved to retrieved chunk metadata.
- Source display includes title, publisher, admission year, page range, section, verification status, and URL.
- Historical documents remain distinguished from active 2026 documents.

## Retrieval evaluation

From the executed offline evaluation of 108 valid unique JSONL questions:

| Metric | Result |
|---|---:|
| Recall@5 | 91.01% |
| Recall@10 | 95.51% |
| MRR | 79.95% |
| nDCG@10 | 79.25% |
| Routing accuracy | 77.78% |
| Citation validity | 100% |
| Citation coverage | 100% |
| Admission-year filtering accuracy | 88.89% |
| Unsupported abstention rate | 26.67% |
| Evidence fact coverage | 84.55% |

CrossEncoder reranking was disabled; no reranking benefit was claimed.

## Tests

- Unit discovery: 215 tests passed.
- RAG focused tests: 10 tests passed.
- Existing 1,200-case chatbot harness: 1,200/1,200 passed.
- Stage 4 conversation suite is included in unit discovery.
- RAG generation tests use mocks and do not make paid API calls.

## Streamlit

Streamlit startup was verified over HTTP on port 8505 with a 200 response. RAG evidence expands under a source section, and RAG-disabled/unavailable behavior leaves structured recommendations available.

## Live API versus mocked API

- Live OpenRouter calls: not performed.
- RAG generation tests: mocked/offline.
- Evaluation generation: extractive deterministic fallback, not live LLM.
- Missing-key, timeout, rate-limit, and exception handling: implemented in the existing generator.

## Remaining limitations

- The 2026 B.Arch. brochure needs OCR before indexing.
- Unsupported-query abstention is below 100% and requires evidence/threshold tuning.
- Admission-year routing/filtering is not perfect in all edge cases.
- Routing accuracy is 77.78% and should be improved through further deterministic and evaluation work.
- Live answer faithfulness and OpenRouter availability were not production-tested.
- Production readiness is not claimed.
