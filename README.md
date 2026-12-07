# Saathi – AI-Powered TNEA Engineering College Counselling Assistant

An intelligent counselling assistant designed to help students explore Tamil Nadu Engineering Admissions (TNEA) college options through their cutoff marks, community, preferred branch, district, Class 12 marksheet PDF/OCR extraction, and official TNEA document Q&A (RAG).

> **Design rule:** The LLM never picks or ranks colleges. All filtering, ranking, tiering, comparison, eligibility checks, and cutoff math run in deterministic Python over local structured datasets and official brochure rules.

---

## Project Structure

```text
tnea_final/
├── app.py                              # Root Streamlit entry point (delegates to frontend/app.py)
├── requirements.txt                    # Python dependencies
├── packages.txt                        # System packages for Streamlit Cloud (tesseract-ocr)
├── Dockerfile                          # Production container build (Python 3.13 + CPU Torch + Tesseract)
├── .dockerignore
├── render.yaml                         # Render deployment manifest
├── Procfile                            # Process entry point
├── .env.example                        # Environment variable template
├── .gitignore
├── .streamlit/
│   └── config.toml                     # Streamlit light/dark theme configuration
│
├── config/                             # Centralized settings, domain constants, and logging
│   ├── __init__.py
│   ├── settings.py
│   ├── constants.py
│   └── logging_config.py
│
├── frontend/                           # Streamlit UI layer
│   ├── __init__.py
│   ├── app.py                          # Primary Streamlit UI orchestrator
│   ├── components/
│   │   ├── __init__.py
│   │   ├── sidebar.py
│   │   ├── college_cards.py
│   │   ├── chat_interface.py
│   │   └── marksheet_upload.py
│   └── styles/
│       └── custom.css
│
├── core/                               # Deterministic counselling, chatbot, and ML/ranking logic
│   ├── __init__.py
│   ├── chatbot.py
│   ├── counselling_flow.py
│   ├── conversation_memory.py
│   ├── conversation_router.py
│   ├── entity_extractor.py
│   ├── followup_resolver.py
│   ├── slot_filling.py
│   ├── cutoff_calculator.py
│   ├── eligibility_engine.py
│   └── recommendation_engine.py
│
├── services/                           # Domain & external integration services
│   ├── __init__.py
│   ├── college_data_service.py
│   ├── knowledge_service.py
│   └── pdf_marksheet_service.py
│
├── rag/                                # Hybrid RAG (ChromaDB + BM25 + E5 + citations)
│   ├── __init__.py
│   ├── admin.py
│   ├── chunking.py
│   ├── citation_formatter.py
│   ├── config.py
│   ├── document_parser.py
│   ├── embedding_service.py
│   ├── generation.py
│   ├── ingestion.py
│   ├── lexical_retriever.py
│   ├── query_router.py
│   ├── rag_service.py
│   ├── reranker.py
│   ├── retriever.py
│   ├── vector_store.py
│   └── evaluation/
│       ├── evaluate_rag.py
│       └── rag_golden_dataset.jsonl
│
├── utils/                              # Shared PDF, OCR, text-cleaning, validation, and helper utilities
│   ├── __init__.py
│   ├── pdf_utils.py
│   ├── ocr_utils.py
│   ├── text_cleaner.py
│   ├── validators.py
│   └── helpers.py
│
├── data/
│   ├── raw/                            # Original TNEA cutoff source & reference files
│   ├── processed/                      # Cleaned datasets, college master, branch mapping, college_info.json
│   │   └── audits/                     # Data quality and branch coverage audit CSVs
│   ├── knowledge_base/                 # Official 2026 & archived TNEA PDFs + source_manifest.csv
│   └── database/                       # Persistent local ChromaDB & SQLite BM25 stores (gitignored)
│
├── data_pipeline/                      # Offline data cleaning, website verification, and branch audit scripts
│   ├── __init__.py
│   ├── branch_audit.py
│   ├── finalize_deliverables.py
│   ├── integrate_chatbot_db.py
│   └── stage2_data_audit.py
│
├── scripts/                            # Startup checks, production server, health check, QA audit, test runner
│   ├── __init__.py
│   ├── startup_check.py
│   ├── start_production.py
│   ├── health_server.py
│   ├── evaluate_conversations.py
│   ├── qa_audit_reconcile.py
│   ├── rebuild_vector_store.py
│   └── run_tests.py
│
├── tests/                              # Unit, integration, OCR, RAG, security, UI, and deployment tests
│   ├── __init__.py
│   ├── data/                           # Test question datasets and evaluation fixtures
│   └── test_*.py
│
├── logs/                               # Runtime log directory (logs/*.log gitignored)
└── docs/                               # Architecture, schema, data sources, ops & deployment docs
    ├── ARCHITECTURE.md
    ├── DATABASE_SCHEMA.md
    ├── DATA_SOURCES.md
    ├── DEPLOYMENT_GUIDE.md
    ├── BACKUP_AND_RECOVERY.md
    ├── OPERATIONS_GUIDE.md
    ├── PRODUCTION_ENVIRONMENT.md
    ├── WEBSITE_VERIFICATION_SUMMARY.md
    └── reports/                        # Historical stage audit reports and CSV artifacts
```

