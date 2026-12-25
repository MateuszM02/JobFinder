# JobFinder — Agent Guide

Pure-Python (stdlib only, `dependencies = []`, Python >= 3.11) job-offer scraper, deterministic 2-mode filter, 60-day SQLite evaluated-offer cache, and AI preselection/report pipeline.

## Verify Commands
- Tests (offline, zero LLM calls): `.venv/bin/pytest`
- Environment & config health: `job-finder doctor`
- Layout hygiene: `python3 ~/.gemini/config/skills/repo-architect/scripts/audit_layout.py . --json`

## Key Paths
- `src/cli.py` — CLI entry point (`job-finder`, bare opens localhost Web UI; `--cli` runs the 6-step pipeline)
- `src/web_ui.py` + `src/web/index.html` — stdlib HTTP server & config/filter studio (`127.0.0.1` only)
- `src/criteria_parsers.py` + `src/criteria_engine.py` — 2-mode (`preference` vs `mandatory`) filter & scorer
- `src/cost_optimizer.py` + `src/preselection.py` + `src/analyzer.py` — pipe-table preselection, RODO stripping, integer-ID hydration
- `src/evaluated_cache.py` — 60-day cross-profile SQLite cache (stored outside git in `offer_cache_dir`, `<backup321>/common/projects/JobFinder/YourData/`, or `YourData/`)
- `src/WebScrappers/web_scrapper.py`, `src/listing_finder.py`, `src/schema_cache.py` — parallel board scraping, link discovery, cached column mapping
- `src/utils.py` — shared `atomic_write_text`, `norm_url`, `fold_text`, `normalize_job_key_parts`

## Pitfalls
- `install.sh` / `install.ps1` clone `IntelligentWebScrapper` into gitignored `dependencies/IntelligentWebScrapper/`. Push scraper changes separately and pull that nested clone.
- `job-finder update --force` resets tracked local changes to `FETCH_HEAD`. Refresh `installed.json` via `updater.write_installed_version_info(...)` after local commits so `job-finder doctor` reports a match.
- Never commit `YourData/`, `FoundJobs/`, `.env`, or `*evaluated_offers.db*`.
- Never reorder `preselection.preselect_offers()` away from `filter_offers -> filter_cached_offers -> deduplicate_offers` (`tests/test_evaluated_cache.py` asserts exact counts).
