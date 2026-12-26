"""Pure-stdlib TOML config loader, validator, atomic writer, and preset manager for JobFinder.

Reads and writes YourData/settings.toml, YourData/websites.toml, YourData/user_profile.toml,
and YourData/presets.json while preserving 100% backwards compatibility with existing TOML files.
"""
import copy
import json
import os
import re
import shutil
import threading
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from criteria_engine import (
    ALL_CRITERIA,
    CORE_CRITERIA,
    DEFAULT_WEIGHTS,
    normalize_criteria,
    profile_work_modes,
    validate_criteria_config,
    work_mode_problem,
)
from settings_spec import SETTINGS_SPEC, list_problems, problem_with
from utils import atomic_write_text

BUILTIN_PRESETS = {
    "Balanced (Preference Scoring)": {
        "description": "All core fields act as weighted preferences; LLM decides missing fields (classic behavior).",
        "criteria": {name: {"mode": "preference", "weight": DEFAULT_WEIGHTS[name]} for name in CORE_CRITERIA},
        "search_filters": {},
    },
    "Cost-Saver (Mandatory Core Filters)": {
        "description": "Reject wrong role, tech stack, and work mode deterministically before any LLM call.",
        "criteria": {
            "stanowisko": {"mode": "mandatory", "weight": 20},
            "technologie": {"mode": "mandatory", "weight": 25, "match_mode": "any", "min_match": 1},
            "wynagrodzenie": {"mode": "preference", "weight": 20},
            "lokalizacja": {"mode": "preference", "weight": 15},
            "tryb_pracy": {"mode": "mandatory", "weight": 20},
            "preferencje": {"mode": "preference", "weight": 20},
        },
        "search_filters": {},
    },
    "Strict Salary & Remote/City Gate": {
        "description": "Maximum pre-LLM filtering: rejects missing/low salary, wrong city, wrong work mode, and wrong stack.",
        "criteria": {
            "stanowisko": {"mode": "mandatory", "weight": 20},
            "technologie": {"mode": "mandatory", "weight": 25, "match_mode": "min", "min_match": 2},
            "wynagrodzenie": {"mode": "mandatory", "weight": 25},
            "lokalizacja": {"mode": "mandatory", "weight": 15},
            "tryb_pracy": {"mode": "mandatory", "weight": 15},
            "preferencje": {"mode": "preference", "weight": 20},
        },
        "search_filters": {},
    },
}


def project_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def data_root() -> Path:
    return Path(os.environ.get("JOB_FINDER_DATA_ROOT") or project_dir())


def your_data_dir() -> Path:
    return data_root() / "YourData"


def offers_dir() -> Path:
    return data_root() / "FoundJobs"


def ensure_your_data() -> Path:
    """Create YourData/ from YourData.example/ if missing so the Web UI works on a fresh clone."""
    target = your_data_dir()
    example = project_dir() / "YourData.example"
    if not target.exists():
        shutil.copytree(example, target)
    else:
        for src in example.iterdir():
            dst = target / src.name
            if src.is_file() and not dst.exists():
                shutil.copy2(src, dst)
    return target


PROFILE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
_PRESETS_LOCK = threading.RLock()


def profile_path(name: str = "") -> Path | None:
    """YourData/user_profile.toml for "", YourData/user_profile_NAME.toml for a name (as job-finder --profile
    NAME reads it), or None for a name that is not 1-40 letters, digits, - or _."""
    name = (name or "").strip()
    if not name:
        return your_data_dir() / "user_profile.toml"
    return your_data_dir() / f"user_profile_{name}.toml" if PROFILE_NAME_RE.fullmatch(name) else None


def list_profiles() -> list[str]:
    """"" (user_profile.toml) first, then the names of YourData/user_profile_NAME.toml."""
    names = (p.stem.removeprefix("user_profile_") for p in your_data_dir().glob("user_profile_*.toml"))
    return [""] + sorted(n for n in names if PROFILE_NAME_RE.fullmatch(n))


def create_profile(name: str, copy_from: str = "") -> list[str]:
    """New YourData/user_profile_NAME.toml, a copy of profile copy_from (or of the example profile)."""
    target = profile_path(name) if (name or "").strip() else None
    if target is None:
        return ["profile name must be 1-40 letters, digits, - or _ (e.g. cpp)"]
    if target.exists():
        return [f"{target.name} already exists"]
    source = profile_path(copy_from)
    if source is None or not source.is_file():
        source = project_dir() / "YourData.example" / "user_profile.toml"
    _atomic_write(target, source.read_text(encoding="utf-8"))
    return []


def _atomic_write(path: Path, content: str) -> None:
    atomic_write_text(path, content)