---

## Key Features

- **TNEA Cutoff Calculator:** Calculates `Maths + (Physics / 2) + (Chemistry / 2)` for Tamil Nadu State Board, vocational cutoff calculations, and preliminary/official normalized handling for CBSE/ICSE/other boards.
- **Verified Official College Websites:** Audited all `469` TNEA colleges (`433 / 469` verified active websites = `92.32%`: `334` `MATCH`, `99` `UPDATED`; `36` unresolved: `2` `NEEDS REVIEW`, `33` `BROKEN`, `1` `NOT FOUND`) and integrated `364 / 397` cutoff colleges into `data/processed/college_info.json` and `data/processed/college_master.csv` (see [docs/WEBSITE_VERIFICATION_SUMMARY.md](docs/WEBSITE_VERIFICATION_SUMMARY.md)).
- **Intelligent College Recommendations & 4-Tier Zero-Match Fallback (`build_zero_match_fallback`):** Filters and ranks colleges by cutoff, community (`OC`, `BC`, `BCM`, `MBC`, `SC`, `SCA`, `ST`), district (all `38` canonical districts), 25+ branch groups, strict guided ownership/autonomous matching, and student priorities. When exact matches are `0`, runs deterministic 4-tier progressive relaxation across college types (Tier 1), geographically adjacent Tamil Nadu districts via `NEARBY_DISTRICTS` (Tier 2), alternative eligible branches (Tier 3), and historical cutoff gap benchmarks (Tier 4), paired with verified official website links.
- **Conversational AI, State Machine & One-Tap Refinements:** Guides users cleanly through a multi-turn state lifecycle (`COLLECTING` -> `CONFIRMATION` -> `RECOMMENDED`) with full skip/any alias support (`Any`, `nil`, `none`, `skip`), profile snapshot preservation, contextual follow-ups (`compare 1 and 2`, `more`), and one-tap post-recommendation refinements (`Show Private ECE in Chennai`, `Expand to nearby districts`, `Show other branches at 132`). Optional OpenRouter (`OPENROUTER_API_KEY`) fallback handles general open-ended questions.
- **Official Document RAG:** Hybrid semantic (ChromaDB + `multilingual-e5-small`) and lexical (BM25 over SQLite) retrieval with year filtering, source citations, and abstention guards.
- **Marksheet PDF Upload & OCR:** Extracts PCM marks from native PDFs via PyMuPDF and scanned PDFs via Tesseract OCR (`pytesseract`), with manual edit & confirmation controls.
- **Eligibility Engine:** Official 2026 TNEA brochure-backed PCM eligibility checks with page/section citations.

---

## Quick Start (Local Development)

### 1. Create and Activate a Virtual Environment

```powershell
python -m venv .venv
.\.venv\Scripts\activate
```

### 2. Install Dependencies

```bash
python -m pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

For scanned PDF OCR locally, install [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) and ensure `tesseract` is on `PATH` (or set `TESSERACT_CMD`).

### 3. Configure Environment Variables

```powershell
Copy-Item .env.example .env
```

Edit `.env` to optionally add your `OPENROUTER_API_KEY`. All college search, cutoff calculation, eligibility rules, comparison, and document retrieval work even without an OpenRouter key.

### 4. Run Startup Check & Launch Streamlit

```bash
python scripts/startup_check.py
streamlit run app.py
```

Or run the modular frontend entry point directly:

```bash
streamlit run frontend/app.py
```

Open `http://localhost:8501`.

---

## Testing & Verification Commands

Run the full `298`-test suite from the project root:

```bash
python -m unittest discover -s tests -t . -v
```

Or via the test runner script:

```bash
python scripts/run_tests.py
```

Run guided counselling flow, fallback, and one-tap refinement regression tests (`15` tests):

```bash
python -m unittest tests/test_counselling_flow.py -v
```

