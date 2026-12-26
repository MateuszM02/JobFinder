# PowerShell argument completer for job-finder and jobFinder

$script:JobFinderCommands = @('help', 'version', 'update', 'doctor', 'config', 'web')
$script:JobFinderPipelineFlags = @(
    '-h', '--help', '--cli', '--profile', '--websites', '--offers-to-scrape', '--batch',
    '--offers-in-report', '--offers-in-list', '--min-offers-for-report', '--max-pages-per-board',
    '--preselection-model', '--analysis-model'
)
$script:JobFinderFlags = @(
    '-h', '--help', '--version', '--cli', '--web', '--host', '--port', '--no-browser',
    '--profile', '--websites', '--offers-to-scrape', '--batch', '--offers-in-report', '--offers-in-list',
    '--min-offers-for-report', '--max-pages-per-board', '--preselection-model', '--analysis-model'
)
$script:JobFinderConfigActions = @('list', 'get', 'set', 'reset')
$script:JobFinderConfigKeys = @(
    'offers_to_scrape', 'batch', 'offers_in_report', 'offers_in_list', 'min_offers_for_report', 'max_pages_per_board',
    'offer_cache_dir', 'llm.preselection_model', 'llm.analysis_model', 'websites',
    'search_filters.min_salary_pln', 'search_filters.seniority', 'search_filters.contract_types',
    'search_filters.required_keywords', 'search_filters.excluded_keywords', 'search_filters.excluded_companies',
    'criteria.stanowisko.mode', 'criteria.stanowisko.weight',
    'criteria.technologie.mode', 'criteria.technologie.weight', 'criteria.technologie.match_mode', 'criteria.technologie.min_match',
    'criteria.wynagrodzenie.mode', 'criteria.wynagrodzenie.weight',
    'criteria.lokalizacja.mode', 'criteria.lokalizacja.weight',
    'criteria.tryb_pracy.mode', 'criteria.tryb_pracy.weight',
    'criteria.preferencje.mode', 'criteria.preferencje.weight',
    'criteria.seniority.mode', 'criteria.seniority.weight',
    'criteria.contract_types.mode', 'criteria.contract_types.weight',
    'criteria.required_keywords.mode', 'criteria.required_keywords.weight',
    'criteria.excluded_keywords.mode', 'criteria.excluded_keywords.weight',
    'criteria.excluded_companies.mode', 'criteria.excluded_companies.weight'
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
        } elseif ($wordToComplete -eq '') {
            $candidates = $script:JobFinderCommands + $script:JobFinderFlags
        } else {
            $candidates = $script:JobFinderCommands
        }
    } else {
        $cmd = $tokens[1].ToLowerInvariant()
        switch ($cmd) {
            { $_ -in 'help', 'version', 'doctor' } {
                $candidates = @('-h', '--help')
            }
            'update' {
                $candidates = @('--dry-run', '--force', '-h', '--help')
            }
            { $_ -in 'web', '--web' } {
                $candidates = @('--host', '--port', '--no-browser', '-h', '--help')
            }
            'config' {
                if ($wordToComplete.StartsWith('-')) {
                    $candidates = @('-h', '--help')
                } elseif ($argIdx -eq 2) {
                    $candidates = $script:JobFinderConfigActions
                } elseif ($argIdx -eq 3 -and $tokens.Count -ge 3) {
                    $act = $tokens[2].ToLowerInvariant()
                    if ($act -eq 'reset') {
                        $candidates = $script:JobFinderConfigKeys + @('all')
                    } elseif ($act -in 'get', 'set') {
                        $candidates = $script:JobFinderConfigKeys
                    }
                } elseif ($argIdx -eq 4 -and $tokens.Count -ge 4 -and $tokens[2] -ieq 'set') {
                    if ($tokens[3] -like 'criteria.*.mode') {
                        $candidates = @('preference', 'mandatory')
                    } elseif ($tokens[3] -eq 'criteria.technologie.match_mode') {
                        $candidates = @('any', 'min', 'all')
                    } elseif ($tokens[3] -like 'llm.*') {
                        $candidates = @('fast', 'strong')
                    }
                }
            }
            default {
                $prev = if ($isNewArg) {
                    if ($tokens.Count -ge 1) { $tokens[$tokens.Count - 1] } else { '' }
                } else {
                    if ($tokens.Count -ge 2) { $tokens[$tokens.Count - 2] } else { '' }
                }
                if ($prev -in '--preselection-model', '--analysis-model') {
                    $candidates = @('fast', 'strong')
                } else {
                    $candidates = $script:JobFinderPipelineFlags
                }
            }
        }
    }

    $candidates | Where-Object { $_ -like "$wordToComplete*" } | ForEach-Object {
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }
}
