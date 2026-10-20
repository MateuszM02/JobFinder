"""How long something took, always in seconds: tasks expected to take under 10 s get 2 decimals
(0.46 s, 8.68 s), longer ones none (11 s, 65 s)."""
import time


def seconds(value, quick=False):
    """quick: the task is expected to take under 10 s."""
    return f"{value:.2f} s" if quick else f"{value:.0f} s"


class Stopwatch:
    """Started when created; str() is the time since then, e.g. f"done in {watch}"."""

    def __init__(self, quick=False):
        self.quick = quick
        self.start = time.perf_counter()

    @property
    def elapsed(self):
        return time.perf_counter() - self.start

    def __str__(self):
        return seconds(self.elapsed, self.quick)
