"""Terminal config management for JobFinder (`job-finder config [list|get|set|reset]`).

Mirrors backup321's `config` command while delegating validation and atomic TOML
persistence to config_store so CLI and Web UI stay 100% consistent.
"""
import copy
import sys
import tomllib

import config_store
from criteria_engine import ALL_CRITERIA, DEFAULT_WEIGHTS, normalize_criteria

_SETTINGS_KEYS = (
    "offers_to_scrape",
    "batch",
    "offers_in_report",
    "offers_in_list",
    "min_offers_for_report",
    "max_pages_per_board",
    "offer_cache_dir",
    "llm.preselection_model",
    "llm.analysis_model",
)
_FILTER_LIST_KEYS = (
    "search_filters.seniority",
    "search_filters.contract_types",
    "search_filters.required_keywords",
    "search_filters.excluded_keywords",
    "search_filters.excluded_companies",
)
_ALIASES = {
    "preselection_model": "llm.preselection_model",
    "analysis_model": "llm.analysis_model",
    "min_salary_pln": "search_filters.min_salary_pln",
}


def all_config_keys() -> list[str]:
    keys = [*_SETTINGS_KEYS, "websites", "search_filters.min_salary_pln", *_FILTER_LIST_KEYS]
    for name in ALL_CRITERIA:
        keys.append(f"criteria.{name}.mode")
        keys.append(f"criteria.{name}.weight")
        if name == "technologie":
            keys.append("criteria.technologie.match_mode")
            keys.append("criteria.technologie.min_match")
    return keys


def _canonical_key(raw: str) -> str | None:
    needle = (raw or "").strip().lower()
    if needle in _ALIASES:
        return _ALIASES[needle]
    for key in all_config_keys():
        if key.lower() == needle:
            return key
    return None


def _example_defaults() -> dict:
    ex = config_store.project_dir() / "YourData.example"
    with open(ex / "settings.toml", "rb") as f:
        settings = tomllib.load(f)
    settings.setdefault("offer_cache_dir", "")
    if "llm" not in settings and "claude" in settings:
        settings["llm"] = settings.pop("claude")
    with open(ex / "websites.toml", "rb") as f:
        websites_data = tomllib.load(f)
    websites, _ = config_store.validate_websites(websites_data.get("websites", []))
    return {
        "settings": settings,
        "websites": websites,
        "profile": {
            "criteria": normalize_criteria({}),
            "search_filters": {
                "min_salary_pln": 0,
                "seniority": [],
                "contract_types": [],
                "required_keywords": [],
                "excluded_keywords": [],
                "excluded_companies": [],
            },
        },
    }


def _get_value(bundle: dict, key: str):
    if key == "websites":
        return list(bundle.get("websites") or [])
    if key.startswith("llm."):
        return (bundle.get("settings", {}).get("llm") or {}).get(key.split(".", 1)[1])
    if key in _SETTINGS_KEYS:
        val = bundle.get("settings", {}).get(key)
        return (val or "") if key == "offer_cache_dir" else val
    if key.startswith("search_filters."):
        return (bundle.get("profile", {}).get("search_filters") or {}).get(key.split(".", 1)[1])
    if key.startswith("criteria."):
        _, name, field = key.split(".", 2)
        return (bundle.get("profile", {}).get("criteria") or {}).get(name, {}).get(field)
    raise KeyError(key)


def _set_value(bundle: dict, key: str, value) -> None:
    if key == "websites":
        bundle["websites"] = value
    elif key.startswith("llm."):
        bundle["settings"].setdefault("llm", {})[key.split(".", 1)[1]] = value
    elif key == "offer_cache_dir":
        if value:
            bundle["settings"][key] = value
        else:
            bundle["settings"].pop(key, None)
    elif key in _SETTINGS_KEYS:
        bundle["settings"][key] = value
    elif key.startswith("search_filters."):
        bundle["profile"].setdefault("search_filters", {})[key.split(".", 1)[1]] = value
    elif key.startswith("criteria."):
        _, name, field = key.split(".", 2)
        crit = bundle["profile"].setdefault("criteria", normalize_criteria(bundle["profile"]))
        crit.setdefault(name, {"mode": "preference", "weight": DEFAULT_WEIGHTS[name]})[field] = value


def _parse_int(raw: str, key: str, *, minimum: int, maximum: int | None = None) -> tuple[bool, int | str]:
    text = (raw or "").strip()
    try:
        num = int(text)
    except ValueError:
        num = None
    if num is None or num < minimum or (maximum is not None and num > maximum):
        bounds = f"between {minimum} and {maximum}" if maximum is not None else f"{minimum} or more"
        return False, f"{key} must be a whole number ({bounds}), got {raw!r}"
    return True, num


