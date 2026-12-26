"""Persistent 60-day SQLite cache of strong-model evaluated job offers (pure stdlib).

Offers that reached the strong analysis model (`analyze_offers`) are keyed by normalized
(company, title) so identical listings scraped across different job boards share one identity
regardless of URL, with a normalized URL fallback when company or title is missing.

Each machine stores `evaluated_offers.db` outside git, choosing:
  1. Explicit `JOB_FINDER_OFFER_CACHE_DIR` env override or user-configured `offer_cache_dir`.
  2. `<backup321 localRoot>/common/projects/JobFinder/YourData/` when backup321's common folder exists.
  3. `<YourData>/` fallback on standalone machines without backup321.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from utils import norm_url as _norm_url
from utils import normalize_job_key_parts

CACHE_FILENAME = "evaluated_offers.db"
CACHE_TTL_DAYS = 60
GLOBAL_SCOPE_KEY = "all"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS evaluated_offers (
    scope_key TEXT NOT NULL,
    offer_key TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    evaluated_at REAL NOT NULL,
    PRIMARY KEY (scope_key, offer_key)
);
CREATE INDEX IF NOT EXISTS idx_evaluated_at ON evaluated_offers (evaluated_at);
"""


def _backup321_config_dir(home_path: Path, env: dict[str, str], plat: str) -> Path:
    if env.get("BACKUP321_HOME"):
        return Path(env["BACKUP321_HOME"]).expanduser()
    if plat == "darwin":
        return home_path / "Library" / "Application Support" / "backup321"
    if plat.startswith("win"):
        local_app = env.get("LOCALAPPDATA") or str(home_path / "AppData" / "Local")
        return Path(local_app) / "backup321"
    return home_path / ".config" / "backup321"


def _detect_backup321_common(home_path: Path, env: dict[str, str], plat: str) -> Path | None:
    if raw_common := (env.get("BACKUP321_COMMON_DIR") or "").strip():
        return Path(raw_common).expanduser().resolve()

    cfg_file = _backup321_config_dir(home_path, env, plat) / "config.json"
    local_root = home_path / "backup321"
    try:
        if cfg_file.is_file():
            raw_root = json.loads(cfg_file.read_text(encoding="utf-8")).get("localRoot")
            if isinstance(raw_root, str) and raw_root.strip():
                s = raw_root.strip()
                if s == "~":
                    local_root = home_path
                elif s.startswith(("~/", "~\\")):
                    local_root = home_path / s[2:]
                else:
                    local_root = Path(s)
    except (OSError, ValueError):
        pass

    common_dir = local_root / "common"
    try:
        if common_dir.is_dir():
            return common_dir.resolve()
    except OSError:
        pass
    return None


def _resolve_user_path(raw: str, *, base_dir: Path, home_path: Path) -> Path:
    cleaned = raw.strip()
    if cleaned == "~":
        return home_path
    if cleaned.startswith(("~/", "~\\")):
        return (home_path / cleaned[2:]).resolve()
    p = Path(cleaned)
    return p.resolve() if p.is_absolute() else (base_dir / p).resolve()


def resolve_cache_dir(
    configured_dir: str | None = None,
    *,
    home: Path | None = None,
    env: dict[str, str] | None = None,
    platform_name: str | None = None,
    your_data_dir: Path | None = None,
    data_root: Path | None = None,
) -> tuple[Path, str]:
    """Return `(cache_dir, source_label)` without creating files on disk."""
    eff_env = os.environ if env is None else env
    home_path = (home or Path.home()).resolve()
    plat = platform_name or sys.platform

    if your_data_dir is None or data_root is None:
        import config_store

        your_data_dir = your_data_dir or config_store.your_data_dir()
        data_root = data_root or config_store.data_root()
        if configured_dir is None:
            loaded_cfg = sys.modules.get("configuration")
            if loaded_cfg is not None:
                raw_setting = loaded_cfg.SETTINGS.get("offer_cache_dir")
                configured_dir = raw_setting if isinstance(raw_setting, str) else ""
            else:
                configured_dir = ""

    if override := (eff_env.get("JOB_FINDER_OFFER_CACHE_DIR") or "").strip():
        return _resolve_user_path(override, base_dir=data_root, home_path=home_path), "env"

    if configured_dir and configured_dir.strip():
        return _resolve_user_path(configured_dir, base_dir=data_root, home_path=home_path), "configured"

    if common := _detect_backup321_common(home_path, eff_env, plat):
        return (common / "projects" / "JobFinder" / "YourData").resolve(), "backup321"

    return your_data_dir.resolve(), "YourData"


