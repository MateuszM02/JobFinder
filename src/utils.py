"""Shared pure-stdlib helpers reused across JobFinder modules."""
from __future__ import annotations

import os
import re
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlsplit

_JOB_KEY_TOK_RE = re.compile(r"[\w+#]+")


def atomic_write_text(path: Path, text: str, *, prefix: str | None = None, suffix: str = ".tmp") -> Path:
    """Write UTF-8 text atomically via temp file + os.replace in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix or f".{path.name}_", suffix=suffix, dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def norm_url(url: str | None) -> str:
    """Canonical URL for equality checks across percent-encoding, case, and trailing slashes."""
    if not isinstance(url, str) or not url.strip():
        return ""
    parts = urlsplit(unquote(url.strip()))
    if not parts.netloc:
        return ""
    path = parts.path.rstrip("/")
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{path}" + (f"?{parts.query}" if parts.query else "")


def fold_text(text: object) -> str:
    """Lowercase and strip diacritics (including Polish ł -> l) for reliable matching."""
    if not isinstance(text, str):
        return ""
    s = text.replace("ł", "l").replace("Ł", "L")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.lower().strip()


def normalize_job_key_parts(company: str | None, title: str | None) -> tuple[str, str]:
    """Fold company & title while preserving + and # so C++, C#, and C jobs stay distinct."""
    c = " ".join(_JOB_KEY_TOK_RE.findall(fold_text(company or "")))
    t = " ".join(_JOB_KEY_TOK_RE.findall(fold_text(title or "")))
    return c, t
