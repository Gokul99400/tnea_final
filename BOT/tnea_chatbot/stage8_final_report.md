# Stage 8 Final Report

## Final status

**READY WITH DOCUMENTED LIMITATIONS**

No public hosting account/domain or deployment credentials were used, so this is not a deployed or publicly verified application.

## Hosting recommendation

Primary: Render Docker web service with a mounted persistent disk.

Fallback: A managed Linux VPS.

Render's persistent disk is necessary for ChromaDB and BM25 continuity. Ephemeral free-tier storage is not acceptable for this RAG index.

## Architecture

Browser -> Streamlit -> conversation/recommendation/RAG services -> persistent ChromaDB/BM25/storage -> optional OpenRouter. Render uses Streamlit's public `/_stcore/health` endpoint.

## Runtime

- Python 3.13
- Streamlit 1.68.0
- ChromaDB 1.5.9
- Sentence Transformers 6.3.0
- Docker template added
- Render and Procfile templates added

## Security

The former OpenRouter key is cleared locally. External revocation and replacement configuration remain owner actions. Health responses do not include credentials or secret environment contents.

## Functional verification

- Structured startup passed.
- 202 vector and 202 lexical chunks persisted.
- Production launcher answered HTTP 200.
- Public Streamlit and `/_stcore/health` endpoints answered HTTP 200 in Docker.
- 18 targeted Render/deployment/security tests passed.
- Full final unittest discovery passed 238 tests.
- Current harness passed 1,200/1,200.
- Final Docker image `saathi-tnea-render-v3:latest` built successfully.
- Container public health: HTTP 200 on `/_stcore/health`.
- Container public app: HTTP 200.
- Container persistent counts: 202 Chroma and 202 BM25.
- Container RAG query: not abstained; 3 citations; 5 retrieved chunks.
- Container graceful shutdown: exit code 0.
- Populated disk reuse and one-sided BM25 repair tests passed.

## Monitoring and recovery

Structured logging infrastructure, health endpoints, backup documentation, restore-copy verification, and rollback instructions are prepared.

## Remaining limitations

- Public deployment URL: none.
- Live OpenRouter: unavailable until replacement key is externally configured.
- Public deployment URL: none.
- 2026 B.Arch. OCR index: not available.
- Historical cutoff provenance: unverified and clearly disclosed.

## Rollback

Restore the previous container image and persistent `/data` or mounted storage copy, verify startup health and RAG counts, then route traffic back to the previous deployment.
