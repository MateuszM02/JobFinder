"""Tests proving JobFinder's uninstaller removes dependencies while never deleting created files."""
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest

SRC_UNINSTALL = Path(__file__).resolve().parent.parent / "uninstall.sh"


def _exe(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.mark.skipif(sys.platform == "win32", reason="uninstall.sh is for macOS/Linux")
def test_uninstaller_removes_dependencies_and_never_deletes_created_files(tmp_path):
    project = tmp_path / "JobFinder"
    project.mkdir()
    shutil.copy2(SRC_UNINSTALL, project / "uninstall.sh")
    (project / "src").mkdir()
    (project / "src" / "__pycache__").mkdir()
    (project / ".venv").mkdir()

    # Created user files that MUST NOT be deleted
    found_jobs = project / "FoundJobs"
    found_jobs.mkdir()
    report = found_jobs / "best_offers_20261220.txt"
    report.write_text("Top offers\n", encoding="utf-8")

    your_data = project / "YourData"
    your_data.mkdir()
    profile = your_data / "user_profile.toml"
    profile.write_text('stanowisko = "Python Dev"\n', encoding="utf-8")

    # Fake bundled IntelligentWebScraper dependency & uninstaller
    dep_dir = project / "dependencies" / "IntelligentWebScrapper"
    dep_dir.mkdir(parents=True)
    log = tmp_path / "calls.log"
    _exe(
        dep_dir / "uninstall.sh",
        f'echo "iws-uninstall auto=${{INTELLIGENT_WEB_SCRAPER_AUTO_UNINSTALL:-0}}" >> "{log}"\n',
    )

    # Isolated HOME and fake uv
    fake_home = tmp_path / "home"
    bin_dir = fake_home / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    (fake_home / ".zshrc").write_text(
        "# >>> job-finder completion >>>\nfpath=(test $fpath)\n# <<< job-finder completion <<<\nkeep_me=1\n",
        encoding="utf-8",
    )
    _exe(bin_dir / "uv", f'echo "uv $*" >> "{log}"\n')
    _exe(bin_dir / "job-finder", "#!/bin/sh\n")
    _exe(bin_dir / "jobFinder", "#!/bin/sh\n")

    path_bins = f"{bin_dir}:/bin:/usr/bin"
    env = {
        "PATH": path_bins,
        "HOME": str(fake_home),
        "JOB_FINDER_AUTO_UNINSTALL": "1",
    }
    proc = subprocess.run(["/bin/sh", str(project / "uninstall.sh")], env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr

    calls = log.read_text(encoding="utf-8").splitlines()
    assert "uv tool uninstall job-finder" in calls
    assert "iws-uninstall auto=1" in calls

    # Dependencies & environment removed
    assert not dep_dir.exists()
    assert not (project / ".venv").exists()
    assert not (project / "src" / "__pycache__").exists()
    assert not (bin_dir / "job-finder").exists()
    assert not (bin_dir / "jobFinder").exists()
    zshrc_after = (fake_home / ".zshrc").read_text(encoding="utf-8")
    assert "job-finder completion" not in zshrc_after and "keep_me=1" in zshrc_after

    # Created files MUST remain intact
    assert report.is_file() and report.read_text(encoding="utf-8") == "Top offers\n"
    assert profile.is_file() and 'stanowisko = "Python Dev"' in profile.read_text(encoding="utf-8")
    assert "Kept your job findings" in proc.stdout
