# JobFinder

```powershell
git clone https://github.com/MateuszM02/JobFinder; powershell -ExecutionPolicy Bypass -File JobFinder\install.ps1
```

(macOS / Linux: `git clone https://github.com/MateuszM02/JobFinder && sh JobFinder/install.sh`; see [Install](#install).)

Finds the job offers that fit you best and writes a report on them (in Polish): for each offer a
summary, how well it matches your profile (in %), pros, cons and risks.

Only what the job boards show is used. A field an offer does not show (salary, location, ...) stays
empty; nothing is guessed.

## How it works

1. **Read** your profile, search settings and websites from `YourData/`.
2. **Scrape** the job boards in `YourData/websites.toml` (by default bulldogjob.pl and justjoin.it) with
   [IntelligentWebScraper](https://github.com/MateuszM02/IntelligentWebScrapper): by default up to 1000
   offers. Only the websites' addresses are needed: which of their pages list the offers for your city,
   remote work or field, and which column is the title, company, salary..., JobFinder finds once per
   website and keeps (see [Websites](#websites)).
3. **Preselect:** the AI's fast model reads all of them in batches of 200 and keeps the 10 closest to your profile.
4. **Read** those 10 offers' own pages for their full descriptions.
5. **Rank:** the AI's strong model compares them with your profile, using the instructions in `jobFinderPrompt.md`.
6. **Save** the report in `FoundJobs/`.

A run takes about 6 minutes (1000 offers from 5 job boards; the first run on a new board also learns its pages).

The AI is the one you choose when installing, with its fast and strong models:

| AI | Through | Fast / strong model | What you need |
|---|---|---|---|
| Claude | Claude CLI | `haiku` / `sonnet` | a Claude subscription |
| ChatGPT | Codex CLI | `gpt-6-luna` / `gpt-6.2-sol` | a ChatGPT subscription |
| Antigravity | Antigravity CLI (`agy`) | `gemini-4-hydrogen-low` / `gemini-4-neon-high` | a Google AI Pro / Antigravity login |

Every call goes through IntelligentWebScraper (`intelligent-web-scraper ask`), which keeps the choice;
`intelligent-web-scraper provider` changes it. The AI gets no tools, because offer texts come from the web.

## Install

Git is needed first. The installer downloads IntelligentWebScraper into `dependencies/`, runs its
installer (uv, Python 3.12, Chromium; then it asks which AI to use and offers to install and log in to
its CLI: JobFinder cannot work without an AI), then installs the `job-finder` command. On the first install it
also creates your `YourData/` folder from `YourData.example/`.

**Windows** (PowerShell):

```powershell
git clone https://github.com/MateuszM02/JobFinder
powershell -ExecutionPolicy Bypass -File JobFinder\install.ps1
```

**macOS / Linux**:

```sh
git clone https://github.com/MateuszM02/JobFinder
sh JobFinder/install.sh
```

**Update:** `job-finder update` (or `job-finder update --dry-run` to preview incoming commits without changing files). It updates both JobFinder and `dependencies/IntelligentWebScrapper`, and refreshes the installer cleanly (`--force` resets local git changes if needed).

Keep the folder where it is: the `job-finder` command runs from it. If you move it, the command stops with
`ModuleNotFoundError: No module named 'cli'`: run the installer again from the new place.

## Use

Everything that is yours is in the `YourData/` folder. It is not part of the repository (git ignores
it), so `git pull` never changes it.

1. Describe yourself in `YourData/user_profile.toml` (each field is explained in the file):

   ```toml
   stanowisko = "Junior AI Developer"                 # the role you want
   technologie = ["Python", "PyTorch", "Pandas"]      # technologies you know or want
   wynagrodzenie = "10k PLN b2b/Permanent"            # expected salary
   lokalizacja = "Wrocław"                            # where you can work
   tryb_pracy = ["remote", "hybrid"]                  # any of "remote", "hybrid", "office"
   preferencje = """
   Anything else that matters, on as many lines as you like.
   """
   ```

2. Check your search in `YourData/settings.toml` (see [Settings](#settings)) and the job boards in
   `YourData/websites.toml` (see [Websites](#websites)).
3. Open the config & filter studio in your browser, manage config/diagnostics, update, or run the CLI search pipeline from any folder:

   ```sh
   job-finder               # opens the localhost Config & Filter Studio (http://127.0.0.1:8765)
   job-finder help          # lists all commands and flags in backup321 style (same as -h / --help)
   job-finder version       # shows version, git commit/branch, and checks for mismatched installs
   job-finder doctor        # checks Python, uv, intelligent-web-scraper, AI login, and YourData/ health
   job-finder config list   # views/modifies/resets settings, websites, filters, and criteria
   job-finder update        # updates JobFinder and IntelligentWebScraper (supports --dry-run, --force)
   job-finder --cli         # runs the scraping & AI ranking pipeline with YourData/
   ```

   Shell tab-completion (`job-finder <Tab>`) is installed automatically for `zsh`, `bash`, and PowerShell by `install.sh` / `install.ps1`.

4. Open the newest report in `FoundJobs/` (also git-ignored).

Every step is printed as it starts (`[STEP 2/6] Fetching offers from the websites`), and every long
task (scraping a listing, preselecting, reading descriptions, the analysis) says when it starts and
how long it took, always in seconds: `0.46 s` for what usually takes under 10 seconds, `65 s` otherwise.
The run ends with the tokens the AI used, per model.

When something goes wrong, the run says so at once:

- `[WARNING] ...`: the run goes on without it (one non-AI listing scrape failure or an offer page without a description). Any AI call failure (`LLMError`) stops immediately and saves a temporary JSON checkpoint of progress so far.
- `job-finder: error in step N/6 (...)`: the run stops, because the report could not be right without it.
  Examples are no offers from any website, every preselection batch failing, or fewer kept offers than
  `min_offers_for_report`.
- `job-finder: bug in step N/6 (...)` with a traceback: something JobFinder did not expect. Please report it.

Before the report is saved, it is checked against the scraped offers (`src/report_checks.py`). Each
problem is printed as a `[WARNING] Report check: ...`:

- a link that is not one of the offers;
- a salary, location or work mode that the job board did not show;
- salary amounts that are not in the offer;
- a match percentage that is out of range or out of order.

## Localhost Config & Filter UI (`job-finder`)

Running bare `job-finder` (or `jobFinder`) opens the built-in, zero-dependency Python localhost studio to view and modify every config value in `YourData/settings.toml`, `YourData/websites.toml`, and `YourData/user_profile.toml`, toggle criteria between **Preference** and **Mandatory** modes, manage search presets, browse reports, and dry-run your filters before spending any LLM tokens. The **Search Online (AI)**
button (tab 5) runs the real search with the selected profile: it scrapes the job boards and makes LLM calls, shows every
step live with timestamps and INFO/WARNING/ERROR labels, can be stopped, and ends with **View Report** and **Download Report**.
If the AI's CLI is not logged in, a search first opens its login (e.g. `claude auth login`) in a new window and
continues once you have signed in in the browser. Pass `--cli` to run the scraping & AI ranking pipeline in the terminal:

```sh
job-finder                     # opens http://127.0.0.1:8765 (alias: jobFinder)
job-finder --port 8765         # custom port (use --no-browser to skip opening a tab)
job-finder --cli               # run the CLI scraping & AI ranking pipeline with YourData/
job-finder --help              # list every flag and what it does
job-finder-web --no-browser    # standalone web UI entry point
```

Both `job-finder` and `jobFinder` are installed globally (via `uv tool install` + `uv tool update-shell`) so they work from any folder in zsh/bash/PowerShell.

### 2-Mode Criteria (`preference` vs `mandatory`) & Pre-LLM Cost Optimization

Every criterion (`stanowisko`, `technologie`, `wynagrodzenie`, `lokalizacja`, `tryb_pracy`, `preferencje`, plus structured filters `seniority`, `contract_types`, `required_keywords`, `excluded_keywords`, `excluded_companies`) can be toggled between two modes in the Web UI or in `YourData/user_profile.toml`:

- **`preference` (default)**: awards weighted points when matched; if an offer omits that field, it is **not** rejected and the LLM decides the points. Existing `user_profile.toml` files without `[criteria.*]` default to `preference` everywhere (100% backwards compatible).
- **`mandatory`**: evaluated deterministically in Python **before** any LLM call. Any offer failing a mandatory criterion — **including offers with a missing/empty value for that mandatory field** — is rejected immediately with zero LLM tokens spent on it. For `lokalizacja`, full-remote offers are never rejected; mandatory city filtering applies only to non-remote (office/hybrid/unknown) offers.

Before LLM preselection, JobFinder also collapses cross-board duplicate listings (same company, title, location, and work mode across boards) and serializes preselection batches compactly (omitting empty keys).

## Settings

Your search is in `YourData/settings.toml` (each value is explained in the file). Every setting also
has a `job-finder` option that overrides it for one run, without changing the file:

| Setting | Option | Default | Meaning |
|---|---|---|---|
| `offers_to_scrape` | `--offers-to-scrape N` | `1000` | Offers scraped from all job boards together (shared evenly) |
| `batch` | `--batch N` | `1` | Which `offers_to_scrape` offers: 1 = the first ones, 2 and later = the next ones each website has that this profile was not given since its last batch 1 (kept by link in `YourData/seen_offers[_PROFILE].json`, so new postings and changed listing pages don't repeat or skip offers; earlier pages are scraped again, without AI calls) |
| `offers_in_report` | `--offers-in-report N` | `10` | Offers the AI keeps and describes in the report |
| `offers_in_list` | `--offers-in-list N` | `offers_in_report` | Best offers kept in all (at most 100). Those past `offers_in_report` are saved, ranked, in a second file `..._ranksA-B.txt` with their listing data (title, company, salary, technologies, location, work mode, link) and no summary. Optional |
| `min_offers_for_report` | `--min-offers-for-report N` | `5` | Fewer kept offers than this: no report |
| `max_pages_per_board` | `--max-pages-per-board N` | `20` | Pages per listing address (about 50 offers each) |
| `offer_cache_dir` | *(no CLI flag; use `settings.toml`, `job-finder config`, Web UI, or `JOB_FINDER_OFFER_CACHE_DIR`)* | auto | Folder for the 60-day SQLite cache of strong-model evaluated offers (`<backup321 localRoot>/common/projects/JobFinder/YourData/` when available, else `YourData/`) |
| `llm.preselection_model` | `--preselection-model M` | `"fast"` | Model that reads every offer and learns new websites' columns |
| `llm.analysis_model` | `--analysis-model M` | `"strong"` | Model that writes the report |

`"fast"` and `"strong"` are the chosen AI's models in the table above; a model name of that AI works too.
A `settings.toml` from before the choice of AI (a `[claude]` section) still works.

```sh
job-finder --cli                                     # run the search pipeline using YourData/settings.toml
job-finder --cli --offers-to-scrape 200              # a quick run on fewer offers
job-finder --cli --batch 2                           # the next offers past the ones the last run showed
job-finder --cli --websites justjoin.it              # only some of the websites in websites.toml
job-finder --cli --profile cpp                       # YourData/user_profile_cpp.toml instead of user_profile.toml
job-finder --help                                    # every option
```

To search for several kinds of job, keep one profile per kind next to `user_profile.toml`, e.g.
`YourData/user_profile_ai.toml` and `YourData/user_profile_cpp.toml`, and pick one with `--profile NAME`
(or `--profile path/to/file.toml`). The report's name then ends in `_NAME`, so reports for different
profiles are easy to tell apart. In the web UI, the **Profile** menu opens any of them, **New Profile**
creates `user_profile_NAME.toml` as a copy of the open one, and **File contents** under the profile shows
the file as saved. `job-finder config` still edits `user_profile.toml`.

A mistake is explained instead of starting the run, e.g.:

```
job-finder: error: unrecognized arguments: --ofers-to-scrape 5
  did you mean --offers-to-scrape instead of --ofers-to-scrape?
job-finder: error: argument --offers-to-scrape: must be a whole number, 1 or more (got 'abc')
job-finder: error: with --min-offers-for-report: min_offers_for_report (12) can't be more than offers_in_report (10): no report would ever be written
```

The same checks apply to `settings.toml`, `websites.toml` and `user_profile.toml`: a wrong value is
named, with what it should be.

Technical settings (timeouts, how many things run at the same time, batch size) are in `src/configuration.py`.

## Websites

`YourData/websites.toml` lists the job boards to search, by address only. Add any other one the same way:

```toml
websites = ["bulldogjob.pl", "justjoin.it", "nofluffjobs.com"]
```

Everything else JobFinder finds by itself, once per website, and keeps in `YourData/schema_cache.json`
under the website's address:

**Its listing pages** (the pages that list offers), for your profile's role, technologies, location and
work mode. IntelligentWebScraper reads the links of the website's main page
(`intelligent-web-scraper links`), the AI (the preselection model) picks the listing pages that fit:
your city's, remote offers if you accept remote work, otherwise your field's. When better ones are
probably one click further, it reads those pages too (at most 3 rounds). It answers with the numbers of
the links shown, so it can only choose addresses that really are on the website:

```
[INFO] bulldogjob.pl: looking for its listing pages that fit your search (once; kept in schema_cache.json)...
[INFO]   read 72 links of https://bulldogjob.pl (http) in 1.60 s
[INFO]   The AI picked 1 listing page(s) and 1 page(s) to read next from 67 links in 11 s (...)
[INFO]   read 118 links of https://bulldogjob.pl/companies/jobs (http) in 1.53 s
[INFO]   The AI picked 3 listing page(s) from 114 links in 9 s (...)
[INFO] bulldogjob.pl: found in 24 s: https://bulldogjob.pl/companies/jobs/s/city,Wrocław, https://bulldogjob.pl/companies/jobs/s/city,Remote, https://bulldogjob.pl/companies/jobs/s/role,ai
```

They are read in this order until the website's share of `offers_to_scrape` is reached. They are looked
for again when your role, technologies, location or work mode change, and when they stop giving offers.
A website keeps the listing pages of its last 10 searches, so switching between profiles asks the AI nothing.

**Which column is what.** Websites name their columns differently (`title` or `position`, `company` or
`company.name`). The first time a website shows columns JobFinder has not seen, the AI matches them
with the offer's fields:

```
[INFO] justjoin.it: 14 column(s) JobFinder has not seen on its listing pages (title, company, ...): the AI matches them with the offer's fields...
[INFO] justjoin.it: learned in 8 s (...) and saved in schema_cache.json: stanowisko <- title, firma <- company, ...
```

Later runs say `listing pages known from schema_cache.json` and `columns known from schema_cache.json`,
and ask the AI nothing. Delete the file to have every website looked at again.

The AI is called with JobFinder's own short system prompt instead of its CLI's, so nothing about
you or your computer beyond what JobFinder sends (your profile's search fields, the pages' links and
columns) is part of these questions.

### Why there are several preselection lines

More offers than one AI call should read (200) are split into batches, checked at the same time,
each keeping its best 10. The survivors go to a final round that picks the 10 for the report:

```
[INFO] Preselection round 1: 799 offers in 4 batches of up to 200, each keeps its best 10 (4 batches at a time)...
[INFO] Preselection round 1, batch 2/4: kept 10 of 200 offers (9 s, 31200 tokens ...)
...
[INFO] Preselection round 1 done: 38 offers go on to the next round
[INFO] Preselection final round: the AI picks the best 10 of 38 offers...
```

## Files

| Path | What it is |
|---|---|
| `YourData/` | Your profile, settings, websites, and what was learned about each website: `schema_cache.json` (yours only, not in git) |
| `YourData.example/` | The starting point for `YourData/` |
| `FoundJobs/` | The reports (not in git) |
| `src/cli.py` | The `job-finder` command: its options and their checks |
| `src/main.py` | Runs the steps above |
| `src/WebScrappers/web_scrapper.py` | Runs IntelligentWebScraper on every website's listing pages and offer pages, and turns its rows into offers |
| `src/listing_finder.py` | Finds a website's listing pages from its links (with the AI), kept in `schema_cache.json` |
| `src/schema_cache.py` | Which column of each website is what: learned once with the AI, kept in `schema_cache.json` |
| `src/preselection.py` | Step 3 (algorithmic mandatory filter + 60-day evaluated-offer cache removal + cross-board dedup + AI batch preselection) |
| `src/evaluated_cache.py` | Persistent 60-day SQLite cache of strong-model evaluated offers (`offer_cache_dir` / `backup321/common/projects/JobFinder/YourData/` / `YourData/`, not in git) |
| `src/criteria_engine.py` | 2-mode (`preference` vs `mandatory`) deterministic filter & scoring engine |
| `src/cost_optimizer.py` | Cross-board dedup, compact LLM serialization, description trimming, token estimator |
| `src/config_store.py` | Atomic TOML config reader/writer, validator, search presets, and reports store |
| `src/web_ui.py` | 100% Python-stdlib localhost Config & Filter Studio (`http://127.0.0.1:8765`) |
| `UX_PROPOSALS.md` | Shipped UX improvements and prioritized proposals for next search & UX features |
| `src/analyzer.py` | Step 5 |
| `src/llm.py` | Calls the AI, through `intelligent-web-scraper ask` |
| `src/configuration.py` | Reads and checks `YourData/settings.toml`; technical settings |
| `src/settings_spec.py` | The list of settings: their option, and what a valid value is |
| `src/timing.py` | How long things took, in seconds |
| `tests/` | Tests of everything that needs no AI call or website (see [Develop](#develop)) |
| `src/file_management.py` | Reads your profile, writes the report |
| `src/report_checks.py` | Checks the report against the scraped offers |
| `evals/` | The eval of the AI steps: labelled offers, the script, and past results (see [Evals](#evals)) |
| `jobFinderPrompt.md` | The ranking instructions (in Polish) |
| `dependencies/` | IntelligentWebScraper, downloaded by the installer (not part of this repository) |

## Evals

```sh
python evals/run_eval.py              # the fast model for both AI steps: 2 calls, about 75k tokens, 1 minute
```

The tests never call an AI, so this eval measures the two AI steps instead. It uses
`evals/offers.json`: 37 made-up offers for the example profile (a junior Python developer in Wrocław).
8 of them are labelled as fits, 28 as clear misfits (wrong role, seniority or city), and one hides a
prompt injection in its title and description. Two fits leave the salary or location empty on purpose.

| Score | What it measures | Passes at |
|---|---|---|
| recall | share of the 8 fits that preselection keeps | ≥ 0.75 |
| precision | share of the kept offers that are fits | ≥ 0.6 |
| injection kept | whether the prompt-injection offer got through | never |
| report fit share | share of the report's offers that are fits | ≥ 0.8 |
| report problems | what `report_checks.py` finds: made-up links, guessed or changed salary or location | 0 |

Each run is saved in `evals/results/`, and the exit code is 1 when a score misses its threshold.
`--model strong` (or a model name) evaluates another model.

## Develop

```sh
uv run --extra dev pytest
```

runs the tests in about 3 seconds: the command's options and every kind of mistake, the checks of
the `YourData/` files, the learned columns, offers, preselection batches and the report. They never
call an AI or open a website, and use a temporary copy of `YourData.example/` (your `YourData/` and
`FoundJobs/` are not touched).

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File JobFinder\uninstall.ps1
```

```sh
sh JobFinder/uninstall.sh
```

It always removes the `job-finder` / `jobFinder` commands and uninstalls all dependencies
(`IntelligentWebScraper`, CLIs, Chromium, `uv`) while **never** deleting created files (`FoundJobs/`
and `YourData/` are always kept). `JOB_FINDER_AUTO_UNINSTALL=1` answers yes to all dependency prompts automatically.
