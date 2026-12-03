# Stage 8 Deployment Audit

## Deployment decision

Status: **READY WITH DOCUMENTED LIMITATIONS**

Core local functionality is reproducible and deployment templates exist. Public deployment is not claimed because no hosting credentials or external domain were provided and the OpenRouter credential remains unreplaced.

## Platform assessment

Primary: Render with a Docker web service and persistent disk.

Fallback: VPS/cloud VM for complete control of `/data`, ChromaDB, BM25, logs, backups, and HTTPS.

Render is suitable for a small Streamlit service, but persistent storage and model startup must remain on mounted storage. A free/ephemeral host is unsuitable for this RAG index.

## Readiness gates

| Gate | Result |
|---|---|
| Security | Core key removed; external old-key revocation not confirmed |
| Dependencies | Reproducible manifest; `pip check` passed |
| Structured data | `data.txt` and college master present |
| RAG persistence | Chroma 202; BM25 202 |
| Health | Startup and ready endpoints passed locally |
| Public hosting | Not deployed; credentials/domain unavailable |
| Docker build | Completed successfully |
| Public Streamlit port | Render-assigned `PORT`; container bound `0.0.0.0` |
| Public health path | `/_stcore/health` |
| First-start index init | Implemented and tested |
| Populated index reuse | Implemented and tested |
| Restart persistence | Docker volume: 202 vector / 202 lexical |
| Graceful shutdown | Container exit code: 0 |
| Docker build | `saathi-tnea-render-v3:latest` completed |
| Public app smoke | Local Docker HTTP 200 |
| Public health smoke | `/_stcore/health` HTTP 200 |

## Deployment blockers

- Old OpenRouter key has not been externally confirmed revoked.
- No replacement credential or platform secret was configured.
- Public URL and hosting credentials were not available.
Public URL and hosting credentials were not available.
- Official 2025 provenance, 2026 cutoff data, ownership metadata, and B.Arch. OCR remain limitations.

LLM-disabled deployment is allowed because structured recommendations and extractive RAG fallback remain usable.
