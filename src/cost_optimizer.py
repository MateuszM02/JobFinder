"""Bonus LLM token & cost optimizations (pure Python stdlib).

1. Near-duplicate collapsing (same company + title, on one board in several cities or across boards)
   keeping the most informative offer without fabricating fields.
2. Compact JSON serialization (no extra spaces, omitting empty fields in preselection batches)
   and description whitespace/length normalization before the strong analysis model.
3. Deterministic token/cost estimator comparing raw vs optimized payloads (used by tests & Web UI).
"""
import json
import re

from criteria_engine import filter_offers, fold_text

OFFER_PRESELECTION_FIELDS = ("stanowisko", "poziom", "firma", "technologie", "wynagrodzenie", "lokalizacja", "tryb_pracy")
MAX_DESCRIPTION_CHARS = 6000
CHARS_PER_TOKEN_ESTIMATE = 3.8  # conservative average for Polish + English + JSON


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
        company = " ".join(re.findall(r"[\w+#]+", fold_text(offer.get("firma") or "")))
        title = " ".join(re.findall(r"[\w+#]+", fold_text(offer.get("stanowisko") or "")))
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


def compact_json(obj) -> str:
    """Compact JSON without whitespace bloat."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def clean_description(text: str, max_chars: int = MAX_DESCRIPTION_CHARS) -> str:
    """Collapse repeated whitespace/blank lines and cap huge boilerplate footers."""
    if not isinstance(text, str) or not text:
        return ""
    # Collapse horizontal spaces and excessive blank lines
    cleaned = re.sub(r"[ \t]+", " ", text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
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


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(round(len(text) / CHARS_PER_TOKEN_ESTIMATE)))


def estimate_pipeline_savings(offers: list[dict], profile: dict) -> dict:
    """Compare baseline (unfiltered, verbose JSON) vs optimized (dedup + mandatory filter + compact JSON) payload."""
    baseline_lines = [
        f"{i}. {json.dumps({k: o.get(k, '' if k != 'technologie' else []) for k in OFFER_PRESELECTION_FIELDS}, ensure_ascii=False)}"
        for i, o in enumerate(offers, 1)
    ]
    baseline_chars = len("\n".join(baseline_lines))

    report = filter_offers(offers, profile)
    deduped, dedup_dropped = deduplicate_offers(report.kept)
    opt_lines = [
        f"{i}. {compact_json(compact_offer_for_preselection(o))}"
        for i, o in enumerate(deduped, 1)
    ]
    optimized_chars = len("\n".join(opt_lines))

    base_tokens = estimate_tokens("\n".join(baseline_lines))
    opt_tokens = estimate_tokens("\n".join(opt_lines)) if opt_lines else 0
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
