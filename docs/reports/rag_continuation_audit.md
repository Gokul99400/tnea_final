# Saathi TNEA Stage 5 RAG Continuation Audit

## Scope

The existing `rag/` implementation was reused and completed. No RAG module was rebuilt from scratch.

| Module | Exists | Imports | Implemented | Tests | Passed | Integrated | Remaining work |
|---|---|---|---|---|---|---|---|
| `rag/__init__.py` | Yes | Yes | Package exports | Import smoke test | Yes | Yes | None |
| `rag/config.py` | Yes | Yes | Environment and chunk settings | RAG unit tests | Yes | Yes | Continue environment-specific review |
| `rag/document_parser.py` | Yes | Yes | PyMuPDF, TXT, Markdown, DOCX, HTML; headings/tables; low-text detection | Ingestion tests + parser suite | Yes | Ingestion | OCR engine remains external |
| `rag/chunking.py` | Yes | Yes | Section-aware, overlap, stable IDs | `test_rag_chunking.py` | Yes | Ingestion | Tune only with evidence |
| `rag/embedding_service.py` | Yes | Yes | E5 prefixes, batching, caching, dimension validation | `test_rag_embeddings.py` | Yes | Retrieval/Ingestion | Live model behavior verified locally |
| `rag/vector_store.py` | Yes | Yes | Persistent ChromaDB, filters, upsert/delete | `test_rag_vector_store.py` | Yes | Retrieval | Safe reindex verified |
| `rag/lexical_retriever.py` | Yes | Yes | SQLite FTS5/BM25 persistence | Retriever tests | Yes | Retrieval | None |
| `rag/reranker.py` | Yes | Yes | Optional reranker | Retriever tests | Yes | Disabled by config | CrossEncoder not enabled |
| `rag/retriever.py` | Yes | Yes | Dense, lexical, RRF, deduplication, year gates | `test_rag_retriever.py` | Yes | RAG service | Unsupported abstention still needs tuning |
| `rag/query_router.py` | Yes | Yes | Deterministic 8-route classification | `test_rag_query_router.py` | Yes | RAG/Stage 4 | Routing accuracy 77.78% |
| `rag/citation_formatter.py` | Yes | Yes | Citation validation and source formatting | `test_rag_citations.py` | Yes | Generation/UI | None |
| `rag/generation.py` | Yes | Yes | OpenRouter, fallback, abstention, citation checks | `test_rag_generation.py` (mocked) | Yes | RAG service | Live API not tested |
| `rag/ingestion.py` | Yes | Yes | Incremental SHA-256 ingestion/report/state | `test_rag_ingestion.py` | Yes | Admin/store | OCR-dependent B.Arch. source remains unindexed |
| `rag/rag_service.py` | Yes | Yes | Unified routing/retrieval/generation | Integration tests | Yes | `knowledge_service.py` | None |
| `rag/admin.py` | Yes | Yes | CLI inspect, ingest, reindex, archive, failed | Manual/CLI | Yes | Operations | None |
| `rag/evaluation/evaluate_rag.py` | Yes | Yes | Retrieval and offline grounded evaluation | Executed locally | Yes | Reporting | Generation quality not live-LLM measured |

## Key integration gaps closed

- `knowledge_service.py` now adapts the existing `RAGService`.
- `chatbot.py` sends policy, eligibility, procedure, document, and general TNEA follow-up intents to RAG.
- Exact structured college and cutoff paths remain on existing deterministic services.
- `app.py` now expands retrieved evidence with title, publisher, year, page, section, verification status, and source link.
- RAG fallbacks are exception-safe and do not break structured recommendations.

## Verification caveat

Offline evaluation used extracted documents and deterministic extractive generation. OpenRouter calls were not made, and no live answer quality is claimed.
