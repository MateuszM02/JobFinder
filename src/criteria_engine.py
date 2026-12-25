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
import re
import unicodedata


VALID_MODES = ("preference", "mandatory")
CORE_CRITERIA = ("stanowisko", "technologie", "wynagrodzenie", "lokalizacja", "tryb_pracy", "preferencje")
EXTRA_CRITERIA = ("seniority", "contract_types", "required_keywords", "excluded_keywords", "excluded_companies")
ALL_CRITERIA = CORE_CRITERIA + EXTRA_CRITERIA

DEFAULT_WEIGHTS = {
    "stanowisko": 20,
    "technologie": 20,
    "wynagrodzenie": 20,
    "lokalizacja": 10,
    "tryb_pracy": 10,
    "preferencje": 20,
    "seniority": 15,
    "contract_types": 10,
    "required_keywords": 15,
    "excluded_keywords": 10,
    "excluded_companies": 10,
}

SENIORITY_ORDER = ("intern", "junior", "mid", "senior", "lead")
SENIORITY_PATTERNS = {
    "intern": (r"\bintern\b", r"\binternship\b", r"\bsta[zż]\w*", r"\bpraktyk\w*", r"\btrainee\b"),
    "junior": (r"\bjunior\b", r"\bjr\.?\b", r"\bm[lł]odsz\w*", r"\bentry[\s-]?level\b", r"\bgraduate\b", r"\babsolwent\w*"),
    "mid": (r"\bmid\b", r"\bregular\b", r"\bmiddle\b", r"\bspecjalist\w*", r"\bmedior\b"),
    "senior": (r"\bsenior\b", r"\bsr\.?\b", r"\bstarsz\w*", r"\bexpert\b", r"\bekspert\w*"),
    "lead": (r"\blead\b", r"\bprincipal\b", r"\bstaff\b", r"\barchitect\b", r"\barchitekt\w*", r"\bhead\b", r"\bmanager\b", r"\bdirector\b"),
}

WORK_MODE_PATTERNS = {
    "remote": (r"\bzdaln\w*", r"\bremote\b", r"\bhome\s*office\b", r"\bwfh\b", r"\bfully\s*remote\b"),
    "hybrid": (r"\bhybryd\w*", r"\bhybrid\b", r"\bcz[eę][sś]ciowo\s+zdaln\w*"),
    "onsite": (r"\bstacjonar\w*", r"\bon[\s-]?site\b", r"\bin[\s-]?office\b", r"\bw\s+biurze\b", r"\bbiuro\b", r"\boffice\b"),
}

CONTRACT_PATTERNS = {
    "b2b": (r"\bb2b\b", r"\bkontrakt\b", r"\bdzia[lł]alno[sś][cć]\b", r"\bfaktur\w*"),
    "uop": (r"\buop\b", r"\bumow[aey]\s+o\s+prac[eę]\b", r"\bpermanent\b", r"\betat\b", r"\bemployment\s+contract\b"),
    "uz": (r"\buz\b", r"\bumow[aey]\s+zleceni\w*", r"\bmandate\b"),
    "uod": (r"\buod\b", r"\bumow[aey]\s+o\s+dzie[lł]o\b"),
}

TECH_ALIASES = {
    "sql": ("sql", "postgresql", "postgres", "mysql", "mariadb", "sqlite", "mssql", "t-sql", "pl/sql", "oracle sql", "nosql"),
    "python": ("python", "python3", "py"),
    "django": ("django", "django rest framework", "drf"),
    "javascript": ("javascript", "js", "ecmascript", "es6"),
    "typescript": ("typescript", "ts"),
    "kubernetes": ("kubernetes", "k8s"),
    "react": ("react", "reactjs", "react.js"),
    "node": ("node", "nodejs", "node.js"),
    "csharp": ("c#", "csharp", ".net", "dotnet"),
    "cpp": ("c++", "cpp"),
    "golang": ("go", "golang"),
    "aws": ("aws", "amazon web services"),
    "gcp": ("gcp", "google cloud"),
    "pytorch": ("pytorch", "torch"),
}

