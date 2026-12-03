# Backup and recovery

Back up:

- `data.txt`, `data_cleaned.txt`, `college_master.csv`, `college_branch_mapping.csv`
- `knowledge_base/`
- `rag_source_manifest.csv`
- `storage/chroma/`
- `storage/lexical_fts.sqlite`
- `storage/ingestion_state.json`
- `.env.example` and deployment templates; never export secrets

Recommended schedule:

- College/RAG source data: weekly and before updates
- Vector/lexical indexes: daily or before reindexing
- Configuration: with every deployment

Restore only in a separate environment. Verify:

1. Required datasets load.
2. Chroma and BM25 counts match the backup baseline.
3. A representative policy query returns citations.
4. A college recommendation returns real records.
5. The 2025 historical warning remains visible.
