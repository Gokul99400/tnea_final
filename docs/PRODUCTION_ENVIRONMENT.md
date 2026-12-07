# Production Environment

| Variable | Purpose | Default |
|---|---|---|
| `OPENROUTER_API_KEY` | Optional replacement LLM credential | Unset |
| `OPENROUTER_MODEL` | OpenRouter model | `openai/gpt-4o-mini` |
| `TNEA_DATA_FILE` | Primary cutoff dataset path | `data/processed/data_cleaned.txt` (falls back to `data/raw/data.txt`) |
| `RAG_ENABLED` | Enable RAG | `true` |
| `RAG_PERSIST_DIRECTORY` | Persistent Chroma directory | `data/database/chroma` |
| `RAG_LEXICAL_DB_PATH` | Persistent BM25 SQLite path | `data/database/lexical_fts.sqlite` |
| `RAG_INGESTION_STATE_PATH` | Incremental ingestion state | `data/database/ingestion_state.json` |
| `RAG_KNOWLEDGE_BASE_DIR` | Knowledge base | `data/knowledge_base` |
| `RAG_EMBEDDING_MODEL` | Sentence embedding model | `intfloat/multilingual-e5-small` |
| `RAG_MAX_QUERY_CHARS` | Query size bound | `2000` |
| `RAG_MAX_RETRIEVAL_CANDIDATES` | Retrieval size bound | `20` |
| `RAG_RERANK_ENABLED` | CrossEncoder reranking | `false` |
| `SAATHI_LOG_LEVEL` | Application logging level | `INFO` |
| `SAATHI_LOG_TO_FILE` | Write logs to `logs/application.log` | `0` |
| `TNEA_DEBUG` | Show developer debug expander | `0` |
| `PORT` | Public Streamlit port assigned by Render | `10000` |

Render sets `PORT` automatically. Do not configure `SAATHI_HEALTH_PORT` or a second public health port.

Never hardcode credentials or local Windows paths.
