"""Self-updater, version inspection, mismatch warnings, and release notes for JobFinder.

Mirrors backup321's version/update lifecycle using only the Python standard library:
- Reads version from pyproject.toml + commit/branch from .git/HEAD
- Tracks installed version metadata in OS app-data dir (`installed.json`) and warns on mismatches
- Updates JobFinder (and dependencies/IntelligentWebScrapper) via git with --dry-run / --force
- Displays dynamic release notes from CHANGELOG.md (or git log) after updating
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent


def state_dir() -> Path:
    """App-state directory for installed.json (overridable via JOB_FINDER_STATE_DIR)."""
    override = os.environ.get("JOB_FINDER_STATE_DIR", "").strip()
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "job-finder"
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "job-finder"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "job-finder"


def installed_meta_path() -> Path:
    return state_dir() / "installed.json"


def read_pyproject_version(repo_root: Path = PROJECT_DIR) -> str:
    """Return the version string from pyproject.toml, falling back to package metadata."""
    pyproject = repo_root / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            ver = str((data.get("project") or {}).get("version") or "").strip()
            if ver:
                return ver
        except (OSError, tomllib.TOMLDecodeError):
            pass
    try:
        return pkg_version("job-finder")
    except PackageNotFoundError:
        return "0.0.0"


def read_git_head_info(repo_root: Path = PROJECT_DIR) -> tuple[str, str]:
    """Read short commit SHA and branch name from .git/HEAD without spawning git."""
    git_dir = repo_root / ".git"
    head_file = git_dir / "HEAD"
    if not head_file.is_file():
        return "", ""
    try:
        head = head_file.read_text(encoding="utf-8").strip()
    except OSError:
        return "", ""
    if not head:
        return "", ""
    if head.startswith("ref:"):
        ref = head.split(":", 1)[1].strip()
        branch = ref.removeprefix("refs/heads/") if ref.startswith("refs/heads/") else ref
        sha = ""
        ref_file = git_dir / Path(ref)
        if ref_file.is_file():
            try:
                sha = ref_file.read_text(encoding="utf-8").strip()
            except OSError:
                sha = ""
        else:
            packed = git_dir / "packed-refs"
            if packed.is_file():
                pattern = re.compile(rf"^([0-9a-f]{{7,40}})\s+{re.escape(ref)}$")
                try:
                    for line in packed.read_text(encoding="utf-8").splitlines():
                        match = pattern.match(line.strip())
                        if match:
                            sha = match.group(1)
                            break
                except OSError:
                    pass
        return (sha[:7] if len(sha) >= 7 else sha), branch
    return (head[:7] if len(head) >= 7 else head), "detached"


def get_app_version_info(repo_root: Path = PROJECT_DIR) -> dict[str, str]:
    """Return version, git commit/branch, projectPath, and a backup321-style display banner."""
    ver = read_pyproject_version(repo_root)
    commit, branch = read_git_head_info(repo_root)
    meta = [part for part in (commit, branch) if part]
    display = f"job-finder v{ver}" + (f" ({', '.join(meta)})" if meta else "")
    return {
        "version": ver,
        "commit": commit,
        "branch": branch,
        "projectPath": str(repo_root.resolve()),
        "display": display,
    }


def load_installed_version_info() -> dict | None:
    """Read recorded installer metadata from installed.json, or None if missing/invalid."""
    meta_file = installed_meta_path()
    if not meta_file.is_file():
        return None
    try:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def write_installed_version_info(repo_root: Path = PROJECT_DIR) -> dict[str, str]:
    """Atomically persist installed.json matching the given repo_root."""
    info = get_app_version_info(repo_root)
    payload = {
        "version": info["version"],
        "commit": info["commit"],
        "branch": info["branch"],
        "projectPath": info["projectPath"],
        "installedAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    target = installed_meta_path()
    from utils import atomic_write_text

    atomic_write_text(target, json.dumps(payload, indent=2) + "\n", prefix=".installed_")
    return payload


def compare_semver(a: str, b: str) -> int:
    """Compare dotted semver strings (`'0.2.0'`, `'0.10.0'` -> -1, 0, or 1)."""
    def _parts(text: str) -> list[int]:
        nums = []
        for chunk in text.strip().lstrip("v").split("."):
            m = re.match(r"(\d+)", chunk)
            nums.append(int(m.group(1)) if m else 0)
        return nums

    pa, pb = _parts(a), _parts(b)
    length = max(len(pa), len(pb))
    for i in range(length):
        xa = pa[i] if i < len(pa) else 0
        xb = pb[i] if i < len(pb) else 0
        if xa < xb:
            return -1
        if xa > xb:
            return 1
    return 0


def check_version_mismatch(current: dict | None, installed: dict | None) -> str | None:
    """Return a clear warning message if running copy differs from installed.json, else None."""
    if not current or not installed:
        return None
    cur_ver = str(current.get("version") or "")
    inst_ver = str(installed.get("version") or "")
    cur_sha = str(current.get("commit") or "")
    inst_sha = str(installed.get("commit") or "")
    cur_path = str(current.get("projectPath") or "")
    inst_path = str(installed.get("projectPath") or "")
    if cur_path:
        try:
            cur_path = str(Path(cur_path).resolve())
        except OSError:
            pass
    if inst_path:
        try:
            inst_path = str(Path(inst_path).resolve())
        except OSError:
            pass

    cur_tag = f"v{cur_ver}" + (f" ({cur_sha})" if cur_sha else "")
    inst_tag = f"v{inst_ver}" + (f" ({inst_sha})" if inst_sha else "")

    if inst_path and cur_path and inst_path != cur_path:
        return f"Running JobFinder {cur_tag} from '{cur_path}', which differs from installed {inst_tag} at '{inst_path}'."
    if inst_ver and cur_ver:
        cmp = compare_semver(cur_ver, inst_ver)
        if cmp < 0:
            return f"Running OLDER JobFinder {cur_tag} (installed is {inst_tag}). Pull/switch to the newest version."
        if cmp > 0:
            return (
                f"Running JobFinder {cur_tag}, newer than last installed {inst_tag}. "
                "Run `job-finder update --force` (or install.sh / install.ps1) to refresh completions and helpers."
            )
    if inst_sha and cur_sha and inst_sha != cur_sha:
        return (
            f"Running JobFinder {cur_tag}, which differs from last installed {inst_tag}. "
            "Run `job-finder update --force` (or install.sh / install.ps1) to refresh helpers."
        )
    return None


def warn_if_version_mismatch(repo_root: Path = PROJECT_DIR) -> None:
    """Print a concise warning to stderr if installed copy metadata mismatches the running code."""
    msg = check_version_mismatch(get_app_version_info(repo_root), load_installed_version_info())
    if msg:
        print(f"[WARNING] {msg}", file=sys.stderr)


def parse_release_notes(changelog_path: Path, from_version: str, to_version: str) -> list[str]:
    """Extract bullet items from CHANGELOG.md for fresh installs or (from_version, to_version] upgrades."""
    if not changelog_path.is_file():
        return []
    sections: list[tuple[str, list[str]]] = []
    cur_ver = None
    cur_items: list[str] = []
    for line in changelog_path.read_text(encoding="utf-8", errors="replace").splitlines():
        hdr = re.match(r"^##\s+v?(\d+\.\d+\.\d+)\b", line)
        if hdr:
            if cur_ver is not None:
                sections.append((cur_ver, cur_items))
            cur_ver = hdr.group(1)
            cur_items = []
        elif cur_ver is not None:
            item = re.match(r"^\s*[-*]\s+(.+)$", line)
            if item:
                cur_items.append(item.group(1).strip())
    if cur_ver is not None:
        sections.append((cur_ver, cur_items))

    is_fresh = not from_version.strip() or compare_semver(from_version, to_version) == 0
    notes: list[str] = []
    for sec_ver, items in sections:
        include = (
            compare_semver(sec_ver, to_version) == 0
            if is_fresh
            else compare_semver(sec_ver, from_version) > 0 and compare_semver(sec_ver, to_version) <= 0
        )
        if include:
            notes.extend(items)
    return notes


def show_version(repo_root: Path = PROJECT_DIR) -> int:
    """Print backup321-style detailed version, project path, installed check, and CLI locations."""
    cur = get_app_version_info(repo_root)
    inst = load_installed_version_info()
    print(cur["display"])
    print(f"  Project:   {cur['projectPath']}")
    if inst:
        inst_meta = [p for p in (inst.get("commit"), inst.get("branch")) if p]
        inst_tag = f"v{inst.get('version', '0.0.0')}" + (f" ({', '.join(inst_meta)})" if inst_meta else "")
        mismatch = check_version_mismatch(cur, inst)
        if mismatch:
            print(f"  Installed: {inst_tag}  [MISMATCH]")
            print(f"[WARNING] {mismatch}", file=sys.stderr)
        else:
            print(f"  Installed: {inst_tag}  [up to date]")
    else:
        print("  Installed: not recorded yet (run install.sh / install.ps1 or `job-finder update --force`)")

    for name in ("job-finder", "jobFinder"):
        found = shutil.which(name)
        if found:
            resolved = ""
            try:
                p = Path(found)
                if p.is_symlink():
                    resolved = f" -> {p.resolve()}"
            except OSError:
                pass
            print(f"  CLI link:  {found}{resolved}")
    return 0


def _git(git_exe: str, repo_root: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [git_exe, "-C", str(repo_root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess([git_exe, *args], 124, "", f"git {args[0] if args else ''} timed out after {timeout}s")


def _git_output(res: subprocess.CompletedProcess[str]) -> str:
    return (res.stdout or res.stderr or "").strip()


def _resolve_upstream(git_exe: str, repo_root: Path, fallback_branch: str) -> tuple[str, str]:
    up = _git(git_exe, repo_root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if up.returncode == 0:
        ref = up.stdout.strip()
        if "/" in ref:
            remote, branch = ref.split("/", 1)
            if remote and branch:
                return remote, branch
    if fallback_branch and fallback_branch != "detached":
        return "origin", fallback_branch
    return "origin", "main"


def _rev_counts(git_exe: str, repo_root: Path) -> tuple[int, int]:
    res = _git(git_exe, repo_root, "rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD")
    if res.returncode == 0:
        parts = res.stdout.strip().split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            return int(parts[0]), int(parts[1])
    return 0, 0


def _commit_log(git_exe: str, repo_root: Path, rev_range: str) -> str:
    res = _git(git_exe, repo_root, "log", "--format=  - %s (%h)", rev_range)
    return res.stdout.rstrip() if res.returncode == 0 else ""


def _check_scraper_updates(git_exe: str, repo_root: Path) -> tuple[int, str, str]:
    """Check dependencies/IntelligentWebScrapper for upstream commits if present."""
    scraper_dir = repo_root / "dependencies" / "IntelligentWebScrapper"
    if not (scraper_dir / ".git").exists():
        return 0, "", ""
    _, branch = read_git_head_info(scraper_dir)
    remote, branch = _resolve_upstream(git_exe, scraper_dir, branch)
    fetch = _git(git_exe, scraper_dir, "fetch", "--quiet", remote, branch)
    if fetch.returncode != 0:
        return 0, "", f"could not check IntelligentWebScraper updates from {remote}/{branch}"
    _, behind = _rev_counts(git_exe, scraper_dir)
    commits = _commit_log(git_exe, scraper_dir, "HEAD..FETCH_HEAD") if behind > 0 else ""
    return behind, commits, ""


def _print_release_notes(git_exe: str, repo_root: Path, prev_ver: str, prev_sha: str, new_info: dict[str, str]) -> None:
    new_ver = new_info["version"]
    notes = parse_release_notes(repo_root / "CHANGELOG.md", prev_ver, new_ver)
    lines = [f"  - {item}" for item in notes]
    if compare_semver(prev_ver, new_ver) == 0 and prev_sha and new_info["commit"] and prev_sha != new_info["commit"]:
        git_notes = _commit_log(git_exe, repo_root, f"{prev_sha}..HEAD")
        if git_notes:
            lines = git_notes.splitlines()
    if lines:
        print("What's new:")
        print("\n".join(lines))


def _run_installer(
    repo_root: Path,
    force: bool = False,
    *,
    installer_runner: Callable[[Path, bool], bool] | None = None,
) -> bool | str:
    """Re-run install.sh / install.ps1 (returns 'deferred' on Windows when launched in a new window)."""
    if installer_runner is not None:
        return bool(installer_runner(repo_root, force))
    if sys.platform.startswith("win"):
        ps1 = repo_root / "install.ps1"
        if not ps1.is_file():
            print(f"job-finder: error: installer not found at {ps1}", file=sys.stderr)
            return False
        # The installer replaces job-finder's own Python environment, which Windows can't do while this process
        # runs from it (the files are locked and the command is left broken): run it in a new window after exit.
        escaped_ps1 = str(ps1).replace("'", "''")
        script = (f"Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue; Start-Sleep 1; "
                  f"try {{ & '{escaped_ps1}' }} finally {{ Read-Host 'Press Enter to close' }}")
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                         cwd=str(repo_root), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10))
        print("update: the installer opens in a new window as soon as job-finder exits.")
        return "deferred"
    sh_path = repo_root / "install.sh"
    if not sh_path.is_file():
        print(f"job-finder: error: installer not found at {sh_path}", file=sys.stderr)
        return False
    try:
        res = subprocess.run(["/bin/sh", str(sh_path)], cwd=str(repo_root), timeout=300, check=False)
    except subprocess.TimeoutExpired:
        print("job-finder: error: installer timed out after 300s", file=sys.stderr)
        return False
    return res.returncode == 0


def _apply_installer_and_record(
    repo_root: Path,
    *,
    force: bool = False,
    fail_msg: str = "running the installer failed.",
    installer_runner: Callable[[Path, bool], bool] | None = None,
) -> int:
    outcome = _run_installer(repo_root, force=force, installer_runner=installer_runner)
    if not outcome:
        print(f"job-finder: error: {fail_msg}", file=sys.stderr)
        return 1
    if outcome != "deferred":
        write_installed_version_info(repo_root)
    return 0


def _prepare_update_repo(repo_root: Path, force: bool) -> tuple[str | None, bool]:
    git_exe = shutil.which("git")
    if not git_exe:
        print("job-finder: error: git not found. Install git and try again.", file=sys.stderr)
        return None, False
    if not (repo_root / ".git").exists():
        print(f"job-finder: error: {repo_root} is not a git clone; download the latest release or clone from GitHub.", file=sys.stderr)
        return None, False
    status = _git(git_exe, repo_root, "status", "--porcelain")
    if status.returncode != 0:
        print(f"job-finder: error: git status failed: {_git_output(status)}", file=sys.stderr)
        return None, False
    dirty = bool(status.stdout.strip())
    if dirty and not force:
        print(f"job-finder: error: local uncommitted changes found in {repo_root}. Commit or stash them first, or pass --force to overwrite.", file=sys.stderr)
        return None, False
    return git_exe, dirty


def _handle_up_to_date(
    git_exe: str,
    repo_root: Path,
    *,
    cur: dict[str, str],
    inst: dict | None,
    remote: str,
    branch: str,
    short_head: str,
    short_remote: str,
    ahead: int,
    dirty: bool,
    scraper_behind: int,
    scraper_commits: str,
    dry_run: bool,
    force: bool,
    installer_runner: Callable[[Path, bool], bool] | None,
) -> int:
    if ahead > 0 and not force:
        print(f"No need to update — already on newest version (v{cur['version']}, commit {short_head}; {ahead} unpushed local commit(s)).")
        if scraper_behind > 0:
            print(f"[INFO] IntelligentWebScraper has {scraper_behind} upstream update(s); re-run install.sh / install.ps1 to pull it.")
        return 0
    if force and (ahead > 0 or dirty):
        if dry_run:
            print(f"dry-run: would reset {repo_root} to {remote}/{branch} ({short_remote}) and run installer")
            return 0
        print(f"update: resetting to {remote}/{branch} ({short_remote}) (--force)...")
        reset = _git(git_exe, repo_root, "reset", "--hard", "FETCH_HEAD")
        if reset.returncode != 0:
            print(f"job-finder: error: git reset failed: {_git_output(reset)}", file=sys.stderr)
            return 1
        return _apply_installer_and_record(repo_root, force=True, fail_msg="update pulled, but re-running the installer failed.", installer_runner=installer_runner)
    if scraper_behind > 0:
        if dry_run:
            print(f"dry-run: JobFinder is already on newest version (v{cur['version']}, commit {short_head}), but IntelligentWebScraper has {scraper_behind} update(s):")
            if scraper_commits:
                print(scraper_commits)
            print("dry-run: would run platform installer to update IntelligentWebScraper (no files changed)")
            return 0
        print(f"update: JobFinder is up to date (v{cur['version']}, commit {short_head}); updating IntelligentWebScraper ({scraper_behind} commit(s))...")
        return _apply_installer_and_record(repo_root, force=force, installer_runner=installer_runner)
    needs_helper_refresh = bool(inst and check_version_mismatch(cur, inst))
    if force or needs_helper_refresh:
        reason = "refreshing helpers" if not needs_helper_refresh else "refreshing out-of-sync helpers"
        if dry_run:
            print(f"dry-run: already at newest commit v{cur['version']} ({short_head}); would {reason}")
            return 0
        print(f"update: already at newest commit v{cur['version']} ({short_head}); {reason}...")
        return _apply_installer_and_record(repo_root, force=force, fail_msg="refreshing the installer failed.", installer_runner=installer_runner)
    print(f"No need to update — already on newest version (v{cur['version']}, commit {short_head}).")
    return 0


def _apply_remote_update(
    git_exe: str,
    repo_root: Path,
    *,
    cur: dict[str, str],
    remote: str,
    branch: str,
    short_head: str,
    short_remote: str,
    ahead: int,
    behind: int,
    dirty: bool,
    scraper_behind: int,
    scraper_commits: str,
    dry_run: bool,
    force: bool,
    installer_runner: Callable[[Path, bool], bool] | None,
) -> int:
    if ahead > 0 and not force:
        print(f"job-finder: error: local branch diverged from {remote}/{branch} ({ahead} ahead, {behind} behind). Resolve with git or pass --force to reset to remote.", file=sys.stderr)
        return 1
    incoming = _commit_log(git_exe, repo_root, "HEAD..FETCH_HEAD")
    if dry_run:
        print(f"dry-run: {behind} update(s) available ({short_head} -> {short_remote}):")
        if incoming:
            print(incoming)
        if scraper_behind > 0:
            print(f"dry-run: plus {scraper_behind} update(s) in IntelligentWebScraper:")
            if scraper_commits:
                print(scraper_commits)
        print("dry-run: would pull updates and run platform installer (no files changed)")
        return 0
    print(f"update: applying {behind} update(s) ({short_head} -> {short_remote})...")
    apply_res = _git(git_exe, repo_root, "reset", "--hard", "FETCH_HEAD") if (force and (ahead > 0 or dirty)) else _git(git_exe, repo_root, "merge", "--ff-only", "FETCH_HEAD")
    if apply_res.returncode != 0:
        print(f"job-finder: error: failed to apply git update: {_git_output(apply_res)}", file=sys.stderr)
        return 1
    new_ver = get_app_version_info(repo_root)
    print(f"update: updated repository from v{cur['version']} ({short_head}) to v{new_ver['version']} ({new_ver['commit'] or short_remote})")
    _print_release_notes(git_exe, repo_root, cur["version"], short_head, new_ver)
    return _apply_installer_and_record(
        repo_root, force=force,
        fail_msg=f"updated files to v{new_ver['version']} ({new_ver['commit'] or short_remote}), but installer failed. Re-run install.sh / install.ps1 manually.",
        installer_runner=installer_runner,
    )


def run_update(
    repo_root: Path = PROJECT_DIR,
    *,
    dry_run: bool = False,
    force: bool = False,
    installer_runner: Callable[[Path, bool], bool] | None = None,
) -> int:
    """Update JobFinder (and IntelligentWebScraper) from git, matching backup321 update semantics."""
    git_exe, dirty = _prepare_update_repo(repo_root, force)
    if not git_exe:
        return 1
    cur = get_app_version_info(repo_root)
    inst = load_installed_version_info()
    remote, branch = _resolve_upstream(git_exe, repo_root, cur["branch"])
    print(f"update: checking {remote}/{branch} for updates...")
    fetch = _git(git_exe, repo_root, "fetch", "--quiet", remote, branch)
    if fetch.returncode != 0:
        print(f"job-finder: error: could not check for updates from {remote}/{branch} (offline or git error): {_git_output(fetch)}", file=sys.stderr)
        return 1
    short_head = _git(git_exe, repo_root, "rev-parse", "HEAD").stdout.strip()[:7] or cur["commit"]
    short_remote = _git(git_exe, repo_root, "rev-parse", "FETCH_HEAD").stdout.strip()[:7]
    ahead, behind = _rev_counts(git_exe, repo_root)
    scraper_behind, scraper_commits, scraper_warn = _check_scraper_updates(git_exe, repo_root)
    if scraper_warn:
        print(f"[WARNING] {scraper_warn}")
    ctx = {
        "cur": cur, "remote": remote, "branch": branch, "short_head": short_head, "short_remote": short_remote,
        "ahead": ahead, "dirty": dirty, "scraper_behind": scraper_behind, "scraper_commits": scraper_commits,
        "dry_run": dry_run, "force": force, "installer_runner": installer_runner,
    }
    if behind == 0:
        return _handle_up_to_date(git_exe, repo_root, inst=inst, **ctx)
    return _apply_remote_update(git_exe, repo_root, behind=behind, **ctx)
