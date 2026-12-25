"""Deterministic 2-mode (preference vs mandatory) criteria engine for JobFinder.

Every user criterion supports two modes:
  - "preference": awards points when matched; if the offer omits the field, the offer is NOT
    rejected and the LLM decides points during preselection/analysis.
  - "mandatory": evaluated deterministically in Python BEFORE any LLM call. Any offer that
    violates a mandatory rule — OR has a missing/empty value for that mandatory field — is
    rejected immediately so zero LLM tokens are spent on it.

Existing YourData/user_profile.toml files without a [criteria] section default to
mode="preference" on all core fields for 100% backwards compatibility.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from criteria_model import _CompiledProfile, _OfferView, normalize_criteria, validate_criteria_config  # noqa: F401
from criteria_parsers import (  # noqa: F401
    ALL_CRITERIA,
    CONTRACT_PATTERNS,
    CORE_CRITERIA,
    CURRENCY_TO_PLN,
    DEFAULT_WEIGHTS,
    EXTRA_CRITERIA,
    POLISH_CITY_STEMS,
    ROLE_STOPWORDS,
    ROLE_SYNONYMS,
    SENIORITY_ORDER,
    SENIORITY_PATTERNS,
    TECH_ALIASES,
    VALID_MODES,
    WORK_MODES,
    WORK_MODE_PATTERNS,
    _GENERIC_ROLE_WORDS,
    _PREF_KW_RE,
    _ROLE_TOK_RE,
    _TECH_CANONICAL,
    _city_stems,
    _get_dict,
    _has_list,
    _tech_list,
    _tech_matches,
    _word_re,
    extract_contract_types,
    extract_seniority,
    extract_work_modes,
    fold_text,
    parse_salary_pln_range,
    profile_work_modes,
    work_mode_problem,
)


# ------------------------------------------------------------------ Evaluation


@dataclass
class CriterionDecision:
    criterion: str
    mode: str           # "preference" | "mandatory"
    status: str         # "pass" | "fail" | "missing_rejected" | "missing_llm" | "skipped"
    score_ratio: float | None   # 0.0..1.0 when deterministically scored, None when deferred to LLM or skipped
    weight: int
    reason: str = ""


@dataclass
class OfferEvaluation:
    offer: dict
    accepted: bool
    rejection_reasons: list[str] = field(default_factory=list)
    decisions: list[CriterionDecision] = field(default_factory=list)
    preference_points: float = 0.0
    preference_max_scored: float = 0.0
    deferred_to_llm: list[str] = field(default_factory=list)


@dataclass
class FilterReport:
    kept: list[dict]
    rejected: list[OfferEvaluation]
    evaluations: list[OfferEvaluation]
    rejection_counts: dict[str, int]


def _missing_decision(criterion: str, cfg: dict, reason: str | None = None) -> CriterionDecision:
    if cfg["mode"] == "mandatory":
        return CriterionDecision(criterion, "mandatory", "missing_rejected", 0.0, cfg["weight"], reason or f"{criterion}: missing value")
    return CriterionDecision(criterion, "preference", "missing_llm", None, cfg["weight"], f"{criterion}: missing -> LLM decides")


def _eval_stanowisko(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.wanted_role:
        return CriterionDecision("stanowisko", cfg["mode"], "skipped", None, cfg["weight"], "no target role configured")

    raw_title = (offer.get("stanowisko") or "").strip()
    if not raw_title:
        return _missing_decision("stanowisko", cfg)

    ov = _ov or _OfferView(offer)
    title_folded = ov.title_f
    combined_folded = f"{title_folded} {fold_text(ov.tech_str)}"

    offer_levels = extract_seniority(raw_title)
    if cp.wanted_role_levels and offer_levels and not (cp.wanted_role_levels & offer_levels):
        if not (cp.expanded_role_levels & offer_levels):
            return CriterionDecision(
                "stanowisko", cfg["mode"], "fail", 0.0, cfg["weight"],
                f"stanowisko: seniority mismatch (want {sorted(cp.wanted_role_levels)}, got {sorted(offer_levels)} in {raw_title!r})",
            )

    if not cp.role_token_specs:
        matched = True
        ratio = 1.0
    else:
        title_hits = 0
        combined_hits = 0
        specific_hits = 0
        for _, is_spec, regexes in cp.role_token_specs:
            in_title = any(rx.search(title_folded) for rx in regexes)
            in_combined = in_title or any(rx.search(combined_folded) for rx in regexes)
            if in_title:
                title_hits += 1
            if in_combined:
                combined_hits += 1
                if is_spec:
                    specific_hits += 1
        if cp.specific_role_count:
            matched = title_hits >= 1 and specific_hits >= 1
            ratio = (0.5 * (specific_hits / cp.specific_role_count)) + (0.5 * (combined_hits / len(cp.role_token_specs)))
        else:
            matched = title_hits >= 1
            ratio = title_hits / len(cp.role_token_specs)

    if matched:
        return CriterionDecision("stanowisko", cfg["mode"], "pass", round(ratio, 3), cfg["weight"], f"stanowisko matched ({raw_title})")
    return CriterionDecision(
        "stanowisko", cfg["mode"], "fail", 0.0, cfg["weight"],
        f"stanowisko: {raw_title!r} does not match {cp.wanted_role!r}",
    )


def _eval_technologie(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.wanted_techs:
        return CriterionDecision("technologie", cfg["mode"], "skipped", None, cfg["weight"], "no target technologies configured")

    ov = _ov or _OfferView(offer)
    if not ov.techs:
        return _missing_decision("technologie", cfg)

    offer_techs_folded = ov.techs_f
    title_folded = ov.title_f
    matched = [
        name for name, cands in cp.tech_specs
        if any(
            any(c == t or rx.search(t) for t in offer_techs_folded) or (title_folded and rx.search(title_folded))
            for c, rx in cands
        )
    ]
    ratio = len(matched) / len(cp.wanted_techs)

    match_mode = cfg.get("match_mode", "any")
    if match_mode == "all":
        required = len(cp.wanted_techs)
    elif match_mode == "min":
        required = min(cfg.get("min_match", 1), len(cp.wanted_techs))
    else:
        required = 1

    if len(matched) >= required:
        return CriterionDecision(
            "technologie", cfg["mode"], "pass", round(ratio, 3), cfg["weight"],
            f"technologie matched {len(matched)}/{len(cp.wanted_techs)} ({', '.join(matched)})",
        )
    return CriterionDecision(
        "technologie", cfg["mode"], "fail", round(ratio, 3), cfg["weight"],
        f"technologie: matched {len(matched)}/{len(cp.wanted_techs)} (need >= {required} of {', '.join(cp.wanted_techs)})",
    )


def _eval_wynagrodzenie(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if cp.min_salary_pln is None:
        return CriterionDecision("wynagrodzenie", cfg["mode"], "skipped", None, cfg["weight"], "no numeric salary expectation configured")

    raw_salary = (offer.get("wynagrodzenie") or "").strip()
    parsed_offer = parse_salary_pln_range(raw_salary)
    if not raw_salary or parsed_offer is None:
        return _missing_decision("wynagrodzenie", cfg)

    offer_min, offer_max = parsed_offer
    if offer_max >= cp.min_salary_pln:
        ratio = 1.0 if offer_min >= cp.min_salary_pln else max(0.6, round(offer_min / cp.min_salary_pln, 3))
        return CriterionDecision(
            "wynagrodzenie", cfg["mode"], "pass", ratio, cfg["weight"],
            f"wynagrodzenie: {raw_salary} meets >= {int(cp.min_salary_pln)} PLN",
        )
    ratio = max(0.0, round(offer_max / cp.min_salary_pln, 3))
    return CriterionDecision(
        "wynagrodzenie", cfg["mode"], "fail", ratio, cfg["weight"],
        f"wynagrodzenie: max {int(offer_max)} PLN < expected {int(cp.min_salary_pln)} PLN ({raw_salary!r})",
    )


def _eval_lokalizacja(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.wanted_loc:
        return CriterionDecision("lokalizacja", cfg["mode"], "skipped", None, cfg["weight"], "no target location configured")

    raw_loc = (offer.get("lokalizacja") or "").strip()
    offer_modes = extract_work_modes(f"{offer.get('tryb_pracy') or ''} {raw_loc}")
    if offer_modes == {"remote"}:
        detail = f"lokalizacja: full remote ({raw_loc})" if raw_loc else "lokalizacja: full remote"
        return CriterionDecision("lokalizacja", cfg["mode"], "pass", 1.0, cfg["weight"], detail)

    if not raw_loc:
        return _missing_decision("lokalizacja", cfg, "lokalizacja: missing value (non-remote offer)")

    offer_stems = _city_stems(raw_loc)
    offer_loc_folded = fold_text(raw_loc)
    if cp.wanted_city_stems and (cp.wanted_city_stems & offer_stems or any(stem in offer_loc_folded for stem in cp.wanted_city_stems)):
        return CriterionDecision("lokalizacja", cfg["mode"], "pass", 1.0, cfg["weight"], f"lokalizacja matched ({raw_loc})")

    return CriterionDecision(
        "lokalizacja", cfg["mode"], "fail", 0.0, cfg["weight"],
        f"lokalizacja: {raw_loc!r} does not match {cp.wanted_loc!r} (non-remote)",
    )


def _eval_tryb_pracy(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.allowed_modes:
        return CriterionDecision("tryb_pracy", cfg["mode"], "skipped", None, cfg["weight"], "no target work mode configured")

    raw_mode = (offer.get("tryb_pracy") or "").strip()
    offer_modes = extract_work_modes(raw_mode)
    if not raw_mode or not offer_modes:
        return _missing_decision("tryb_pracy", cfg)

    if cp.allowed_modes & offer_modes:
        return CriterionDecision("tryb_pracy", cfg["mode"], "pass", 1.0, cfg["weight"], f"tryb_pracy matched ({raw_mode})")
    return CriterionDecision(
        "tryb_pracy", cfg["mode"], "fail", 0.0, cfg["weight"],
        f"tryb_pracy: {raw_mode!r} ({sorted(offer_modes)}) not in allowed {sorted(cp.allowed_modes)}",
    )


def _eval_preferencje(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.wanted_prefs:
        return CriterionDecision("preferencje", cfg["mode"], "skipped", None, cfg["weight"], "no free-text preferences configured")
    if cfg["mode"] == "preference":
        return CriterionDecision("preferencje", "preference", "missing_llm", None, cfg["weight"], "preferencje -> LLM decides")

    ov = _ov or _OfferView(offer)
    opis = (offer.get("opis") or "").strip()
    searchable = fold_text(" ".join([offer.get("stanowisko") or "", ov.tech_str, opis]))
    if not searchable:
        return CriterionDecision("preferencje", "mandatory", "missing_rejected", 0.0, cfg["weight"], "preferencje: missing offer text")

    if not cp.pref_keywords:
        return CriterionDecision("preferencje", "mandatory", "pass", 1.0, cfg["weight"], "preferencje: no strict keywords")
    hits = [kw for kw in cp.pref_keywords if kw in searchable]
    if hits:
        return CriterionDecision("preferencje", "mandatory", "pass", round(len(hits) / len(cp.pref_keywords), 3), cfg["weight"], f"preferencje matched ({', '.join(hits[:3])})")
    return CriterionDecision("preferencje", "mandatory", "fail", 0.0, cfg["weight"], "preferencje: no preference keywords found in offer")


def _eval_seniority(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.wanted_seniority:
        return CriterionDecision("seniority", cfg["mode"], "skipped", None, cfg["weight"], "no seniority filter configured")

    text = f"{offer.get('stanowisko') or ''} {offer.get('poziom') or ''} {offer.get('opis') or ''}"
    offer_levels = extract_seniority(text)
    if not offer_levels:
        return _missing_decision("seniority", cfg)

    if cp.wanted_seniority_set & offer_levels:
        return CriterionDecision("seniority", cfg["mode"], "pass", 1.0, cfg["weight"], f"seniority matched ({sorted(offer_levels)})")
    return CriterionDecision("seniority", cfg["mode"], "fail", 0.0, cfg["weight"], f"seniority: got {sorted(offer_levels)}, want {cp.wanted_seniority}")


def _eval_contract_types(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.wanted_contracts:
        return CriterionDecision("contract_types", cfg["mode"], "skipped", None, cfg["weight"], "no contract filter configured")

    text = f"{offer.get('wynagrodzenie') or ''} {offer.get('opis') or ''}"
    offer_contracts = extract_contract_types(text)
    if not offer_contracts:
        return _missing_decision("contract_types", cfg)

    if cp.wanted_contracts_set & offer_contracts:
        return CriterionDecision("contract_types", cfg["mode"], "pass", 1.0, cfg["weight"], f"contract_types matched ({sorted(offer_contracts)})")
    return CriterionDecision("contract_types", cfg["mode"], "fail", 0.0, cfg["weight"], f"contract_types: got {sorted(offer_contracts)}, want {cp.wanted_contracts}")


def _eval_required_keywords(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.required_keywords:
        return CriterionDecision("required_keywords", cfg["mode"], "skipped", None, cfg["weight"], "no required keywords")

    ov = _ov or _OfferView(offer)
    blob = ov.blob
    if not blob:
        return _missing_decision("required_keywords", cfg, "required_keywords: empty offer")

    matched = [raw for raw, folded in cp.required_keywords if folded in blob]
    if len(matched) == len(cp.required_keywords):
        return CriterionDecision("required_keywords", cfg["mode"], "pass", 1.0, cfg["weight"], f"required_keywords matched all ({', '.join(matched)})")
    missing = [raw for raw, _ in cp.required_keywords if raw not in matched]
    return CriterionDecision(
        "required_keywords", cfg["mode"], "fail", round(len(matched) / len(cp.required_keywords), 3), cfg["weight"],
        f"required_keywords: missing {', '.join(missing)}",
    )


def _eval_excluded_keywords(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.excluded_keywords:
        return CriterionDecision("excluded_keywords", cfg["mode"], "skipped", None, cfg["weight"], "no excluded keywords")

    ov = _ov or _OfferView(offer)
    blob = ov.blob
    hits = [raw for raw, rx in cp.excluded_keywords if rx.search(blob)]
    if hits:
        return CriterionDecision("excluded_keywords", cfg["mode"], "fail", 0.0, cfg["weight"], f"excluded_keywords matched: {', '.join(hits)}")
    return CriterionDecision("excluded_keywords", cfg["mode"], "pass", 1.0, cfg["weight"], "no excluded keywords present")


def _eval_excluded_companies(offer: dict, profile: dict, cfg: dict, *, _cp: _CompiledProfile | None = None, _ov: _OfferView | None = None) -> CriterionDecision:
    cp = _cp or _CompiledProfile(profile)
    if not cp.excluded_companies:
        return CriterionDecision("excluded_companies", cfg["mode"], "skipped", None, cfg["weight"], "no excluded companies")

    company = (offer.get("firma") or "").strip()
    if not company:
        return _missing_decision("excluded_companies", cfg, "excluded_companies: missing firma")

    ov = _ov or _OfferView(offer)
    company_folded = ov.company_f
    hits = [raw for raw, folded in cp.excluded_companies if folded in company_folded]
    if hits:
        return CriterionDecision("excluded_companies", cfg["mode"], "fail", 0.0, cfg["weight"], f"excluded_companies matched: {', '.join(hits)}")
    return CriterionDecision("excluded_companies", cfg["mode"], "pass", 1.0, cfg["weight"], f"company {company!r} allowed")


def _offer_searchable_blob(offer: dict) -> str:
    return _OfferView(offer).blob


EVALUATORS = {
    "stanowisko": _eval_stanowisko,
    "technologie": _eval_technologie,
    "wynagrodzenie": _eval_wynagrodzenie,
    "lokalizacja": _eval_lokalizacja,
    "tryb_pracy": _eval_tryb_pracy,
    "preferencje": _eval_preferencje,
    "seniority": _eval_seniority,
    "contract_types": _eval_contract_types,
    "required_keywords": _eval_required_keywords,
    "excluded_keywords": _eval_excluded_keywords,
    "excluded_companies": _eval_excluded_companies,
}


def evaluate_offer(offer: dict, profile: dict, criteria: dict | None = None, *, _compiled: _CompiledProfile | None = None) -> OfferEvaluation:
    """Evaluate a single offer against all configured criteria."""
    cp = _compiled or _CompiledProfile(profile, criteria)
    eff_criteria = cp.criteria
    ov = _OfferView(offer)
    decisions = []
    rejection_reasons = []
    deferred_to_llm = []
    pref_points = 0.0
    pref_max = 0.0

    for name in ALL_CRITERIA:
        cfg = eff_criteria[name]
        decision = EVALUATORS[name](offer, profile, cfg, _cp=cp, _ov=ov)
        decisions.append(decision)
        if decision.status == "skipped":
            continue
        if cfg["mode"] == "mandatory":
            if decision.status in ("fail", "missing_rejected"):
                rejection_reasons.append(decision.reason)
        else:
            if decision.status == "missing_llm":
                deferred_to_llm.append(name)
            elif decision.score_ratio is not None:
                pref_points += decision.score_ratio * cfg["weight"]
                pref_max += cfg["weight"]

    return OfferEvaluation(
        offer=offer,
        accepted=not rejection_reasons,
        rejection_reasons=rejection_reasons,
        decisions=decisions,
        preference_points=round(pref_points, 2),
        preference_max_scored=round(pref_max, 2),
        deferred_to_llm=deferred_to_llm,
    )


def filter_offers(offers: list[dict], profile: dict) -> FilterReport:
    """Run deterministic mandatory filtering (and preference pre-scoring) BEFORE any LLM call.

    Returns FilterReport containing:
      - kept: offers passing every mandatory criterion (ordered by preference_points desc as a tie-friendly hint,
              preserving original order when no preference points differentiate them)
      - rejected: OfferEvaluation entries rejected by at least one mandatory criterion
      - evaluations: all OfferEvaluation entries
      - rejection_counts: {criterion_name: count}
    """
    compiled = _CompiledProfile(profile)
    evaluations = [evaluate_offer(offer, profile, compiled.criteria, _compiled=compiled) for offer in offers]
    kept_evals = [ev for ev in evaluations if ev.accepted]
    rejected_evals = [ev for ev in evaluations if not ev.accepted]

    counts: dict[str, int] = {}
    for ev in rejected_evals:
        for d in ev.decisions:
            if d.mode == "mandatory" and d.status in ("fail", "missing_rejected"):
                counts[d.criterion] = counts.get(d.criterion, 0) + 1

    # Stable sort: keep original order when scores tie (so default all-preference mode preserves order when desired)
    has_mandatory = any(cfg["mode"] == "mandatory" for cfg in compiled.criteria.values())
    kept_offers = [ev.offer for ev in kept_evals]
    if has_mandatory:
        # Sort by deterministic preference score descending (stable on ties)
        kept_offers = [ev.offer for ev in sorted(kept_evals, key=lambda e: e.preference_points, reverse=True)]

    return FilterReport(
        kept=kept_offers,
        rejected=rejected_evals,
        evaluations=evaluations,
        rejection_counts=counts,
    )


def describe_criteria_for_llm(profile: dict) -> str:
    """Short summary of active criteria modes, preference weights, and non-mandatory search filters."""
    criteria = normalize_criteria(profile)
    mandatory = [name for name, cfg in criteria.items() if cfg["mode"] == "mandatory"]
    prefs = [f"{name} ({cfg['weight']} pts)" for name, cfg in criteria.items() if cfg["mode"] == "preference" and name in CORE_CRITERIA]
    filters = _get_dict(profile, "search_filters")
    filter_bits = []
    for key in ("seniority", "contract_types", "required_keywords", "excluded_keywords", "excluded_companies"):
        vals = [v.strip() for v in (filters.get(key) or []) if isinstance(v, str) and v.strip()]
        if vals and criteria.get(key, {}).get("mode") != "mandatory":
            w = criteria.get(key, {}).get("weight", 0)
            filter_bits.append(f"{key}={', '.join(vals)} ({w} pts)")
    min_sal = filters.get("min_salary_pln")
    if isinstance(min_sal, (int, float)) and not isinstance(min_sal, bool) and min_sal > 0:
        if criteria.get("wynagrodzenie", {}).get("mode") != "mandatory":
            filter_bits.append(f"min_salary_pln={int(min_sal)}")

    parts = []
    if mandatory:
        parts.append("Mandatory criteria (already algorithmically verified): " + ", ".join(mandatory) + ".")
    if prefs:
        parts.append("Preference criteria weights (if a field is empty/missing on an offer, decide points reasonably without guessing): " + ", ".join(prefs) + ".")
    if filter_bits:
        parts.append("Additional preference filters: " + "; ".join(filter_bits) + ".")
    return " ".join(parts)
