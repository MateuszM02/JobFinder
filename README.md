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
6. **Save** the report in `FoundJobs/`.

A run takes about 3 minutes. Claude is used through the
[Claude CLI](https://docs.claude.com/en/docs/claude-code) with your Claude subscription (no API key).
It runs with all tools disabled, because offer texts come from the web.

## Install

Git is needed first. The installer downloads IntelligentWebScraper into `dependencies/`, runs its
installer (uv, Python 3.12, Chromium, and an offer to install and log in to the Claude CLI: answer yes,
JobFinder cannot work without it), then installs the `job-finder` command. On the first install it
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

**Update:** `git pull`. Changes to JobFinder work at once (the command runs the code in this folder);
run the installer again to also update IntelligentWebScraper.

Keep the folder where it is: the `job-finder` command runs from it. If you move it, run the installer
again from the new place.

## Use

Everything that is yours is in the `YourData/` folder. It is not part of the repository (git ignores
it), so `git pull` never changes it.

1. Describe yourself in `YourData/user_profile.toml` (each field is explained in the file):

   ```toml
   stanowisko = "Junior AI Developer"                 # the role you want
   technologie = ["Python", "PyTorch", "Pandas"]      # technologies you know or want
   wynagrodzenie = "10k PLN b2b/Permanent"            # expected salary
   lokalizacja = "Wrocław"                            # where you can work
   tryb_pracy = "Zdalnie lub Wrocław"                 # remote / hybrid / office
   preferencje = """
   Anything else that matters, on as many lines as you like.
   """
   ```

2. Check your search in `YourData/settings.toml` (see [Settings](#settings)).
3. Run it, from any folder:

   ```sh
   job-finder
   ```

4. Open the newest report in `FoundJobs/` (also git-ignored).

Every step is printed as it starts (`[STEP 2/6] Fetching offers from the job boards`), and every long
task (scraping a job board, preselecting, reading descriptions, the analysis) says when it starts and
how long it took.

## Settings

Your search is in `YourData/settings.toml` (each value is explained in the file). Every setting also
has a `job-finder` option that overrides it for one run, without changing the file:

| Setting | Option | Default | Meaning |
|---|---|---|---|
| `offers_to_scrape` | `--offers-to-scrape N` | `1000` | Offers scraped from all job boards together (shared evenly) |
| `offers_in_report` | `--offers-in-report N` | `10` | Offers Claude keeps and describes in the report |
| `min_offers_for_report` | `--min-offers-for-report N` | `5` | Fewer kept offers than this: no report |
| `max_pages_per_board` | `--max-pages-per-board N` | `20` | Listing pages per job board (about 50 offers each) |
| `bulldogjob.cities` | `--bulldogjob-cities A,B` | `["Wrocław", "Remote"]` | Bulldogjob's city filter (`"Remote"` = remote offers) |
| `justjoin.listings` | `--justjoin-listings A,B` | `["wroclaw", "remote"]` | JustJoin.it listings (`justjoin.it/job-offers/<listing>`), in this order |
| `claude.preselection_model` | `--preselection-model M` | `"haiku"` | Model that reads every offer |
| `claude.analysis_model` | `--analysis-model M` | `"sonnet"` | Model that writes the report |

```sh
job-finder --offers-to-scrape 200                    # a quick run on fewer offers
job-finder --justjoin-listings krakow,remote --bulldogjob-cities "Kraków,Remote"
job-finder --help                                    # every option
```

A mistake is explained instead of starting the run, e.g.:

```
job-finder: error: unrecognized arguments: --ofers-to-scrape 5
  did you mean --offers-to-scrape instead of --ofers-to-scrape?
job-finder: error: argument --offers-to-scrape: must be a whole number, 1 or more (got 'abc')
job-finder: error: with --min-offers-for-report: min_offers_for_report (12) can't be more than offers_in_report (10): no report would ever be written
```

The same checks apply to `settings.toml` and `user_profile.toml`: a wrong value is named, with what it should be.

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
| `FoundJobs/` | The reports (not in git) |
| `src/cli.py` | The `job-finder` command: its options and their checks |
| `src/main.py` | Runs the steps above |
| `src/WebScrappers/` | One file per job board; `web_scrapper.py` runs IntelligentWebScraper and turns its rows into offers |
| `src/preselection.py` | Step 3 |
| `src/analyzer.py` | Step 5 |
| `src/claude_cli.py` | Calls the Claude CLI |
| `src/configuration.py` | Reads and checks `YourData/settings.toml`; technical settings |
| `src/settings_spec.py` | The list of settings: their option, and what a valid value is |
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

It always removes the `job-finder` command. It asks first (Enter = yes) before deleting `FoundJobs/` and before
removing IntelligentWebScraper (whose own uninstaller then asks about its parts: scrape history,
Claude CLI, Git, uv). `JOB_FINDER_AUTO_UNINSTALL=1` answers yes to everything.
