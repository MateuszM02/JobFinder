"""Checks of the AI's report against the offers it was given: JobFinder promises that nothing is made up
or guessed, so every report is checked before it is saved (and by evals/run_eval.py)."""
import math
import re

REQUIRED = ("miejsce", "id", "firma", "stanowisko", "szczegoly", "dopasowanie_procent", "zalety", "wady_ryzyka")
# Fields the job board shows (or not): when the offer leaves one empty, the report must too.
SHOWN_FIELDS = ("wynagrodzenie", "lokalizacja", "tryb_pracy")


def amounts(text):
    """The amounts in a salary text: "10 000 - 15 000 PLN" -> {10000, 15000}. Small numbers (",00") are ignored."""
    found = re.findall(r"\d{1,3}(?:[  .,]\d{3})+(?!\d)|\d+", text or "")  # "0 45000" is not 450
    return {n for n in (int(re.sub(r"\D", "", f)) for f in found) if n >= 100}


def check_report(report, offers):
    """Everything wrong with the report (the AI's JSON), as one sentence each; [] when it is fine."""
    if not isinstance(report, dict) or not isinstance(report.get("raport"), list):
        return ['the report has no "raport" list']
    by_link = {offer["link"]: offer for offer in offers}
    problems, seen, previous = [], set(), None
    for place, item in enumerate(report["raport"], 1):
        if not isinstance(item, dict):
            problems.append(f"place {place}: not an object")
            continue
        name = f"place {place} ({item.get('stanowisko', '?')})"
        if missing := [key for key in REQUIRED if key not in item]:
            problems.append(f"{name}: missing {', '.join(missing)}")
        details = item.get("szczegoly") if isinstance(item.get("szczegoly"), dict) else {}
        link = details.get("link") or item.get("id")
        offer = by_link.get(link) or by_link.get(item.get("id"))
        if offer is None:
            problems.append(f"{name}: its link {link!r} is not one of the offers given (made up?)")
            continue
        if offer["link"] in seen:
            problems.append(f"{name}: the same offer is in the report twice")
        seen.add(offer["link"])
        for field in SHOWN_FIELDS:
            if not offer.get(field) and str(details.get(field) or "").strip():
                problems.append(f"{name}: {field} {details[field]!r} is guessed, the job board did not show it")
        if offer.get("wynagrodzenie") and (extra := amounts(str(details.get("wynagrodzenie") or "")) - amounts(offer["wynagrodzenie"])):
            problems.append(f"{name}: salary amounts {sorted(extra)} are not in the offer ({offer['wynagrodzenie']!r})")
        percent = item.get("dopasowanie_procent")
        if isinstance(percent, str):
            raw_pct = percent.strip().rstrip("%").strip()
            try:
                parsed = float(raw_pct)
            except ValueError:
                parsed = None
            if parsed is not None and math.isfinite(parsed):
                percent = int(parsed) if parsed.is_integer() else parsed
        if (
            not isinstance(percent, (int, float))
            or isinstance(percent, bool)
            or not math.isfinite(percent)
            or not 0 <= percent <= 100
        ):
            problems.append(f"{name}: dopasowanie_procent {item.get('dopasowanie_procent')!r} is not a number from 0 to 100")
        else:
            if previous is not None and percent > previous:
                problems.append(f"{name}: {percent}% ranks below an offer with {previous}% (not sorted best first)")
            previous = percent
    return problems
