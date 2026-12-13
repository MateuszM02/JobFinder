"""Unit and git-integration tests for JobFinder's `update` command and version helpers."""
import os
from pathlib import Path
import subprocess

import pytest

import updater


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return res.stdout.strip()


def _init_bare_and_clone(tmp_path: Path, name: str = "JobFinder", version: str = "0.2.0"):
    remote = tmp_path / f"{name}-remote.git"
    subprocess.run(["git", "init", "--bare", "--initial-branch=main", str(remote)], check=True, capture_output=True)

    work = tmp_path / f"{name}-seed"
    subprocess.run(["git", "clone", str(remote), str(work)], check=True, capture_output=True)
    _git(work, "config", "user.name", "Test")
    _git(work, "config", "user.email", "test@example.com")
    (work / ".gitignore").write_text("dependencies/\n", encoding="utf-8")
    (work / "pyproject.toml").write_text(f'[project]\nname = "job-finder"\nversion = "{version}"\n', encoding="utf-8")
    (work / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "initial")
    _git(work, "push", "-u", "origin", "main")

    local = tmp_path / name
    subprocess.run(["git", "clone", str(remote), str(local)], check=True, capture_output=True)
    _git(local, "config", "user.name", "Test")
    _git(local, "config", "user.email", "test@example.com")
    return remote, work, local


def _make_test_installer(tmp_path: Path, marker: Path) -> Path:
    script = tmp_path / "fake_installer.py"
    script.write_text(
        f"import sys\nfrom pathlib import Path\n"
        f"Path({str(marker)!r}).write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    return script


def test_windows_installer_runs_in_a_new_window_after_job_finder_exits(tmp_path, monkeypatch, capsys):
    """Run in-process, install.ps1 deleted the environment job-finder was running from and left it broken."""
    (tmp_path / "install.ps1").write_text("", encoding="utf-8")
    started = []
    monkeypatch.delenv("JOB_FINDER_TEST_INSTALLER", raising=False)
    monkeypatch.setattr(updater.sys, "platform", "win32")
    monkeypatch.setattr(updater.subprocess, "run", lambda *a, **k: pytest.fail("installer run while job-finder runs"))
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    assert updater._run_installer(tmp_path)
    (cmd, kw), = started
    assert f"Wait-Process -Id {os.getpid()}" in cmd[-1] and str(tmp_path / "install.ps1") in cmd[-1]
    assert kw["creationflags"] == getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10)
    assert "as soon as job-finder exits" in capsys.readouterr().out


def test_version_info_reads_git_head_and_pyproject(tmp_path):
    _, _, local = _init_bare_and_clone(tmp_path, version="0.3.1")
    info = updater.get_app_version_info(local)
    sha = _git(local, "rev-parse", "--short", "HEAD")
    assert info["version"] == "0.3.1"
    assert info["branch"] == "main"
    assert info["commit"] == sha[:7]
    assert info["display"] == f"job-finder v0.3.1 ({sha[:7]}, main)"


def test_update_already_up_to_date(tmp_path, capsys):
    _, _, local = _init_bare_and_clone(tmp_path)
    assert updater.run_update(local) == 0
    out = capsys.readouterr().out
    assert "No need to update — already on newest version" in out


def test_update_dry_run_and_apply_with_installer(tmp_path, monkeypatch, capsys):
    _, work, local = _init_bare_and_clone(tmp_path, version="0.2.0")
    marker = tmp_path / "installed.txt"
    installer = _make_test_installer(tmp_path, marker)
    monkeypatch.setenv("JOB_FINDER_TEST_INSTALLER", str(installer))

    (work / "CHANGELOG.md").write_text("# Changelog\n\n## 0.2.1\n- Added update command\n", encoding="utf-8")
    (work / "pyproject.toml").write_text('[project]\nname = "job-finder"\nversion = "0.2.1"\n', encoding="utf-8")
    (work / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "feat: add update command")
    _git(work, "push", "origin", "main")

    # Dry-run shows incoming commit and does not pull or run installer.
    assert updater.run_update(local, dry_run=True) == 0
    dry_out = capsys.readouterr().out
    assert "dry-run: 1 update(s) available" in dry_out
    assert "feat: add update command" in dry_out
    assert (local / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"
    assert not marker.exists()

    # Real update pulls and runs installer.
    assert updater.run_update(local) == 0
    real_out = capsys.readouterr().out
    assert "updated repository from v0.2.0" in real_out
    assert "to v0.2.1" in real_out
    assert "What's new:" in real_out
    assert "Added update command" in real_out
    assert (local / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"
    assert marker.read_text(encoding="utf-8") == str(local)


def test_update_refuses_dirty_tree_without_force_and_resets_with_force(tmp_path, monkeypatch, capsys):
    _, work, local = _init_bare_and_clone(tmp_path)
    marker = tmp_path / "installed.txt"
    monkeypatch.setenv("JOB_FINDER_TEST_INSTALLER", str(_make_test_installer(tmp_path, marker)))

    (work / "app.py").write_text("VALUE = 9\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "remote update")
    _git(work, "push", "origin", "main")

    (local / "app.py").write_text("VALUE = 999\n", encoding="utf-8")
    assert updater.run_update(local) == 1
    assert "local uncommitted changes found" in capsys.readouterr().err
    assert not marker.exists()

    assert updater.run_update(local, force=True) == 0
    assert (local / "app.py").read_text(encoding="utf-8") == "VALUE = 9\n"
    assert str(local) in marker.read_text(encoding="utf-8")


def test_update_diverged_branch_requires_force(tmp_path, monkeypatch, capsys):
    _, work, local = _init_bare_and_clone(tmp_path)
    marker = tmp_path / "installed.txt"
    monkeypatch.setenv("JOB_FINDER_TEST_INSTALLER", str(_make_test_installer(tmp_path, marker)))

    (work / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "remote commit")
    _git(work, "push", "origin", "main")

    (local / "local_only.txt").write_text("local\n", encoding="utf-8")
    _git(local, "add", ".")
    _git(local, "commit", "-m", "local commit")

    assert updater.run_update(local) == 1
    assert "local branch diverged" in capsys.readouterr().err

    assert updater.run_update(local, force=True) == 0
    assert not (local / "local_only.txt").exists()
    assert (local / "app.py").read_text(encoding="utf-8") == "VALUE = 2\n"


def test_update_detects_scraper_dependency_updates(tmp_path, monkeypatch, capsys):
    _, _, local = _init_bare_and_clone(tmp_path)
    _, scraper_work, scraper_local = _init_bare_and_clone(tmp_path, name="IntelligentWebScrapper", version="0.25.0")
    deps = local / "dependencies"
    deps.mkdir()
    scraper_local.rename(deps / "IntelligentWebScrapper")

    marker = tmp_path / "installed.txt"
    monkeypatch.setenv("JOB_FINDER_TEST_INSTALLER", str(_make_test_installer(tmp_path, marker)))

    (scraper_work / "app.py").write_text("VALUE = 42\n", encoding="utf-8")
    _git(scraper_work, "add", ".")
    _git(scraper_work, "commit", "-m", "chore: bump scraper")
    _git(scraper_work, "push", "origin", "main")

    assert updater.run_update(local, dry_run=True) == 0
    out = capsys.readouterr().out
    assert "IntelligentWebScraper has 1 update(s)" in out
    assert "chore: bump scraper" in out
    assert not marker.exists()

    assert updater.run_update(local) == 0
    assert marker.exists()
