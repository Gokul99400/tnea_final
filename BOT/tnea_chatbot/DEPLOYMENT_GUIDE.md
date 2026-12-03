# Deployment guide

## Exact Render checklist

| Setting | Value |
|---|---|
| Git branch | `main` |
| Root Directory | `BOT/tnea_chatbot` |
| Runtime | Docker |
| Dockerfile Path | `./Dockerfile` |
| Health Check Path | `/_stcore/health` |
| Disk mount path | `/data` |
| Disk size | 5 GB minimum recommendation |
| Instance recommendation | At least 2 GB RAM; 4 GB recommended |
| Region recommendation | Singapore or nearest available India-compatible region |
| Start command | Not required; Dockerfile `CMD ["python", "start_production.py"]` |
| Public port | Render-provided `PORT` |

Required environment-variable names:

- `RAG_ENABLED=true`
- `RAG_PERSIST_DIRECTORY=/data/chroma`
- `RAG_LEXICAL_DB_PATH=/data/lexical_fts.sqlite`
- `RAG_INGESTION_STATE_PATH=/data/ingestion_state.json`
- `RAG_KNOWLEDGE_BASE_DIR=/app/knowledge_base`
- `RAG_COLLECTION=saathi_tnea_knowledge`
- `RAG_EMBEDDING_MODEL=intfloat/multilingual-e5-small`
- `RAG_RERANK_ENABLED=false`
- `RAG_CURRENT_ADMISSION_YEAR=2026`

Optional secret:

- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL`

Do not put the API key in `render.yaml`, Dockerfile, environment example, Git, or reports.

## First deployment initialization

On first start, `start_production.py` checks Chroma and BM25 counts:

- If both are populated, it reuses the disk indexes.
- If either index is missing or empty, it runs safe incremental ingestion from `knowledge_base/source_manifest.csv`.
- If only one index is missing, it force-reindexes both stores once.
- It does not duplicate populated indexes or delete a populated side.

## Recommended platform

Use a VPS or Render with a persistent mounted disk. Render is the primary reproducible template; a VPS is the fallback for full control. Ephemeral hosts are not suitable for the prebuilt ChromaDB index without an external volume or rebuild process.

## Runtime

- Python 3.13
- Streamlit entry point: `app.py`
- Production launcher: `python start_production.py`
- Streamlit port: Render-assigned `PORT`
- Public health check: `/_stcore/health`
- Docker: `docker build -t saathi-tnea .`
- Local container: `docker run --env-file .env -e PORT=10000 -p 10000:10000 saathi-tnea`

## Secrets

Set `OPENROUTER_API_KEY` in the platform secret manager only. The old credential must be revoked outside source control. If no replacement exists, leave it unset; structured recommendations remain enabled and RAG generation uses extractive fallback.

## Persistent paths

- `/data/chroma`
- `/data/lexical_fts.sqlite`
- `/data/ingestion_state.json`

Mount at least 5 GB under `/data` on a persistent volume.

## Health checks

- Public Streamlit health endpoint: `/_stcore/health`
- Custom readiness diagnostics are not required for public routing.
