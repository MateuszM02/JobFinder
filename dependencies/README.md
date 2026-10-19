# Dependencies

`install.ps1` / `install.sh` clone the tools JobFinder runs into this folder (they are not part of
the JobFinder repository) and install them with their own installers:

| Folder | What it is | Used by |
|---|---|---|
| `IntelligentWebScrapper/` | [IntelligentWebScraper](https://github.com/MateuszM02/IntelligentWebScrapper), installed as the `intelligent-web-scraper` command | `src/WebScrappers/` (runs it to scrape job boards and offer pages) |

Re-running the installer pulls the newest version of each. `uninstall.ps1` / `uninstall.sh` asks
before removing them.
