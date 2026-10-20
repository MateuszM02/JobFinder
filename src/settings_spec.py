"""The settings in YourData/settings.toml: where each one is, the job-finder option that overrides it,
and what a valid value looks like. Kept apart from configuration.py so `job-finder --help` works even
when settings.toml is missing or broken."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Setting:
    keys: tuple # where it is in settings.toml, e.g. ("claude", "analysis_model")
    option: str # the job-finder option that overrides it
    kind: str # "count" (whole number, 1 or more), "names" (list of texts) or "text"
    help: str

    @property
    def name(self):
        return ".".join(self.keys)


SETTINGS_SPEC = [
    Setting(("offers_to_scrape",), "--offers-to-scrape", "count", "offers scraped from all job boards together"),
    Setting(("offers_in_report",), "--offers-in-report", "count", "offers Claude keeps and describes in the report"),
    Setting(("min_offers_for_report",), "--min-offers-for-report", "count", "fewer kept offers than this: no report"),
    Setting(("max_pages_per_board",), "--max-pages-per-board", "count", "listing pages per job board (about 50 offers each)"),
    Setting(("bulldogjob", "cities"), "--bulldogjob-cities", "names",
            'Bulldogjob\'s cities, comma-separated, e.g. "Wrocław,Remote" ("Remote" = remote offers)'),
    Setting(("justjoin", "listings"), "--justjoin-listings", "names",
            'JustJoin.it listings (justjoin.it/job-offers/<listing>), comma-separated, e.g. "wroclaw,remote"'),
    Setting(("claude", "preselection_model"), "--preselection-model", "text", 'Claude model that reads every offer, e.g. "haiku"'),
    Setting(("claude", "analysis_model"), "--analysis-model", "text", 'Claude model that writes the report, e.g. "sonnet"'),
]


def problem_with(setting, value):
    """What is wrong with this value of the setting, or None when it is fine."""
    if setting.kind == "count":
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return f"{setting.name} must be a whole number, 1 or more (it is {value!r})"
    elif setting.kind == "names":
        if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
            return f'{setting.name} must be a list of names, e.g. ["Wrocław", "Remote"] (it is {value!r})'
    elif not isinstance(value, str) or not value.strip():
        return f'{setting.name} must be a name in quotes, e.g. "sonnet" (it is {value!r})'
    return None
