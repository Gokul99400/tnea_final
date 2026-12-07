# Stage 8 Backup and Recovery Report

## Backup copy

An isolated backup copy was created in the session artifact area from:

- `data.txt`
- `data_cleaned.txt`
- `college_master.csv`
- `college_branch_mapping.csv`
- `knowledge_base/`
- `storage/`

No API secret was copied.

## Restoration verification

The copied ChromaDB and SQLite stores were opened independently:

- Restored Chroma chunk count: 202
- Restored lexical chunk count: 202
- Docker named-volume restart retained 202 Chroma chunks and 202 lexical chunks.
- Final Docker v3 image reused the populated named volume successfully.
- A one-sided missing-BM25 test triggered force reindex repair and restored both indexes.
- Backup source was not applied to the working index.

This verifies storage readability, but it does not create or replace a public backup destination or prove automated scheduling.
