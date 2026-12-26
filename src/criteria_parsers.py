"""Pattern tables, text folding, and salary/seniority/mode/city parsers for criteria_engine."""
from __future__ import annotations

import re

from utils import fold_text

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

WORK_MODES = ("remote", "hybrid", "office")

_SENIORITY_RE = {k: tuple(re.compile(p) for p in pats) for k, pats in SENIORITY_PATTERNS.items()}
_WORK_MODE_RE = {k: tuple(re.compile(p) for p in pats) for k, pats in WORK_MODE_PATTERNS.items()}
_CONTRACT_RE = {k: tuple(re.compile(p) for p in pats) for k, pats in CONTRACT_PATTERNS.items()}
_CURRENCY_RE = {cur: (None if cur == "$" else re.compile(rf"\b{re.escape(cur)}\b")) for cur in CURRENCY_TO_PLN}
_HOURLY_RE = re.compile(r"(/\s*(h|hr|hour|godz)\b|\b(pln|zl|eur|usd)\s*/\s*(h|godz)\b|\bgodz\w*|\bper\s+hour\b)")
_YEARLY_RE = re.compile(r"(/\s*(y|yr|year|rok|rocznie)\b|\bper\s+year\b|\bannual\w*)")
_K_RANGE_RE = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*(?:[-–—]|\bdo\b|\bto\b)\s*(\d+(?:[.,]\d+)?)\s*k\b")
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


def _has_list(value) -> bool:
    return isinstance(value, list) and any(isinstance(v, str) and v.strip() for v in value)


def _tech_list(raw_techs) -> list[str]:
    if isinstance(raw_techs, list):
        return [t.strip() for t in raw_techs if isinstance(t, str) and t.strip()]
    if isinstance(raw_techs, str) and raw_techs.strip():
        return [t.strip() for t in _TECH_SPLIT_RE.split(raw_techs) if t.strip()]
    return []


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


def profile_work_modes(value) -> list[str]:
    """The work modes a profile allows, in WORK_MODES order (list or legacy free text)."""
    if isinstance(value, list):
        picked = {v.strip().lower() for v in value if isinstance(v, str)}
    else:
        picked = {"office" if mode == "onsite" else mode for mode in extract_work_modes(value or "")}
    return [mode for mode in WORK_MODES if mode in picked]


def work_mode_problem(value) -> str | None:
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
    """Parse salary text into (min_pln_monthly, max_pln_monthly) or None."""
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

    values = []
    for m in _K_RANGE_RE.finditer(folded):
        values.append(float(m.group(1).replace(",", ".")) * 1000.0)
        values.append(float(m.group(2).replace(",", ".")) * 1000.0)
    cleaned = _K_RANGE_RE.sub(" ", folded)
    values.extend(float(m.group(1).replace(",", ".")) * 1000.0 for m in _K_TOKEN_RE.finditer(cleaned))
    cleaned = _K_TOKEN_RE.sub(" ", cleaned)
    for m in _NUM_TOKEN_RE.finditer(cleaned):
        whole = int(_NON_DIGIT_RE.sub("", m.group(1)))
        if hourly:
            if 15 <= whole <= 2000:
                values.append(float(whole))
        elif whole >= 500:
            values.append(float(whole))

    if not values:
        return None
    multiplier = rate * (168.0 if hourly else (1.0 / 12.0 if yearly else 1.0))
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
