# Production environment

| Variable | Purpose | Default |
|---|---|---|
| `OPENROUTER_API_KEY` | Optional replacement LLM credential | Unset |
| `OPENROUTER_MODEL` | OpenRouter model | `openai/gpt-4o-mini` |
| `RAG_ENABLED` | Enable RAG | `true` |
| `RAG_PERSIST_DIRECTORY` | Persistent Chroma directory | `storage/chroma` |
| `RAG_LEXICAL_DB_PATH` | Persistent BM25 SQLite path | `storage/lexical_fts.sqlite` |
| `RAG_INGESTION_STATE_PATH` | Incremental ingestion state | `storage/ingestion_state.json` |
| `RAG_KNOWLEDGE_BASE_DIR` | Knowledge base | `knowledge_base` |
| `RAG_EMBEDDING_MODEL` | Sentence embedding model | `intfloat/multilingual-e5-small` |
| `RAG_MAX_QUERY_CHARS` | Query size bound | `2000` |
| `RAG_MAX_RETRIEVAL_CANDIDATES` | Retrieval size bound | `20` |
| `RAG_RERANK_ENABLED` | CrossEncoder reranking | `false` |
| `PORT` | Public Streamlit port assigned by Render | Required |

Render should set `PORT` automatically. Do not configure `SAATHI_HEALTH_PORT` or a second public health port.

Never hardcode credentials or local Windows paths.
