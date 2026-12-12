# PowerShell argument completer for job-finder and jobFinder

$script:JobFinderCommands = @('help', 'version', 'update', 'doctor', 'config', 'web')
$script:JobFinderFlags = @(
    '-h', '--help', '--version', '--cli', '--web', '--host', '--port', '--no-browser',
    '--profile', '--websites', '--offers-to-scrape', '--offers-in-report', '--offers-in-list', '--min-offers-for-report',
    '--max-pages-per-board', '--preselection-model', '--analysis-model'
)
$script:JobFinderConfigActions = @('list', 'get', 'set', 'reset')
$script:JobFinderConfigKeys = @(
    'offers_to_scrape', 'offers_in_report', 'offers_in_list', 'min_offers_for_report', 'max_pages_per_board',
    'llm.preselection_model', 'llm.analysis_model', 'websites',
    'search_filters.min_salary_pln', 'search_filters.seniority', 'search_filters.contract_types',
    'search_filters.required_keywords', 'search_filters.excluded_keywords', 'search_filters.excluded_companies',
    'criteria.stanowisko.mode', 'criteria.technologie.mode', 'criteria.technologie.match_mode',
    'criteria.technologie.min_match', 'criteria.wynagrodzenie.mode', 'criteria.lokalizacja.mode',
    'criteria.tryb_pracy.mode', 'criteria.preferencje.mode'
)

Register-ArgumentCompleter -Native -CommandName @('job-finder', 'jobFinder') -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)

    $tokens = @($commandAst.CommandElements | ForEach-Object { $_.Extent.Text })
    $isNewArg = ($commandAst.Extent.Text.Length -lt $cursorPosition) -or ($wordToComplete -eq '')
    $argIdx = if ($isNewArg) { $tokens.Count } else { $tokens.Count - 1 }

    $candidates = @()
    if ($argIdx -le 1) {
        if ($wordToComplete.StartsWith('-')) {
            $candidates = $script:JobFinderFlags
        } else {
            $candidates = $script:JobFinderCommands
        }
    } else {
        $cmd = $tokens[1].ToLowerInvariant()
        switch ($cmd) {
            'update' {
                $candidates = @('--dry-run', '--force', '-h', '--help')
            }
            'web' {
                $candidates = @('--host', '--port', '--no-browser', '-h', '--help')
            }
            'config' {
                if ($argIdx -eq 2) {
                    $candidates = $script:JobFinderConfigActions
                } elseif ($argIdx -eq 3 -and $tokens.Count -ge 3) {
                    $act = $tokens[2].ToLowerInvariant()
                    if ($act -eq 'reset') {
                        $candidates = $script:JobFinderConfigKeys + @('all')
                    } elseif ($act -in 'get', 'set') {
                        $candidates = $script:JobFinderConfigKeys
                    }
                } elseif ($argIdx -eq 4 -and $tokens.Count -ge 4 -and $tokens[2] -ieq 'set' -and $tokens[3] -like 'criteria.*.mode') {
                    $candidates = @('preference', 'mandatory')
                }
            }
            default {
                $prev = if ($tokens.Count -ge 2) { $tokens[$tokens.Count - 2] } else { '' }
                if ($prev -in '--preselection-model', '--analysis-model') {
                    $candidates = @('fast', 'strong')
                } else {
                    $candidates = $script:JobFinderFlags
                }
            }
        }
    }

    $candidates | Where-Object { $_ -like "$wordToComplete*" } | ForEach-Object {
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }
}
