import json
import tomllib
from datetime import datetime

import configuration as config
from configuration import (
    OFFERS_DIR,
    OFFERS_MAX_COUNT,
    PROFILE_NAME,
    SUMMARIZE_MAX_COUNT,
    USER_PROFILE,
)
from criteria_engine import (
    profile_work_modes,
    validate_criteria_config,
    work_mode_problem,
)
from utils import atomic_write_text


def load_from_file(filename) -> str:
    if not filename.exists():
        raise RuntimeError(f"Brak pliku {filename}.")

    with open(filename, "r", encoding="utf-8") as f:
        key = f.read().strip()

    if not key:
        raise RuntimeError(f"Plik {filename} istnieje, ale jest pusty.")

    return key


PROFILE_TEXT_FIELDS = ["stanowisko", "wynagrodzenie", "lokalizacja", "preferencje"]


def load_user_profile():
    if not USER_PROFILE.exists():
        raise SystemExit(f"{USER_PROFILE} not found. Run install.ps1 / install.sh, or copy YourData.example/ to YourData/ and edit it.")

    try:
        with open(USER_PROFILE, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{USER_PROFILE} has an error: {e}")
    data = {key: value.strip() if isinstance(value, str) else value for key, value in data.items()}

    found = [f"{field} is missing" for field in PROFILE_TEXT_FIELDS + ["technologie", "tryb_pracy"] if field not in data]
    found += [f'{field} must be text in quotes, e.g. {field} = "..." (it is {data[field]!r})'
              for field in PROFILE_TEXT_FIELDS if field in data and not isinstance(data[field], str)]
    if "tryb_pracy" in data:
        if problem := work_mode_problem(data["tryb_pracy"]):
            found.append(problem)
        data["tryb_pracy"] = profile_work_modes(data["tryb_pracy"])   # a text from older profiles too
    technologies = data.get("technologie", [])
    if not isinstance(technologies, list) or not all(isinstance(t, str) for t in technologies):
        found.append(f'technologie must be a list, e.g. technologie = ["Python", "SQL"] (it is {technologies!r})')
    else:
        data["technologie"] = [t.strip() for t in technologies if t.strip()]
    found += validate_criteria_config(data)
    if found:
        raise SystemExit(f"{USER_PROFILE} needs fixing (see YourData.example/user_profile.toml):\n"
                         + "\n".join(f"  - {p}" for p in found))

    return data


def generate_report_filename(suffix="", stamp=None):
    """FoundJobs/best_offers_..._<stamp>[_profile][suffix].txt; one stamp per run pairs its report and list."""
    OFFERS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    profile = f"_{PROFILE_NAME}" if PROFILE_NAME else ""   # job-finder --profile: one report per profile
    return OFFERS_DIR / f"best_offers_{OFFERS_MAX_COUNT}_{SUMMARIZE_MAX_COUNT}_{config.OFFSET}_{timestamp}{profile}{suffix}.txt"


def list_to_text(offers, first_rank):
    """The offers past the report (offers_in_list): their listing data, in the preselection's order, no summary."""
    last = first_rank + len(offers) - 1
    lines = [f"Oferty {first_rank}-{last}: dane z ogłoszeń, bez streszczenia (kolejność z preselekcji AI).", ""]
    for rank, offer in enumerate(offers, first_rank):
        lines += [f"[{rank}]",
                  f"- Firma: {offer.get('firma') or ''}",
                  f"- Stanowisko: {offer.get('stanowisko') or ''}",
                  f"- Wynagrodzenie: {offer.get('wynagrodzenie') or ''}",
                  f"- Technologie: {', '.join(_as_str_list(offer.get('technologie')))}",
                  f"- Lokalizacja: {offer.get('lokalizacja') or ''}",
                  f"- Tryb pracy: {offer.get('tryb_pracy') or ''}",
                  f"- Link: {offer.get('link') or ''}",
                  ""]
    return "\n".join(lines)


def save_list(offers, first_rank, stamp=None):
    last = first_rank + len(offers) - 1
    path = generate_report_filename(f"_ranks{first_rank}-{last}", stamp)
    atomic_write_text(path, list_to_text(offers, first_rank))
    print(f"[INFO] Saved offers {first_rank}-{last} (no summary) to {path}")
    return path


def _as_str_list(value):
    if isinstance(value, list):
        return [str(v) for v in value if v is not None and str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def json_to_human_report(data):
    lines = []

    raport = data.get("raport") if isinstance(data, dict) else []
    if not isinstance(raport, list):
        raport = []
    info = data.get("informacja_o_mniejszej_liczbie_ofert") if isinstance(data, dict) else None

    for offer in raport:
        if not isinstance(offer, dict):
            continue
        miejsce = offer.get("miejsce")
        firma = offer.get("firma") or ""
        stanowisko = offer.get("stanowisko") or ""
        szczegoly = offer.get("szczegoly") if isinstance(offer.get("szczegoly"), dict) else {}
        streszczenie = offer.get("streszczenie_opisu") or ""
        dopasowanie = offer.get("dopasowanie_procent")
        if dopasowanie is None:
            dopasowanie = ""
        dop_szcz = offer.get("dopasowanie_szczegoly") if isinstance(offer.get("dopasowanie_szczegoly"), dict) else {}
        zalety = _as_str_list(offer.get("zalety"))
        wady = _as_str_list(offer.get("wady_ryzyka"))
        uwagi = offer.get("uwagi_koncowe") or ""

        lines.append(f"[{miejsce}]")
        lines.append(f"- Firma: {firma}")
        lines.append(f"- Stanowisko: {stanowisko}")
        lines.append("")
        lines.append("Szczegóły:")
        lines.append(f"- Wynagrodzenie: {szczegoly.get('wynagrodzenie') or ''}")
        lines.append(f"- Technologie: {', '.join(_as_str_list(szczegoly.get('technologie')))}")
        lines.append(f"- Lokalizacja: {szczegoly.get('lokalizacja') or ''}")
        lines.append(f"- Tryb pracy: {szczegoly.get('tryb_pracy') or ''}")
        lines.append(f"- Link: {szczegoly.get('link') or ''}")
        lines.append("")

        lines.append("Streszczenie opisu:")
        lines.append(streszczenie)
        lines.append("")

        lines.append(f"Dopasowanie do preferencji - {dopasowanie}%:" if dopasowanie != "" else "Dopasowanie do preferencji:")
        lines.append(f"- Technologie: {dop_szcz.get('technologie') or ''}")
        lines.append(f"- Poziom doświadczenia: {dop_szcz.get('poziom_doswiadczenia') or ''}")
        lines.append(f"- Wynagrodzenie: {dop_szcz.get('wynagrodzenie') or ''}")
        lines.append(f"- Lokalizacja / tryb pracy: {dop_szcz.get('lokalizacja_tryb_pracy') or ''}")
        lines.append(f"- Preferencje dodatkowe: {dop_szcz.get('preferencje_dodatkowe') or ''}")
        lines.append("")

        lines.append("Zalety:")
        for z in zalety:
            lines.append(f"- {z}")
        lines.append("")

        lines.append("Wady / Ryzyka:")
        for w in wady:
            lines.append(f"- {w}")
        lines.append("")

        lines.append("Uwagi Końcowe:")
        lines.append(uwagi)
        lines.append("\n")

    if info:
        lines.append(str(info))

    return "\n".join(lines)


def save_output(text: str, stamp=None):
    dynamic_path = generate_report_filename(stamp=stamp)

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        human = json_to_human_report(data)  # ← konwersja JSON → raport
        atomic_write_text(dynamic_path, human)
    else:
        print("[WARNING] The report is not JSON, so it is saved as the AI wrote it")
        atomic_write_text(dynamic_path, text)

    print(f"[INFO] Saved results to {dynamic_path}")
