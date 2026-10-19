# JobFinder

Finds the job offers that fit you best and writes a report on them (in Polish): for each offer a
summary, how well it matches your profile (in %), pros, cons and risks.

Only what the job boards show is used. A field an offer does not show (salary, location, ...) stays
empty; nothing is guessed.

## How it works

1. **Scrape** Bulldogjob and JustJoin.it (Wrocław and remote offers) with
   [IntelligentWebScraper](https://github.com/MateuszM02/IntelligentWebScrapper): up to 1500 offers.
2. **Preselect:** Claude (Haiku) reads all of them in batches of 200 and keeps the 10 closest to your profile.
3. **Read** those 10 offers' own pages for their full descriptions.
4. **Rank:** Claude (Sonnet) compares them with your profile, using the instructions in `jobFinderPrompt.md`.
5. **Save** the report in `~/.config/jobs/offers/`.

A run takes about 3 minutes. Claude is used through the
[Claude CLI](https://docs.claude.com/en/docs/claude-code) with your Claude subscription (no API key).
It runs with all tools disabled, because offer texts come from the web.

## Install

Git is needed first. The installer downloads IntelligentWebScraper into `dependencies/`, runs its
installer (uv, Python 3.12, Chromium, and an offer to install and log in to the Claude CLI: answer yes,
JobFinder cannot work without it), then prepares JobFinder's own Python environment (`.venv`).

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

1. Describe yourself in `user_profile.json`:

   | Field | Example |
   |---|---|
   | `stanowisko` (role) | `"Junior AI Developer"` |
   | `technologie` (technologies) | `["Python", "PyTorch", "Pandas"]` |
   | `wynagrodzenie` (salary) | `"10k PLN b2b/Permanent"` |
   | `lokalizacja` (location) | `"Wrocław"` |
   | `tryb_pracy` (work mode) | `"Zdalnie lub Wrocław"` |
   | `preferencje` (anything else) | `"Przyjazne dla nowicjuszy..."` |

2. Run it:

   ```sh
   cd JobFinder
   uv run src/main.py
   ```

3. Open the newest file in `~/.config/jobs/offers/`.

## Settings

In `src/configuration.py`: how many offers to scrape (`OFFERS_MAX_COUNT`) and keep (`SUMMARIZE_MAX_COUNT`),
the Claude models, and the scraper's page limit and timeouts. The job boards and their filters are in
`src/WebScrappers/`.

## Files

| Path | What it is |
|---|---|
| `src/main.py` | Runs the steps above |
| `src/WebScrappers/` | One file per job board; `web_scrapper.py` runs IntelligentWebScraper and turns its rows into offers |
| `src/preselection.py` | Step 2 |
| `src/analyzer.py` | Step 4 |
| `src/claude_cli.py` | Calls the Claude CLI |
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
