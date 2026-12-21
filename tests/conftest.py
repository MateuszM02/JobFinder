"""Every test runs on a copy of YourData.example/ in a temporary folder (JOB_FINDER_DATA_ROOT), so your own
YourData/ and FoundJobs/ are never read or changed, and no test calls Claude or a website."""
import copy
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import pytest

PROJECT = Path(__file__).resolve().parent.parent
SRC = PROJECT / "src"

DATA_ROOT = Path(tempfile.mkdtemp(prefix="job-finder-tests-"))
shutil.copytree(PROJECT / "YourData.example", DATA_ROOT / "YourData")
os.environ["JOB_FINDER_DATA_ROOT"] = str(DATA_ROOT)   # before configuration.py is imported anywhere
os.environ.setdefault("JOB_FINDER_STATE_DIR", str(DATA_ROOT / ".state"))
os.environ.setdefault("JOB_FINDER_CHECKPOINT_DIR", str(DATA_ROOT / ".checkpoints"))
os.environ.setdefault("JOB_FINDER_OFFER_CACHE_DIR", str(DATA_ROOT / ".offer_cache"))

import configuration  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_settings():
    """Settings and websites as in YourData.example/ again after each test (cli.main and the overrides change them)."""
    settings, websites = copy.deepcopy(configuration.SETTINGS), list(configuration.WEBSITES)
    yield
    configuration.SETTINGS.clear()
    configuration.SETTINGS.update(settings)
    configuration._set_constants()
    configuration.WEBSITES = websites


@pytest.fixture
def data_root(tmp_path):
    """An empty data folder for running JobFinder in a separate process (python src/cli.py ...)."""
    (tmp_path / "YourData").mkdir()
    return tmp_path


def run_cli(*args, data_root):
    """`job-finder ARGS` in its own process, with YourData/ and FoundJobs/ in data_root."""
    env = dict(os.environ, JOB_FINDER_DATA_ROOT=str(data_root), PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(SRC / "cli.py"), *args], capture_output=True, text=True,
                          encoding="utf-8", env=env, timeout=60)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(DATA_ROOT, ignore_errors=True)