ROLE_SYNONYMS = {
    "developer": ("developer", "dev", "engineer", "programista", "programmer", "inzynier", "software"),
    "engineer": ("developer", "dev", "engineer", "programista", "programmer", "inzynier", "software"),
    "programista": ("developer", "dev", "engineer", "programista", "programmer", "inzynier", "software"),
    "backend": ("backend", "back-end", "server", "api"),
    "frontend": ("frontend", "front-end", "ui"),
    "fullstack": ("fullstack", "full-stack", "backend", "frontend"),
    "ai": ("ai", "ml", "machine", "learning", "llm", "genai", "nlp", "data"),
    "ml": ("ml", "ai", "machine", "learning", "deep", "pytorch", "tensorflow"),
    "data": ("data", "etl", "analytics", "bi", "sql", "spark", "airflow"),
    "qa": ("qa", "tester", "test", "quality", "automation"),
    "devops": ("devops", "sre", "platform", "infrastructure", "cloud"),
}

ROLE_STOPWORDS = {
    "and", "or", "with", "for", "the", "a", "an", "in", "of", "to", "i", "lub", "oraz", "w", "we", "z", "na", "do",
    "junior", "mid", "regular", "senior", "lead", "principal", "staff", "intern", "stazysta", "mlodszy", "starszy",
}

POLISH_CITY_STEMS = {
    "wroclaw": "wroclaw",
    "wroclawiu": "wroclaw",
    "warszawa": "warszaw",
    "warszawie": "warszaw",
    "warsaw": "warszaw",
    "krakow": "krakow",
    "krakowie": "krakow",
    "cracow": "krakow",
    "gdansk": "gdansk",
    "gdansku": "gdansk",
    "poznan": "poznan",
    "poznaniu": "poznan",
    "katowice": "katowic",
    "katowicach": "katowic",
    "lodz": "lodz",
    "lodzi": "lodz",
    "szczecin": "szczecin",
    "szczecinie": "szczecin",
    "lublin": "lublin",
    "lublinie": "lublin",
    "bydgoszcz": "bydgoszcz",
    "bialystok": "bialystok",
    "gdynia": "gdyn",
    "gdyni": "gdyn",
    "sopot": "sopot",
    "gliwice": "gliwic",
    "gliwicach": "gliwic",
    "opole": "opol",
    "opolu": "opol",
    "rzeszow": "rzeszow",
    "rzeszowie": "rzeszow",
    "torun": "torun",
    "toruniu": "torun",
    "trojmiasto": "trojmiast",
    "slask": "slask",
    "polska": "polsk",
    "poland": "polsk",
}

CURRENCY_TO_PLN = {
    "pln": 1.0,
    "zl": 1.0,
    "eur": 4.3,
    "euro": 4.3,
    "usd": 4.0,
    "$": 4.0,
    "gbp": 5.0,
    "chf": 4.5,
}


def fold_text(text: object) -> str:
    """Lowercase and strip diacritics (including Polish ł -> l) for reliable matching."""
    if not isinstance(text, str):
        return ""
    s = text.replace("ł", "l").replace("Ł", "L")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().strip()


