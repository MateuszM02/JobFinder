# JobFinder

Finds the job offers that fit you best and writes a report on them (in Polish): for each offer a
summary, how well it matches your profile (in %), pros, cons and risks.

Only what the job boards show is used. A field an offer does not show (salary, location, ...) stays
empty; nothing is guessed.

## How it works

1. **Read** your profile and search settings from `YourData/`.
2. **Scrape** Bulldogjob and JustJoin.it (by default Wrocław and remote offers) with
   [IntelligentWebScraper](https://github.com/MateuszM02/IntelligentWebScrapper): by default up to 1000 offers.
3. **Preselect:** Claude (Haiku) reads all of them in batches of 200 and keeps the 10 closest to your profile.
4. **Read** those 10 offers' own pages for their full descriptions.
5. **Rank:** Claude (Sonnet) compares them with your profile, using the instructions in `jobFinderPrompt.md`.
6. **Save** the report in `~/.config/jobs/offers/`.

A run takes about 3 minutes. Claude is used through the
[Claude CLI](https://docs.claude.com/en/docs/claude-code) with your Claude subscription (no API key).
It runs with all tools disabled, because offer texts come from the web.

## Install

Git is needed first. The installer downloads IntelligentWebScraper into `dependencies/`, runs its
installer (uv, Python 3.12, Chromium, and an offer to install and log in to the Claude CLI: answer yes,
JobFinder cannot work without it), then prepares JobFinder's own Python environment (`.venv`).
On the first install it also creates your `YourData/` folder from `YourData.example/`.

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

**Update:** `git pull`, then run the installer again; it also updates IntelligentWebScraper.

## Use

Everything that is yours is in the `YourData/` folder. It is not part of the repository (git ignores
it), so `git pull` never changes it.

1. Describe yourself in `YourData/user_profile.json`:

   | Field | Example |
   |---|---|
   | `stanowisko` (role) | `"Junior AI Developer"` |
   | `technologie` (technologies) | `["Python", "PyTorch", "Pandas"]` |
   | `wynagrodzenie` (salary) | `"10k PLN b2b/Permanent"` |
   | `lokalizacja` (location) | `"Wrocław"` |
   | `tryb_pracy` (work mode) | `"Zdalnie lub Wrocław"` |
   | `preferencje` (anything else) | `"Przyjazne dla nowicjuszy..."` |

2. Check your search in `YourData/settings.toml` (see [Settings](#settings)).
3. Run it:

   ```sh
   cd JobFinder
   uv run src/main.py
   ```

4. Open the newest file in `~/.config/jobs/offers/`.

Every step is printed as it starts (`[STEP 2/6] Fetching offers from the job boards`), and every long
task (scraping a job board, preselecting, reading descriptions, the analysis) says when it starts and
how long it took.

## Settings

Your search is in `YourData/settings.toml` (each value is explained in the file):

| Setting | Default | Meaning |
|---|---|---|
| `offers_to_scrape` | `1000` | Offers scraped from all job boards together (shared evenly) |
| `offers_in_report` | `10` | Offers Claude keeps and describes in the report |
| `min_offers_for_report` | `5` | Fewer kept offers than this: no report |
| `max_pages_per_board` | `20` | Listing pages per job board (about 50 offers each) |
| `bulldogjob.cities` | `["Wrocław", "Remote"]` | Bulldogjob's city filter (`"Remote"` = remote offers) |
| `justjoin.listings` | `["wroclaw", "remote"]` | JustJoin.it listings (`justjoin.it/job-offers/<listing>`), in this order |
| `claude.preselection_model` | `"haiku"` | Model that reads every offer |
| `claude.analysis_model` | `"sonnet"` | Model that writes the report |

Technical settings (timeouts, how many things run at the same time, batch size) are in `src/configuration.py`.

### Why there are several preselection lines

More offers than one Claude call should read (200) are split into batches, checked at the same time,
each keeping its best 10. The survivors go to a final round that picks the 10 for the report:

```
[INFO] Preselection round 1: 799 offers in 4 batches of up to 200, each keeps its best 10 (4 batches at a time)...
[INFO] Preselection round 1, batch 2/4: kept 10 of 200 offers (9 s, 31200 tokens ...)
...
[INFO] Preselection round 1 done: 38 offers go on to the next round
[INFO] Preselection final round: Claude picks the best 10 of 38 offers...
```

## Files

| Path | What it is |
|---|---|
| `YourData/` | Your profile and search settings (yours only, not in git) |
| `YourData.example/` | The starting point for `YourData/` |
| `src/main.py` | Runs the steps above |
| `src/WebScrappers/` | One file per job board; `web_scrapper.py` runs IntelligentWebScraper and turns its rows into offers |
| `src/preselection.py` | Step 3 |
| `src/analyzer.py` | Step 5 |
| `src/claude_cli.py` | Calls the Claude CLI |
| `src/configuration.py` | Reads `YourData/settings.toml`; technical settings |
| `src/file_management.py` | Reads your profile, writes the report |
| `jobFinderPrompt.md` | The ranking instructions (in Polish); `jobFinderPromptOG.md` is their first version |
| `dependencies/` | IntelligentWebScraper, downloaded by the installer (not part of this repository) |

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File JobFinder\uninstall.ps1
```

```sh
sh JobFinder/uninstall.sh
```

It always removes `.venv`. It asks first (Enter = yes) before deleting your saved reports and before
removing IntelligentWebScraper (whose own uninstaller then asks about its parts: scrape history,
Claude CLI, Git, uv). `JOB_FINDER_AUTO_UNINSTALL=1` answers yes to everything.
