"""The web UI's online search: runs `job-finder --cli [--profile NAME]` in its own process (one at a time) and
keeps what it prints as timestamped lines labelled STEP, INFO, WARNING or ERROR, for the page to show live."""
import os
import re
import signal
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

CLI = Path(__file__).resolve().parent / "cli.py"
_LABEL = re.compile(r"^\[(STEP \d+/\d+|INFO|WARNING|ERROR)\]\s*")
_SAVED = re.compile(r"Saved results to (.+\.txt)\s*$")
_LISTED = re.compile(r"Saved offers \d+-\d+ \(no summary\) to (.+\.txt)\s*$")

MAX_LINES = 5000
_KILL_AFTER_SECONDS = 5.0

_lock = threading.Lock()
_proc = None
_run = {"state": "idle", "profile": "", "started": None, "lines": [], "total_lines": 0, "report": None, "list": None, "exit_code": None}


def label(line):
    """(level, text) of one printed line: [STEP 2/6] keeps its number in the text; errors and tracebacks are ERROR."""
    if m := _LABEL.match(line):
        tag = m.group(1)
        return ("STEP", line[1:m.end()].replace("]", "").strip() + " " + line[m.end():]) if tag.startswith("STEP") \
            else (tag, line[m.end():])
    if line.startswith(("job-finder: error", "job-finder: bug", "Traceback", "  File ")) or re.match(r"^\w+Error\b", line):
        return "ERROR", line
    return "INFO", line


def _add(level, text):
    lines = _run["lines"]
    lines.append({"time": datetime.now().strftime("%H:%M:%S"), "level": level, "text": text})
    _run["total_lines"] += 1
    if len(lines) > MAX_LINES:
        del lines[:-MAX_LINES]


def _follow(proc):
    for raw in proc.stdout:
        line = raw.rstrip()
        if not line.strip():
            continue
        level, text = label(line)
        with _lock:
            _add(level, text)
            if m := _SAVED.search(line):
                _run["report"] = Path(m.group(1)).name
            elif m := _LISTED.search(line):
                _run["list"] = Path(m.group(1)).name
    code = proc.wait()
    with _lock:
        _run["exit_code"] = code
        if _run["state"] == "stopping":
            _run["state"] = "stopped"
            _add("WARNING", "Search stopped.")
        elif code == 0 and _run["report"]:
            _run["state"] = "done"
            _add("INFO", f"Search finished: report {_run['report']}")
        else:
            _run["state"] = "failed"
            _add("ERROR", f"Search failed (exit code {code}): see the errors above.")


def start(profile_name=""):
    """Start a search with this profile ("" = user_profile.toml). Returns what is wrong, or an empty list."""
    global _proc
    with _lock:
        if _run["state"] in ("running", "stopping"):
            return ["a search is already running"]
        cmd = [sys.executable, "-u", str(CLI), "--cli"] + (["--profile", profile_name] if profile_name else [])
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        _proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                 errors="replace", bufsize=1, cwd=str(CLI.parent.parent), env=env, **group)
        _run.update(state="running", profile=profile_name, started=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    lines=[], total_lines=0, report=None, list=None, exit_code=None)
        _add("INFO", "Online search started: job-finder " + " ".join(cmd[3:]))
    threading.Thread(target=_follow, args=(_proc,), daemon=True).start()
    return []


def _escalate_kill(proc, pid):
    try:
        proc.wait(timeout=_KILL_AFTER_SECONDS)
        return
    except subprocess.TimeoutExpired:
        pass
    with _lock:
        if _proc is not proc or proc.poll() is not None:
            return
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, OSError):
        pass


def stop():
    """Stop the running search with everything it started (the scraper, the AI's CLI)."""
    with _lock:
        if _run["state"] != "running" or _proc is None:
            return ["no search is running"]
        _run["state"] = "stopping"
        proc = _proc
        pid = proc.pid
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=10, check=False)
        except subprocess.TimeoutExpired:
            pass
    else:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        else:
            threading.Thread(target=_escalate_kill, args=(proc, pid), daemon=True).start()
    return []


def status(since=0):
    """The run's state and its lines from number `since` on (the page asks only for new ones)."""
    with _lock:
        total = _run["total_lines"]
        lines = _run["lines"]
        offset = max(0, total - len(lines))
        start = max(0, since - offset)
        return {**{k: v for k, v in _run.items() if k not in ("lines", "total_lines")},
                "lines": lines[start:], "next": total}
