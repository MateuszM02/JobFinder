from datetime import datetime
import json
import tomllib

from configuration import OFFERS_DIR, USER_PROFILE, OFFERS_MAX_COUNT, SUMMARIZE_MAX_COUNT, OFFSET


def load_from_file(filename) -> str:
    if not filename.exists():
        raise RuntimeError(f"Brak pliku {filename}.")

    with open(filename, "r", encoding="utf-8") as f:
        key = f.read().strip()

    if not key:
        raise RuntimeError(f"Plik {filename} istnieje, ale jest pusty.")

    return key


PROFILE_TEXT_FIELDS = ["stanowisko", "wynagrodzenie", "lokalizacja", "tryb_pracy", "preferencje"]


def load_user_profile():
    if not USER_PROFILE.exists():
        raise SystemExit(f"{USER_PROFILE} not found. Run install.ps1 / install.sh, or copy YourData.example/ to YourData/ and edit it.")

    try:
        with open(USER_PROFILE, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(f"{USER_PROFILE} has an error: {e}")
    data = {key: value.strip() if isinstance(value, str) else value for key, value in data.items()}

    found = [f"{field} is missing" for field in PROFILE_TEXT_FIELDS + ["technologie"] if field not in data]
    found += [f'{field} must be text in quotes, e.g. {field} = "..." (it is {data[field]!r})'
              for field in PROFILE_TEXT_FIELDS if field in data and not isinstance(data[field], str)]
    technologies = data.get("technologie", [])
    if not isinstance(technologies, list) or not all(isinstance(t, str) for t in technologies):
        found.append(f'technologie must be a list, e.g. technologie = ["Python", "SQL"] (it is {technologies!r})')
    if found:
        raise SystemExit(f"{USER_PROFILE} needs fixing (see YourData.example/user_profile.toml):\n"
                         + "\n".join(f"  - {p}" for p in found))

    return data


def generate_report_filename():
    OFFERS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return OFFERS_DIR / f"best_offers_{OFFERS_MAX_COUNT}_{SUMMARIZE_MAX_COUNT}_{OFFSET}_{timestamp}.txt"


def json_to_human_report(data):
    lines = []

    raport = data.get("raport", [])
    info = data.get("informacja_o_mniejszej_liczbie_ofert")

    for offer in raport:
        miejsce = offer.get("miejsce")
        firma = offer.get("firma", "")
        stanowisko = offer.get("stanowisko", "")
        szczegoly = offer.get("szczegoly", {})
        streszczenie = offer.get("streszczenie_opisu", "")
        dopasowanie = offer.get("dopasowanie_procent", "")
        dop_szcz = offer.get("dopasowanie_szczegoly", {})
        zalety = offer.get("zalety", [])
        wady = offer.get("wady_ryzyka", [])
        uwagi = offer.get("uwagi_koncowe", "")

        lines.append(f"[{miejsce}]")
        lines.append(f"- Firma: {firma}")
        lines.append(f"- Stanowisko: {stanowisko}")
        lines.append("")
        lines.append("Szczegóły:")
        lines.append(f"- Wynagrodzenie: {szczegoly.get('wynagrodzenie', '')}")
        lines.append(f"- Technologie: {', '.join(szczegoly.get('technologie', []))}")
        lines.append(f"- Lokalizacja: {szczegoly.get('lokalizacja', '')}")
        lines.append(f"- Tryb pracy: {szczegoly.get('tryb_pracy', '')}")
        lines.append(f"- Link: {szczegoly.get('link', '')}")
        lines.append("")

        lines.append("Streszczenie opisu:")
        lines.append(streszczenie)
        lines.append("")

        lines.append(f"Dopasowanie do preferencji - {dopasowanie}%:" if dopasowanie != "" else "Dopasowanie do preferencji:")
        lines.append(f"- Technologie: {dop_szcz.get('technologie', '')}")
        lines.append(f"- Poziom doświadczenia: {dop_szcz.get('poziom_doswiadczenia', '')}")
        lines.append(f"- Wynagrodzenie: {dop_szcz.get('wynagrodzenie', '')}")
        lines.append(f"- Lokalizacja / tryb pracy: {dop_szcz.get('lokalizacja_tryb_pracy', '')}")
        lines.append(f"- Preferencje dodatkowe: {dop_szcz.get('preferencje_dodatkowe', '')}")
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
        lines.append(info)

    return "\n".join(lines)


def save_output(text: str):
    dynamic_path = generate_report_filename()

    try:
        data = json.loads(text)
        human = json_to_human_report(data)  # ← konwersja JSON → raport
        dynamic_path.write_text(human, encoding="utf-8")
    except json.JSONDecodeError:
        print("[WARNING] The report is not JSON, so it is saved as the AI wrote it")
        dynamic_path.write_text(text, encoding="utf-8")

    print(f"[INFO] Saved results to {dynamic_path}")
