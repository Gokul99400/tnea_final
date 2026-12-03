# Stage 6 Regression Report

## Executed checks

| Check | Result |
|---|---|
| `python -m unittest discover -v` | 223 tests passed |
| `python -u test_harness.py` | 1,200/1,200 passed |
| Stage 6 AppTest suite | 8/8 passed |
| Conversation evaluation | 150/150 intent accuracy; entity proxy 90.91% |
| RAG evaluation | Recall@5 91.01%; Recall@10 95.51%; MRR 79.95%; nDCG@10 79.25%; citation validity 100% |
| Streamlit startup | HTTP 200 on port 8506 |

## UI verification

- Initial load passed.
- Welcome and new-conversation controls passed.
- Chat submission/history passed.
- Guided counselling progress passed.
- Profile correction preserved cutoff/community.
- Recommendation records remained structured.
- RAG unavailable fallback did not break structured queries.
- Historical warnings remained visible.

## Live API status

- OpenRouter: mocked/forbidden in AppTest; no live API call made.
- RAG generation: offline/evaluation fallback status unchanged.
- Structured recommendations: executed locally.

## Remaining issues

- Unsupported RAG abstention requires further threshold/tuning work.
- Visual browser automation for every narrow viewport was not run.
- Production readiness is not claimed.
