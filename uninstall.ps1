# JobFinder uninstaller for Windows 10/11. Reverses install.ps1.
#
#   powershell -ExecutionPolicy Bypass -File JobFinder\uninstall.ps1
#
# Always removes the job-finder command. Asks first (Enter = yes) before deleting your reports
# (FoundJobs\), and before removing IntelligentWebScraper: then its own uninstaller runs (it asks
# about your scrape history and AI choice, the Claude and Codex CLIs, Git and uv) and dependencies\IntelligentWebScrapper is deleted.
#
# Environment variables:
#   JOB_FINDER_AUTO_UNINSTALL=1   answer yes to every question, IntelligentWebScraper's included (remove everything)

$ErrorActionPreference = "Continue"     # best effort: one failed step must not stop the others
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$scraperDir = Join-Path $here "dependencies\IntelligentWebScrapper"

# Yes/no question (default yes). Never blocks when nobody can answer: then the answer is no.
function Confirm-Step([string]$question) {
    if ($env:JOB_FINDER_AUTO_UNINSTALL -eq "1") { Write-Host "$question yes (automatic)"; return $true }
    if (-not [Environment]::UserInteractive -or [Console]::IsInputRedirected) { return $false }
    $answer = Read-Host "$question [Y/n]"
    return -not ($answer -match "^\s*n(o)?\s*$")
}

function Remove-Paths([string[]]$paths) {
    foreach ($path in $paths) {
        if (-not $path -or -not (Test-Path -LiteralPath $path)) { continue }
        try { Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction Stop; Write-Host "Deleted $path" }
        catch { Write-Warning "Could not delete $path : $($_.Exception.Message)" }
    }
}

function Remove-Environment {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        Write-Host "Removing the job-finder command..."
        uv tool uninstall job-finder
    }
    if ($PROFILE -and (Test-Path -LiteralPath $PROFILE)) {
        $prof = Get-Content -LiteralPath $PROFILE -Raw -ErrorAction SilentlyContinue
        if ($prof -match '# >>> job-finder completion >>>') {
            $cleaned = [regex]::Replace($prof, "(?ms)\r?\n?# >>> job-finder completion >>>.*?# <<< job-finder completion <<<\r?\n?", "`n")
            Set-Content -LiteralPath $PROFILE -Value $cleaned -Encoding UTF8
            Write-Host "Removed job-finder completions from $PROFILE"
        }
    }
    $stateDir = if ($env:JOB_FINDER_STATE_DIR) { $env:JOB_FINDER_STATE_DIR } else { Join-Path $env:LOCALAPPDATA "job-finder" }
    $caches = @(Get-ChildItem -LiteralPath (Join-Path $here "src") -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName })
    Remove-Paths (@($stateDir, (Join-Path $here ".venv")) + $caches)
}

function Remove-Reports {
    $reports = Join-Path $here "FoundJobs"
    if (-not (Test-Path -LiteralPath $reports)) { return }
    if (Confirm-Step "Delete your JobFinder reports ($reports)?") {
        Remove-Paths @($reports)
    } else {
        Write-Host "Kept: $reports"
    }
}

function Remove-Scraper {
    $uninstaller = Join-Path $scraperDir "uninstall.ps1"
    if (-not (Test-Path -LiteralPath $uninstaller)) {
        Write-Host "IntelligentWebScraper: not installed by install.ps1 (no $scraperDir), so it is left as it is."
        return
    }
    if (-not (Confirm-Step "Remove IntelligentWebScraper too? Other programs, or you, may use it on its own.")) {
        Write-Host "Kept IntelligentWebScraper ($scraperDir)."
        return
    }
    $saved = $env:INTELLIGENT_WEB_SCRAPER_AUTO_UNINSTALL
    if ($env:JOB_FINDER_AUTO_UNINSTALL -eq "1") { $env:INTELLIGENT_WEB_SCRAPER_AUTO_UNINSTALL = "1" }
    try {
        powershell -ExecutionPolicy Bypass -NoProfile -File $uninstaller
        if ($LASTEXITCODE -ne 0) { Write-Warning "IntelligentWebScraper's uninstaller exited with code $LASTEXITCODE." }
    } finally { $env:INTELLIGENT_WEB_SCRAPER_AUTO_UNINSTALL = $saved }
    Remove-Paths @($scraperDir)
}

function Invoke-Uninstall {
    Write-Host "Uninstalling JobFinder..."
    foreach ($step in "Remove-Environment", "Remove-Reports", "Remove-Scraper") {
        try { & $step } catch { Write-Warning "$step failed: $($_.Exception.Message)" }
    }
    Write-Host ""
    Write-Host "Done. You can delete this folder ($here) now; your profile and settings in YourData\ (and FoundJobs\, if kept) go with it."
}

Invoke-Uninstall
