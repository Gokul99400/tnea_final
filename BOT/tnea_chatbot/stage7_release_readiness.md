# Stage 7 Release Readiness

## Configuration checklist

- `.env.example` contains placeholders only.
- `.env` is ignored and the exposed key was cleared.
- The real key must be externally revoked and rotated.
- `requirements.txt` now includes direct RAG dependencies.
- Streamlit dual light/dark theme is configured.
- Persistent ChromaDB and SQLite paths are under `storage/`.
- Original and cleaned college datasets remain present.
- OpenRouter timeout is 15 seconds in the conversational provider and configurable for RAG.
- Explicit OpenRouter retries are 0.

## Backup and recovery

- Back up original `data.txt` before replacement.
- Back up cleaned/normalized CSV and `college_master.csv`.
- Back up `knowledge_base/` and `rag_source_manifest.csv`.
- Back up `storage/chroma/`, `storage/lexical_fts.sqlite`, and `storage/ingestion_state.json`.
- Restore a copy in an isolated environment and rerun ingestion/tests before replacing live files.
- No automated backup schedule or external redundancy was found.

## Release blockers

| Severity | Issue | Status | Blocking? |
|---|---|---|---|
| High | Previously exposed OpenRouter credential | Key cleared locally; external revocation/rotation required | Yes, for live OpenRouter use |
| Medium | 2026 B.Arch. brochure not OCR-indexed | Document excluded from RAG | Yes for B.Arch. RAG completeness, not for core chatbot |
| Medium | Unsupported RAG abstention 26.67% | Measured limitation | Not verified for production quality |
| Medium | 2025 cutoff provenance remains unverified | Explicitly disclosed | Yes for any claim of official 2025 cutoff authority |
| Medium | 2026 cutoff data unavailable | Explicitly disclosed | Yes for 2026 cutoff calculations |

## Readiness decision

Release readiness is **NO-GO for production deployment** until the credential is externally rotated and the remaining official-data/OCR limitations are either resolved or formally accepted. Core local structured functionality is usable and regression-tested.
