# Stage 6 UI Audit

## Existing interface reviewed

- `app.py`: custom dark-green theme, centered chat layout, sidebar profile/marksheet/editor controls, markdown chat, and basic evidence expanders.
- `chatbot.py`: deterministic stateful recommendations, counselling flow, and Stage 4 conversation routing.
- `rag/rag_service.py` and `rag/citation_formatter.py`: grounded answers and source metadata.
- Existing AppTest suites: guided counselling, CBSE flow, marksheet upload, chat persistence, and free-chat structured queries.

## Existing UI findings

- Hard-coded dark styling overrode native theme behavior and made light/dark parity inconsistent.
- The sidebar always showed counselling progress, including outside active counselling.
- The welcome screen used custom HTML and lacked fully functional suggestion chips.
- Chat history used markdown and evidence expanders but did not provide follow-up chips.
- Structured recommendation records were shown as text/tables; the UI did not present stable recommendation cards or a compatible comparison table.
- The interface lacked a clear session-header control and native theme-aware design tokens.
- Mobile behavior depended on custom/private CSS and the centered layout.

## Accessibility and responsive findings

- Existing emoji-only avatars were not consistently named.
- The chat input already had a usable placeholder, but the response flow allowed simultaneous submissions.
- Profile and progress used markdown instead of compact native labels.
- Tables needed horizontal/compact treatment on narrow screens.

## Stage 6 improvements completed

- Native light/dark theme configured in `.streamlit/config.toml`.
- Saathi header and session badge added.
- New-conversation control added to the sidebar.
- Progress is shown only for active counselling or a progressed student profile.
- Profile summary converted to a compact native table.
- Welcome suggestions and follow-up pills route through the actual chat prompt handler.
- Chat input disables submission while a response run is in progress.
- Material-style avatars and actions replace emoji-heavy navigation.
- Recommendation cards expose only real record fields.
- Optional college comparison uses actual returned records and warns where metadata is unavailable.
- RAG evidence remains expandable and includes document, publisher, year, page, section, status, and source link.
