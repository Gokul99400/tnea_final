# Operations Guide

## Startup

Run `python scripts/start_production.py` (or locally `streamlit run app.py` / `streamlit run frontend/app.py`).

Check:

- `python scripts/startup_check.py`
- Public endpoint: `GET /_stcore/health`

## Data Updates

Update college data through the validated `data_pipeline/stage2_data_audit.py` and `data_pipeline/branch_audit.py` workflow. Do not overwrite `data/raw/data.txt` directly with unverified records.

## RAG Updates

Run `python -m rag.admin ingest` (or `python scripts/rebuild_vector_store.py`) against `data/knowledge_base/source_manifest.csv`, then back up and atomically replace the persistent indexes. Re-run `python -m rag.evaluation.evaluate_rag` after reindexing.

## Monitoring

Monitor platform logs for structured `saathi` events (`config/logging_config.py`), HTTP availability, memory/CPU, disk usage, RAG retrieval failures, and OpenRouter failures.

## Rollback

Keep the previous container image, dataset package, ChromaDB, SQLite index, and source manifest. Restore the previous image and copy persistent directories back under an isolated test path before switching traffic.
