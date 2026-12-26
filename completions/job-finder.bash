# Bash completion for job-finder / jobFinder

_job_finder_completions() {
  local cur prev cmd
  COMPREPLY=()
  cur="${COMP_WORDS[COMP_CWORD]:-}"
  prev=""
  if (( COMP_CWORD > 0 )); then
    prev="${COMP_WORDS[COMP_CWORD-1]:-}"
  fi

  local commands="help version update doctor config web"
  local pipeline_flags="-h --help --cli --profile --websites --offers-to-scrape --batch --offers-in-report --offers-in-list --min-offers-for-report --max-pages-per-board --preselection-model --analysis-model"
  local flags="-h --help --version --cli --web --host --port --no-browser --profile --websites --offers-to-scrape --batch --offers-in-report --offers-in-list --min-offers-for-report --max-pages-per-board --preselection-model --analysis-model"
  local config_actions="list get set reset"
  local config_keys="offers_to_scrape batch offers_in_report offers_in_list min_offers_for_report max_pages_per_board offer_cache_dir llm.preselection_model llm.analysis_model websites search_filters.min_salary_pln search_filters.seniority search_filters.contract_types search_filters.required_keywords search_filters.excluded_keywords search_filters.excluded_companies criteria.stanowisko.mode criteria.stanowisko.weight criteria.technologie.mode criteria.technologie.weight criteria.technologie.match_mode criteria.technologie.min_match criteria.wynagrodzenie.mode criteria.wynagrodzenie.weight criteria.lokalizacja.mode criteria.lokalizacja.weight criteria.tryb_pracy.mode criteria.tryb_pracy.weight criteria.preferencje.mode criteria.preferencje.weight criteria.seniority.mode criteria.seniority.weight criteria.contract_types.mode criteria.contract_types.weight criteria.required_keywords.mode criteria.required_keywords.weight criteria.excluded_keywords.mode criteria.excluded_keywords.weight criteria.excluded_companies.mode criteria.excluded_companies.weight"

  if (( COMP_CWORD == 1 )); then
    if [[ "$cur" == -* ]]; then
      COMPREPLY=( $(compgen -W "$flags" -- "$cur") )
    elif [[ -z "$cur" ]]; then
      COMPREPLY=( $(compgen -W "$commands $flags" -- "$cur") )
    else
      COMPREPLY=( $(compgen -W "$commands" -- "$cur") )
    fi
    return 0
  fi

  cmd="${COMP_WORDS[1]:-}"
  case "$cmd" in
    help|version|doctor)
      COMPREPLY=( $(compgen -W "-h --help" -- "$cur") )
      ;;
    update)
      COMPREPLY=( $(compgen -W "--dry-run --force -h --help" -- "$cur") )
      ;;
    config)
      if [[ "$cur" == -* ]]; then
        COMPREPLY=( $(compgen -W "-h --help" -- "$cur") )
      elif (( COMP_CWORD == 2 )); then
        COMPREPLY=( $(compgen -W "$config_actions" -- "$cur") )
      elif (( COMP_CWORD == 3 )); then
        if [[ "${COMP_WORDS[2]:-}" == "reset" ]]; then
          COMPREPLY=( $(compgen -W "$config_keys all" -- "$cur") )
        elif [[ "${COMP_WORDS[2]:-}" == "get" || "${COMP_WORDS[2]:-}" == "set" ]]; then
          COMPREPLY=( $(compgen -W "$config_keys" -- "$cur") )
        fi
      elif (( COMP_CWORD == 4 )) && [[ "${COMP_WORDS[2]:-}" == "set" ]]; then
        if [[ "${COMP_WORDS[3]:-}" == criteria.*.mode ]]; then
          COMPREPLY=( $(compgen -W "preference mandatory" -- "$cur") )
        elif [[ "${COMP_WORDS[3]:-}" == "criteria.technologie.match_mode" ]]; then
          COMPREPLY=( $(compgen -W "any min all" -- "$cur") )
        elif [[ "${COMP_WORDS[3]:-}" == llm.* ]]; then
          COMPREPLY=( $(compgen -W "fast strong" -- "$cur") )
        fi
      fi
      ;;
    web|--web)
      COMPREPLY=( $(compgen -W "--host --port --no-browser -h --help" -- "$cur") )
      ;;
    *)
      if [[ "$prev" == "--preselection-model" || "$prev" == "--analysis-model" ]]; then
        COMPREPLY=( $(compgen -W "fast strong" -- "$cur") )
      else
        COMPREPLY=( $(compgen -W "$pipeline_flags" -- "$cur") )
      fi
      ;;
  esac
}

complete -F _job_finder_completions job-finder jobFinder
