# JobFinder uninstaller for Windows 10/11. Reverses install.ps1.
#
#   powershell -ExecutionPolicy Bypass -File JobFinder\uninstall.ps1
#
# Always removes the job-finder / jobFinder commands and environment, and runs IntelligentWebScraper's
# uninstaller to remove all installed dependencies (`uv`, CLIs, Chromium, dependencies\IntelligentWebScrapper).
# NEVER deletes created user files (`FoundJobs\` job findings or `YourData\` profiles and settings).
#
# Environment variables:
#   JOB_FINDER_AUTO_UNINSTALL=1   answer yes to every dependency prompt automatically (never deletes user files)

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
    $localBin = Join-Path $env:USERPROFILE ".local\bin"
    Remove-Paths @(
        (Join-Path $localBin "job-finder.exe"),
        (Join-Path $localBin "jobFinder.exe"),
        (Join-Path $localBin "jobFinder.cmd"),
        (Join-Path $localBin "job-finder-web.exe")
    )
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    $docs = [Environment]::GetFolderPath("MyDocuments")
    $candidateProfiles = @($PROFILE)
    if ($docs) {
        $candidateProfiles += (Join-Path $docs "PowerShell\Microsoft.PowerShell_profile.ps1")
        $candidateProfiles += (Join-Path $docs "WindowsPowerShell\Microsoft.PowerShell_profile.ps1")
    }
    foreach ($profPath in @($candidateProfiles | Where-Object { $_ } | Select-Object -Unique)) {
        if (-not (Test-Path -LiteralPath $profPath)) { continue }
        $prof = Get-Content -LiteralPath $profPath -Raw -ErrorAction SilentlyContinue
        if ($null -eq $prof) { continue }
        if ($prof -match '# >>> job-finder completion >>>' -and $prof -match '# <<< job-finder completion <<<') {
            $cleaned = [regex]::Replace($prof, "(?ms)\r?\n?# >>> job-finder completion >>>.*?# <<< job-finder completion <<<\r?\n?", "`n")
            [System.IO.File]::WriteAllText($profPath, $cleaned, $utf8NoBom)
            Write-Host "Removed job-finder completions from $profPath"
        }
    }
    $stateDir = if ($env:JOB_FINDER_STATE_DIR) { $env:JOB_FINDER_STATE_DIR } else { Join-Path $env:LOCALAPPDATA "job-finder" }
    $caches = @(Get-ChildItem -LiteralPath (Join-Path $here "src") -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName })
    Remove-Paths (@($stateDir, (Join-Path $here ".venv")) + $caches)
}

function Remove-Scraper {
    $uninstaller = Join-Path $scraperDir "uninstall.ps1"
    if (Test-Path -LiteralPath $uninstaller) {
        if (-not (Confirm-Step "Remove IntelligentWebScraper and all installed dependencies (Chromium, CLIs, uv)?")) {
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
    } else {
        if ((Get-Command uv -ErrorAction SilentlyContinue) -and (Confirm-Step "Remove standalone intelligent-web-scraper tool?")) {
            uv tool uninstall intelligent-web-scraper
        }
        Remove-Paths @($scraperDir)
    }
}

function Invoke-Uninstall {
    Write-Host "Uninstalling JobFinder..."
    foreach ($step in "Remove-Environment", "Remove-Scraper") {
        try { & $step } catch { Write-Warning "$step failed: $($_.Exception.Message)" }
    }
    Write-Host ""
    Write-Host "Kept your job findings ($here\FoundJobs) and profile/settings ($here\YourData)."
    Write-Host "Done. You can delete this folder ($here) whenever you no longer need those files."
}

Invoke-Uninstall
