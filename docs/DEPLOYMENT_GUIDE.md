# Deployment Guide

## 1. Streamlit Community Cloud

Saathi is compatible with Streamlit Community Cloud directly from the repository root:

- **Repository:** `Gokul99400/tnea_final`
- **Branch:** `main`
- **Main file path:** `app.py` (or `frontend/app.py`)
- **Python packages:** `requirements.txt`
- **System packages:** `packages.txt` (`tesseract-ocr` for scanned marksheet PDF OCR)
- **Secrets (`.streamlit/secrets.toml` / Cloud Secrets UI):**
  ```toml
  OPENROUTER_API_KEY = "your_openrouter_api_key_here"
  OPENROUTER_MODEL = "openai/gpt-4o-mini"
  ```

## 2. Docker & Render Deployment

`render.yaml` and `Dockerfile` are configured at the repository root:

| Setting | Value |
|---|---|
| Root Directory | `.` (repository root) |
| Runtime | Docker |
| Dockerfile Path | `./Dockerfile` |
| Health Check Path | `/_stcore/health` |
| Disk mount path | `/data` (5 GB recommended) |
| Instance recommendation | 2 GB RAM minimum; 4 GB recommended |
| Start command | `CMD ["python", "scripts/start_production.py"]` |
| Public port | Render-provided `PORT` (defaults to `10000`) |

Required environment variables (configured in `render.yaml` for `/data` persistence):

- `RAG_ENABLED=true`
- `RAG_PERSIST_DIRECTORY=/data/chroma`
- `RAG_LEXICAL_DB_PATH=/data/lexical_fts.sqlite`
- `RAG_INGESTION_STATE_PATH=/data/ingestion_state.json`
- `RAG_KNOWLEDGE_BASE_DIR=/app/data/knowledge_base`
- `RAG_COLLECTION=saathi_tnea_knowledge`
- `RAG_EMBEDDING_MODEL=intfloat/multilingual-e5-small`
- `RAG_RERANK_ENABLED=false`
- `RAG_CURRENT_ADMISSION_YEAR=2026`

Optional secrets (set only in platform Secret Manager or `.env`):

- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL`

## 3. First Deployment Initialization

On startup, `scripts/start_production.py` runs `scripts/startup_check.py`, starts Streamlit on `0.0.0.0:$PORT`, and initializes missing Chroma/BM25 indexes in the background from `data/knowledge_base/source_manifest.csv` without duplicating populated indexes.

## 4. Local Docker Commands

```bash
docker build -t saathi-tnea .
docker run --env-file .env -e PORT=10000 -p 10000:10000 saathi-tnea
```
