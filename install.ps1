# JobFinder installer for Windows 10/11.
#
#   git clone https://github.com/MateuszM02/JobFinder
#   powershell -ExecutionPolicy Bypass -File JobFinder\install.ps1
#
# JobFinder scrapes job boards with IntelligentWebScraper, a mandatory dependency: this script clones
# it into dependencies\IntelligentWebScrapper (or pulls it there when already cloned) and runs its own
# installer, which installs uv, Python 3.12, the intelligent-web-scraper command and Chromium, and
# asks which AI to use: Claude, ChatGPT or Antigravity (JobFinder uses it too: every LLM call goes through
# `intelligent-web-scraper ask`), offering that AI's CLI and login. Then it creates
# the job-finder command with uv, and YourData\ (your profile and search settings) from
# YourData.example\ unless you already have it. Reports are saved in FoundJobs\.
# Safe to re-run to update (git pull first). uninstall.ps1 removes it all again.
#
# Environment variables:
#   JOB_FINDER_SCRAPER_REPO   clone IntelligentWebScraper from here instead of GitHub
#   INTELLIGENT_WEB_SCRAPER_* are passed on to IntelligentWebScraper's installer (see its install.ps1)

$ErrorActionPreference = "Stop"
$toolBin = Join-Path $env:USERPROFILE ".local\bin"
$scraperRepo = if ($env:JOB_FINDER_SCRAPER_REPO) { $env:JOB_FINDER_SCRAPER_REPO } else { "https://github.com/MateuszM02/IntelligentWebScrapper" }

