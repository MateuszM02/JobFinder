"""Bonus LLM token & cost optimizations (pure Python stdlib).

1. Near-duplicate collapsing (same company + title, on one board in several cities or across boards)
   keeping the most informative offer without fabricating fields.
2. Compact JSON serialization (no extra spaces, omitting empty fields in preselection batches)
   and description whitespace/length normalization before the strong analysis model.
3. Deterministic token/cost estimator comparing raw vs optimized payloads (used by tests & Web UI).
"""
import json
import re

from criteria_engine import filter_offers
from utils import normalize_job_key_parts

OFFER_PRESELECTION_FIELDS = ("stanowisko", "poziom", "firma", "technologie", "wynagrodzenie", "lokalizacja", "tryb_pracy")
PRESELECTION_TABLE_HEADER = (
    "Format per line: #. stanowisko|poziom|firma|technologie|wynagrodzenie|lokalizacja|tryb_pracy (empty = unknown)"
)
MAX_DESCRIPTION_CHARS = 6000
CHARS_PER_TOKEN_ESTIMATE = 3.8  # conservative average for Polish + English + JSON
_RODO_FOOTER_RE = re.compile(
    r"(?:^|\n)[ \t]*(?:#+\s*)?(?:"
    r"klauzula\s+informacyjna|"
    r"administratorem\s+danych\s+osobowych|"
    r"wyra[żz]am\s+zgod[ęe]\s+na\s+przetwarzanie|"
    r"informacja\s+o\s+przetwarzaniu\s+danych|"
    r"rodo\s*:|"
    r"gdpr\s*(?:notice|clause|statement)?\s*:|"
    r"privacy\s+notice\s*:"
    r")",
    re.IGNORECASE,
)


def _richness(offer: dict) -> tuple[int, int, int]:
    techs = offer.get("technologie") or []
    tech_count = len(techs) if isinstance(techs, list) else (1 if techs else 0)
    non_empty = sum(1 for k in OFFER_PRESELECTION_FIELDS if offer.get(k))
    desc_len = len(offer.get("opis") or "")
    return (non_empty, tech_count, desc_len)


def deduplicate_offers(offers: list[dict]) -> tuple[list[dict], int]:
    """Collapse listings of the same job: one company's same title, posted per city or on several boards
    (one application either way). Run it on offers that passed the location filter, so every copy fits.

    Only deduplicates when BOTH `firma` and `stanowisko` are non-empty (so synthetic or
    anonymous offers without company names are never mistakenly merged).
    Returns (deduplicated_offers, dropped_count).
    """
    kept: list[dict] = []
    index_by_key: dict[tuple[str, str], int] = {}
    dropped = 0

    for offer in offers:
        company, title = normalize_job_key_parts(offer.get("firma"), offer.get("stanowisko"))
        if not company or not title:
            kept.append(offer)
            continue
        key = (company, title)
        existing_idx = index_by_key.get(key)
        if existing_idx is None:
            index_by_key[key] = len(kept)
            kept.append(offer)
        else:
            dropped += 1
            if _richness(offer) > _richness(kept[existing_idx]):
                kept[existing_idx] = offer

    return kept, dropped


def compact_offer_for_preselection(offer: dict) -> dict:
    """Return a compact offer dict with only non-empty preselection fields."""
    compact = {}
    for field in OFFER_PRESELECTION_FIELDS:
        val = offer.get(field)
        if val is None or val == "" or val == []:
            continue
        compact[field] = val
    return compact


def strip_profile_for_llm(profile: dict) -> dict:
    """Drop raw criteria/search_filters JSON when describe_criteria_for_llm already summarizes them."""
    if not isinstance(profile, dict):
        return profile
    return {k: v for k, v in profile.items() if k not in ("criteria", "search_filters")}


def _pipe_cell(value) -> str:
    if value is None or value == "" or value == []:
        return ""
    if isinstance(value, list):
        text = ", ".join(str(v).strip() for v in value if v is not None and str(v).strip())
    else:
        text = str(value)
    return re.sub(r"[\r\n|]+", " ", text).strip()


