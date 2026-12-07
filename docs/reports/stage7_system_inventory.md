# Stage 7 System Inventory

## Architecture

- Streamlit entry point: `app.py`
- Conversation orchestration: `chatbot.py`, `conversation_state.py`, `conversation_router.py`, `entity_extractor.py`, `slot_filling.py`, `followup_resolver.py`
- Structured recommendations: `recommendation_engine.py`, `college_data_service.py`
- RAG: `rag/` modules for parsing, chunking, embeddings, ChromaDB, BM25, RRF, generation, ingestion, and evaluation
- External provider: OpenRouter through the OpenAI-compatible Python client
- Persistent data: `data.txt`, cleaned/master CSV and JSON files, ChromaDB, SQLite FTS5, ingestion state

## Data flow

Student input enters `app.py`, is passed to `chatbot.process_message`, updates `ConversationStateManager`, and is routed by deterministic Stage 4 logic. Exact college/cutoff intents use structured engines. Policy/document/procedure intents use `knowledge_service.RAGKnowledgeService`.

RAG flow: normalize and route query -> encode E5 query -> dense Chroma retrieval -> BM25 lexical retrieval -> RRF -> year/status filtering -> grounded extraction/generation -> citation validation.

## Cache and storage

- Streamlit session state holds per-browser-tab conversation/profile state.
- RAG service is cached at module level for reuse.
- ChromaDB persists in `storage/chroma`.
- Lexical FTS5 persists in `storage/lexical_fts.sqlite`.
- Ingestion state persists in `storage/ingestion_state.json`.

## Known limitations

- 2026 B.Arch. source still requires OCR.
- Unsupported-query abstention is not 100%.
- Local 2025 cutoff provenance is not independently verified.
- Ownership/autonomous metadata is not independently verified for every college.
- 2026 historical cutoff data is unavailable.
- Live OpenRouter verification was skipped because the local key was cleared.