function Test-Command($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

# Clones IntelligentWebScraper into $dir, or brings the existing clone up to date.
function Get-Scraper([string]$dir) {
    if (Test-Path -LiteralPath (Join-Path $dir ".git")) {
        Write-Host "Updating IntelligentWebScraper in $dir..."
        git -C "$dir" pull --ff-only
        if ($LASTEXITCODE -ne 0) { Write-Warning "Could not update $dir (git pull failed); installing the version that is there." }
        return
    }
    if ((Test-Path -LiteralPath $dir) -and (Get-ChildItem -LiteralPath $dir -Force | Select-Object -First 1)) {
        throw "$dir exists but is not a git clone. Delete it and run this script again."
    }
    Write-Host "Downloading IntelligentWebScraper into $dir..."
    git clone "$scraperRepo" "$dir"
    if ($LASTEXITCODE -ne 0) { throw "git clone $scraperRepo failed: check your internet connection and that git works (git --version)." }
}

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$scraperDir = Join-Path $here "dependencies\IntelligentWebScrapper"

if (-not (Test-Command git)) {
    throw "Git is needed to download IntelligentWebScraper. Install it (winget install Git.Git, or https://git-scm.com/downloads), open a new terminal and run this script again."
}

# Reinstalling while job-finder runs (its web UI too) deletes the environment it runs from and leaves the command broken.
$toolDir = if (Test-Command uv) { "$(uv tool dir)".Trim() } else { Join-Path $env:APPDATA "uv\tools" }
$running = @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and (
    $_.ExecutablePath.StartsWith((Join-Path $toolDir "job-finder\"), [StringComparison]::OrdinalIgnoreCase) -or
    $_.ExecutablePath -like (Join-Path $toolBin "job*finder*.exe")) })
if ($running) { throw "job-finder is running (process $($running.ProcessId -join ', ')). Close it and its web UI, then run this script again." }

Get-Scraper $scraperDir

# Your profile, search settings and websites: started from the example once, never overwritten afterwards;
# a file the example gained in a newer version (e.g. websites.toml) is added.
$yourData = Join-Path $here "YourData"
if (-not (Test-Path -LiteralPath $yourData)) {
    Copy-Item -LiteralPath (Join-Path $here "YourData.example") -Destination $yourData -Recurse
    Write-Host "Created YourData\ from YourData.example\. Describe yourself in YourData\user_profile.toml, your search in YourData\settings.toml and the job boards in YourData\websites.toml."
} else {
    foreach ($file in Get-ChildItem -LiteralPath (Join-Path $here "YourData.example") -File) {
        $target = Join-Path $yourData $file.Name
        if (-not (Test-Path -LiteralPath $target)) {
            Copy-Item -LiteralPath $file.FullName -Destination $target
            Write-Host "Added YourData\$($file.Name) (new in this version) from YourData.example\."
        }
    }
    Write-Host "Keeping your YourData\ files as they are."
}

Write-Host ""
Write-Host "Running IntelligentWebScraper's installer..."
powershell -ExecutionPolicy Bypass -NoProfile -File (Join-Path $scraperDir "install.ps1")
if ($LASTEXITCODE -ne 0) { throw "IntelligentWebScraper's installer failed (exit code $LASTEXITCODE); JobFinder cannot scrape without it." }
$env:PATH = "$toolBin;$env:PATH"
if (-not (Test-Command intelligent-web-scraper)) {
    throw "The intelligent-web-scraper command is not on PATH after its installer ran. Open a new terminal and run this script again."
}

Write-Host ""
Write-Host "Installing the job-finder (and jobFinder) command..."
$stateDir = if ($env:JOB_FINDER_STATE_DIR) { $env:JOB_FINDER_STATE_DIR } else { Join-Path $env:LOCALAPPDATA "job-finder" }
$metaPath = Join-Path $stateDir "installed.json"
$prevMetaJson = if (Test-Path -LiteralPath $metaPath) { Get-Content -LiteralPath $metaPath -Raw -ErrorAction SilentlyContinue } else { "" }

# Editable: the command runs the code in this folder, so it finds YourData\ and FoundJobs\ here
# and `git pull` / `job-finder update` takes effect without reinstalling.
uv tool install --force --editable --python 3.12 "$here"
if ($LASTEXITCODE -ne 0) { throw "uv tool install failed" }
uv tool update-shell
Remove-Item -LiteralPath (Join-Path $here ".venv") -Recurse -Force -ErrorAction SilentlyContinue   # used by versions before the command

# Install PowerShell tab-completions ("job-finder <Tab>") into PS 5.1 & PS 7 profiles.
$completerPath = Join-Path $here "completions\job-finder-completer.ps1"
if (Test-Path -LiteralPath $completerPath) {
    $escapedCompleter = $completerPath.Replace("'", "''")
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    $docs = [Environment]::GetFolderPath("MyDocuments")
    $candidateProfiles = @($PROFILE)
    if ($docs) {
        $candidateProfiles += (Join-Path $docs "PowerShell\Microsoft.PowerShell_profile.ps1")
        $candidateProfiles += (Join-Path $docs "WindowsPowerShell\Microsoft.PowerShell_profile.ps1")
    }
    $targetProfiles = @($candidateProfiles | Where-Object { $_ } | Select-Object -Unique)
    foreach ($targetProfile in $targetProfiles) {
        $profDir = Split-Path -Parent $targetProfile
        if ($profDir -and -not (Test-Path -LiteralPath $profDir)) { New-Item -ItemType Directory -Force -Path $profDir | Out-Null }
        $existingProf = if (Test-Path -LiteralPath $targetProfile) { Get-Content -LiteralPath $targetProfile -Raw -ErrorAction SilentlyContinue } else { "" }
        if ($null -eq $existingProf) { $existingProf = "" }
        $cleanedProf = [regex]::Replace($existingProf, "(?ms)\r?\n?# >>> job-finder completion >>>.*?# <<< job-finder completion <<<\r?\n?", "`n")
        $block = "`n# >>> job-finder completion >>>`nif (Test-Path -LiteralPath '$escapedCompleter') { . '$escapedCompleter' }`n# <<< job-finder completion <<<`n"
        [System.IO.File]::WriteAllText($targetProfile, ($cleanedProf.TrimEnd() + $block), $utf8NoBom)
    }
}

$jfPy = $null
if (Test-Command uv) {
    $uvToolDir = "$(uv tool dir)".Trim()
    if ($LASTEXITCODE -eq 0 -and $uvToolDir) {
        $candidatePy = Join-Path $uvToolDir "job-finder\Scripts\python.exe"
        if (Test-Path -LiteralPath $candidatePy) { $jfPy = $candidatePy }
    }
}
if (-not $jfPy) {
    $fallbackPy = Join-Path $env:APPDATA "uv\tools\job-finder\Scripts\python.exe"
    if (Test-Path -LiteralPath $fallbackPy) { $jfPy = $fallbackPy }
}
if (-not $jfPy) {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) { $jfPy = $pyCmd.Source }
}
if ($jfPy -and (Test-Path -LiteralPath $jfPy)) {
    $env:PYTHONPATH = Join-Path $here "src"
    $pyCode = @"
import json, os, pathlib, sys
import updater
root = pathlib.Path(sys.argv[1])
prev_raw = os.environ.get('JOB_FINDER_PREV_META', '').strip()
prev = {}
if prev_raw:
    try:
        prev = json.loads(prev_raw)
    except ValueError:
        prev = {}
cur = updater.write_installed_version_info(root)
prev_ver = str(prev.get('version') or '')
prev_sha = str(prev.get('commit') or '')
if prev_ver:
    p_tag = f'v{prev_ver}' + (f' ({prev_sha})' if prev_sha else '')
    c_meta = ', '.join(p for p in (cur['commit'], cur['branch']) if p)
    c_tag = f"v{cur['version']}" + (f' ({c_meta})' if c_meta else '')
    print(f'Updated JobFinder from {p_tag} to {c_tag}.')
else:
    c_meta = ', '.join(p for p in (cur['commit'], cur['branch']) if p)
    c_tag = f"v{cur['version']}" + (f' ({c_meta})' if c_meta else '')
    print(f'Installed JobFinder {c_tag}.')
notes = updater.parse_release_notes(root / 'CHANGELOG.md', prev_ver, cur['version'])
if notes and (not prev_ver or prev_ver != cur['version']):
    print("What's new:")
    for item in notes:
        print(f'  - {item}')
"@
    # Windows PowerShell 5.1 drops the double quotes inside arguments to programs, which broke this code
    # and the JSON: both go through environment variables instead.
    $env:JOB_FINDER_INSTALL_PY = $pyCode
    $env:JOB_FINDER_PREV_META = $prevMetaJson
    & $jfPy -c "import os; exec(os.environ['JOB_FINDER_INSTALL_PY'])" $here
    if ($LASTEXITCODE -ne 0) { Write-Warning "Could not record installed version metadata (exit code $LASTEXITCODE)." }
    Remove-Item Env:JOB_FINDER_INSTALL_PY, Env:JOB_FINDER_PREV_META -ErrorAction SilentlyContinue
}

# Reports used to be saved in %USERPROFILE%\.config\jobs\offers; they belong in FoundJobs\ now.
$oldReports = Join-Path $env:USERPROFILE ".config\jobs\offers"
if (Test-Path -LiteralPath $oldReports) {
    $foundJobs = Join-Path $here "FoundJobs"
    New-Item -ItemType Directory -Force $foundJobs | Out-Null
    Get-ChildItem -LiteralPath $oldReports -File | Move-Item -Destination $foundJobs -ErrorAction SilentlyContinue
    if (-not (Get-ChildItem -LiteralPath $oldReports -Force)) {
        Remove-Item -LiteralPath $oldReports
        $oldJobs = Split-Path -Parent $oldReports
        if (-not (Get-ChildItem -LiteralPath $oldJobs -Force)) { Remove-Item -LiteralPath $oldJobs }
    }
    Write-Host "Moved your earlier reports from $oldReports to FoundJobs\."
}

Write-Host ""
Write-Host "Done. Run JobFinder with:  job-finder   (job-finder --help lists the options; open a new terminal if it is not found)"
Write-Host "Your profile and search: YourData\   Reports: FoundJobs\"
