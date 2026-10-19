# JobFinder

Finds the job offers that fit your profile (`user_profile.json`): scrapes job boards
(Bulldogjob, JustJoin.it), keeps the offers closest to your profile by OpenAI embeddings, then has
an OpenAI model rank and describe the best ones. The report is saved in `~/.config/jobs/offers`.

## Install

Scraping is done by [IntelligentWebScraper](https://github.com/MateuszM02/IntelligentWebScrapper), a
mandatory dependency. The installer clones it into `dependencies/IntelligentWebScrapper` and runs its
own installer (uv, Python 3.12, the `intelligent-web-scraper` command, Chromium, and an offer to
install the Claude CLI it uses once per new site), then creates JobFinder's Python environment (`.venv`).
Git is needed first.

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

Put your OpenAI API key in `~/.config/OpenAI_API_key.txt` (one line).

**Update:** `git pull`, then run the installer again; it also pulls the newest IntelligentWebScraper.

## Use

```
cd JobFinder
uv run src/main.py
```

Settings (models, how many offers, scraper limits and timeouts) are in `src/configuration.py`.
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
CLI, Git, uv). Your OpenAI API key file stays. `JOB_FINDER_AUTO_UNINSTALL=1` answers yes to everything.
