# Database & Storage Schema

Saathi uses flat structured datasets for TNEA college cutoffs/metadata and SQLite-backed storage for the RAG vector and lexical indexes.

## 1. Structured College & Cutoff Datasets (`data/`)

- `data/raw/data.txt`: Primary historical TNEA 2025 closing-cutoff records (`---`-delimited key-value blocks with `College Code`, `College Name and Location`, `District`, `Branch`, `Admission Year`, `Community`, `Closing Cutoff Mark`).
- `data/processed/data_cleaned.txt`: Deduplicated derivative of `data.txt` (exact duplicate records removed while preserving all unique `(College Code, Branch, Community, Admission Year, Closing Cutoff)` entries).
- `data/processed/college_master.csv`: Master college table keyed by `College Code` with district, address, enrichment fields, and audit verification status.
- `data/processed/college_branch_mapping.csv`: Audited `(College Code, Original Branch Name, Standardized Branch, Branch Code, Match Type)` mapping table.
- `data/processed/college_info.json`: JSON object (`{"colleges": [...]}`) keyed by `college_code` containing verified official websites (`official_website`, `website_verified`, `website_verification_sources`) and optional field-level verified metadata (`ownership`, `autonomous_status`, `tuition_fees`, `hostel_availability`, `placement_statistics`).

## 2. RAG Lexical Index (`data/database/lexical_fts.sqlite`)

Managed by `rag/lexical_retriever.py` using Python `sqlite3` (and overrideable via `RAG_LEXICAL_DB_PATH`).

- Stores chunked official TNEA document text and metadata (`chunk_id`, `document_id`, `document_title`, `admission_year`, `page_start`, `page_end`, `section_title`, `source_url`, `publisher`, `verification_status`, `active_status`, `text`) for BM25 lexical retrieval and metadata filtering.

## 3. RAG Vector Store (`data/database/chroma/chroma.sqlite3`)

Managed by `rag/vector_store.py` using `chromadb.PersistentClient` (and overrideable via `RAG_PERSIST_DIRECTORY`).

- Collection: `saathi_tnea_knowledge` (configurable via `RAG_COLLECTION`).
- Embedding model: `intfloat/multilingual-e5-small` (384-dimensional cosine embeddings).
- Stores chunk embeddings, documents, and verification/year metadata for dense semantic retrieval.

## 4. Ingestion State (`data/database/ingestion_state.json`)

Managed by `rag/ingestion.py` (and overrideable via `RAG_INGESTION_STATE_PATH`).

- Tracks ingested `document_id`, `sha256_hash`, metadata fingerprint, `chunks_count`, `status`, and `last_ingested_at` to support incremental updates without duplicating chunks.
