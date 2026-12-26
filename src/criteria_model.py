"""Criteria configuration normalization, validation, and compiled per-profile/offer views."""
from __future__ import annotations

from criteria_parsers import (
    _GENERIC_ROLE_WORDS,
    _PREF_KW_RE,
    _ROLE_TOK_RE,
    _TECH_CANONICAL,
    ALL_CRITERIA,
    CONTRACT_PATTERNS,
    DEFAULT_WEIGHTS,
    ROLE_STOPWORDS,
    ROLE_SYNONYMS,
    SENIORITY_ORDER,
    TECH_ALIASES,
    VALID_MODES,
    _city_stems,
    _get_dict,
    _has_list,
    _tech_list,
    _word_re,
    extract_seniority,
    fold_text,
    parse_salary_pln_range,
    profile_work_modes,
)


def normalize_criteria(profile: dict) -> dict:
    """Return normalized criteria config for every supported criterion (safe defaults when omitted)."""
    raw = _get_dict(profile, "criteria")
    filters = _get_dict(profile, "search_filters")
    normalized = {}
    for name in ALL_CRITERIA:
        entry = _get_dict(raw, name)
        default_mode = "mandatory" if name in ("excluded_keywords", "excluded_companies") and _has_list(filters.get(name)) else "preference"
        mode = entry.get("mode", default_mode)
        if mode not in VALID_MODES:
            mode = default_mode
        weight = entry.get("weight", DEFAULT_WEIGHTS[name])
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or weight < 0:
            weight = DEFAULT_WEIGHTS[name]
        item = {"mode": mode, "weight": round(weight)}
        if name == "technologie":
            match_mode = entry.get("match_mode", "any")
            if match_mode not in ("any", "all", "min"):
                match_mode = "any"
            min_match = entry.get("min_match", 1)
            if isinstance(min_match, bool) or not isinstance(min_match, int) or min_match < 1:
                min_match = 1
            item["match_mode"] = match_mode
            item["min_match"] = min_match
        normalized[name] = item
    return normalized


def _validate_criteria_table(raw) -> list[str]:
    if not isinstance(raw, dict):
        return ["criteria must be a TOML table (e.g. [criteria.wynagrodzenie])"]
    errors: list[str] = []
    for name, entry in raw.items():
        if name not in ALL_CRITERIA:
            errors.append(f"criteria.{name} is unknown (valid: {', '.join(ALL_CRITERIA)})")
            continue
        if not isinstance(entry, dict):
            errors.append(f"criteria.{name} must be a table with mode/weight")
            continue
        if "mode" in entry and entry["mode"] not in VALID_MODES:
            errors.append(f"criteria.{name}.mode must be 'preference' or 'mandatory' (got {entry['mode']!r})")
        if "weight" in entry:
            w = entry["weight"]
            if isinstance(w, bool) or not isinstance(w, (int, float)) or not (0 <= w <= 100):
                errors.append(f"criteria.{name}.weight must be a number from 0 to 100 (got {w!r})")
        if name == "technologie":
            errors.extend(_validate_tech_criteria(entry))
    return errors


def _validate_tech_criteria(entry: dict) -> list[str]:
    errors: list[str] = []
    if "match_mode" in entry and entry["match_mode"] not in ("any", "all", "min"):
        errors.append(f"criteria.technologie.match_mode must be 'any', 'all', or 'min' (got {entry['match_mode']!r})")
    if "min_match" in entry:
        m = entry["min_match"]
        if isinstance(m, bool) or not isinstance(m, int) or m < 1:
            errors.append(f"criteria.technologie.min_match must be a whole number >= 1 (got {m!r})")
    return errors


def _validate_search_filters(filters) -> list[str]:
    if not isinstance(filters, dict):
        return ["search_filters must be a TOML table ([search_filters])"]
    errors: list[str] = []
    for list_field in ("seniority", "contract_types", "required_keywords", "excluded_keywords", "excluded_companies"):
        if list_field in filters:
            val = filters[list_field]
            if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
                errors.append(f"search_filters.{list_field} must be a list of strings")
    if "min_salary_pln" in filters:
        ms = filters["min_salary_pln"]
        if isinstance(ms, bool) or not isinstance(ms, (int, float)) or ms < 0:
            errors.append(f"search_filters.min_salary_pln must be a number >= 0 (got {ms!r})")
    return errors


def validate_criteria_config(profile: dict) -> list[str]:
    """Return human-readable validation errors for optional [criteria] / [search_filters] sections."""
    errors: list[str] = []
    if profile.get("criteria") is not None:
        errors.extend(_validate_criteria_table(profile["criteria"]))
    if profile.get("search_filters") is not None:
        errors.extend(_validate_search_filters(profile["search_filters"]))
    return errors


