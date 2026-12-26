#!/usr/bin/env sh
# JobFinder installer for macOS and Linux.
#
#   git clone https://github.com/MateuszM02/JobFinder
#   sh JobFinder/install.sh
#
# JobFinder scrapes job boards with IntelligentWebScraper, a mandatory dependency: this script clones
# it into dependencies/IntelligentWebScrapper (or pulls it there when already cloned) and runs its own
# installer, which installs uv, Python 3.12, the intelligent-web-scraper command and Chromium, and
# asks which AI to use: Claude, ChatGPT or Antigravity (JobFinder uses it too: every LLM call goes through
# `intelligent-web-scraper ask`), offering that AI's CLI and login. Then it creates
# the job-finder command with uv, and YourData/ (your profile and search settings) from
# YourData.example/ unless you already have it. Reports are saved in FoundJobs/.
# Safe to re-run to update (git pull first). uninstall.sh removes it all again.
#
# Environment variables:
#   JOB_FINDER_SCRAPER_REPO   clone IntelligentWebScraper from here instead of GitHub
#   INTELLIGENT_WEB_SCRAPER_* are passed on to IntelligentWebScraper's installer (see its install.sh)
set -eu

tool_bin="${XDG_BIN_HOME:-$HOME/.local/bin}"
PATH="$tool_bin:$PATH"
for hb in /opt/homebrew/bin /usr/local/bin; do
  [ -d "$hb" ] && PATH="$PATH:$hb"
done
export PATH
scraper_repo="${JOB_FINDER_SCRAPER_REPO:-https://github.com/MateuszM02/IntelligentWebScrapper}"

have() { command -v "$1" >/dev/null 2>&1; }

# Clones IntelligentWebScraper into $1, or brings the existing clone up to date.
get_scraper() {
  if [ -e "$1/.git" ]; then
    echo "Updating IntelligentWebScraper in $1..."
    git -C "$1" pull --ff-only || echo "Could not update $1 (git pull failed); installing the version that is there." >&2
    return 0
  fi
  if [ -d "$1" ] && [ -n "$(ls -A "$1")" ]; then
    echo "$1 exists but is not a git clone. Delete it and run this script again." >&2
    return 1
  fi
  echo "Downloading IntelligentWebScraper into $1..."
  git clone "$scraper_repo" "$1" || {
    echo "git clone $scraper_repo failed: check your internet connection and that git works (git --version)." >&2
    return 1
  }
}

here="$(cd "$(dirname "$0")" && pwd)"
scraper_dir="$here/dependencies/IntelligentWebScrapper"

have git || {
  echo "Git is needed to download IntelligentWebScraper. Install it (https://git-scm.com/downloads) and run this script again." >&2
  exit 1
}

get_scraper "$scraper_dir"

# Your profile, search settings and websites: started from the example once, never overwritten afterwards;
# a file the example gained in a newer version (e.g. websites.toml) is added.
if [ ! -e "$here/YourData" ]; then
  cp -R "$here/YourData.example" "$here/YourData"
  echo "Created YourData/ from YourData.example/. Describe yourself in YourData/user_profile.toml, your search in YourData/settings.toml and the job boards in YourData/websites.toml."
