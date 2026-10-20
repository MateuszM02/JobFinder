import pytest

from timing import Stopwatch, seconds


@pytest.mark.parametrize("value, quick, shown", [
    (0.456, True, "0.46 s"),
    (8.678, True, "8.68 s"),
    (0.004, True, "0.00 s"),
    (11.4, False, "11 s"),
    (65.2, False, "65 s"),
    (64.5, False, "64 s"),          # rounding to even, like Python's format
    (12.34, True, "12.34 s"),       # a quick task that took long still keeps its 2 decimals
])
def test_seconds_have_two_decimals_only_for_quick_tasks(value, quick, shown):
    assert seconds(value, quick) == shown


def test_stopwatch_counts_from_when_it_was_made(monkeypatch):
    now = iter([100.0, 103.257])
    monkeypatch.setattr("timing.time.perf_counter", lambda: next(now))
    assert str(Stopwatch(quick=True)) == "3.26 s"