_SENIORITY_RE = {k: tuple(re.compile(p) for p in pats) for k, pats in SENIORITY_PATTERNS.items()}
_WORK_MODE_RE = {k: tuple(re.compile(p) for p in pats) for k, pats in WORK_MODE_PATTERNS.items()}
_CONTRACT_RE = {k: tuple(re.compile(p) for p in pats) for k, pats in CONTRACT_PATTERNS.items()}
_CURRENCY_RE = {
    cur: (None if cur == "$" else re.compile(rf"\b{re.escape(cur)}\b"))
    for cur in CURRENCY_TO_PLN
}
_HOURLY_RE = re.compile(r"(/\s*(h|hr|hour|godz)\b|\b(pln|zl|eur|usd)\s*/\s*(h|godz)\b|\bgodz\w*|\bper\s+hour\b)")
_YEARLY_RE = re.compile(r"(/\s*(y|yr|year|rok|rocznie)\b|\bper\s+year\b|\bannual\w*)")
_K_TOKEN_RE = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*k\b")
_NUM_TOKEN_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[\s\u00a0.,]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?!\d)")
_NON_DIGIT_RE = re.compile(r"\D")
_CITY_TOK_RE = re.compile(r"[a-z]+")
_ROLE_TOK_RE = re.compile(r"[a-z0-9#+]+")
_PREF_KW_RE = re.compile(r"[a-z0-9]+")
_TECH_SPLIT_RE = re.compile(r"[|,]")
_TECH_CANONICAL = {alias: key for key, aliases in TECH_ALIASES.items() for alias in aliases}
_TECH_CANONICAL.update({key: key for key in TECH_ALIASES})
_TECH_PATTERNS = {
    alias: re.compile(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])")
    for aliases in TECH_ALIASES.values()
    for alias in aliases
}
_GENERIC_ROLE_WORDS = frozenset({"developer", "dev", "engineer", "programista", "programmer", "inzynier", "software"})
_NON_CITY_WORDS = frozenset({"zdalnie", "remote", "hybrydowo", "hybrid", "stacjonarnie", "office", "biuro", "lub", "oraz", "praca", "city"})


def _get_dict(mapping: dict, key: str) -> dict:
    val = mapping.get(key)
    return val if isinstance(val, dict) else {}


def _word_re(token: str) -> re.Pattern[str]:
    cached = _TECH_PATTERNS.get(token)
    if cached is not None:
        return cached
    return re.compile(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])")


def normalize_criteria(profile: dict) -> dict:
    """Return normalized criteria config for every supported criterion.

    Format in user_profile.toml (all optional; missing keys use safe defaults):
        [criteria.stanowisko]
        mode = "preference"   # or "mandatory"
        weight = 20

        [criteria.technologie]
        mode = "mandatory"
        weight = 25
        match_mode = "any"    # "any" | "all" | "min"
        min_match = 1

        [search_filters]
        seniority = ["junior"]
        contract_types = ["b2b", "uop"]
        required_keywords = []
        excluded_keywords = ["PHP", "COBOL"]
        excluded_companies = []
        min_salary_pln = 0
    """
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
        item = {"mode": mode, "weight": int(round(weight))}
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


def validate_criteria_config(profile: dict) -> list[str]:
    """Return human-readable validation errors for optional [criteria] / [search_filters] sections."""
    errors = []
    raw = profile.get("criteria")
    if raw is not None:
        if not isinstance(raw, dict):
            errors.append("criteria must be a TOML table (e.g. [criteria.wynagrodzenie])")
        else:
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
                    if "match_mode" in entry and entry["match_mode"] not in ("any", "all", "min"):
                        errors.append(f"criteria.technologie.match_mode must be 'any', 'all', or 'min' (got {entry['match_mode']!r})")
                    if "min_match" in entry:
                        m = entry["min_match"]
                        if isinstance(m, bool) or not isinstance(m, int) or m < 1:
                            errors.append(f"criteria.technologie.min_match must be a whole number >= 1 (got {m!r})")

    filters = profile.get("search_filters")
    if filters is not None:
        if not isinstance(filters, dict):
            errors.append("search_filters must be a TOML table ([search_filters])")
        else:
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


def _has_list(value) -> bool:
    return isinstance(value, list) and any(isinstance(v, str) and v.strip() for v in value)


# ------------------------------------------------------------------ Parsers


def extract_seniority(text: str) -> set[str]:
    folded = fold_text(text)
    if not folded:
        return set()
    return {level for level, regexes in _SENIORITY_RE.items() if any(rx.search(folded) for rx in regexes)}


def extract_work_modes(text: str) -> set[str]:
    folded = fold_text(text)
    if not folded:
        return set()
    return {mode for mode, regexes in _WORK_MODE_RE.items() if any(rx.search(folded) for rx in regexes)}


WORK_MODES = ("remote", "hybrid", "office")   # what a profile's tryb_pracy picks from ("office" = onsite)


