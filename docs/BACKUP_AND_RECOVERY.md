# Backup and Recovery

Back up:

- `data/raw/data.txt`, `data/processed/data_cleaned.txt`, `data/processed/college_master.csv`, `data/processed/college_branch_mapping.csv`, `data/processed/college_info.json`
- `data/knowledge_base/`
- `data/database/chroma/`
- `data/database/lexical_fts.sqlite`
- `data/database/ingestion_state.json`
- `.env.example` and deployment templates (`Dockerfile`, `render.yaml`, `Procfile`, `.streamlit/config.toml`); never export secrets

Recommended schedule:

- College/RAG source data: weekly and before updates
- Vector/lexical indexes: daily or before reindexing
- Configuration: with every deployment

Restore only in a separate environment. Verify:

1. Required datasets load (`python scripts/startup_check.py`).
2. Chroma and BM25 counts match the backup baseline.
3. A representative policy query returns citations.
4. A college recommendation returns real records.
5. The 2025 historical warning remains visible.
