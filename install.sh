#!/usr/bin/env sh
# JobFinder installer for macOS and Linux.
#
#   git clone https://github.com/MateuszM02/JobFinder
#   sh JobFinder/install.sh
#
# JobFinder scrapes job boards with IntelligentWebScraper, a mandatory dependency: this script clones
# it into dependencies/IntelligentWebScrapper (or pulls it there when already cloned) and runs its own
# installer, which installs uv, Python 3.12, the intelligent-web-scraper command and Chromium, and
# offers the Claude CLI (JobFinder needs it too: every LLM call goes through it). Then it creates
# the job-finder command with uv, and YourData/ (your profile and search settings) from
# YourData.example/ unless you already have it. Reports are saved in FoundJobs/.
# Safe to re-run to update (git pull first). uninstall.sh removes it all again.
#
# Environment variables:
#   JOB_FINDER_SCRAPER_REPO   clone IntelligentWebScraper from here instead of GitHub
#   INTELLIGENT_WEB_SCRAPER_* are passed on to IntelligentWebScraper's installer (see its install.sh)
set -eu

tool_bin="$HOME/.local/bin"
PATH="$tool_bin:$PATH"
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
echo "Installing the job-finder command..."
# Editable: the command runs the code in this folder, so it finds YourData/ and FoundJobs/ here
# and `git pull` takes effect without reinstalling.
uv tool install --force --editable --python 3.12 "$here" || { echo "uv tool install failed" >&2; exit 1; }
rm -rf "$here/.venv"   # used by versions before the command

# Reports used to be saved in ~/.config/jobs/offers; they belong in FoundJobs/ now.
old_reports="$HOME/.config/jobs/offers"
if [ -d "$old_reports" ]; then
  mkdir -p "$here/FoundJobs"
  for report in "$old_reports"/*; do [ -f "$report" ] && mv "$report" "$here/FoundJobs/"; done
  rmdir "$old_reports" "$HOME/.config/jobs" 2>/dev/null || true
  echo "Moved your earlier reports from $old_reports to FoundJobs/."
fi

if ! have claude; then
  echo
  echo "WARNING: JobFinder needs the Claude CLI to preselect and analyse offers. Install it with: curl -fsSL https://claude.ai/install.sh | bash , then run: claude auth login" >&2
fi

echo
echo "Done. Run JobFinder with:  job-finder   (job-finder --help lists the options; open a new terminal if it is not found)"
echo "Your profile and search: YourData/   Reports: FoundJobs/"