def profile_work_modes(value) -> list[str]:
    """The work modes a profile allows, in WORK_MODES order: from its list (["remote", "office"]) or
    from a text written before the list existed ("Zdalnie lub hybrydowo")."""
    if isinstance(value, list):
        picked = {v.strip().lower() for v in value if isinstance(v, str)}
    else:
        picked = {"office" if mode == "onsite" else mode for mode in extract_work_modes(value or "")}
    return [mode for mode in WORK_MODES if mode in picked]


def work_mode_problem(value) -> str | None:
    """Why tryb_pracy is not a valid choice of work modes, or None."""
    modes = profile_work_modes(value)
    if not modes or (isinstance(value, list) and len(modes) != len(value)):
        return f'tryb_pracy must pick from "remote", "hybrid", "office", e.g. tryb_pracy = ["remote", "hybrid"] (it is {value!r})'
    return None


def extract_contract_types(text: str) -> set[str]:
    folded = fold_text(text)
    if not folded:
        return set()
    return {ctype for ctype, regexes in _CONTRACT_RE.items() if any(rx.search(folded) for rx in regexes)}


def parse_salary_pln_range(text: str) -> tuple[float, float] | None:
    """Parse a salary text into (min_pln_monthly, max_pln_monthly) or None if no amount present.

    Handles formats like:
      - "8 000 - 10 000 PLN"
      - "10k PLN b2b" / "8.5k - 12k zł"
      - "100 - 140 PLN/h" (converted using 168 h/month)
      - "3000 - 4000 EUR" (converted via approximate PLN rate)
    """
    folded = fold_text(text)
    if not folded:
        return None

    hourly = bool(_HOURLY_RE.search(folded))
    yearly = bool(_YEARLY_RE.search(folded))

    rate = 1.0
    for cur, mult in CURRENCY_TO_PLN.items():
        rx = _CURRENCY_RE[cur]
        if rx is None:
            if "$" in folded:
                rate = mult
                break
        elif rx.search(folded):
            rate = mult
            break

    values = [float(m.group(1).replace(",", ".")) * 1000.0 for m in _K_TOKEN_RE.finditer(folded)]
    cleaned = _K_TOKEN_RE.sub(" ", folded)
    for m in _NUM_TOKEN_RE.finditer(cleaned):
        whole = int(_NON_DIGIT_RE.sub("", m.group(1)))
        if hourly:
            if 15 <= whole <= 2000:
                values.append(float(whole))
        elif whole >= 500:
            values.append(float(whole))

    if not values:
        return None

    multiplier = rate
    if hourly:
        multiplier *= 168.0
    elif yearly:
        multiplier /= 12.0

    scaled = [v * multiplier for v in values]
    return min(scaled), max(scaled)


def _city_stems(text: str) -> set[str]:
    folded = fold_text(text)
    if not folded:
        return set()
    stems = set()
    for tok in _CITY_TOK_RE.findall(folded):
        if tok in POLISH_CITY_STEMS:
            stems.add(POLISH_CITY_STEMS[tok])
        elif len(tok) >= 4 and tok not in _NON_CITY_WORDS:
            stems.add(tok)
    return stems


def _tech_matches(wanted_tech: str, offer_techs_folded: list[str], offer_text_folded: str) -> bool:
    w = fold_text(wanted_tech)
    if not w:
        return False
    canonical = _TECH_CANONICAL.get(w)
    candidates = TECH_ALIASES[canonical] if canonical else (w,)
    for cand in candidates:
        pat = _word_re(cand)
        if any(cand == t or pat.search(t) for t in offer_techs_folded):
            return True
        if offer_text_folded and pat.search(offer_text_folded):
            return True
    return False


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


def _tech_list(raw_techs) -> list[str]:
    if isinstance(raw_techs, list):
        return [t.strip() for t in raw_techs if isinstance(t, str) and t.strip()]
    if isinstance(raw_techs, str) and raw_techs.strip():
        return [t.strip() for t in _TECH_SPLIT_RE.split(raw_techs) if t.strip()]
    return []


