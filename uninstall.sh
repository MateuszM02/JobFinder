#!/usr/bin/env sh
# JobFinder uninstaller for macOS and Linux. Reverses install.sh.
#
#   sh JobFinder/uninstall.sh
#
# Always removes the job-finder / jobFinder commands and environment, and runs IntelligentWebScraper's
# uninstaller (or asks first in interactive mode) to remove all installed dependencies (`uv`, CLIs,
# Chromium, `dependencies/IntelligentWebScrapper`).
#
# NEVER deletes created user files (`FoundJobs/` job findings or `YourData/` profiles and settings).
#
# Environment variables:
#   JOB_FINDER_AUTO_UNINSTALL=1   answer yes to every dependency prompt automatically (never deletes user files)
set -u

here="$(cd "$(dirname "$0")" && pwd)"
scraper_dir="$here/dependencies/IntelligentWebScrapper"

# Ask a yes/no question (default yes). Never blocks when there is nobody to answer: then it is no.
confirm() {
  if [ "${JOB_FINDER_AUTO_UNINSTALL:-0}" = "1" ]; then echo "$1 yes (automatic)"; return 0; fi
  if [ -t 0 ]; then source_tty=""
  elif (: </dev/tty) 2>/dev/null; then source_tty="/dev/tty"
  else return 1; fi
  printf '%s [Y/n] ' "$1"
  answer=""
  if [ -z "$source_tty" ]; then read -r answer || return 1; else read -r answer <"$source_tty" || return 1; fi
  case "$answer" in n|N|no|NO|No) return 1 ;; *) return 0 ;; esac
}

delete() {
  for path in "$@"; do
    if [ -n "$path" ] && { [ -e "$path" ] || [ -L "$path" ]; }; then
      if rm -rf "$path"; then echo "Deleted $path"; else echo "Could not delete $path" >&2; fi
    fi
  done
}

remove_environment() {
  if command -v uv >/dev/null 2>&1; then
    echo "Removing the job-finder command..."
    uv tool uninstall job-finder || true
  fi
  bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"
  delete "$bin_dir/job-finder" "$bin_dir/jobFinder" "$bin_dir/job-finder-web"
  zsh_site_link="${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions/_job-finder"
  bash_comp_dir="${XDG_DATA_HOME:-$HOME/.local/share}/bash-completion/completions"
  delete "$zsh_site_link" "$bash_comp_dir/job-finder" "$bash_comp_dir/jobFinder"
  if [ -f "$HOME/.zshrc" ] && grep -Fq "# >>> job-finder completion >>>" "$HOME/.zshrc" 2>/dev/null && grep -Fq "# <<< job-finder completion <<<" "$HOME/.zshrc" 2>/dev/null; then
    tmp_rc="$HOME/.zshrc.job-finder.tmp.$$"
    awk '/^# >>> job-finder completion >>>$/{skip=1;next}/^# <<< job-finder completion <<<$/{skip=0;next}!skip' "$HOME/.zshrc" > "$tmp_rc" && cat "$tmp_rc" > "$HOME/.zshrc"
    rm -f "$tmp_rc"
    echo "Removed job-finder completions from $HOME/.zshrc"
  fi
  if [ -n "${JOB_FINDER_STATE_DIR:-}" ]; then
    delete "$JOB_FINDER_STATE_DIR"
  elif [ "$(uname -s)" = "Darwin" ]; then
    delete "$HOME/Library/Application Support/job-finder"
  else
    delete "${XDG_DATA_HOME:-$HOME/.local/share}/job-finder"
  fi
  delete "$here/.venv"
  find "$here/src" -type d -name __pycache__ 2>/dev/null | while IFS= read -r cache; do delete "$cache"; done
}

remove_scraper() {
  if [ -f "$scraper_dir/uninstall.sh" ]; then
    if confirm "Remove IntelligentWebScraper and all installed dependencies (Chromium, CLIs, uv)?"; then
      if [ "${JOB_FINDER_AUTO_UNINSTALL:-0}" = "1" ]; then
        INTELLIGENT_WEB_SCRAPER_AUTO_UNINSTALL=1 sh "$scraper_dir/uninstall.sh"
      else
        sh "$scraper_dir/uninstall.sh"
      fi || echo "IntelligentWebScraper's uninstaller reported a problem (see above)." >&2
      delete "$scraper_dir"
    else
      echo "Kept IntelligentWebScraper ($scraper_dir)."
    fi
  else
    if command -v uv >/dev/null 2>&1 && confirm "Remove standalone intelligent-web-scraper tool?"; then
      uv tool uninstall intelligent-web-scraper || true
    fi
    delete "$scraper_dir"
  fi
}

echo "Uninstalling JobFinder..."
remove_environment
remove_scraper
echo
echo "Kept your job findings ($here/FoundJobs) and profile/settings ($here/YourData)."
echo "Done. You can delete this folder ($here) whenever you no longer need those files."
