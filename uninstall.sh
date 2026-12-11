#!/usr/bin/env sh
# JobFinder uninstaller for macOS and Linux. Reverses install.sh.
#
#   sh JobFinder/uninstall.sh
#
# Always removes the job-finder command. Asks first (Enter = yes) before deleting your reports
# (FoundJobs/), and before removing IntelligentWebScraper: then its own uninstaller runs (it asks
# about your scrape history and AI choice, the Claude and Codex CLIs, Git and uv) and dependencies/IntelligentWebScrapper is deleted.
#
# Environment variables:
#   JOB_FINDER_AUTO_UNINSTALL=1   answer yes to every question, IntelligentWebScraper's included (remove everything)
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
  zsh_site_link="${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions/_job-finder"
  bash_comp_link="${XDG_DATA_HOME:-$HOME/.local/share}/bash-completion/completions/job-finder"
  delete "$zsh_site_link" "$bash_comp_link"
  if [ -f "$HOME/.zshrc" ] && grep -Fq "# >>> job-finder completion >>>" "$HOME/.zshrc" 2>/dev/null; then
    awk '/^# >>> job-finder completion >>>$/{skip=1;next}/^# <<< job-finder completion <<<$/{skip=0;next}!skip' "$HOME/.zshrc" > "$HOME/.zshrc.job-finder.tmp" && mv "$HOME/.zshrc.job-finder.tmp" "$HOME/.zshrc"
    echo "Removed job-finder completions from $HOME/.zshrc"
  fi
  if [ "$(uname -s)" = "Darwin" ]; then
    delete "$HOME/Library/Application Support/job-finder"
  else
    delete "${XDG_DATA_HOME:-$HOME/.local/share}/job-finder"
  fi
  [ -n "${JOB_FINDER_STATE_DIR:-}" ] && delete "$JOB_FINDER_STATE_DIR"
  delete "$here/.venv"
  find "$here/src" -type d -name __pycache__ 2>/dev/null | while IFS= read -r cache; do delete "$cache"; done
}

remove_reports() {
  reports="$here/FoundJobs"
  [ -e "$reports" ] || return 0
  if confirm "Delete your JobFinder reports ($reports)?"; then delete "$reports"; else echo "Kept: $reports"; fi
}

remove_scraper() {
  if [ ! -f "$scraper_dir/uninstall.sh" ]; then
    echo "IntelligentWebScraper: not installed by install.sh (no $scraper_dir), so it is left as it is."
    return 0
  fi
  if ! confirm "Remove IntelligentWebScraper too? Other programs, or you, may use it on its own."; then
    echo "Kept IntelligentWebScraper ($scraper_dir)."; return 0
  fi
  if [ "${JOB_FINDER_AUTO_UNINSTALL:-0}" = "1" ]; then
    INTELLIGENT_WEB_SCRAPER_AUTO_UNINSTALL=1 sh "$scraper_dir/uninstall.sh"
  else
    sh "$scraper_dir/uninstall.sh"
  fi || echo "IntelligentWebScraper's uninstaller reported a problem (see above)." >&2
  delete "$scraper_dir"
}

echo "Uninstalling JobFinder..."
remove_environment
remove_reports
remove_scraper
echo
echo "Done. You can delete this folder ($here) now; your profile and settings in YourData/ (and FoundJobs/, if kept) go with it."
