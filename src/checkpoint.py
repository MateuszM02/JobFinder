"""Search checkpoint persistence when an LLM call fails mid-run.

Any LLMError during a pipeline search immediately halts further AI/scraping work and
atomically writes the current step, error reason, found/filtered/kept offers, and AI usage
to a temporary JSON file so nothing scraped so far is lost.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import threading

from llm import LLMError, TOTALS


class CheckpointAbort(LLMError):
    """Raised after an LLMError has halted the search and written a temporary checkpoint."""

    def __init__(self, message, checkpoint_path: Path):
        super().__init__(str(message))
        self.checkpoint_path = Path(checkpoint_path)


def checkpoint_dir() -> Path:
    """Temporary directory for saved search checkpoints (overridable via JOB_FINDER_CHECKPOINT_DIR)."""
    override = os.environ.get("JOB_FINDER_CHECKPOINT_DIR", "").strip()
    path = Path(override) if override else Path(tempfile.gettempdir())
    path.mkdir(parents=True, exist_ok=True)
    return path


class RunCheckpoint:
    """Thread-safe live snapshot of a JobFinder pipeline run."""

    def __init__(self, *, stamp: str, profile_name: str, websites: list[str], settings: dict):
        self._lock = threading.Lock()
        self.stamp = stamp
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.profile_name = profile_name
        self.websites = list(websites)
        self.settings = dict(settings)
        self.step = 0
        self.steps_total = 6
        self.step_text = ""
        self.listings_by_site: dict[str, list[str]] = {}
        self.found_offers: list[dict] = []
        self._found_seen: set[str] = set()
        self.filtered_offers: list[dict] = []
        self.preselected_offers: list[dict] = []
        self._preselected_seen: set[str] = set()
        self.described_offers: list[dict] = []

    def set_step(self, number: int, text: str) -> None:
        with self._lock:
            self.step = number
            self.step_text = text

    def record_listings(self, site: str, urls: list[str]) -> None:
        with self._lock:
            self.listings_by_site[site] = list(urls)

    def record_found_offers(self, offers: list[dict]) -> None:
        with self._lock:
            for offer in offers or []:
                if not isinstance(offer, dict):
                    continue
                key = str(offer.get("link") or offer.get("id") or "")
                if key and key in self._found_seen:
                    continue
                if key:
                    self._found_seen.add(key)
                self.found_offers.append(dict(offer))

    def set_filtered_offers(self, offers: list[dict]) -> None:
        with self._lock:
            self.filtered_offers = [dict(o) for o in (offers or []) if isinstance(o, dict)]

    def add_preselected_offers(self, offers: list[dict]) -> None:
        with self._lock:
            for offer in offers or []:
                if not isinstance(offer, dict):
                    continue
                key = str(offer.get("link") or offer.get("id") or "")
                if key and key in self._preselected_seen:
                    continue
                if key:
                    self._preselected_seen.add(key)
                self.preselected_offers.append(dict(offer))

    def set_preselected_offers(self, offers: list[dict]) -> None:
        with self._lock:
            self.preselected_offers = [dict(o) for o in (offers or []) if isinstance(o, dict)]
            self._preselected_seen = {
                str(o.get("link") or o.get("id") or "")
                for o in self.preselected_offers
                if o.get("link") or o.get("id")
            }

    def set_described_offers(self, offers: list[dict]) -> None:
        """Keep a live view of offers being enriched with full descriptions (`opis`)."""
        with self._lock:
            self.described_offers = list(offers or [])

    def summary_text(self) -> str:
        with self._lock:
            parts = [f"step {self.step}/{self.steps_total}"]
            if self.found_offers:
                parts.append(f"{len(self.found_offers)} found offers")
            if self.filtered_offers:
                parts.append(f"{len(self.filtered_offers)} post-filter")
            if self.preselected_offers:
                parts.append(f"{len(self.preselected_offers)} preselected")
            described_count = sum(1 for o in self.described_offers if isinstance(o, dict) and o.get("opis"))
            if described_count:
                parts.append(f"{described_count} described")
            return ", ".join(parts)

    def save(self, error: Exception) -> Path:
        """Write current progress atomically to a temporary JSON checkpoint file."""
        with self._lock:
            described_snapshot = [dict(o) for o in self.described_offers if isinstance(o, dict)]
            payload = {
                "version": 1,
                "status": "stopped_on_llm_error",
                "saved_at": datetime.now(timezone.utc).isoformat(),
                "started_at": self.started_at,
                "stamp": self.stamp,
                "step": self.step,
                "steps_total": self.steps_total,
                "step_text": self.step_text,
                "error": str(error),
                "profile_name": self.profile_name,
                "websites": list(self.websites),
                "settings": dict(self.settings),
                "listings_by_site": {k: list(v) for k, v in self.listings_by_site.items()},
                "counts": {
                    "found_offers": len(self.found_offers),
                    "filtered_offers": len(self.filtered_offers),
                    "preselected_offers": len(self.preselected_offers),
                    "described_offers": sum(1 for o in described_snapshot if o.get("opis")),
                },
                "found_offers": list(self.found_offers),
                "filtered_offers": list(self.filtered_offers),
                "preselected_offers": list(self.preselected_offers),
                "described_offers": described_snapshot,
                "ai_usage": {model: dict(counts) for model, counts in TOTALS.items()},
            }

        target_dir = checkpoint_dir()
        fd, tmp_name = tempfile.mkstemp(
            prefix=f"jobfinder_checkpoint_{self.stamp}_",
            suffix=".json",
            dir=target_dir,
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
                f.write("\n")
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return Path(tmp_name)


_ACTIVE_LOCK = threading.Lock()
_ACTIVE_CHECKPOINT: RunCheckpoint | None = None


def active_checkpoint() -> RunCheckpoint | None:
    with _ACTIVE_LOCK:
        return _ACTIVE_CHECKPOINT


@contextmanager
def use_checkpoint(checkpoint: RunCheckpoint):
    global _ACTIVE_CHECKPOINT
    with _ACTIVE_LOCK:
        prev = _ACTIVE_CHECKPOINT
        _ACTIVE_CHECKPOINT = checkpoint
    try:
        yield checkpoint
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE_CHECKPOINT = prev
