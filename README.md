# JobFinder

Finds the job offers that fit your profile (`user_profile.json`): scrapes job boards
(Bulldogjob, JustJoin.it), has Claude preselect the offers closest to your profile, then has Claude
rank and describe the best ones. The report is saved in `~/.config/jobs/offers`.

Every LLM call goes through the [Claude CLI](https://docs.claude.com/en/docs/claude-code) (`claude -p`,
your Claude subscription, no API key, all tools disabled since offers are untrusted web text). Only what
the job boards show is used: a field an offer does not show (salary, location, ...) stays empty.

## Install

Scraping is done by [IntelligentWebScraper](https://github.com/MateuszM02/IntelligentWebScrapper), a
mandatory dependency. The installer clones it into `dependencies/IntelligentWebScrapper` and runs its
own installer (uv, Python 3.12, the `intelligent-web-scraper` command, Chromium, and an offer to
install the Claude CLI and log in), then creates JobFinder's Python environment (`.venv`).
Git is needed first. JobFinder cannot run without the Claude CLI, so answer yes to it.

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

**Update:** `git pull`, then run the installer again; it also pulls the newest IntelligentWebScraper.

## Use

```
cd JobFinder
uv run src/main.py
```

Settings (Claude models, how many offers, scraper limits and timeouts) are in `src/configuration.py`.
Preselection (`haiku`) reads the offers in batches of 200 and keeps the best 10; the analysis (`sonnet`)
ranks those with the instructions in `jobFinderPrompt.md`.
The job boards and their filters (Wrocław + remote) are in `src/WebScrappers/`; each one runs
`intelligent-web-scraper scrape <listing URL> --max-records N --max-pages P --format json`, and the
offers kept for the report get their description from `intelligent-web-scraper scrape <offer URL> --max-records 1`.

## Uninstall

```powershell
powershell -ExecutionPolicy Bypass -File JobFinder\uninstall.ps1
```

```sh
sh JobFinder/uninstall.sh
```

It always removes `.venv`. It asks first (Enter = yes) before deleting your saved reports and before
removing IntelligentWebScraper (its own uninstaller then asks about its parts: scrape history, Claude
CLI, Git, uv). `JOB_FINDER_AUTO_UNINSTALL=1` answers yes to everything.