class _OfferView:
    """Lazy per-offer folded field cache so each offer field is normalized at most once across 11 evaluators."""

    __slots__ = ("offer", "_title_f", "_company_f", "_techs", "_techs_f", "_tech_str", "_blob", "_loc_modes")

    def __init__(self, offer: dict):
        self.offer = offer
        self._title_f: str | None = None
        self._company_f: str | None = None
        self._techs: list[str] | None = None
        self._techs_f: list[str] | None = None
        self._tech_str: str | None = None
        self._blob: str | None = None
        self._loc_modes: set[str] | None = None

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


class _CompiledProfile:
    """Pre-parsed and pre-compiled profile rules reused across every offer in filter_offers()."""

    def __init__(self, profile: dict, criteria: dict | None = None):
        self.profile = profile
        self.criteria = criteria if criteria is not None else normalize_criteria(profile)
        filters = _get_dict(profile, "search_filters")

        # stanowisko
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

        # technologie
        self.wanted_techs = [t.strip() for t in (profile.get("technologie") or []) if isinstance(t, str) and t.strip()]
        self.tech_specs = []
        for t in self.wanted_techs:
            w = fold_text(t)
            if not w:
                continue
            canon = _TECH_CANONICAL.get(w)
            cands = TECH_ALIASES[canon] if canon else (w,)
            self.tech_specs.append((t, tuple((c, _word_re(c)) for c in cands)))

        # wynagrodzenie
        explicit_min = filters.get("min_salary_pln")
        if isinstance(explicit_min, (int, float)) and not isinstance(explicit_min, bool) and explicit_min > 0:
            self.min_salary_pln: float | None = float(explicit_min)
        else:
            parsed = parse_salary_pln_range((profile.get("wynagrodzenie") or "").strip())
            self.min_salary_pln = parsed[0] if parsed else None

        # lokalizacja & tryb_pracy
        self.wanted_loc = (profile.get("lokalizacja") or "").strip()
        self.wanted_city_stems = _city_stems(self.wanted_loc)
        self.allowed_modes = {"onsite" if m == "office" else m for m in profile_work_modes(profile.get("tryb_pracy"))}

        # preferencje
        self.wanted_prefs = (profile.get("preferencje") or "").strip()
        self.pref_keywords = [
            w for w in _PREF_KW_RE.findall(fold_text(self.wanted_prefs))
            if len(w) >= 4 and w not in ("praca", "osob", "dla", "bez", "oraz", "jest")
        ]

        # extra filters
        self.wanted_seniority = [
            s for s in (fold_text(x) for x in (filters.get("seniority") or []) if isinstance(x, str) and x.strip())
            if s in SENIORITY_ORDER
        ]
        self.wanted_seniority_set = set(self.wanted_seniority)
        self.wanted_contracts = [
            c for c in (fold_text(x) for x in (filters.get("contract_types") or []) if isinstance(x, str) and x.strip())
            if c in CONTRACT_PATTERNS
        ]
        self.wanted_contracts_set = set(self.wanted_contracts)
        self.required_keywords = [
            (k.strip(), fold_text(k.strip()))
            for k in (filters.get("required_keywords") or []) if isinstance(k, str) and k.strip()
        ]
        self.excluded_keywords = [
            (k.strip(), _word_re(fold_text(k.strip())))
            for k in (filters.get("excluded_keywords") or []) if isinstance(k, str) and k.strip()
        ]
        self.excluded_companies = [
            (c.strip(), fold_text(c.strip()))
            for c in (filters.get("excluded_companies") or []) if isinstance(c, str) and c.strip()
        ]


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
    """Short summary of active criteria modes and preference weights to guide LLM scoring."""
    criteria = normalize_criteria(profile)
    mandatory = [name for name, cfg in criteria.items() if cfg["mode"] == "mandatory"]
    prefs = [f"{name} ({cfg['weight']} pts)" for name, cfg in criteria.items() if cfg["mode"] == "preference" and name in CORE_CRITERIA]
    parts = []
    if mandatory:
        parts.append("Mandatory criteria (already algorithmically verified): " + ", ".join(mandatory) + ".")
    if prefs:
        parts.append("Preference criteria weights (if a field is empty/missing on an offer, decide points reasonably without guessing): " + ", ".join(prefs) + ".")
    return " ".join(parts)