def _toml_str(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _toml_multiline_or_str(value: str) -> str:
    text = str(value)
    if "\n" not in text or '"""' in text or text.endswith('"'):
        return _toml_str(text)
    escaped = text.replace("\\", "\\\\")
    return f'"""\n{escaped}\n"""'


def _toml_str_list(items: list[str]) -> str:
    return "[" + ", ".join(_toml_str(str(i)) for i in items) + "]"


def _host(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        return ""
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


# ------------------------------------------------------------------ Validation


def validate_settings(settings: dict) -> list[str]:
    if not isinstance(settings, dict):
        return ["settings must be an object"]
    found = []
    for setting in SETTINGS_SPEC:
        value = settings
        for key in setting.keys:
            if not isinstance(value, dict) or key not in value:
                value = None
                break
            value = value[key]
        if value is None:
            if not setting.optional:
                found.append(f"{setting.name} is missing")
        elif problem := problem_with(setting, value):
            found.append(problem)
    if not found:
        scrape = settings["offers_to_scrape"]
        report = settings["offers_in_report"]
        minimum = settings["min_offers_for_report"]
        if report > scrape:
            found.append(f"offers_in_report ({report}) can't be more than offers_to_scrape ({scrape})")
        if minimum > report:
            found.append(f"min_offers_for_report ({minimum}) can't be more than offers_in_report ({report})")
        found += list_problems(settings)
    cache_dir = settings.get("offer_cache_dir")
    if cache_dir is not None and (not isinstance(cache_dir, str) or "\x00" in cache_dir):
        found.append(f"offer_cache_dir must be a folder path string (got {cache_dir!r})")
    return found


def validate_websites(entries) -> tuple[list[str], list[str]]:
    if not isinstance(entries, list) or not entries:
        return [], ['websites must be a non-empty list, e.g. ["bulldogjob.pl", "justjoin.it"]']
    websites, found = [], []
    for entry in entries:
        if not isinstance(entry, str) or not entry.strip():
            found.append(f"{entry!r} is not a website address")
            continue
        text = entry.strip()
        address = text if "://" in text else "https://" + text
        parts = urlsplit(address)
        site = _host(address)
        if parts.scheme not in ("http", "https") or not site or "." not in site:
            found.append(f'"{text}" is not a website address, e.g. "justjoin.it"')
        elif parts.path.strip("/") or parts.query or parts.fragment:
            found.append(f'"{text}": write only the bare domain "{site}"')
        elif site in websites:
            found.append(f'"{site}" is listed twice')
        else:
            websites.append(site)
    return websites, found


def validate_profile(profile: dict) -> list[str]:
    if not isinstance(profile, dict):
        return ["profile must be an object"]
    found = []
    for field in ("stanowisko", "wynagrodzenie", "lokalizacja", "tryb_pracy", "preferencje"):
        if field not in profile:
            found.append(f"{field} is missing")
        elif field == "tryb_pracy":
            if problem := work_mode_problem(profile[field]):
                found.append(problem)
        elif not isinstance(profile[field], str):
            found.append(f"{field} must be text")
    techs = profile.get("technologie")
    if not isinstance(techs, list) or not all(isinstance(t, str) for t in techs):
        found.append("technologie must be a list of strings")
    found += validate_criteria_config(profile)
    return found


# ------------------------------------------------------------------ Serialization


def serialize_settings_toml(settings: dict) -> str:
    llm = settings.get("llm") or {}
    cache_dir = str(settings.get("offer_cache_dir") or "").strip()
    lines = [
        "# JobFinder search settings (editable via CLI, TOML, or `job-finder --web`).",
        f"offers_to_scrape = {int(settings['offers_to_scrape'])}",
        *([f"batch = {int(settings['batch'])}"] if settings.get("batch") else []),
        f"offers_in_report = {int(settings['offers_in_report'])}",
        *([f"offers_in_list = {int(settings['offers_in_list'])}"] if settings.get("offers_in_list") else []),
        f"min_offers_for_report = {int(settings['min_offers_for_report'])}",
        f"max_pages_per_board = {int(settings['max_pages_per_board'])}",
        *([f"offer_cache_dir = {_toml_str(cache_dir)}"] if cache_dir else []),
        "",
        "[llm]",
        f"preselection_model = {_toml_str(llm['preselection_model'].strip())}",
        f"analysis_model = {_toml_str(llm['analysis_model'].strip())}",
        "",
    ]
    return "\n".join(lines)


def serialize_websites_toml(websites: list[str]) -> str:
    lines = [
        "# Job boards searched by JobFinder (bare domains only).",
        f"websites = {_toml_str_list(websites)}",
        "",
    ]
    return "\n".join(lines)


def serialize_profile_toml(profile: dict) -> str:
    techs = [t.strip() for t in profile.get("technologie", []) if isinstance(t, str) and t.strip()]
    lines = [
        "# JobFinder candidate profile & 2-mode criteria config (editable via TOML or `job-finder --web`).",
        f"stanowisko = {_toml_str(profile.get('stanowisko', '').strip())}",
        f"technologie = {_toml_str_list(techs)}",
        f"wynagrodzenie = {_toml_str(profile.get('wynagrodzenie', '').strip())}",
        f"lokalizacja = {_toml_str(profile.get('lokalizacja', '').strip())}",
        f"tryb_pracy = {_toml_str_list(profile_work_modes(profile.get('tryb_pracy')))}",
        f"preferencje = {_toml_multiline_or_str(profile.get('preferencje', '').strip())}",
    ]

    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    cleaned_filters = {
        "min_salary_pln": round(filters.get("min_salary_pln") or 0),
        "seniority": [s.strip().lower() for s in (filters.get("seniority") or []) if isinstance(s, str) and s.strip()],
        "contract_types": [c.strip().lower() for c in (filters.get("contract_types") or []) if isinstance(c, str) and c.strip()],
        "required_keywords": [k.strip() for k in (filters.get("required_keywords") or []) if isinstance(k, str) and k.strip()],
        "excluded_keywords": [k.strip() for k in (filters.get("excluded_keywords") or []) if isinstance(k, str) and k.strip()],
        "excluded_companies": [c.strip() for c in (filters.get("excluded_companies") or []) if isinstance(c, str) and c.strip()],
    }
    if any(cleaned_filters.values()):
        lines.append("")
        lines.append("[search_filters]")
        lines.append(f"min_salary_pln = {cleaned_filters['min_salary_pln']}")
        for key in ("seniority", "contract_types", "required_keywords", "excluded_keywords", "excluded_companies"):
            lines.append(f"{key} = {_toml_str_list(cleaned_filters[key])}")

    criteria = normalize_criteria(profile)
    lines.append("")
    lines.append("# Per-criterion mode: 'preference' (points; missing -> LLM decides) or 'mandatory' (algo rejects before LLM, incl. missing)")
    for name in ALL_CRITERIA:
        cfg = criteria[name]
        lines.append(f"[criteria.{name}]")
        lines.append(f"mode = {_toml_str(cfg['mode'])}")
        lines.append(f"weight = {int(cfg['weight'])}")
        if name == "technologie":
            lines.append(f"match_mode = {_toml_str(cfg.get('match_mode', 'any'))}")
            lines.append(f"min_match = {int(cfg.get('min_match', 1))}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


# ------------------------------------------------------------------ Load / Save Bundle


def load_all_config(profile_name: str = "") -> dict:
    """Load settings, websites, a profile (with normalized criteria; "" is user_profile.toml), presets, and
    report list. Raises FileNotFoundError for a profile that does not exist."""
    yd = ensure_your_data()
    path = profile_path(profile_name)
    if path is None or not path.is_file():
        raise FileNotFoundError(f"no profile called {profile_name!r} in {yd.name}/")
    with open(yd / "settings.toml", "rb") as f:
        settings = tomllib.load(f)
    if "llm" not in settings and "claude" in settings:
        settings["llm"] = settings.pop("claude")

    with open(yd / "websites.toml", "rb") as f:
        websites_data = tomllib.load(f)
    websites, _ = validate_websites(websites_data.get("websites", []))

    profile_toml = path.read_text(encoding="utf-8")
    profile = tomllib.loads(profile_toml)
    for k in ("stanowisko", "wynagrodzenie", "lokalizacja", "preferencje"):
        if isinstance(profile.get(k), str):
            profile[k] = profile[k].strip()
    if "tryb_pracy" in profile and not work_mode_problem(profile["tryb_pracy"]):
        profile["tryb_pracy"] = profile_work_modes(profile["tryb_pracy"])   # a text from older profiles too
    if isinstance(profile.get("technologie"), list):
        profile["technologie"] = [t.strip() for t in profile["technologie"] if isinstance(t, str) and t.strip()]

    profile["criteria"] = normalize_criteria(profile)
    raw_filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    profile["search_filters"] = {
        "min_salary_pln": round(raw_filters.get("min_salary_pln") or 0),
        "seniority": list(raw_filters.get("seniority") or []),
        "contract_types": list(raw_filters.get("contract_types") or []),
        "required_keywords": list(raw_filters.get("required_keywords") or []),
        "excluded_keywords": list(raw_filters.get("excluded_keywords") or []),
        "excluded_companies": list(raw_filters.get("excluded_companies") or []),
    }

    return {
        "data_dir": str(yd),
        "settings": settings,
        "websites": websites,
        "profile": profile,
        "profile_name": (profile_name or "").strip(),
        "profile_file": path.name,
        "profile_toml": profile_toml,   # the file as it is on disk, shown in the web UI
        "profiles": list_profiles(),
        "presets": load_presets(),
        "reports": list_reports(),
    }


def save_all_config(payload: dict) -> list[str]:
    """Validate and atomically persist settings, websites, and profile to YourData/*.toml.

    Returns a list of error strings (empty on success; nothing is written if any error exists).
    """
    if not isinstance(payload, dict):
        return ["request body must be a JSON object"]
    settings = payload.get("settings")
    websites_raw = payload.get("websites")
    profile = payload.get("profile")

    errors = []
    target = profile_path(payload.get("profile_name") or "")
    if target is None or (payload.get("profile_name") and not target.is_file()):
        errors.append(f"profile: no profile called {payload.get('profile_name')!r} (create it first)")
    errors += [f"settings: {e}" for e in validate_settings(settings)]
    websites, site_errors = validate_websites(websites_raw)
    errors += [f"websites: {e}" for e in site_errors]
    errors += [f"profile: {e}" for e in validate_profile(profile)]
    if errors:
        return errors

    # Verify serialized TOML parses cleanly before touching disk
    settings_toml = serialize_settings_toml(settings)
    websites_toml = serialize_websites_toml(websites)
    profile_toml = serialize_profile_toml(profile)
    tomllib.loads(settings_toml)
    tomllib.loads(websites_toml)
    tomllib.loads(profile_toml)

    yd = ensure_your_data()
    _atomic_write(yd / "settings.toml", settings_toml)
    _atomic_write(yd / "websites.toml", websites_toml)
    _atomic_write(target, profile_toml)
    return []


# ------------------------------------------------------------------ Presets & Reports


def _presets_file() -> Path:
    return your_data_dir() / "presets.json"


def load_presets() -> dict:
    with _PRESETS_LOCK:
        presets = copy.deepcopy(BUILTIN_PRESETS)
        pfile = _presets_file()
        if pfile.exists():
            try:
                custom = json.loads(pfile.read_text(encoding="utf-8"))
                if isinstance(custom, dict):
                    for name, item in custom.items():
                        if isinstance(name, str) and isinstance(item, dict):
                            presets[name] = item
            except (OSError, json.JSONDecodeError):
                pass
        return presets


def save_preset(name: str, data: dict) -> list[str]:
    name = (name or "").strip()
    if not name or len(name) > 60:
        return ["preset name must be 1–60 characters"]
    if name in BUILTIN_PRESETS:
        return [f"cannot overwrite built-in preset {name!r}"]
    with _PRESETS_LOCK:
        pfile = _presets_file()
        existing: dict = {}
        if pfile.exists():
            try:
                loaded = json.loads(pfile.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                return [f"could not read {pfile.name} ({exc}); fix or back it up before saving presets"]
            if not isinstance(loaded, dict):
                return [f"{pfile.name} must contain a JSON object"]
            existing = loaded
        existing[name] = {
            "description": str(data.get("description") or "Custom user preset")[:200],
            "criteria": data.get("criteria") if isinstance(data.get("criteria"), dict) else {},
            "search_filters": data.get("search_filters") if isinstance(data.get("search_filters"), dict) else {},
            "custom": True,
        }
        _atomic_write(pfile, json.dumps(existing, ensure_ascii=False, indent=2) + "\n")
    return []


def delete_preset(name: str) -> list[str]:
    name = (name or "").strip()
    if name in BUILTIN_PRESETS:
        return [f"cannot delete built-in preset {name!r}"]
    with _PRESETS_LOCK:
        pfile = _presets_file()
        if not pfile.exists():
            return [f"preset {name!r} not found"]
        try:
            existing = json.loads(pfile.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return [f"preset {name!r} not found"]
        if not isinstance(existing, dict) or name not in existing:
            return [f"preset {name!r} not found"]
        del existing[name]
        _atomic_write(pfile, json.dumps(existing, ensure_ascii=False, indent=2) + "\n")
    return []


def list_reports() -> list[dict]:
    folder = offers_dir()
    if not folder.exists():
        return []
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix == ".txt"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"name": p.name, "size": p.stat().st_size} for p in files[:30]]


def read_report(filename: str) -> str | None:
    if not filename or "\x00" in filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    target = (offers_dir() / filename).resolve()
    root = offers_dir().resolve()
    if target.parent != root or target.suffix != ".txt" or not target.is_file():
        return None
    return target.read_text(encoding="utf-8", errors="replace")