class _OfferView:
    """Lazy per-offer folded field cache so each offer field is normalized at most once across 11 evaluators."""

    __slots__ = ("_blob", "_company_f", "_tech_str", "_techs", "_techs_f", "_title_f", "offer")

    def __init__(self, offer: dict):
        self.offer = offer
        self._title_f: str | None = None
        self._company_f: str | None = None
        self._techs: list[str] | None = None
        self._techs_f: list[str] | None = None
        self._tech_str: str | None = None
        self._blob: str | None = None

    @property
    def title_f(self) -> str:
        if self._title_f is None:
            self._title_f = fold_text(self.offer.get("stanowisko") or "")
        return self._title_f

    @property
    def company_f(self) -> str:
        if self._company_f is None:
            self._company_f = fold_text((self.offer.get("firma") or "").strip())
        return self._company_f

    @property
    def techs(self) -> list[str]:
        if self._techs is None:
            self._techs = _tech_list(self.offer.get("technologie"))
        return self._techs

    @property
    def techs_f(self) -> list[str]:
        if self._techs_f is None:
            self._techs_f = [fold_text(t) for t in self.techs]
        return self._techs_f

    @property
    def tech_str(self) -> str:
        if self._tech_str is None:
            self._tech_str = " ".join(self.techs)
        return self._tech_str

    @property
    def blob(self) -> str:
        if self._blob is None:
            o = self.offer
            parts = [
                o.get("stanowisko") or "",
                o.get("firma") or "",
                self.tech_str,
                o.get("wynagrodzenie") or "",
                o.get("lokalizacja") or "",
                o.get("tryb_pracy") or "",
                o.get("opis") or "",
            ]
            self._blob = fold_text(" ".join(p for p in parts if isinstance(p, str) and p.strip()))
        return self._blob


def _clean_str_list(items) -> list[str]:
    return [x.strip() for x in (items or []) if isinstance(x, str) and x.strip()]


class _CompiledProfile:
    """Pre-parsed and pre-compiled profile rules reused across every offer in filter_offers()."""

    def __init__(self, profile: dict, criteria: dict | None = None):
        self.profile = profile
        self.criteria = criteria if criteria is not None else normalize_criteria(profile)
        filters = _get_dict(profile, "search_filters")
        self._compile_role(profile)
        self._compile_techs(profile)
        self._compile_salary_and_place(profile, filters)
        self._compile_filters(filters)

    def _compile_role(self, profile: dict) -> None:
        self.wanted_role = (profile.get("stanowisko") or "").strip()
        wanted_role_f = fold_text(self.wanted_role)
        self.wanted_role_levels = extract_seniority(self.wanted_role)
        self.expanded_role_levels = set(self.wanted_role_levels)
        if "junior" in self.expanded_role_levels:
            self.expanded_role_levels.add("intern")
        self.role_tokens = [t for t in _ROLE_TOK_RE.findall(wanted_role_f) if t not in ROLE_STOPWORDS and len(t) >= 2]
        self.role_token_specs = [
            (tok, tok not in _GENERIC_ROLE_WORDS, tuple(_word_re(s) for s in ROLE_SYNONYMS.get(tok, (tok,))))
            for tok in self.role_tokens
        ]
        self.specific_role_count = sum(1 for _, is_spec, _ in self.role_token_specs if is_spec)

    def _compile_techs(self, profile: dict) -> None:
        self.wanted_techs = _clean_str_list(profile.get("technologie"))
        self.tech_specs = []
        for t in self.wanted_techs:
            w = fold_text(t)
            if not w:
                continue
            canon = _TECH_CANONICAL.get(w)
            cands = TECH_ALIASES[canon] if canon else (w,)
            self.tech_specs.append((t, tuple((c, _word_re(c)) for c in cands)))

    def _compile_salary_and_place(self, profile: dict, filters: dict) -> None:
        explicit_min = filters.get("min_salary_pln")
        if isinstance(explicit_min, (int, float)) and not isinstance(explicit_min, bool) and explicit_min > 0:
            self.min_salary_pln: float | None = float(explicit_min)
        else:
            parsed = parse_salary_pln_range((profile.get("wynagrodzenie") or "").strip())
            self.min_salary_pln = parsed[0] if parsed else None
        self.wanted_loc = (profile.get("lokalizacja") or "").strip()
        self.wanted_city_stems = _city_stems(self.wanted_loc)
        self.allowed_modes = {"onsite" if m == "office" else m for m in profile_work_modes(profile.get("tryb_pracy"))}
        self.wanted_prefs = (profile.get("preferencje") or "").strip()
        self.pref_keywords = [
            w for w in _PREF_KW_RE.findall(fold_text(self.wanted_prefs))
            if len(w) >= 4 and w not in ("praca", "osob", "dla", "bez", "oraz", "jest")
        ]

    def _compile_filters(self, filters: dict) -> None:
        self.wanted_seniority = [s for s in (fold_text(x) for x in _clean_str_list(filters.get("seniority"))) if s in SENIORITY_ORDER]
        self.wanted_seniority_set = set(self.wanted_seniority)
        self.wanted_contracts = [c for c in (fold_text(x) for x in _clean_str_list(filters.get("contract_types"))) if c in CONTRACT_PATTERNS]
        self.wanted_contracts_set = set(self.wanted_contracts)
        self.required_keywords = [(k, fold_text(k)) for k in _clean_str_list(filters.get("required_keywords"))]
        self.excluded_keywords = [(k, _word_re(fold_text(k))) for k in _clean_str_list(filters.get("excluded_keywords"))]
        self.excluded_companies = [(c, fold_text(c)) for c in _clean_str_list(filters.get("excluded_companies"))]
