"""Environment, AI/scraper, and YourData diagnostics for JobFinder (`job-finder doctor`).

Mirrors backup321's `doctor` command using only the Python standard library and existing
JobFinder validators without mutating any user files or invoking any LLM.
"""
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import config_store
from criteria_engine import normalize_criteria
from updater import (
    PROJECT_DIR,
    check_version_mismatch,
    get_app_version_info,
    load_installed_version_info,
)

_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_RED = "\033[31m"
_RESET = "\033[0m"


def _use_color() -> bool:
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def _run_probe(cmd: list[str], timeout: int = 15) -> tuple[bool, str]:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
        out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
        return res.returncode == 0, out.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def _check_toml(path: Path, label: str, validator):
    if not path.exists():
        return False, None, f"{path} not found (run install.sh / install.ps1 or copy from YourData.example/)"
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return False, None, f"invalid {label}: {exc}"
    if label == "settings" and "llm" not in data and "claude" in data:
        data["llm"] = data.pop("claude")
    errors = validator(data)
    if errors:
        return False, data, "; ".join(errors)
    return True, data, ""


def _completion_status() -> tuple[str, str]:
    """Check whether shell tab-completion is configured on this platform."""
    home = Path.home()
    if sys.platform.startswith("win"):
        candidates = [
            home / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1",
            home / "Documents" / "WindowsPowerShell" / "Microsoft.PowerShell_profile.ps1",
        ]
        for shell_exe in ("powershell", "pwsh"):
            try:   # install.ps1 writes to $PROFILE, which is elsewhere when Documents is redirected (e.g. to OneDrive)
                shown = subprocess.run([shell_exe, "-NoProfile", "-Command", "$PROFILE"],
                                       capture_output=True, text=True, timeout=20, check=False).stdout.strip()
                if shown:
                    candidates.append(Path(shown))
            except (OSError, subprocess.SubprocessError):
                pass
        for prof in dict.fromkeys(candidates):
            try:
                if prof.is_file() and "job-finder-completer.ps1" in prof.read_text(encoding="utf-8", errors="replace"):
                    return "OK", f"PowerShell completion registered ({prof})"
            except OSError:
                pass
        return "WARN", "PowerShell completion not found in profile (re-run install.ps1)"

    found = []
    zshrc = home / ".zshrc"
    try:
        if zshrc.is_file() and "job-finder completion" in zshrc.read_text(encoding="utf-8", errors="replace"):
            found.append(str(zshrc))
    except OSError:
        pass
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    data_base = Path(xdg_data) if xdg_data else (home / ".local" / "share")
    bash_comp = data_base / "bash-completion" / "completions" / "job-finder"
    if bash_comp.exists():
        found.append(str(bash_comp))
    if found:
        return "OK", f"configured ({', '.join(found)})"
    return "WARN", "shell tab-completions not enabled (re-run install.sh and open a new terminal)"


def _check_environment(repo_root: Path, report) -> None:
    cur = get_app_version_info(repo_root)
    inst = load_installed_version_info()
    mismatch = check_version_mismatch(cur, inst)
    if mismatch:
        report("WARN", "version", f"{cur['display']} — {mismatch}")
    elif inst:
        report("OK", "version", f"{cur['display']} (matches installed)")
    else:
        report("OK", "version", cur["display"])

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    if sys.version_info >= (3, 11):  # noqa: UP036 - runtime guard shown by `job-finder doctor`
        report("OK", "python", f"Python {py_ver} ({sys.executable})")
    else:
        report("FAIL", "python", f"Python {py_ver} is too old; JobFinder requires >= 3.11")

    if uv_exe := shutil.which("uv"):
        ok, out = _run_probe([uv_exe, "--version"])
        report("OK", "uv", f"{_first_line(out) or uv_exe} ({uv_exe})" if ok else uv_exe)
    else:
        report("WARN", "uv", "uv not found on PATH (needed by install.sh / install.ps1)")

    scraper_exe = shutil.which("intelligent-web-scraper")
    if not scraper_exe:
        report("FAIL", "scraper", "intelligent-web-scraper not found on PATH (run install.sh / install.ps1)")
        report("FAIL", "ai", "cannot verify AI provider without intelligent-web-scraper")
        return

    ok, out = _run_probe([scraper_exe, "--version"])
    ver_line = _first_line(out) or scraper_exe
    if not ok:
        report("FAIL", "scraper", f"intelligent-web-scraper exited with error: {ver_line}")
        report("FAIL", "ai", "skipped because scraper binary failed")
        return

    report("OK", "scraper", f"{ver_line} ({scraper_exe})")
    doc_ok, doc_out = _run_probe([scraper_exe, "doctor"], timeout=45)
    lines = [ln.strip() for ln in doc_out.splitlines() if ln.strip()]
    ai_line = next((ln for ln in lines if "AI:" in ln), "")
    browser_line = next((ln for ln in lines if "Browser tier:" in ln), "")
    if ai_line:
        if ai_line.lower().startswith("[ok]"):
            report("OK", "ai", ai_line.split("]", 1)[-1].strip())
        else:
            report("FAIL", "ai", ai_line.split("]", 1)[-1].strip() if "]" in ai_line else ai_line)
    elif doc_ok:
        report("OK", "ai", "intelligent-web-scraper doctor passed")
    else:
        bad_lines = [ln for ln in lines if ln.lower().startswith(("[warn]", "[fail]", "error"))]
        detail = bad_lines[0] if bad_lines else (lines[-1] if lines else "check failed")
        report("FAIL", "ai", f"intelligent-web-scraper doctor failed: {detail}")
    if browser_line:
        lvl = "OK" if browser_line.lower().startswith("[ok]") else "WARN"
        report(lvl, "browser", browser_line.split("]", 1)[-1].strip())


