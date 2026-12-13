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
    optional: bool = False # may be missing from settings.toml

    @property
    def name(self):
        return ".".join(self.keys)


SETTINGS_SPEC = [
    Setting(("offers_to_scrape",), "--offers-to-scrape", "count", "offers scraped from all job boards together"),
    Setting(("batch",), "--batch", "count", "which offers_to_scrape offers to fetch: 1 = the first ones, "
            "2 and later = the next ones this profile was not given since its last batch 1 (default: 1)", optional=True),
    Setting(("offers_in_report",), "--offers-in-report", "count", "offers the AI keeps and describes in the report"),
    Setting(("offers_in_list",), "--offers-in-list", "count", "best offers kept in all: the report describes the first "
            "offers_in_report, a second file lists the rest without a summary (default: offers_in_report)", optional=True),
    Setting(("min_offers_for_report",), "--min-offers-for-report", "count", "fewer kept offers than this: no report"),
    Setting(("max_pages_per_board",), "--max-pages-per-board", "count", "pages per listing address (about 50 offers each)"),
    Setting(("llm", "preselection_model"), "--preselection-model", "text", 'model that reads every offer and learns new websites\' columns: "fast", "strong" or a model name'),
    Setting(("llm", "analysis_model"), "--analysis-model", "text", 'model that writes the report: "fast", "strong" or a model name'),
]


# Preselection keeps the best offers_in_list of each batch of 200 offers until one batch is left: keeping
# half a batch or more would never get there.
LIST_MAX = 100


def list_problems(settings):
    """What is wrong with offers_in_list (missing = offers_in_report) next to the other counts, or []."""
    report, scrape = settings["offers_in_report"], settings["offers_to_scrape"]
    listed = settings.get("offers_in_list") or report   # None too: `job-finder config reset` leaves it so
    name = "offers_in_list" if settings.get("offers_in_list") else "offers_in_report"
    if listed < report:
        return [f"offers_in_list ({listed}) can't be less than offers_in_report ({report}): the report has the first "
                f"{report} of the list"]
    if listed > LIST_MAX:
        return [f"{name} ({listed}) can be at most {LIST_MAX}"]
    if listed > scrape:
        return [f"{name} ({listed}) can't be more than offers_to_scrape ({scrape})"]
    return []


def problem_with(setting, value):
    """What is wrong with this value of the setting, or None when it is fine."""
    if setting.kind == "count":
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return f"{setting.name} must be a whole number, 1 or more (it is {value!r})"
    elif not isinstance(value, str) or not value.strip():
        return f'{setting.name} must be a name in quotes, e.g. "strong" (it is {value!r})'
    return None
