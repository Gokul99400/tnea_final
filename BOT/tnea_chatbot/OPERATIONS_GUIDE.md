# Operations guide

## Startup

Run `python start_production.py`.

Check:

- `python startup_check.py`
- Public endpoint: `GET /_stcore/health`

## Data updates

Update college data through the existing validated source workflow. Do not overwrite `data.txt` directly with unverified records.

## RAG updates

Run the existing admin ingest workflow against a copy of `knowledge_base/source_manifest.csv`, then back up and atomically replace the persistent indexes. Re-run RAG evaluation after reindexing.

## Monitoring

Monitor platform logs for structured `saathi` events, HTTP availability, memory/CPU, disk usage, RAG retrieval failures, and OpenRouter failures.

## Rollback

Keep the previous container image, dataset package, ChromaDB, SQLite index, and source manifest. Restore the previous image and copy persistent directories back under an isolated test path before switching traffic.
