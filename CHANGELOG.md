# Changelog

All notable changes to **JobFinder** are documented here. `job-finder update` and the platform installers read this file to display what changed on upgrade.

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