def _check_configs(yd: Path, report) -> tuple[bool, dict]:
    settings_ok, settings_data, err = _check_toml(yd / "settings.toml", "settings", config_store.validate_settings)
    if settings_ok:
        llm = settings_data.get("llm") or {}
        report(
            "OK",
            "settings",
            f"{yd / 'settings.toml'} (scrape={settings_data['offers_to_scrape']}, "
            f"report={settings_data['offers_in_report']}, models={llm.get('preselection_model')}/{llm.get('analysis_model')})",
        )
    else:
        report("FAIL", "settings", err)

    sites_ok, sites_data, err = _check_toml(
        yd / "websites.toml",
        "websites",
        lambda d: config_store.validate_websites(d.get("websites", []))[1],
    )
    if sites_ok:
        sites = config_store.validate_websites(sites_data.get("websites", []))[0]
        report("OK", "websites", f"{len(sites)} board(s): {', '.join(sites)}")
    else:
        report("FAIL", "websites", err)

    prof_ok, profile_data, err = _check_toml(yd / "user_profile.toml", "user_profile", config_store.validate_profile)
    if prof_ok:
        criteria = normalize_criteria(profile_data)
        mandatory = [k for k, v in criteria.items() if v.get("mode") == "mandatory"]
        report(
            "OK",
            "profile",
            f"{yd / 'user_profile.toml'} (role={profile_data.get('stanowisko', '')!r}, "
            f"mandatory={len(mandatory)})",
        )
    else:
        report("FAIL", "profile", err)
    return settings_ok, settings_data if isinstance(settings_data, dict) else {}


def _check_storage_and_completions(yd: Path, settings_ok: bool, settings_data: dict, report) -> None:
    cache_file = yd / "schema_cache.json"
    if not cache_file.exists():
        report("OK", "cache", "no schema_cache.json yet (populated on first scrape)")
    else:
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cache, dict):
                report("OK", "cache", f"{cache_file} ({len(cache)} cached website(s))")
            else:
                report("FAIL", "cache", f"{cache_file} is not a JSON object")
        except (OSError, json.JSONDecodeError) as exc:
            report("FAIL", "cache", f"corrupt schema_cache.json: {exc}")

    from evaluated_cache import CACHE_TTL_DAYS, cache_stats

    configured_cache = (settings_data.get("offer_cache_dir") or "") if settings_ok else ""
    oc = cache_stats(configured_dir=configured_cache)
    if oc["error"]:
        report("FAIL", "offer_cache", f"{oc['path']} is unreadable: {oc['error']}")
    elif oc["exists"]:
        report("OK", "offer_cache", f"{oc['path']} ({oc['source']}, {oc['active']} active <= {CACHE_TTL_DAYS}d)")
    else:
        report("OK", "offer_cache", f"{oc['path']} ({oc['source']}, created after first strong analysis)")

    reports_dir = config_store.offers_dir()
    if not reports_dir.exists():
        report("OK", "reports", f"{reports_dir} not created yet (created on first run)")
    elif not reports_dir.is_dir():
        report("FAIL", "reports", f"{reports_dir} exists but is not a directory")
    else:
        txt_files = [p for p in reports_dir.iterdir() if p.is_file() and p.suffix == ".txt"]
        report("OK", "reports", f"{reports_dir} ({len(txt_files)} report(s))")

    comp_lvl, comp_detail = _completion_status()
    report(comp_lvl, "completions", comp_detail)


def run_doctor(repo_root: Path = PROJECT_DIR) -> int:
    """Run read-only environment and configuration checks; return 0 if no failures else 1."""
    counts = {"OK": 0, "WARN": 0, "FAIL": 0}
    colors = {"OK": _GREEN, "WARN": _YELLOW, "FAIL": _RED} if _use_color() else {}

    def report(level: str, area: str, detail: str) -> None:
        counts[level] += 1
        tag = f"[{level}]"
        prefix = f"{tag:<6} {area:<12} {detail}"
        print(f"{col}{prefix}{_RESET}" if (col := colors.get(level)) else prefix)

    print("doctor: running environment and JobFinder checks")
    _check_environment(repo_root, report)
    yd = config_store.your_data_dir()
    settings_ok, settings_data = _check_configs(yd, report)
    _check_storage_and_completions(yd, settings_ok, settings_data, report)
    print(f"doctor: {counts['OK']} ok, {counts['WARN']} warning(s), {counts['FAIL']} failure(s)")
    return 1 if counts["FAIL"] > 0 else 0
