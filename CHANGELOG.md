# Changelog

All notable changes to **JobFinder** are documented here. `job-finder update` and the platform installers read this file to display what changed on upgrade.

## 0.5.2
- Hardened SQLite offer-cache sync (transient lock/I/O errors no longer quarantine healthy DBs, `-wal`/`-shm` sidecars are excluded from conflict cleanup, conflict files are unlinked only after commit, timestamps stay monotonic, and `seed_from_paths()` batches into one transaction)
- Hardened atomic writes (`flush` + `fsync`), preset corruption guards, profile name validation, localhost security headers (`CSP`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, required `Host`), bounded search log buffer with `SIGKILL` escalation, `15-20k` salary-range parsing, and explicit `installer_runner` injection in `updater.py` (removing `JOB_FINDER_TEST_INSTALLER` ambient env execution)
- Unlocked `schema_cache` across LLM calls with per-`(site, kind)` locks and fresh reload-merge, lowered `MAX_LINKS` to `250` with tracking-param stripping and anchor truncation, interleaved preselection batches round-robin, tightened description cleaning & analysis payload allowlist, and avoided `check_updates` network probes on listing scrapes
- Hardened macOS/Linux/Windows installers, uninstallers (UTF-8 no-BOM across PS 5.1/PS 7 profiles, symlink-safe `.zshrc` marker removal, `JOB_FINDER_STATE_DIR` isolation, `job-finder-web` cleanup), and 3-shell completions (`nounset`/`set -u` guards, PowerShell `$prev` trailing-space fix)
- Lowered cyclomatic complexity in `cli.py`, `criteria_model.py`, `updater.py`, and `report_checks.py`; consolidated settings validation/migration into `settings_spec.py`; added Web UI `apiJson` error handling, poll backoff, `NaN` guards, `:focus-visible`, and ARIA roles; added `[tool.pyright]` config

## 0.5.1
- Changed the default `backup321` offer-cache path from `<common>/job-finder/` to `<backup321 localRoot>/common/projects/JobFinder/YourData/`
- Switched the 60-day cache to cross-profile scope (`all`) with dual matching by normalized `(company, title)` or normalized `url`, so already-evaluated offers are skipped regardless of active profile
- Added `seed_from_paths()` (`parse_report_txt`, `parse_applications_md`) to pre-seed `evaluated_offers.db` from prior report `.txt` and daily application `.md` logs with file-date timestamps

## 0.5.0
- Added a 60-day persistent SQLite evaluated-offer cache (`evaluated_offers.db`) keyed by normalized `(company, title)` (with canonical URL fallback) so cross-board duplicates already evaluated by the strong model are pruned right after algorithmic filtering and before the fast preselection LLM
- Auto-resolves cache storage outside git (`JOB_FINDER_OFFER_CACHE_DIR` / `offer_cache_dir` -> `<backup321 localRoot>/common/projects/JobFinder/YourData/` -> `YourData/`), prunes entries older than 60 days on subsequent runs, reconciles `backup321` `.conflict*` copies, and exposes `offer_cache_dir` in `job-finder config`, the localhost Web UI, and `job-finder doctor`

## 0.4.2
- Updated documented Antigravity model defaults to Gemini 4 (`gemini-4-hydrogen-low` for `fast`, `gemini-4-neon-high` for `strong`) matching `IntelligentWebScraper` `v0.31.0`

## 0.4.1
- Fixed shell tab completions (`job-finder <TAB>`) to show all commands, flags (including `--batch`), and all `config` keys across zsh, bash, and PowerShell
- Raised `LLMError` instead of `ScraperError` when `intelligent-web-scraper scrape` fails due to an AI error so searches abort cleanly and save a temporary checkpoint

## 0.4.0
- Switch Google provider from free-tier Gemini API keys to Antigravity (`agy` CLI) so searches draw from your Google AI Pro / Antigravity quota pool (`claude`, `chatgpt`, `antigravity` only)
- Stop immediately on any `LLMError` and atomically save a temporary JSON search checkpoint (`step`, error message, found/filtered/preselected/described offers, AI usage) instead of crashing or continuing with skipped batches
- Update `uninstall.sh` / `uninstall.ps1` to remove all installed dependencies (`uv`, `job-finder`, `IntelligentWebScraper`, CLIs, Chromium) while always keeping created files (`FoundJobs/` and `YourData/`) intact

## 0.3.0
- `backup321`-style `job-finder help` command (with `-h` / `--help` alignment)
- `job-finder update [--dry-run] [--force]` to check and update JobFinder and `dependencies/IntelligentWebScrapper` from git
- `job-finder version` with git commit/branch display, `installed.json` mismatch detection, and dynamic release notes
- `job-finder doctor` diagnostics across Python, `uv`, `intelligent-web-scraper`, AI provider, `YourData/`, schema cache, `FoundJobs/`, and completions
- `job-finder config [list|get|set|reset]` terminal configuration manager with cross-field validation
- Native shell tab-completions (`zsh`, `bash`, `PowerShell`) wired into `install.sh`, `install.ps1`, `uninstall.sh`, and `uninstall.ps1`

## 0.2.0
- Localhost Config & Filter Studio (`job-finder` / `job-finder --web`) with 2-mode criteria (`preference` vs `mandatory`)
- Deterministic pre-LLM offer filter, salary/seniority/contract filters, and cross-board deduplication
- `jobFinder` alias exposed alongside `job-finder` across `zsh`, `bash`, and PowerShell

## 0.1.0
- Initial JobFinder pipeline: automated job board scraping, schema caching, AI preselection, full-offer descriptions, and Polish ranking reports in `FoundJobs/`