def _parse_csv(raw: str) -> list[str]:
    text = (raw or "").strip()
    if not text or text.lower() in ("none", "[]"):
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _parse_config_value(key: str, raw: str) -> tuple[bool, object]:
    if key in ("offers_to_scrape", "batch", "offers_in_report", "offers_in_list", "min_offers_for_report", "max_pages_per_board"):
        return _parse_int(raw, key, minimum=1)
    if key == "offer_cache_dir":
        val = (raw or "").strip()
        if val.lower() in ("", "auto", "default", "none"):
            return True, ""
        if "\x00" in val:
            return False, f"{key} must be a valid folder path"
        return True, val
    if key in ("llm.preselection_model", "llm.analysis_model"):
        val = (raw or "").strip()
        return (True, val) if val else (False, f"{key} must not be empty")
    if key == "websites":
        items = _parse_csv(raw)
        sites, errs = config_store.validate_websites(items)
        return (True, sites) if not errs else (False, "; ".join(errs))
    if key == "search_filters.min_salary_pln":
        return _parse_int(raw, key, minimum=0)
    if key in _FILTER_LIST_KEYS:
        return True, _parse_csv(raw)
    if key.endswith(".mode"):
        val = (raw or "").strip().lower()
        return (True, val) if val in ("preference", "mandatory") else (
            False, f"{key} must be 'preference' or 'mandatory' (got {raw!r})"
        )
    if key.endswith(".weight"):
        return _parse_int(raw, key, minimum=0, maximum=100)
    if key == "criteria.technologie.match_mode":
        val = (raw or "").strip().lower()
        return (True, val) if val in ("any", "min", "all") else (
            False, f"{key} must be 'any', 'min', or 'all' (got {raw!r})"
        )
    if key == "criteria.technologie.min_match":
        return _parse_int(raw, key, minimum=1)
    return False, f"Unsupported setting key {key!r}"


def _format_value(val) -> str:
    if isinstance(val, list):
        return ", ".join(str(x) for x in val) if val else "(none)"
    return str(val)


def run_config(action: str | None = None, key_arg: str | None = None, val_arg: str | None = None) -> int:
    """Handle `job-finder config [list|get|set|reset] [key] [value]`."""
    act = (action or "list").strip().lower()
    if act not in ("list", "get", "set", "reset"):
        print(
            f"job-finder: error: unknown config action {action!r}. Use: job-finder config [list|get|set|reset]",
            file=sys.stderr,
        )
        return 1

    try:
        bundle = config_store.load_all_config()
    except (OSError, SystemExit) as exc:
        print(f"job-finder: error: failed to load YourData config: {exc}", file=sys.stderr)
        return 1

    defaults = _example_defaults()

    if act == "list":
        print("Current configuration (values differing from YourData.example defaults are marked *):")
        for key in all_config_keys():
            cur_val = _get_value(bundle, key)
            def_val = _get_value(defaults, key)
            mark = "*" if cur_val != def_val else " "
            print(f"  {mark} {key:<34} {_format_value(cur_val)}")
        print("Change with: job-finder config set <key> <value>  |  Reset: job-finder config reset <key|all>")
        return 0

    if act == "get":
        if not key_arg:
            print("job-finder: error: usage: job-finder config get <key>", file=sys.stderr)
            return 1
        key = _canonical_key(key_arg)
        if not key:
            print(
                f"job-finder: error: unknown setting {key_arg!r}. Run `job-finder config list` to see valid keys.",
                file=sys.stderr,
            )
            return 1
        print(_format_value(_get_value(bundle, key)))
        return 0

    if act == "set":
        if not key_arg or val_arg is None:
            print("job-finder: error: usage: job-finder config set <key> <value>", file=sys.stderr)
            return 1
        key = _canonical_key(key_arg)
        if not key:
            print(
                f"job-finder: error: unknown setting {key_arg!r}. Run `job-finder config list` to see valid keys.",
                file=sys.stderr,
            )
            return 1
        ok, parsed = _parse_config_value(key, val_arg)
        if not ok:
            print(f"job-finder: error: {parsed}", file=sys.stderr)
            return 1
        updated = copy.deepcopy(bundle)
        _set_value(updated, key, parsed)
        if errs := config_store.save_all_config(updated):
            print("job-finder: error: " + "; ".join(errs), file=sys.stderr)
            return 1
        print(f"config: set {key} = {_format_value(parsed)}")
        return 0

    # act == "reset"
    if not key_arg:
        print("job-finder: error: usage: job-finder config reset <key|all>", file=sys.stderr)
        return 1
    updated = copy.deepcopy(bundle)
    if key_arg.strip().lower() == "all":
        for key in all_config_keys():
            _set_value(updated, key, copy.deepcopy(_get_value(defaults, key)))
        if errs := config_store.save_all_config(updated):
            print("job-finder: error: " + "; ".join(errs), file=sys.stderr)
            return 1
        print("config: reset all settings, websites, search_filters, and criteria to defaults")
        return 0

    key = _canonical_key(key_arg)
    if not key:
        print(
            f"job-finder: error: unknown setting {key_arg!r}. Run `job-finder config list` to see valid keys.",
            file=sys.stderr,
        )
        return 1
    default_val = copy.deepcopy(_get_value(defaults, key))
    _set_value(updated, key, default_val)
    if errs := config_store.save_all_config(updated):
        print("job-finder: error: " + "; ".join(errs), file=sys.stderr)
        return 1
    print(f"config: reset {key} to default ({_format_value(default_val)})")
    return 0
