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


def fold_text(text: str) -> str:
    """Lowercase and strip diacritics (including Polish ł -> l) for reliable matching."""
    if not isinstance(text, str):
        return ""
    s = text.replace("ł", "l").replace("Ł", "L")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().strip()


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
    raw = profile.get("criteria") if isinstance(profile.get("criteria"), dict) else {}
    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    normalized = {}
    for name in ALL_CRITERIA:
        entry = raw.get(name) if isinstance(raw.get(name), dict) else {}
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
    found = set()
    for level, patterns in SENIORITY_PATTERNS.items():
        if any(re.search(pat, folded) for pat in patterns):
            found.add(level)
    return found


def extract_work_modes(text: str) -> set[str]:
    folded = fold_text(text)
    if not folded:
        return set()
    found = set()
    for mode, patterns in WORK_MODE_PATTERNS.items():
        if any(re.search(pat, folded) for pat in patterns):
            found.add(mode)
    return found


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
    found = set()
    for ctype, patterns in CONTRACT_PATTERNS.items():
        if any(re.search(pat, folded) for pat in patterns):
            found.add(ctype)
    return found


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

    hourly = bool(re.search(r"(/\s*(h|hr|hour|godz)\b|\b(pln|zl|eur|usd)\s*/\s*(h|godz)\b|\bgodz\w*|\bper\s+hour\b)", folded))
    yearly = bool(re.search(r"(/\s*(y|yr|year|rok|rocznie)\b|\bper\s+year\b|\bannual\w*)", folded))

    rate = 1.0
    for cur, mult in CURRENCY_TO_PLN.items():
        if cur == "$":
            if "$" in folded:
                rate = mult
                break
        elif re.search(rf"\b{re.escape(cur)}\b", folded):
            rate = mult
            break

    values = []
    # Match "10k", "8.5k", "8,5k"
    for m in re.finditer(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*k\b", folded):
        num = float(m.group(1).replace(",", ".")) * 1000.0
        values.append(num)

    # Remove already matched k-tokens before scanning plain numbers
    cleaned = re.sub(r"(?<![\w.])\d+(?:[.,]\d+)?\s*k\b", " ", folded)
    # Match thousand-separated numbers like "10 000", "10.000", "10,000" (ignoring ",00" decimals)
    for m in re.finditer(r"(?<!\d)(\d{1,3}(?:[\s\u00a0.,]\d{3})+|\d+)(?:[.,](\d{1,2}))?(?!\d)", cleaned):
        whole = int(re.sub(r"\D", "", m.group(1)))
        # Skip tiny numbers like "2" (e.g. "b2b", "2 dni") unless hourly
        if hourly:
            if 15 <= whole <= 2000:
                values.append(float(whole))
        else:
            if whole >= 500:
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
    tokens = re.findall(r"[a-z]+", folded)
    for tok in tokens:
        if tok in POLISH_CITY_STEMS:
            stems.add(POLISH_CITY_STEMS[tok])
        elif len(tok) >= 4 and tok not in ("zdalnie", "remote", "hybrydowo", "hybrid", "stacjonarnie", "office", "biuro", "lub", "oraz", "praca", "city"):
            stems.add(tok)
    return stems


def _tech_matches(wanted_tech: str, offer_techs_folded: list[str], offer_text_folded: str) -> bool:
    w = fold_text(wanted_tech)
    if not w:
        return False
    canonical = None
    for key, aliases in TECH_ALIASES.items():
        if w == key or w in aliases:
            canonical = key
            break
    candidates = TECH_ALIASES[canonical] if canonical else (w,)
    for cand in candidates:
        pat = rf"(?<![a-z0-9]){re.escape(cand)}(?![a-z0-9])"
        if any(cand == t or re.search(pat, t) for t in offer_techs_folded):
            return True
        if offer_text_folded and re.search(pat, offer_text_folded):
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


def _eval_stanowisko(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    wanted = (profile.get("stanowisko") or "").strip()
    if not wanted:
        return CriterionDecision("stanowisko", cfg["mode"], "skipped", None, cfg["weight"], "no target role configured")

    raw_title = (offer.get("stanowisko") or "").strip()
    if not raw_title:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("stanowisko", "mandatory", "missing_rejected", 0.0, cfg["weight"], "stanowisko: missing value")
        return CriterionDecision("stanowisko", "preference", "missing_llm", None, cfg["weight"], "stanowisko: missing -> LLM decides")

    wanted_folded = fold_text(wanted)
    title_folded = fold_text(raw_title)
    offer_tech_str = " ".join(offer.get("technologie") or []) if isinstance(offer.get("technologie"), list) else str(offer.get("technologie") or "")
    combined_folded = f"{title_folded} {fold_text(offer_tech_str)}"

    # Check explicit seniority conflict when role specifies seniority
    wanted_levels = extract_seniority(wanted)
    offer_levels = extract_seniority(raw_title)
    if wanted_levels and offer_levels and not (wanted_levels & offer_levels):
        # Allow intern <-> junior overlap when user is junior and offer is intern/junior or vice versa
        expanded_wanted = set(wanted_levels)
        if "junior" in expanded_wanted:
            expanded_wanted.add("intern")
        if not (expanded_wanted & offer_levels):
            return CriterionDecision(
                "stanowisko", cfg["mode"], "fail", 0.0, cfg["weight"],
                f"stanowisko: seniority mismatch (want {sorted(wanted_levels)}, got {sorted(offer_levels)} in {raw_title!r})",
            )

    tokens = [t for t in re.findall(r"[a-z0-9#+]+", wanted_folded) if t not in ROLE_STOPWORDS and len(t) >= 2]
    if not tokens:
        matched = True
        ratio = 1.0
    else:
        title_hits = 0
        combined_hits = 0
        generic_role_words = {"developer", "dev", "engineer", "programista", "programmer", "inzynier", "software"}
        specific_tokens = [t for t in tokens if t not in generic_role_words]
        specific_hits = 0
        for tok in tokens:
            syns = ROLE_SYNONYMS.get(tok, (tok,))
            in_title = any(re.search(rf"(?<![a-z0-9]){re.escape(s)}(?![a-z0-9])", title_folded) for s in syns)
            in_combined = in_title or any(re.search(rf"(?<![a-z0-9]){re.escape(s)}(?![a-z0-9])", combined_folded) for s in syns)
            if in_title:
                title_hits += 1
            if in_combined:
                combined_hits += 1
                if tok in specific_tokens:
                    specific_hits += 1
        # Require at least one token to appear in the job title itself (prevents e.g. "ML Researcher"
        # with Python in skills from matching "Python Developer"), and if specific domain/tech tokens
        # exist in the target role, require at least one specific token in title+skills.
        if specific_tokens:
            matched = title_hits >= 1 and specific_hits >= 1
            ratio = (0.5 * (specific_hits / len(specific_tokens))) + (0.5 * (combined_hits / len(tokens)))
        else:
            matched = title_hits >= 1
            ratio = title_hits / len(tokens)

    if matched:
        return CriterionDecision("stanowisko", cfg["mode"], "pass", round(ratio, 3), cfg["weight"], f"stanowisko matched ({raw_title})")
    return CriterionDecision(
        "stanowisko", cfg["mode"], "fail", 0.0, cfg["weight"],
        f"stanowisko: {raw_title!r} does not match {wanted!r}",
    )


def _eval_technologie(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    wanted = [t.strip() for t in (profile.get("technologie") or []) if isinstance(t, str) and t.strip()]
    if not wanted:
        return CriterionDecision("technologie", cfg["mode"], "skipped", None, cfg["weight"], "no target technologies configured")

    raw_techs = offer.get("technologie")
    if isinstance(raw_techs, list):
        offer_techs = [t.strip() for t in raw_techs if isinstance(t, str) and t.strip()]
    elif isinstance(raw_techs, str) and raw_techs.strip():
        offer_techs = [t.strip() for t in re.split(r"[|,]", raw_techs) if t.strip()]
    else:
        offer_techs = []

    if not offer_techs:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("technologie", "mandatory", "missing_rejected", 0.0, cfg["weight"], "technologie: missing value")
        return CriterionDecision("technologie", "preference", "missing_llm", None, cfg["weight"], "technologie: missing -> LLM decides")

    offer_techs_folded = [fold_text(t) for t in offer_techs]
    title_folded = fold_text(offer.get("stanowisko") or "")
    matched = [t for t in wanted if _tech_matches(t, offer_techs_folded, title_folded)]
    ratio = len(matched) / len(wanted)

    match_mode = cfg.get("match_mode", "any")
    if match_mode == "all":
        required = len(wanted)
    elif match_mode == "min":
        required = min(cfg.get("min_match", 1), len(wanted))
    else:
        required = 1

    if len(matched) >= required:
        return CriterionDecision(
            "technologie", cfg["mode"], "pass", round(ratio, 3), cfg["weight"],
            f"technologie matched {len(matched)}/{len(wanted)} ({', '.join(matched)})",
        )
    return CriterionDecision(
        "technologie", cfg["mode"], "fail", round(ratio, 3), cfg["weight"],
        f"technologie: matched {len(matched)}/{len(wanted)} (need >= {required} of {', '.join(wanted)})",
    )


def _eval_wynagrodzenie(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    explicit_min = filters.get("min_salary_pln")
    wanted_text = (profile.get("wynagrodzenie") or "").strip()

    if isinstance(explicit_min, (int, float)) and not isinstance(explicit_min, bool) and explicit_min > 0:
        min_expected = float(explicit_min)
    else:
        parsed_wanted = parse_salary_pln_range(wanted_text)
        min_expected = parsed_wanted[0] if parsed_wanted else None

    if min_expected is None:
        return CriterionDecision("wynagrodzenie", cfg["mode"], "skipped", None, cfg["weight"], "no numeric salary expectation configured")

    raw_salary = (offer.get("wynagrodzenie") or "").strip()
    parsed_offer = parse_salary_pln_range(raw_salary)
    if not raw_salary or parsed_offer is None:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("wynagrodzenie", "mandatory", "missing_rejected", 0.0, cfg["weight"], "wynagrodzenie: missing value")
        return CriterionDecision("wynagrodzenie", "preference", "missing_llm", None, cfg["weight"], "wynagrodzenie: missing -> LLM decides")

    offer_min, offer_max = parsed_offer
    if offer_max >= min_expected:
        ratio = 1.0 if offer_min >= min_expected else max(0.6, round(offer_min / min_expected, 3))
        return CriterionDecision(
            "wynagrodzenie", cfg["mode"], "pass", ratio, cfg["weight"],
            f"wynagrodzenie: {raw_salary} meets >= {int(min_expected)} PLN",
        )
    ratio = max(0.0, round(offer_max / min_expected, 3))
    return CriterionDecision(
        "wynagrodzenie", cfg["mode"], "fail", ratio, cfg["weight"],
        f"wynagrodzenie: max {int(offer_max)} PLN < expected {int(min_expected)} PLN ({raw_salary!r})",
    )


def _eval_lokalizacja(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    wanted = (profile.get("lokalizacja") or "").strip()
    if not wanted:
        return CriterionDecision("lokalizacja", cfg["mode"], "skipped", None, cfg["weight"], "no target location configured")

    raw_loc = (offer.get("lokalizacja") or "").strip()
    offer_modes = extract_work_modes(f"{offer.get('tryb_pracy') or ''} {raw_loc}")
    is_full_remote = offer_modes == {"remote"}

    # Full remote work is never rejected by lokalizacja (only office/hybrid/unknown work modes require city match)
    if is_full_remote:
        detail = f"lokalizacja: full remote ({raw_loc})" if raw_loc else "lokalizacja: full remote"
        return CriterionDecision("lokalizacja", cfg["mode"], "pass", 1.0, cfg["weight"], detail)

    if not raw_loc:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("lokalizacja", "mandatory", "missing_rejected", 0.0, cfg["weight"], "lokalizacja: missing value (non-remote offer)")
        return CriterionDecision("lokalizacja", "preference", "missing_llm", None, cfg["weight"], "lokalizacja: missing -> LLM decides")

    wanted_stems = _city_stems(wanted)
    offer_stems = _city_stems(raw_loc)
    offer_loc_folded = fold_text(raw_loc)

    # Check direct city match
    if wanted_stems and (wanted_stems & offer_stems or any(stem in offer_loc_folded for stem in wanted_stems)):
        return CriterionDecision("lokalizacja", cfg["mode"], "pass", 1.0, cfg["weight"], f"lokalizacja matched ({raw_loc})")

    return CriterionDecision(
        "lokalizacja", cfg["mode"], "fail", 0.0, cfg["weight"],
        f"lokalizacja: {raw_loc!r} does not match {wanted!r} (non-remote)",
    )


def _eval_tryb_pracy(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    allowed_modes = {"onsite" if m == "office" else m for m in profile_work_modes(profile.get("tryb_pracy"))}
    if not allowed_modes:
        return CriterionDecision("tryb_pracy", cfg["mode"], "skipped", None, cfg["weight"], "no target work mode configured")

    raw_mode = (offer.get("tryb_pracy") or "").strip()
    offer_modes = extract_work_modes(raw_mode)
    if not raw_mode or not offer_modes:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("tryb_pracy", "mandatory", "missing_rejected", 0.0, cfg["weight"], "tryb_pracy: missing value")
        return CriterionDecision("tryb_pracy", "preference", "missing_llm", None, cfg["weight"], "tryb_pracy: missing -> LLM decides")

    if allowed_modes & offer_modes:
        return CriterionDecision("tryb_pracy", cfg["mode"], "pass", 1.0, cfg["weight"], f"tryb_pracy matched ({raw_mode})")
    return CriterionDecision(
        "tryb_pracy", cfg["mode"], "fail", 0.0, cfg["weight"],
        f"tryb_pracy: {raw_mode!r} ({sorted(offer_modes)}) not in allowed {sorted(allowed_modes)}",
    )


def _eval_preferencje(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    wanted = (profile.get("preferencje") or "").strip()
    if not wanted:
        return CriterionDecision("preferencje", cfg["mode"], "skipped", None, cfg["weight"], "no free-text preferences configured")
    # Free-text preferences are semantically evaluated by the LLM in preference mode;
    # in mandatory mode, require description or offer text to contain at least one keyword from preferencje.
    if cfg["mode"] == "preference":
        return CriterionDecision("preferencje", "preference", "missing_llm", None, cfg["weight"], "preferencje -> LLM decides")

    opis = (offer.get("opis") or "").strip()
    searchable = fold_text(" ".join([
        offer.get("stanowisko") or "",
        " ".join(offer.get("technologie") or []) if isinstance(offer.get("technologie"), list) else str(offer.get("technologie") or ""),
        opis,
    ]))
    if not searchable:
        return CriterionDecision("preferencje", "mandatory", "missing_rejected", 0.0, cfg["weight"], "preferencje: missing offer text")

    keywords = [w for w in re.findall(r"[a-z0-9]+", fold_text(wanted)) if len(w) >= 4 and w not in ("praca", "osob", "dla", "bez", "oraz", "jest")]
    if not keywords:
        return CriterionDecision("preferencje", "mandatory", "pass", 1.0, cfg["weight"], "preferencje: no strict keywords")
    hits = [kw for kw in keywords if kw in searchable]
    if hits:
        return CriterionDecision("preferencje", "mandatory", "pass", round(len(hits) / len(keywords), 3), cfg["weight"], f"preferencje matched ({', '.join(hits[:3])})")
    return CriterionDecision("preferencje", "mandatory", "fail", 0.0, cfg["weight"], "preferencje: no preference keywords found in offer")


def _eval_seniority(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    wanted = [fold_text(s) for s in (filters.get("seniority") or []) if isinstance(s, str) and s.strip()]
    wanted = [s for s in wanted if s in SENIORITY_ORDER]
    if not wanted:
        return CriterionDecision("seniority", cfg["mode"], "skipped", None, cfg["weight"], "no seniority filter configured")

    text = f"{offer.get('stanowisko') or ''} {offer.get('poziom') or ''} {offer.get('opis') or ''}"
    offer_levels = extract_seniority(text)
    if not offer_levels:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("seniority", "mandatory", "missing_rejected", 0.0, cfg["weight"], "seniority: missing value")
        return CriterionDecision("seniority", "preference", "missing_llm", None, cfg["weight"], "seniority: missing -> LLM decides")

    if set(wanted) & offer_levels:
        return CriterionDecision("seniority", cfg["mode"], "pass", 1.0, cfg["weight"], f"seniority matched ({sorted(offer_levels)})")
    return CriterionDecision("seniority", cfg["mode"], "fail", 0.0, cfg["weight"], f"seniority: got {sorted(offer_levels)}, want {wanted}")


def _eval_contract_types(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    wanted = [fold_text(c) for c in (filters.get("contract_types") or []) if isinstance(c, str) and c.strip()]
    wanted = [c for c in wanted if c in CONTRACT_PATTERNS]
    if not wanted:
        return CriterionDecision("contract_types", cfg["mode"], "skipped", None, cfg["weight"], "no contract filter configured")

    text = f"{offer.get('wynagrodzenie') or ''} {offer.get('opis') or ''}"
    offer_contracts = extract_contract_types(text)
    if not offer_contracts:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("contract_types", "mandatory", "missing_rejected", 0.0, cfg["weight"], "contract_types: missing value")
        return CriterionDecision("contract_types", "preference", "missing_llm", None, cfg["weight"], "contract_types: missing -> LLM decides")

    if set(wanted) & offer_contracts:
        return CriterionDecision("contract_types", cfg["mode"], "pass", 1.0, cfg["weight"], f"contract_types matched ({sorted(offer_contracts)})")
    return CriterionDecision("contract_types", cfg["mode"], "fail", 0.0, cfg["weight"], f"contract_types: got {sorted(offer_contracts)}, want {wanted}")


def _eval_required_keywords(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    wanted = [k.strip() for k in (filters.get("required_keywords") or []) if isinstance(k, str) and k.strip()]
    if not wanted:
        return CriterionDecision("required_keywords", cfg["mode"], "skipped", None, cfg["weight"], "no required keywords")

    blob = _offer_searchable_blob(offer)
    if not blob:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("required_keywords", "mandatory", "missing_rejected", 0.0, cfg["weight"], "required_keywords: empty offer")
        return CriterionDecision("required_keywords", "preference", "missing_llm", None, cfg["weight"], "required_keywords: missing -> LLM decides")

    matched = [kw for kw in wanted if fold_text(kw) in blob]
    if len(matched) == len(wanted):
        return CriterionDecision("required_keywords", cfg["mode"], "pass", 1.0, cfg["weight"], f"required_keywords matched all ({', '.join(matched)})")
    missing = [kw for kw in wanted if kw not in matched]
    return CriterionDecision(
        "required_keywords", cfg["mode"], "fail", round(len(matched) / len(wanted), 3), cfg["weight"],
        f"required_keywords: missing {', '.join(missing)}",
    )


def _eval_excluded_keywords(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    banned = [k.strip() for k in (filters.get("excluded_keywords") or []) if isinstance(k, str) and k.strip()]
    if not banned:
        return CriterionDecision("excluded_keywords", cfg["mode"], "skipped", None, cfg["weight"], "no excluded keywords")

    blob = _offer_searchable_blob(offer)
    hits = [kw for kw in banned if re.search(rf"(?<![a-z0-9]){re.escape(fold_text(kw))}(?![a-z0-9])", blob)]
    if hits:
        return CriterionDecision("excluded_keywords", cfg["mode"], "fail", 0.0, cfg["weight"], f"excluded_keywords matched: {', '.join(hits)}")
    return CriterionDecision("excluded_keywords", cfg["mode"], "pass", 1.0, cfg["weight"], "no excluded keywords present")


def _eval_excluded_companies(offer: dict, profile: dict, cfg: dict) -> CriterionDecision:
    filters = profile.get("search_filters") if isinstance(profile.get("search_filters"), dict) else {}
    banned = [c.strip() for c in (filters.get("excluded_companies") or []) if isinstance(c, str) and c.strip()]
    if not banned:
        return CriterionDecision("excluded_companies", cfg["mode"], "skipped", None, cfg["weight"], "no excluded companies")

    company = (offer.get("firma") or "").strip()
    if not company:
        if cfg["mode"] == "mandatory":
            return CriterionDecision("excluded_companies", "mandatory", "missing_rejected", 0.0, cfg["weight"], "excluded_companies: missing firma")
        return CriterionDecision("excluded_companies", "preference", "missing_llm", None, cfg["weight"], "excluded_companies: missing firma -> LLM decides")

    company_folded = fold_text(company)
    hits = [c for c in banned if fold_text(c) in company_folded]
    if hits:
        return CriterionDecision("excluded_companies", cfg["mode"], "fail", 0.0, cfg["weight"], f"excluded_companies matched: {', '.join(hits)}")
    return CriterionDecision("excluded_companies", cfg["mode"], "pass", 1.0, cfg["weight"], f"company {company!r} allowed")


def _offer_searchable_blob(offer: dict) -> str:
    techs = offer.get("technologie") or []
    tech_str = " ".join(techs) if isinstance(techs, list) else str(techs)
    parts = [
        offer.get("stanowisko") or "",
        offer.get("firma") or "",
        tech_str,
        offer.get("wynagrodzenie") or "",
        offer.get("lokalizacja") or "",
        offer.get("tryb_pracy") or "",
        offer.get("opis") or "",
    ]
    return fold_text(" ".join(p for p in parts if isinstance(p, str) and p.strip()))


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


def evaluate_offer(offer: dict, profile: dict, criteria: dict | None = None) -> OfferEvaluation:
    """Evaluate a single offer against all configured criteria."""
    criteria = criteria if criteria is not None else normalize_criteria(profile)
    decisions = []
    rejection_reasons = []
    deferred_to_llm = []
    pref_points = 0.0
    pref_max = 0.0

    for name in ALL_CRITERIA:
        cfg = criteria[name]
        decision = EVALUATORS[name](offer, profile, cfg)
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
    criteria = normalize_criteria(profile)
    evaluations = [evaluate_offer(offer, profile, criteria) for offer in offers]
    kept_evals = [ev for ev in evaluations if ev.accepted]
    rejected_evals = [ev for ev in evaluations if not ev.accepted]

    counts: dict[str, int] = {}
    for ev in rejected_evals:
        for d in ev.decisions:
            if d.mode == "mandatory" and d.status in ("fail", "missing_rejected"):
                counts[d.criterion] = counts.get(d.criterion, 0) + 1

    # Stable sort: keep original order when scores tie (so default all-preference mode preserves order when desired)
    has_mandatory = any(cfg["mode"] == "mandatory" for cfg in criteria.values())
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
