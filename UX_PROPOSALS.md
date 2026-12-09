# JobFinder UX & Search Customizability Proposals

This document summarizes both the **UX & search customizability upgrades already shipped** on this branch and **prioritized next-phase proposals** for future iterations.

---

## 1. Implemented in This Branch

| Feature | What It Solves | Where |
| ------- | -------------- | ----- |
| **Localhost Config & Filter Studio (`job-finder --web`)** | Eliminates manual TOML editing errors; shows and validates every setting, job board, and profile field on `http://127.0.0.1:8765` with atomic TOML persistence (100% Python stdlib). | `src/web_ui.py`, `src/config_store.py` |
| **2-Mode Criteria (`preference` vs `mandatory`)** | Lets the user decide per criterion whether it awards weighted points (missing values deferred to LLM) or acts as a deterministic algorithmic gate before the LLM (including rejecting missing mandatory values with 0 LLM tokens). | `src/criteria_engine.py` |
| **Customizable Preference Weights & Tech Match Rules** | Sliders/inputs for `0–100` point weights per criterion, plus `technologie` match rules (`any`, `min N`, `all`). | `src/criteria_engine.py`, `src/web_ui.py` |
| **Structured Advanced Search Filters** | First-class filters for `seniority` (`intern`..`lead`), `contract_types` (`b2b`/`uop`/`uz`/`uod`), numeric `min_salary_pln`, `required_keywords`, `excluded_keywords`, and `excluded_companies`. | `src/criteria_engine.py`, `src/web_ui.py` |
| **Live 37-Offer Filter & Cost Simulator** | Dry-runs unsaved UI filter settings in real time with 0 LLM calls, showing kept vs rejected offers, exact rejection reasons, preference scores, and estimated pre-LLM token savings. | `src/web_ui.py` (`POST /api/preview`), `src/cost_optimizer.py` |
| **Search Presets (Built-In + Custom)** | One-click switching between search strategies (*Balanced*, *Cost-Saver*, *Strict Salary & Remote/City*) plus saving/deleting custom presets in `YourData/presets.json`. | `src/config_store.py`, `src/web_ui.py` |
| **In-App Reports Browser & Quick-Add Job Boards** | Browse generated `FoundJobs/*.txt` reports right from localhost and one-click add popular Polish IT job boards. | `src/web_ui.py` |

---

## 2. Prioritized Next-Phase UX & New Search Mode Proposals

### High Impact / Low–Medium Effort

1. **Seen-Offers Cache ("Only New Offers Since Last Run")**
   - *Idea:* Keep a lightweight SQLite/JSON ledger (`YourData/seen_offers.json`) of previously scraped/analyzed offer URLs + content hashes. Add a UI toggle **"Only analyze new/changed offers"**.
   - *Why:* Repeat daily/weekly runs currently re-pay LLM tokens on 80–90% of the exact same active listings. Skipping unchanged offers cuts recurring run cost and time dramatically while surfacing only fresh postings.

2. **Interactive Offer Triage & Feedback Loop (Bookmark / Hide / Applied)**
   - *Idea:* Render generated reports as interactive cards in the localhost UI (alongside the `.txt` export) with one-click **Save / Applied / Hide Company / Hide Offer** buttons. Clicking "Hide Company" appends directly to `excluded_companies`.
   - *Why:* Turns JobFinder from a one-shot text generator into a personal job search tracker and feeds user dislikes directly back into the zero-cost algorithmic filter.

3. **One-Click "Run Search Now" with Live Streaming Logs in Web UI**
   - *Idea:* Add a **Run JobFinder** button on localhost using Server-Sent Events (SSE, 100% stdlib) to stream `[STEP 1/6]`..`[STEP 6/6]` progress, live pre-filter rejection counts, token meter, and open the newly generated report automatically when done.
   - *Why:* Users never need to switch back and forth between terminal and browser.

4. **Multi-Role / Multi-Profile Search Tabs**
   - *Idea:* Support multiple named candidate profiles (e.g., *"Junior Python Backend"* vs *"Junior AI/ML Engineer"*) selectable in the Web UI and via `job-finder --profile ai-ml`.
   - *Why:* Many job seekers search across two adjacent tracks simultaneously with different stacks, target roles, and salary floors.

### Medium–High Impact / New Ways to Search

5. **Direct URL / Single-Offer "Check This Link" Mode**
   - *Idea:* Paste any single job offer URL (e.g., from LinkedIn, email, or a friend) into the localhost UI to scrape and score it immediately against your profile & criteria.
   - *Why:* Lets users evaluate ad-hoc offers with the same objective scoring rubric without scraping 1,000 board listings.

6. **CV / Resume Import to Auto-Draft Profile**
   - *Idea:* Upload or paste plain-text/Markdown CV in the localhost UI; run a single LLM extraction call to prefill `stanowisko`, `technologie`, `seniority`, and `preferencje`.
   - *Why:* Cuts onboarding friction from 10 minutes of manual editing to 15 seconds.

7. **Two-Stage Cost Cap & Dry-Run Mode in CLI (`--dry-run-filter`, `--max-llm-offers N`)**
   - *Idea:* Add a CLI flag to scrape + run the deterministic algorithmic filter and print how many offers survived + estimated tokens *before* invoking any LLM, or cap the maximum offers forwarded to LLM preselection sorted by deterministic preference score.
   - *Why:* Gives strict predictable cost ceilings even on huge 2,000+ offer scrapes.