Run website & deliverable QA reconciliation and targeted validation tests:

```powershell
python scripts/qa_audit_reconcile.py
python -m unittest tests/test_official_website_verification.py -v
```

Syntax / compilation check:

```bash
python -m compileall -q config core services frontend rag utils data_pipeline scripts tests app.py
```

Rebuild/verify RAG indexes:

```bash
python scripts/rebuild_vector_store.py
```

---

## Deployment

- **Streamlit Community Cloud:** Point the app to `app.py` (or `frontend/app.py`) at the repository root. `requirements.txt` and `packages.txt` are at the root.
- **Docker / Render:** Configured via root `Dockerfile`, `render.yaml`, `Procfile`, and `scripts/start_production.py`. See [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md).

---

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Database & Storage Schema](docs/DATABASE_SCHEMA.md)
- [Data Sources & Provenance](docs/DATA_SOURCES.md)
- [Official College Website Verification Summary](docs/WEBSITE_VERIFICATION_SUMMARY.md)
- [Deployment Guide](docs/DEPLOYMENT_GUIDE.md)
- [Production Environment](docs/PRODUCTION_ENVIRONMENT.md)
- [Operations Guide](docs/OPERATIONS_GUIDE.md)
- [Backup and Recovery](docs/BACKUP_AND_RECOVERY.md)

---

### LinkedIn Showcase

A complete LinkedIn showcase package for **TNEA Saarthi** is available under [data/linkedin_showcase/](data/linkedin_showcase/), including the professional PowerPoint presentation, mobile-friendly 4:5 LinkedIn carousel PDF, AI-narrated product demo video, individual website screenshots, slide exports, voiceover audio, English subtitles, and narration script.

| Deliverable | File |
|---|---|
| Final Demo Video | [TNEA_Saarthi_Final_Voiceover.mp4](data/linkedin_showcase/TNEA_Saarthi_Final_Voiceover.mp4) |
| Voiceover Audio | [TNEA_Saarthi_Voiceover.mp3](data/linkedin_showcase/TNEA_Saarthi_Voiceover.mp3) |
| Background Music | [audio_assets/background_music.mp3](data/linkedin_showcase/audio_assets/background_music.mp3) |
| Subtitles | [subtitles.srt](data/linkedin_showcase/subtitles.srt) |
| Narration Script | [TNEA_Saarthi_Voiceover_Script.txt](data/linkedin_showcase/TNEA_Saarthi_Voiceover_Script.txt) |
| PowerPoint | [TNEA_Saarthi_LinkedIn_Showcase.pptx](data/linkedin_showcase/TNEA_Saarthi_LinkedIn_Showcase.pptx) |
| Carousel PDF | [TNEA_Saarthi_LinkedIn_Carousel.pdf](data/linkedin_showcase/TNEA_Saarthi_LinkedIn_Carousel.pdf) |

Additional showcase assets:
- **Original Screen Recording (No Voiceover):** [TNEA_Saarthi_Demo.mp4](data/linkedin_showcase/TNEA_Saarthi_Demo.mp4)
- **Individual 1080p Website Screenshots:** [data/linkedin_showcase/screenshots/](data/linkedin_showcase/screenshots/) (`01_homepage.png` – `06_final_screen.png`)
- **Exported Presentation Slide Images:** [data/linkedin_showcase/slides/](data/linkedin_showcase/slides/) (`slide_01.png` – `slide_06.png`)
- **LinkedIn Post Caption & Guide:** [linkedin_caption.txt](data/linkedin_showcase/linkedin_caption.txt) · [Showcase README](data/linkedin_showcase/README.md)

#### Demo Video Specifications
- **60-second product demonstration** (`60.53s`) covering homepage, AI chatbot Q&A, TNEA cutoff calculation, college/branch discovery, and official 2026 eligibility guidance.
- **Indian English AI narration** (`en-IN-PrabhatNeural`) synchronized directly with the live application walkthrough.
- **Synchronized English subtitles** burned into the video and exported separately as [subtitles.srt](data/linkedin_showcase/subtitles.srt).
- **1920 × 1080 resolution** (`16:9` widescreen) at **30 FPS** (`H.264` MP4).
- **Subtle background music** mixed below the primary voiceover track with sidechain ducking for clear mobile playback.

---

## Disclaimer

Saathi is an educational project intended to assist students in exploring TNEA counselling information. Historical 2025 cutoff values are reference data only and do not guarantee admission. Always verify admission rules and cutoffs against official TNEA/DoTE publications.
