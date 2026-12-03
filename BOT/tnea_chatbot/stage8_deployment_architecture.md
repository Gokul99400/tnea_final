# Stage 8 Deployment Architecture

```text
Browser
  -> Streamlit application (app.py)
       -> Conversation and counselling state
       -> Recommendation engine -> college_master/data files
       -> RAG knowledge service
            -> E5 embedding service
            -> ChromaDB persistent volume
            -> SQLite BM25 persistent volume
            -> Optional OpenRouter API
       -> Structured logs
```

## Persistence

- ChromaDB: mounted persistent `/data/chroma`
- Lexical FTS5: `/data/lexical_fts.sqlite`
- Ingestion state: `/data/ingestion_state.json`
- Knowledge-base PDFs: deployment package plus optional persistent backup

Deployment containers are replaceable. Persistent indexes must remain mounted across container restarts.