def format_offer_pipe_row(index: int, offer: dict) -> str:
    """Compact pipe-delimited offer row avoiding repeated Polish JSON keys on every line."""
    cells = [_pipe_cell(offer.get(field)) for field in OFFER_PRESELECTION_FIELDS]
    while cells and not cells[-1]:
        cells.pop()
    return f"{index}. " + "|".join(cells)


def compact_json(obj) -> str:
    """Compact JSON without whitespace bloat."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


_ANALYSIS_FIELDS = ("stanowisko", "poziom", "firma", "technologie", "wynagrodzenie", "lokalizacja", "tryb_pracy", "opis")


def clean_description(text: str, max_chars: int = MAX_DESCRIPTION_CHARS) -> str:
    """Collapse whitespace, whitespace-only lines, strip trailing RODO/GDPR boilerplate, and cap footer bloat."""
    if not isinstance(text, str) or not text:
        return ""
    cleaned = re.sub(r"[ \t]+", " ", text)
    cleaned = re.sub(r"[ \t]*\n[ \t]*", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if len(cleaned) >= 400:
        half = len(cleaned) // 2
        if match := _RODO_FOOTER_RE.search(cleaned, pos=half):
            cleaned = cleaned[:match.start()].rstrip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + " […]"
    return cleaned


def prepare_offers_for_analysis(offers: list[dict]) -> list[dict]:
    """Return copies of offers with normalized descriptions for the strong model."""
    prepared = []
    for offer in offers:
        copy = dict(offer)
        if "opis" in copy and isinstance(copy["opis"], str):
            copy["opis"] = clean_description(copy["opis"])
        prepared.append(copy)
    return prepared


def prepare_analysis_payload(offers: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """Build slim integer-ID offers (allowlisted fields only) for the strong model plus lookup map for hydration."""
    compact_offers: list[dict] = []
    id_to_offer: dict[str, dict] = {}
    for idx, offer in enumerate(offers, 1):
        id_to_offer[str(idx)] = offer
        slim: dict = {"id": idx}
        for key in _ANALYSIS_FIELDS:
            value = offer.get(key)
            if value is None or value == "" or value == []:
                continue
            if key == "opis" and isinstance(value, str):
                cleaned = clean_description(value)
                if cleaned:
                    slim["opis"] = cleaned
            else:
                slim[key] = value
        compact_offers.append(slim)
    return compact_offers, id_to_offer


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, round(len(text) / CHARS_PER_TOKEN_ESTIMATE))


def estimate_pipeline_savings(offers: list[dict], profile: dict, *, report=None) -> dict:
    """Compare baseline (unfiltered, verbose JSON) vs optimized (filter + dedup + pipe table) payload."""
    baseline_text = "\n".join(
        f"{i}. {json.dumps({k: o.get(k, '' if k != 'technologie' else []) for k in OFFER_PRESELECTION_FIELDS}, ensure_ascii=False)}"
        for i, o in enumerate(offers, 1)
    )
    baseline_chars = len(baseline_text)

    if report is None:
        report = filter_offers(offers, profile)
    deduped, dedup_dropped = deduplicate_offers(report.kept)
    opt_text = "\n".join(format_offer_pipe_row(i, o) for i, o in enumerate(deduped, 1))
    optimized_chars = len(opt_text)

    base_tokens = estimate_tokens(baseline_text)
    opt_tokens = estimate_tokens(opt_text) if opt_text else 0
    saved_tokens = max(0, base_tokens - opt_tokens)
    savings_pct = round((saved_tokens / base_tokens) * 100.0, 1) if base_tokens > 0 else 0.0

    return {
        "total_offers": len(offers),
        "dedup_dropped": dedup_dropped,
        "mandatory_rejected": len(report.rejected),
        "sent_to_llm": len(deduped),
        "rejection_counts": report.rejection_counts,
        "baseline_chars": baseline_chars,
        "optimized_chars": optimized_chars,
        "baseline_est_tokens": base_tokens,
        "optimized_est_tokens": opt_tokens,
        "saved_est_tokens": saved_tokens,
        "savings_pct": savings_pct,
    }
