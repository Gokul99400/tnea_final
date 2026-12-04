# Saathi — TNEA Engineering College Counselling Chatbot

A chat assistant that helps Tamil Nadu students (TNEA — *Tamil Nadu Engineering Admissions*) shortlist engineering colleges from **real 2025 closing-cutoff data**. Type your cutoff (or your Maths / Physics / Chemistry marks), your community, and optionally a district or branch, and it returns **Reach / Good Chance / Safe** college lists.

Built with **Python + Streamlit**, with an optional LLM (via **OpenRouter**) used *only* for general questions.

> **Design rule:** the LLM never picks or ranks colleges. All filtering, ranking, tiering, comparison and cutoff maths is plain, deterministic Python over the local dataset. The app works for every data question even if no API key is configured.

---

## Contents

1. [Features](#features)
2. [Quick start](#quick-start)
3. [Configuration](#configuration)
4. [How to use it (example chats)](#how-to-use-it)
5. [How it works](#how-it-works)
6. [The recommendation logic](#the-recommendation-logic)
7. [The dataset](#the-dataset)
8. [Project layout](#project-layout)
9. [Testing](#testing)
10. [FAQ / Q&A](#faq--qa)
11. [Known limitations](#known-limitations)
12. [Security & privacy](#security--privacy)
13. [Changelog](#changelog)

---

## Features

| Feature | Example input |
|---|---|
| Question-first counselling | Click **Start college counselling**, then answer cutoff, category, district, branch, college type, and priority questions |
| Cutoff calculator (200-mark scale) | `Maths = 57, Physics = 69, Chemistry = 70` |
| Tiered recommendations | `160 BC CSE Chennai` |
| Community filter (OC, BC, BCM, MBC, SC, SCA, ST) | `BC`, `backward class`, `most backward class` |
| District filter (all 38 districts, many aliases / typos) | `Coimbatore`, `CBE`, `trichy`, `villupuram` |
| Branch filter (25+ branch groups) | `CSE`, `AI & DS`, `ECE`, `mechanical` |
| Ownership filter | `government`, `government aided`, `private` / `self financing` |
| Autonomous filter | `autonomous`, `non autonomous` |
| College lookup by code or alias | `college code 2347`, `tell me about SSN` |
| Eligibility check for one college | `Can I get RIT with 126.5?` |
| College comparison | `compare SVCE and SRM Valliammai` |
| Explain a recommendation | `why this college?` |
| Pagination | `more` |
| General TNEA Q&A (LLM) | `how is cutoff calculated?`, `what is choice filling?` |
| Counselling-process guide (no LLM) | `explain the TNEA counselling process` |
| State control | `clear filters`, `reset` |

### Guided college counselling

The guided Streamlit flow asks one question at a time and skips preferences already supplied. Cutoff and community are required for personalized recommendations; district, branch, college type, and priorities can be set to **Any** or skipped. Students who do not know their cutoff can enter Tamil Nadu State Board subject marks; marks are calculated with `Maths + Physics/2 + Chemistry/2`. Other boards require the student's official normalized TNEA cutoff because board maxima are not in the local data. Review and confirm the collected profile before searching. Recommendations come from local TNEA closing-cutoff records and show up to three colleges at a time. Select a recommendation by its number, name, or code to view the college profile and category-wise cutoff history.

The results view presents a student search summary and structured college cards. Students can search by college name, filter by district and branch, set a cutoff range, sort by historical closing cutoff, page through results, open full profiles, and compare selected colleges. Chat follow-ups such as `college 2` refer to the current recommendation list; profile details include the TNEA-listed branches and historical category cutoffs.

The cutoff dataset contains 2025 college, address, district, branch, community, and historical closing-cutoff records. Cutoffs are historical references, not guaranteed admission chances. Metadata in `college_info.json` is keyed by TNEA college code. Official website links are shown only when the website URL has a verified flag and matching source evidence; currently, verified links are retained for codes `1`, `2006`, and `1315`. Other websites are shown as **Official website not verified**. Ownership, autonomous status, contact details, fees, hostel information, and placement figures are shown only when their individual verification flags are true; otherwise they are unavailable. The 2026 official-resource index is a reference for current TNEA resources, not proof of a college's own website or of its 2025 historical cutoffs.

---

## Quick start

Requires **Python 3.9+**.

```bash
cd tnea_chatbot
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env              # then edit .env (API key is optional, see below)
streamlit run app.py
```

Streamlit opens at <http://localhost:8501>.

**Do I need an API key?** Not for colleges, cutoffs, comparisons, eligibility, or basic FAQs such as TNEA, cutoff calculation, counselling, choice filling, and seat allotment — those are answered locally. A key is only needed for questions outside the offline FAQ (e.g. "Is CSE better than ECE?").

---

## Configuration

Set in `.env` (see `.env.example`) or as real environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | *(empty)* | OpenRouter key. Optional. Enables LLM answers for general questions. |
| `OPENROUTER_MODEL` | `openai/gpt-4o-mini` | Any model id available on OpenRouter. |
| `TNEA_DATA_FILE` | `data.txt` | Path to the dataset (absolute, or relative to `chatbot.py`). |
| `TNEA_DEBUG` | `0` | Set `1` to show a "Developer Debug" expander (intent, filters, result count) under each answer. |

Tunables in code (`chatbot.py`): `MAX_HISTORY = 20` (turns sent to the LLM) and `REACH_BAND = 5` (marks above the student's cutoff that still count as "Reach").

---

## How to use it

Everything can be given in one message, or step by step — the bot remembers cutoff, category, district, branch and ownership across the conversation.

**One-shot**
```
You : 160 BC CSE Chennai
Bot : 🎯 Reach / 🟢 Good Chance / 🔵 Safe tables for BC, CSE-family branches, Chennai
```

**Step by step**
```
You : 160                -> assumes OC (and tells you), shows results; say "BC" to switch
You : BC                 -> re-runs with Backward Class
You : Coimbatore         -> adds the district filter
You : ECE                -> adds the branch filter
You : more               -> next batch (never repeats colleges already shown)
You : why this college?  -> margin breakdown for the top result
```

**Marks instead of cutoff**
```
You : My Maths is 57, Physics is 69, Chemistry is 70
Bot : Cutoff = 57 + 69/2 + 70/2 = 126.5 / 200   (saved for later questions)
You : What is my cutoff?  -> answers 126.5 from saved marks
```

**Colleges**
```
college code 2347
compare 1413 and 2347
Can I get RIT with 126.5?
show all branches in SSN
```

**Other**: `top 5 colleges in Madurai`, `government colleges for MBC in Salem`, `clear filters` (keeps cutoff + category), `reset` (wipes everything).

---

## How it works

```
User message
   │
   ▼
app.py: explicit recommendation request / Start button?
   ├── yes ──► CounsellingFlowService (counselling.py)
   │             ContextManager ──► one-at-a-time questions
   │             CollegeRecommendationService ──► filter_and_rank()
   │             CollegeDetailsService / CollegeComparisonService
   └── no
       │
       ▼
detect_intent()            deterministic regex router (chatbot.py)
   │
   ├── reset / clear_filters / greeting / help
   ├── college_details / branches / lookup / eligibility / compare / explain
   ├── PCM marks  ──► calculate_tnea_cutoff()
   ├── counselling / cutoff-formula guides  (static text, no LLM)
   ├── recommendation ──► extract_* (cutoff, category, district, branch, ownership)
   │                         ──► filter_and_rank()  ──► build_tiered_response()
   └── general knowledge / fallback ──► ask_openrouter()   (LLM, no college data)
```

* **Python (`chatbot.py`)** owns the legacy query router, parsing, filtering, ranking, tiers, comparison, explanations and tables. **`counselling.py`** provides the guided context manager, question flow, recommendation, details and comparison services.
* **OpenRouter** is used only for general/educational questions and for adding a short prose answer to *mixed* questions. When it is used, the system prompt forbids inventing colleges, cutoffs, fees, seats or placements, and forbids using any cutoff formula other than the verified one.
* The full dataset is loaded once at import and **never sent to the LLM**.

State is a plain dict (`new_state()`): cutoff, maths/physics/chemistry, category, district, branch, ownership, autonomous, page size, `_shown_codes` (for pagination) and `last_recommendations` (for "why this college?"). Streamlit keeps it in `st.session_state`.

> `chatbot.py` also contains `process_current_query()`, a second, stateless-per-message router (profile kept separate from per-question filters). `app.py` uses `process_message()`; the alternate router is exercised by `test_query_engine.py`.

---

## The recommendation logic

`filter_and_rank()` applies, in order: district → branch → ownership → autonomous → **community (exact match; defaults to OC if none given)** → cutoff, then sorts by closing cutoff **descending** (closest to your score first) and keeps **one row per college** (the best-matching branch).

Chance labels (`chance_label`), where `diff = your cutoff − college closing cutoff`:

| Label | Condition | Shown in tier |
|---|---|---|
| 🎯 Reach | `diff < 0` (up to `REACH_BAND` = 5 marks above you) | Reach (max 3 rows) |
| 🟡 Moderate | `0 ≤ diff < 4` | Good Chance (max 7 rows) |
| 🟢 Good | `4 ≤ diff < 10` | Good Chance |
| 🔵 Safe | `diff ≥ 10` | Safe Options (max 12 rows) |

Example: cutoff 160, BC → Reach colleges close at 161–165; Good Chance 151–160; Safe ≤ 150.

All of this is a **historical estimate from one year's closing cutoffs**, not a prediction or guarantee.

**Cutoff formula** (`calculate_tnea_cutoff`): `Maths + Physics/2 + Chemistry/2`, out of 200. Each subject mark must be 0–100. The bot never averages the three marks.

**Community normalisation**: the data's `MBC/DNC` is stored as `MBC`; user input such as `dnc`, `mbc/dnc`, `most backward class` also maps to `MBC`.

**College ownership and autonomous status** are not inferred from names. They are displayed only when the corresponding metadata field has been independently verified and its field-level verification flag is true.

---

## The dataset

`data.txt` — TNEA **2025** closing cutoff marks. Blocks are separated by `---`:

```
College Code: 2347
College Name and Location: A V S College Of Technology, Attur Main Road, ... Salem-636106.
District: Salem
Branch: Agriculture Engineering
Admission Year: 2025
Community: OC
Closing Cutoff Mark: 108.5
---
```

Current file: **14,168 records · 397 colleges · 38 districts · 7 communities**, all year 2025, zero missing/invalid fields (checked by `validate_data()`).

To use newer data keep the same field names, or adjust `parse_records()`.

---

## Project layout

```
tnea_chatbot/
├── app.py                      Streamlit UI (dark theme, chat, optional debug panel)
├── chatbot.py                  All logic: parsing, filters, tiers, comparison, LLM call
├── counselling.py              Question-first flow, context, recommendations, details, comparison
├── data.txt                    2025 cutoff dataset
├── requirements.txt            streamlit, openai, python-dotenv
├── .env.example                Template for configuration
├── .gitignore
├── tnea_questions_dataset.csv  1,200 test questions with expected filter values
├── test_results.csv            Last output of test_harness.py
├── test_harness.py             Runs the 1,200-question pipeline test
├── test_cutoff.py              Cutoff formula + PCM chat flow
├── test_query_engine.py        Per-message query router / intent tests
├── test_conversation_regressions.py Branch switching, context, and offline FAQ regressions
├── test_counselling_flow.py     Guided flow, selection, comparison, and data-availability tests
└── test_viluppuram_bug.py      Regression tests (district spelling, college eligibility)
```

---

## Testing

All tests run offline — no API key needed.

```bash
cd tnea_chatbot
python -m unittest discover -v
python test_pdf_marksheet.py
python test_harness.py            # 1,200 questions; flags: --limit N --verbose --fail-only --out file.csv
python test_cutoff.py
python test_query_engine.py
python test_conversation_regressions.py
python test_viluppuram_bug.py
```

The query harness checks that cutoff, category, district, branch and ownership are extracted correctly and that the filter returns the expected number of matches — it does not call the LLM.

### Marksheet PDF OCR setup

The app first reads embedded PDF text locally with PyMuPDF. Scanned pages fall back to PyMuPDF's Tesseract OCR at 280 DPI; OCR is not required for readable digital PDFs.

**Windows:** install Tesseract OCR (for example, the UB Mannheim Windows build), add its installation directory (commonly `C:\Program Files\Tesseract-OCR`) to `PATH`, and restart VS Code/Streamlit. If Tesseract cannot find English language data, set `TESSDATA_PREFIX` to the installed `tessdata` directory (commonly `C:\Program Files\Tesseract-OCR\tessdata`). Verify with `tesseract --version`.

**Streamlit Community Cloud:** `packages.txt` installs the system package `tesseract-ocr`; `requirements.txt` installs PyMuPDF. The app still offers manual entry if OCR is unavailable. Native PDF text extraction does not depend on Tesseract.

Extracted data stays in the current Streamlit session. The source PDF and extracted text are not persisted or sent to OpenRouter. Marks and the resulting cutoff are shown for student confirmation before being saved.

---

## FAQ / Q&A

**What does the app actually do?**
It turns a student's cutoff + community (+ optional district/branch/college type) into a ranked, tiered shortlist from TNEA 2025 closing cutoffs, and can look up, compare and explain colleges.

**Does it use AI to recommend colleges?**
No. Recommendations are produced by Python filters over `data.txt`. The LLM only answers general questions and adds explanatory prose.

**Does it work without an OpenRouter key?**
Yes, for everything data-related. Only open-ended general questions need the key.

**How is the cutoff calculated?**
`Maths + Physics/2 + Chemistry/2` out of 200 (e.g. 57, 69, 70 → 126.5). Implemented in `calculate_tnea_cutoff()`.

**Can I upload a marksheet?**
Yes. Upload PDF, TXT, or CSV from the sidebar. PDF embedded text is tried first; image-based pages use local Tesseract OCR when available. Confirm or edit the extracted marks before a Tamil Nadu State Board cutoff is saved. For CBSE, ICSE, and other boards, provide the official normalized TNEA cutoff; raw marks are not treated as normalized values. Vocational students enter the related engineering-subject and vocational theory/practical marks separately and confirm the applicable vocational calculation.

**What if I ask for colleges without giving a cutoff?**
You get a general "Top Colleges" list for your filters, ranked by **OC** closing cutoff (a browse list, not personalised). Add your cutoff and community for tiered, personalised results.

**What if I don't give my community?**
It assumes **OC** and prints a note saying so. Give your community (`BC`, `MBC`…) and results are recomputed.

**Which communities are supported?**
OC, BC, BCM, MBC (incl. MBC/DNC), SC, SCA, ST.

**What do Reach / Good / Safe mean?**
Reach: the college's last closing cutoff is 1–5 marks above yours. Good: your cutoff is up to 10 marks above the closing cutoff. Safe: 10+ marks above. See [The recommendation logic](#the-recommendation-logic).

**Why do I see only one row per college?**
Results are de-duplicated by college code; each college appears once with its best-matching branch for your filters. Ask `show all branches in <college>` for every branch.

**What does `more` do?**
Shows the next colleges you haven't seen yet. It tracks displayed college codes, so there are no repeats or gaps.

**How are districts matched?**
Through an alias table (`DISTRICT_ALIASES`): official names, short forms (CBE, Trichy, Nellai), old names (Madras, Tuticorin) and common typos, plus a fuzzy fallback.

**How are branches matched?**
`BRANCH_MAP` maps user words to a group (e.g. `CSE`) and to keywords found in the data's branch names (so `CSE` also matches *Computer Science and Engineering (AI and ML)*, *Cyber Security*, etc.). A lone `AI` means AI & DS. ECE and EEE are kept distinct.
Changing the requested branch replaces the previous branch filter. Petroleum Engineering and Petrochemical Engineering are separate filters; an unavailable branch is reported instead of reusing the previous branch.

**Do basic TNEA questions need an API key?**
No. TNEA meaning, the cutoff formula, counselling, choice filling, and seat allotment have offline answers. OpenRouter is used only for questions outside that verified FAQ.

**How does it know if a college is Government / Aided / Private?**
From keywords in the college name. This is a heuristic; the dataset has no ownership field.

**Which year's data is this?**
TNEA 2025 closing cutoffs (14,168 college × branch × community records).

**Can it tell me fees, placements, hostels or seat counts?**
No — that data isn't in the dataset and the bot is instructed never to invent it. Check official college/TNEA sources.

**Can it tell me counselling dates?**
No. It explains the general process and points to <https://www.tneaonline.org> for official dates.

**How do I add or update college data?**
Replace/append blocks in `data.txt` using the same fields, restart the app, and run the tests. `validate_data()` reports missing/invalid fields.

**How do I change the LLM?**
Set `OPENROUTER_MODEL` (e.g. `anthropic/claude-3.5-sonnet`). To use a different provider, change the `OpenAI(base_url=..., api_key=...)` client at the top of `chatbot.py`.

**How do I add a district alias or branch?**
Add to `DISTRICT_ALIASES` or `BRANCH_MAP` in `chatbot.py` (each branch has `user` aliases for matching input and `data` keywords for matching records), then add a case to the tests.

**How do I add a college nickname (e.g. "ssn")?**
Add it to `EXPLICIT_COLLEGE_ALIASES` with the college code(s). Names are also resolved by fuzzy matching and auto-generated acronyms.

**The bot says "OpenRouter API key is not configured".**
You asked something that needs the LLM and no key is set. Add `OPENROUTER_API_KEY` to `.env`, restart Streamlit.

**"I couldn't find college code …"**
The code isn't in `data.txt` (the dataset covers 397 colleges). Check the code or search by name.

**How do I deploy it?**
Any host that runs Streamlit (Streamlit Community Cloud, a VM, Docker). Set the environment variables as secrets; keep `.env` out of git.

**How do I see why the bot answered the way it did?**
Set `TNEA_DEBUG=1`. A "Developer Debug" expander shows the detected intent, active filters and result count.

**Is student data stored?**
No server-side storage. Conversation state lives in the Streamlit session; only recent chat turns are sent to OpenRouter for general questions, never the dataset.

---

## Known limitations

* Based on **one year** of single closing-cutoff values per (college, branch, community); no round-wise data, seat matrix, or trends.
* No special reservations (7.5 % government-school quota, sports, ex-servicemen, differently-abled) — only the seven community categories.
* Official college websites are verified for only a subset of TNEA codes; unverified URLs are withheld rather than guessed. Ownership, autonomous status, and non-TNEA institutional details remain unavailable until independently verified.
* Intent detection is regex-based: unusual phrasing may fall through to the LLM (or to a "not configured" message if no key is set).
* Admission outcomes depend on the year's competition and seat availability — treat results as guidance, not a guarantee.

---

## Security & privacy

* `.env` is git-ignored; commit only `.env.example`. Never commit a real key.
* The dataset and marksheet contents are local and never sent to the LLM; marksheet feedback is excluded from external chat history.
* The Developer Debug panel is off by default.

---

## Changelog

**Latest update**
* Fixed: `What is my cutoff?` now answers from the saved marks instead of calling the LLM (and asks for marks if none are saved).
* Fixed: `more` after a tiered result no longer repeats or skips colleges (pagination now tracks shown college codes).
* Fixed: Developer Debug panel showed empty fields because of key mismatches; it now renders whatever the bot recorded and is opt-in via `TNEA_DEBUG`.
* Fixed: removed the `skct` alias, which pointed to a college code that is not in the dataset.
* Added: `.env.example`, pinned minimum dependency versions, full README (the previous READMEs were UTF-16 / empty).
* Removed: scratch scripts (`_probe.py`, `_scan.py`) and committed `__pycache__`.

## License

MIT

# TNEA Engineering College Assistant (Saathi)

The project lives in [`tnea_chatbot/`](tnea_chatbot/). See **[tnea_chatbot/README.md](tnea_chatbot/README.md)** for setup, usage, architecture, FAQ and testing.

```bash
cd tnea_chatbot
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```
