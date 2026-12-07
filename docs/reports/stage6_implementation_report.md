# Stage 6 Implementation Report

## Files modified

- `app.py`: native header, welcome, follow-ups, cards, comparison, profile, progress, and conversation controls.
- `knowledge_service.py`: cached RAG service instance for model/resource reuse.
- `.streamlit/config.toml`: professional light/dark theme.
- `test_stage6_ui.py`: Streamlit AppTest coverage.

## Design system

- Primary: indigo/blue.
- Success, warning, error, and status meanings remain native Streamlit semantics.
- Neutral light background and dark slate dark mode.
- Native radii, borders, and theme padding replace hard-coded dark CSS.
- Sentence-cased headings and Material Symbols for navigation/actions.

## Chat interface

- Welcome screen with five functional suggestion chips.
- Functional follow-up pills above the chat input.
- Clear student/assistant chat roles.
- Submission disabled while a response is running.
- Chat history remains in `st.session_state.messages`.
- New-conversation control resets chat and counselling state without unrelated file edits.

## Profile dashboard

- Student profile is summarized in the sidebar.
- Profile fields preserve existing cutoff, community, district, branch, ownership, autonomous, and marks state.
- Progress appears only during counselling or after profile parameters are collected.
- Official normalized cutoff, preliminary score, missing cutoff, and skipped cutoff are kept distinct by existing state formatting.

## Recommendation cards

- Cards render existing `last_recommendations` or counselling `recommendations`.
- Fields shown: name, code, district, requested/dataset branch, community, admission year, historical cutoff, student cutoff, difference, ownership, autonomous status, and provenance.
- Unavailable values are labeled as unavailable rather than fabricated.
- The local 2025 historical-data warning remains visible.

## College comparison

- A multiselect accepts two or more existing returned records.
- Comparison is a native table with district, branch, community, year, cutoff, ownership, autonomous status, and data status.
- It does not combine incompatible communities or years into a calculated guarantee.

## RAG presentation

- Existing evidence expanders remain integrated with assistant messages.
- Source metadata is rendered from resolved citations.
- Historical status is distinguishable from active and official-verified status.
- RAG unavailable behavior does not prevent structured chat.

## Performance

- RAG service and embedding/client resources are cached through a module-level LRU cache.
- Native Streamlit reruns and existing session-state flow remain intact.
- Existing recommendation calculations are not duplicated in the UI.
- The UI only renders cards from existing ranked records.
- No live OpenRouter call was made in UI tests.

## Remaining limitations

- Theme toggle is controlled by Streamlit settings when the app is in dual-mode configuration.
- Comparison support is based on currently returned records and does not persist across a new query.
- Desktop/card behavior is native and responsive, but visual browser screenshots were not required for automated verification.
- Production readiness is not claimed.
