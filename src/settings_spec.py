"""The settings in YourData/settings.toml: where each one is, the job-finder option that overrides it,
and what a valid value looks like. Kept apart from configuration.py so `job-finder --help` works even
when settings.toml is missing or broken."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Setting:
    keys: tuple # where it is in settings.toml, e.g. ("llm", "analysis_model")
    option: str # the job-finder option that overrides it
    kind: str # "count" (whole number, 1 or more) or "text"
    help: str

    @property
    def name(self):
        return ".".join(self.keys)


SETTINGS_SPEC = [
    Setting(("offers_to_scrape",), "--offers-to-scrape", "count", "offers scraped from all job boards together"),
    Setting(("offers_in_report",), "--offers-in-report", "count", "offers the AI keeps and describes in the report"),
    Setting(("min_offers_for_report",), "--min-offers-for-report", "count", "fewer kept offers than this: no report"),
    Setting(("max_pages_per_board",), "--max-pages-per-board", "count", "pages per listing address (about 50 offers each)"),
    Setting(("llm", "preselection_model"), "--preselection-model", "text", 'model that reads every offer and learns new websites\' columns: "fast", "strong" or a model name'),
    Setting(("llm", "analysis_model"), "--analysis-model", "text", 'model that writes the report: "fast", "strong" or a model name'),
]


def problem_with(setting, value):
    """What is wrong with this value of the setting, or None when it is fine."""
    if setting.kind == "count":
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return f"{setting.name} must be a whole number, 1 or more (it is {value!r})"
    elif not isinstance(value, str) or not value.strip():
        return f'{setting.name} must be a name in quotes, e.g. "strong" (it is {value!r})'
    return None