else
  for file in "$here/YourData.example"/*; do
    name="$(basename "$file")"
    if [ -f "$file" ] && [ ! -e "$here/YourData/$name" ]; then
      cp "$file" "$here/YourData/$name"
      echo "Added YourData/$name (new in this version) from YourData.example/."
    fi
  done
  echo "Keeping your YourData/ files as they are."
fi

echo
echo "Running IntelligentWebScraper's installer..."
sh "$scraper_dir/install.sh" || {
  echo "IntelligentWebScraper's installer failed; JobFinder cannot scrape without it." >&2
  exit 1
}
have intelligent-web-scraper || {
  echo "The intelligent-web-scraper command is not on PATH after its installer ran. Open a new terminal and run this script again." >&2
  exit 1
}

echo
echo "Installing the job-finder (and jobFinder) command..."
# Capture previously installed version/commit (if any) for upgrade notes.
PREV_META_FILE=""
if [ "$(uname -s)" = "Darwin" ]; then
  PREV_META_FILE="$HOME/Library/Application Support/job-finder/installed.json"
else
  PREV_META_FILE="${XDG_DATA_HOME:-$HOME/.local/share}/job-finder/installed.json"
fi
[ -n "${JOB_FINDER_STATE_DIR:-}" ] && PREV_META_FILE="$JOB_FINDER_STATE_DIR/installed.json"
PREV_META_BACKUP=""
if [ -f "$PREV_META_FILE" ]; then
  PREV_META_BACKUP="$(cat "$PREV_META_FILE" 2>/dev/null || true)"
fi

# Editable: the command runs the code in this folder, so it finds YourData/ and FoundJobs/ here
# and `git pull` / `job-finder update` takes effect without reinstalling.
uv tool install --force --editable --python 3.12 "$here" || { echo "uv tool install failed" >&2; exit 1; }
uv tool update-shell || true
rm -rf "$here/.venv"   # used by versions before the command

# Install shell tab-completions for zsh and bash ("job-finder <Tab>").
zsh_site_dir="${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions"
bash_comp_dir="${XDG_DATA_HOME:-$HOME/.local/share}/bash-completion/completions"
mkdir -p "$zsh_site_dir" "$bash_comp_dir"
ln -sf "$here/completions/_job-finder" "$zsh_site_dir/_job-finder"
ln -sf "$here/completions/job-finder.bash" "$bash_comp_dir/job-finder"
ln -sf "$here/completions/job-finder.bash" "$bash_comp_dir/jobFinder"

zshrc="$HOME/.zshrc"
[ -e "$zshrc" ] || [ -L "$zshrc" ] || : > "$zshrc"
if [ -f "$zshrc" ] && grep -Fq "# >>> job-finder completion >>>" "$zshrc" 2>/dev/null && grep -Fq "# <<< job-finder completion <<<" "$zshrc" 2>/dev/null; then
  tmp_rc="${zshrc}.job-finder.tmp.$$"
  awk '/^# >>> job-finder completion >>>$/{skip=1;next}/^# <<< job-finder completion <<<$/{skip=0;next}!skip' "$zshrc" > "$tmp_rc" && cat "$tmp_rc" > "$zshrc"
  rm -f "$tmp_rc"
fi
cat >> "$zshrc" <<EOF

# >>> job-finder completion >>>
fpath=("$zsh_site_dir" \$fpath)
if (( \$+functions[compdef] )); then
  autoload -Uz _job-finder && compdef _job-finder job-finder jobFinder
else
  autoload -Uz compinit && compinit -i
fi
# <<< job-finder completion <<<
EOF
rm -f "$HOME"/.zcompdump* 2>/dev/null || true

# Record installed version metadata and show upgrade notes cleanly.
uv_tool_dir="$(uv tool dir 2>/dev/null || true)"
jf_py=""
if [ -n "$uv_tool_dir" ] && [ -x "$uv_tool_dir/job-finder/bin/python" ]; then
  jf_py="$uv_tool_dir/job-finder/bin/python"
elif [ -x "$HOME/.local/share/uv/tools/job-finder/bin/python" ]; then
  jf_py="$HOME/.local/share/uv/tools/job-finder/bin/python"
else
  jf_py="$(command -v python3 2>/dev/null || true)"
fi
if [ -n "$jf_py" ] && [ -x "$jf_py" ]; then
  PYTHONPATH="$here/src" "$jf_py" - "$here" "$PREV_META_BACKUP" <<'PYEOF'
import json, pathlib, sys
import updater

root = pathlib.Path(sys.argv[1])
prev_raw = sys.argv[2].strip() if len(sys.argv) > 2 else ""
prev = {}
if prev_raw:
    try:
        prev = json.loads(prev_raw)
    except ValueError:
        prev = {}
cur = updater.write_installed_version_info(root)
prev_ver = str(prev.get("version") or "")
prev_sha = str(prev.get("commit") or "")
if prev_ver:
    p_tag = f"v{prev_ver}" + (f" ({prev_sha})" if prev_sha else "")
    c_meta = ", ".join(p for p in (cur["commit"], cur["branch"]) if p)
    c_tag = f"v{cur['version']}" + (f" ({c_meta})" if c_meta else "")
    print(f"Updated JobFinder from {p_tag} to {c_tag}.")
else:
    c_meta = ", ".join(p for p in (cur["commit"], cur["branch"]) if p)
    c_tag = f"v{cur['version']}" + (f" ({c_meta})" if c_meta else "")
    print(f"Installed JobFinder {c_tag}.")
notes = updater.parse_release_notes(root / "CHANGELOG.md", prev_ver, cur["version"])
if notes and (not prev_ver or prev_ver != cur["version"]):
    print("What's new:")
    for item in notes:
        print(f"  - {item}")
PYEOF
fi

# Reports used to be saved in ~/.config/jobs/offers; they belong in FoundJobs/ now.
old_reports="$HOME/.config/jobs/offers"
if [ -d "$old_reports" ]; then
  mkdir -p "$here/FoundJobs"
  for report in "$old_reports"/*; do [ -f "$report" ] && mv "$report" "$here/FoundJobs/"; done
  rmdir "$old_reports" "$HOME/.config/jobs" 2>/dev/null || true
  echo "Moved your earlier reports from $old_reports to FoundJobs/."
fi

echo
echo "Done. Run JobFinder with:  job-finder   (job-finder --help lists the options; open a new terminal if it is not found)"
echo "Your profile and search: YourData/   Reports: FoundJobs/"