def cache_db_path(configured_dir: str | None = None, **kwargs) -> Path:
    cache_dir, _ = resolve_cache_dir(configured_dir=configured_dir, **kwargs)
    return cache_dir / CACHE_FILENAME


def offer_cache_key(offer: dict) -> str:
    """Stable cross-board identity: normalized (company, title), falling back to canonical URL."""
    if not isinstance(offer, dict):
        return ""
    company, title = normalize_job_key_parts(str(offer.get("firma") or ""), str(offer.get("stanowisko") or ""))
    if company and title:
        raw = f"job:{company}\x1f{title}"
        return "job:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    url = _norm_url(str(offer.get("link") or offer.get("id") or ""))
    if url:
        return "url:" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
    return ""


_CORRUPT_MARKERS = ("not a database", "malformed", "corrupt", "file is encrypted", "disk image")
_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal", ".tmp")


def _is_corruption_error(exc: sqlite3.DatabaseError) -> bool:
    if isinstance(exc, sqlite3.OperationalError):
        msg = str(exc).lower()
        return any(m in msg for m in _CORRUPT_MARKERS)
    return True


def _quarantine_db(db_path: Path) -> None:
    stamp = int(time.time())
    if db_path.exists():
        db_path.replace(db_path.with_name(f"{db_path.name}.corrupt.{stamp}"))
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = db_path.with_name(f"{db_path.name}{suffix}")
        if sidecar.exists():
            try:
                sidecar.replace(db_path.with_name(f"{db_path.name}{suffix}.corrupt.{stamp}"))
            except OSError:
                pass


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(_SCHEMA_SQL)
        return conn
    except sqlite3.DatabaseError as exc:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        if not _is_corruption_error(exc):
            raise
        _quarantine_db(db_path)
        conn = sqlite3.connect(db_path, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(_SCHEMA_SQL)
        return conn


def _reconcile_conflicts(conn: sqlite3.Connection, db_path: Path) -> list[Path]:
    """Merge newer rows from backup321 *.conflict* copies. Returns files safe to delete after commit."""
    try:
        conflicts = sorted(db_path.parent.glob(f"{db_path.name}.conflict*"))
    except OSError:
        return []
    to_delete: list[Path] = []
    for conflict in conflicts:
        if any(conflict.name.endswith(s) for s in _SIDECAR_SUFFIXES):
            continue
        try:
            is_f = conflict.is_file()
        except OSError:
            continue
        if not is_f:
            continue
        other = None
        reconciled = False
        try:
            other = sqlite3.connect(f"{conflict.resolve().as_uri()}?mode=ro&immutable=1", uri=True, timeout=2.0)
            rows = other.execute(
                "SELECT scope_key, offer_key, company, title, url, evaluated_at FROM evaluated_offers"
            ).fetchall()
            for scope_key, offer_key, company, title, url, evaluated_at in rows:
                try:
                    ts_val = float(evaluated_at)
                except (TypeError, ValueError):
                    continue
                conn.execute(
                    """
                    INSERT INTO evaluated_offers (scope_key, offer_key, company, title, url, evaluated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(scope_key, offer_key) DO UPDATE SET
                        company = CASE WHEN excluded.evaluated_at > evaluated_offers.evaluated_at THEN excluded.company ELSE evaluated_offers.company END,
                        title = CASE WHEN excluded.evaluated_at > evaluated_offers.evaluated_at THEN excluded.title ELSE evaluated_offers.title END,
                        url = CASE WHEN excluded.evaluated_at > evaluated_offers.evaluated_at THEN excluded.url ELSE evaluated_offers.url END,
                        evaluated_at = MAX(evaluated_offers.evaluated_at, excluded.evaluated_at)
                    """,
                    (str(scope_key), str(offer_key), str(company or ""), str(title or ""), str(url or ""), ts_val),
                )
            reconciled = True
        except sqlite3.DatabaseError as exc:
            reconciled = _is_corruption_error(exc)  # drop only truly corrupt conflict artifacts
        except OSError:
            reconciled = False
        finally:
            if other is not None:
                try:
                    other.close()
                except sqlite3.Error:
                    pass
        if reconciled:
            to_delete.append(conflict)
    return to_delete


def _unlink_after_commit(paths: list[Path]) -> None:
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _prune_expired(conn: sqlite3.Connection, *, now: float, ttl_days: int) -> int:
    cutoff = now - max(1, int(ttl_days)) * 86400
    cur = conn.execute("DELETE FROM evaluated_offers WHERE evaluated_at <= ?", (cutoff,))
    return int(cur.rowcount or 0)


def filter_cached_offers(
    offers: list[dict],
    profile: dict | None = None,
    *,
    profile_name: str | None = None,
    cache_path: Path | None = None,
    now: float | None = None,
    ttl_days: int = CACHE_TTL_DAYS,
) -> tuple[list[dict], int, int, int]:
    """Prune expired (>60d) rows, then drop offers already evaluated in the last 60 days regardless of profile.

    Matches by cross-board `(company, title)` key or normalized URL.
    Returns `(kept_offers, skipped_count, expired_removed, active_count)`.
    """
    db_path = Path(cache_path) if cache_path is not None else cache_db_path()
    ts_now = float(time.time() if now is None else now)

    conn = _connect(db_path)
    try:
        to_delete = _reconcile_conflicts(conn, db_path)
        expired_removed = _prune_expired(conn, now=ts_now, ttl_days=ttl_days)
        conn.commit()
        _unlink_after_commit(to_delete)
        rows = conn.execute("SELECT offer_key, url FROM evaluated_offers").fetchall()
        cached_keys = {r[0] for r in rows if r[0]}
        cached_urls = {u for _, raw_u in rows if (u := _norm_url(str(raw_u or "")))}
    finally:
        conn.close()

    kept: list[dict] = []
    skipped = 0
    for offer in offers:
        key = offer_cache_key(offer)
        url = _norm_url(str(offer.get("link") or offer.get("id") or "")) if isinstance(offer, dict) else ""
        if (key and key in cached_keys) or (url and url in cached_urls):
            skipped += 1
        else:
            kept.append(offer)
    return kept, skipped, expired_removed, len(cached_keys)


_UPSERT_SQL = """
INSERT INTO evaluated_offers (scope_key, offer_key, company, title, url, evaluated_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(scope_key, offer_key) DO UPDATE SET
    company = CASE WHEN excluded.evaluated_at >= evaluated_offers.evaluated_at THEN excluded.company ELSE evaluated_offers.company END,
    title = CASE WHEN excluded.evaluated_at >= evaluated_offers.evaluated_at THEN excluded.title ELSE evaluated_offers.title END,
    url = CASE WHEN excluded.evaluated_at >= evaluated_offers.evaluated_at THEN excluded.url ELSE evaluated_offers.url END,
    evaluated_at = MAX(evaluated_offers.evaluated_at, excluded.evaluated_at)
"""


def _record_rows(db_path: Path, rows: list[tuple[str, str, str, str, str, float]], *, prune_now: float, ttl_days: int) -> None:
    conn = _connect(db_path)
    try:
        to_delete = _reconcile_conflicts(conn, db_path)
        _prune_expired(conn, now=prune_now, ttl_days=ttl_days)
        conn.executemany(_UPSERT_SQL, rows)
        conn.commit()
        _unlink_after_commit(to_delete)
    finally:
        conn.close()


def _offer_to_row(offer: dict, ts_val: float) -> tuple[str, str, str, str, str, float] | None:
    key = offer_cache_key(offer)
    if not key:
        return None
    return (
        GLOBAL_SCOPE_KEY,
        key,
        str(offer.get("firma") or ""),
        str(offer.get("stanowisko") or ""),
        str(offer.get("link") or offer.get("id") or ""),
        ts_val,
    )


def record_evaluated_offers(
    offers: list[dict],
    profile: dict | None = None,
    *,
    profile_name: str | None = None,
    cache_path: Path | None = None,
    now: float | None = None,
    ttl_days: int = CACHE_TTL_DAYS,
) -> int:
    """Persist strong-model evaluated offers globally (across all profiles) and prune entries older than `ttl_days`."""
    if not offers:
        return 0

    db_path = Path(cache_path) if cache_path is not None else cache_db_path()
    ts_now = float(time.time() if now is None else now)

    rows = [row for offer in offers if (row := _offer_to_row(offer, ts_now)) is not None]
    if not rows:
        return 0

    _record_rows(db_path, rows, prune_now=ts_now, ttl_days=ttl_days)
    return len(rows)


def cache_stats(
    configured_dir: str | None = None,
    *,
    now: float | None = None,
    ttl_days: int = CACHE_TTL_DAYS,
    cache_path: Path | None = None,
) -> dict:
    """Read-only summary of the offer cache DB for diagnostics (`job-finder doctor`)."""
    if cache_path is not None:
        db_path = Path(cache_path)
        source = "explicit"
    else:
        cache_dir, source = resolve_cache_dir(configured_dir=configured_dir)
        db_path = cache_dir / CACHE_FILENAME

    info = {
        "path": str(db_path),
        "source": source,
        "exists": False,
        "active": 0,
        "expired": 0,
        "error": "",
    }
    try:
        exists = db_path.is_file()
    except OSError as exc:
        info["error"] = str(exc)
        return info
    info["exists"] = exists
    if not exists:
        return info

    cutoff = float(time.time() if now is None else now) - max(1, int(ttl_days)) * 86400
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
        try:
            active = conn.execute(
                "SELECT COUNT(*) FROM evaluated_offers WHERE evaluated_at > ?", (cutoff,)
            ).fetchone()[0]
            expired = conn.execute(
                "SELECT COUNT(*) FROM evaluated_offers WHERE evaluated_at <= ?", (cutoff,)
            ).fetchone()[0]
            info["active"] = int(active)
            info["expired"] = int(expired)
        finally:
            conn.close()
    except (sqlite3.DatabaseError, OSError) as exc:
        info["error"] = str(exc)
    return info


_REPORT_STAMP_RE = re.compile(r"_(\d{8})_(\d{6})(?:_|\.)")
_MD_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_MODE_SUFFIX_RE = re.compile(
    r"(?:,\s*(?:100%\s*)?(?:remote|hybrid|office|zdalnie|hybrydowo|stacjonarnie|b2b|uop|freelance|mid|junior|senior)\b.*|\s*\((?:100%\s*remote|remote|b2b|hybrid)[^)]*\))$",
    re.IGNORECASE,
)


def _timestamp_from_path(path: Path) -> float:
    name = path.name
    if m := _REPORT_STAMP_RE.search(name):
        try:
            dt = datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y%m%d_%H%M%S").replace(tzinfo=UTC)
            return dt.timestamp()
        except ValueError:
            pass
    if m := _MD_DATE_RE.search(name):
        try:
            dt = datetime.strptime(m.group(1), "%Y-%m-%d").replace(hour=12, tzinfo=UTC)
            return dt.timestamp()
        except ValueError:
            pass
    try:
        return float(path.stat().st_mtime)
    except OSError:
        return float(time.time())


def parse_report_txt(text: str) -> list[dict]:
    """Parse JobFinder `.txt` offer reports (`[N]`, `- Firma:`, `- Stanowisko:`, `- Link:`) into offer dicts."""
    offers: list[dict] = []
    cur: dict[str, str] | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if re.fullmatch(r"\[\d+\]", line):
            if cur and (cur.get("firma") or cur.get("stanowisko") or cur.get("link")):
                offers.append(cur)
            cur = {"firma": "", "stanowisko": "", "link": ""}
            continue
        if cur is None:
            continue
        if line.startswith("- Firma:"):
            cur["firma"] = line.split(":", 1)[1].strip()
        elif line.startswith("- Stanowisko:"):
            cur["stanowisko"] = line.split(":", 1)[1].strip()
        elif line.startswith("- Link:"):
            cur["link"] = line.split(":", 1)[1].strip()
    if cur and (cur.get("firma") or cur.get("stanowisko") or cur.get("link")):
        offers.append(cur)
    return offers


def parse_applications_md(text: str) -> list[dict]:
    """Parse daily application markdown tables (`| # | Company | Position | ... | Offer URL |`)."""
    offers: list[dict] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not (line.startswith("|") and line.endswith("|")):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4 or not cells[0].isdigit():
            continue
        company = cells[1].strip()
        raw_pos = cells[2].strip()
        position = _MODE_SUFFIX_RE.sub("", raw_pos).strip() or raw_pos
        urls = [u.rstrip(").,;") for u in re.findall(r"https?://[^\s|<>\"']+", " ".join(cells[3:]))]
        if urls:
            for url in urls:
                offers.append({"firma": company, "stanowisko": position, "link": url})
        elif company and position:
            offers.append({"firma": company, "stanowisko": position, "link": ""})
    return offers


def seed_from_paths(
    paths: list[Path],
    *,
    cache_path: Path | None = None,
    ttl_days: int = CACHE_TTL_DAYS,
    now: float | None = None,
) -> dict[str, int]:
    """Seed `evaluated_offers.db` from existing `.txt` reports and `.md` application logs in one transaction."""
    by_file = 0
    rows: list[tuple[str, str, str, str, str, float]] = []
    for src in paths:
        p = Path(src)
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        parsed = parse_applications_md(text) if p.suffix.lower() == ".md" else parse_report_txt(text)
        if not parsed:
            continue
        ts = _timestamp_from_path(p)
        file_rows = [row for offer in parsed if (row := _offer_to_row(offer, ts)) is not None]
        if file_rows:
            rows.extend(file_rows)
            by_file += 1
    if rows:
        db_path = Path(cache_path) if cache_path is not None else cache_db_path()
        prune_now = float(time.time() if now is None else now)
        _record_rows(db_path, rows, prune_now=prune_now, ttl_days=ttl_days)
    return {"files_loaded": by_file, "offers_recorded": len(rows)}
