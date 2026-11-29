# JobFinder installer for Windows 10/11.
#
#   git clone https://github.com/MateuszM02/JobFinder
#   powershell -ExecutionPolicy Bypass -File JobFinder\install.ps1
#
# JobFinder scrapes job boards with IntelligentWebScraper, a mandatory dependency: this script clones
# it into dependencies\IntelligentWebScrapper (or pulls it there when already cloned) and runs its own
# installer, which installs uv, Python 3.12, the intelligent-web-scraper command and Chromium, and
# offers the Claude CLI (JobFinder needs it too: every LLM call goes through it). Then it creates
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
Write-Host "Installing the job-finder command..."
# Editable: the command runs the code in this folder, so it finds YourData\ and FoundJobs\ here
# and `git pull` takes effect without reinstalling.
uv tool install --force --editable --python 3.12 "$here"
if ($LASTEXITCODE -ne 0) { throw "uv tool install failed" }
Remove-Item -LiteralPath (Join-Path $here ".venv") -Recurse -Force -ErrorAction SilentlyContinue   # used by versions before the command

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

if (-not (Test-Command claude)) {
    Write-Host ""
    Write-Warning "JobFinder needs the Claude CLI to preselect and analyse offers. Install it with: irm https://claude.ai/install.ps1 | iex , then run: claude auth login"
}

Write-Host ""
Write-Host "Done. Run JobFinder with:  job-finder   (job-finder --help lists the options; open a new terminal if it is not found)"
Write-Host "Your profile and search: YourData\   Reports: FoundJobs\"
