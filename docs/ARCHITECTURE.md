# Saathi TNEA Architecture

## Overview

Saathi is a deterministic-first TNEA (Tamil Nadu Engineering Admissions) counselling assistant built with Python and Streamlit, enhanced with hybrid RAG (ChromaDB + BM25) over official TNEA documents, PyMuPDF + Tesseract OCR marksheet extraction, and optional OpenRouter LLM responses for open-ended counselling questions.

## Design Principles

1. **Deterministic College Filtering & Ranking**: The LLM never selects, ranks, or invents colleges, codes, or closing cutoffs. All college recommendations come from `core/chatbot.py` and `core/recommendation_engine.py` backed by local historical records.
2. **Separation of Concerns**:
   - `config/`: Environment loading, `pathlib`-based path resolution, domain constants, and structured secret-safe logging.
   - `frontend/`: Pure Streamlit UI (`app.py`, `components/`, `styles/`) separated from business logic.
   - `core/`: Chatbot orchestration, conversation memory, intent routing, entity extraction, follow-up resolution, slot filling, cutoff calculation, eligibility rules, recommendation engine, and guided counselling flow.
   - `services/`: College metadata verification (`college_data_service.py`), RAG knowledge adapter (`knowledge_service.py`), and PDF/OCR marksheet service (`pdf_marksheet_service.py`).
   - `rag/`: Multi-format document parsing, chunking, E5 embeddings, ChromaDB vector store, SQLite FTS/BM25 lexical retriever, query routing, citation validation, and grounded generation.
   - `utils/`: Reusable PDF, OCR, text-cleaning, validation, and general helper functions.
   - `data_pipeline/`: Data quality auditing and branch coverage mapping scripts.
   - `scripts/`: Startup checks, production launcher, health server, conversation evaluation, vector store rebuild, and test runner.

## Request & Data Flow

```text
Student (Browser / Streamlit UI: app.py -> frontend/app.py)
   │
   ├─► Sidebar Marksheet Upload (frontend/components/marksheet_upload.py)
   │      └─► services/pdf_marksheet_service.py -> utils/pdf_utils.py + utils/ocr_utils.py
   │
   ├─► Guided Counselling Mode (core/counselling_flow.py)
   │      └─► core/cutoff_calculator.py + core/eligibility_engine.py + services/college_data_service.py
   │
   └─► Free-Form Chat Mode (core/chatbot.py)
          ├─► core/conversation_router.py + core/entity_extractor.py + core/followup_resolver.py
          ├─► core/conversation_memory.py + core/slot_filling.py
          ├─► Structured Search / Recommendations -> core/recommendation_engine.py
          ├─► Official Brochure Eligibility -> core/eligibility_engine.py
          └─► Policy / Document Q&A -> services/knowledge_service.py -> rag/rag_service.py
                 ├─► ChromaDB (data/database/chroma)
                 ├─► Lexical SQLite / BM25 (data/database/lexical_fts.sqlite)
                 └─► Grounded Generation + Citations (OpenRouter optional / extractive fallback)
```

## Primary Entry Points

- **Streamlit UI (Root)**: `streamlit run app.py`
- **Streamlit UI (Frontend Module)**: `streamlit run frontend/app.py`
- **Production Launcher (Docker / Render)**: `python scripts/start_production.py`
- **Startup Diagnostics**: `python scripts/startup_check.py`
- **Health Endpoint**: `python scripts/health_server.py`
