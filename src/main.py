"""The six steps of a JobFinder run. Start it with the `job-finder` command (cli.py), which applies its
options to the settings first; the steps import their modules only when they run, so they see them.

What goes wrong is printed as it happens: [WARNING] when the run can go on without it (one website,
one batch, one offer page), an error that stops the run when the report could not be right without it."""
from datetime import datetime

import configuration as config
from checkpoint import CheckpointAbort, RunCheckpoint, active_checkpoint, use_checkpoint
from timing import Stopwatch

STEPS = 6
CURRENT = {"step": 0, "text": ""}  # the step running now, for the error message when something breaks
_RUN = Stopwatch()


def step(number, text):
    CURRENT.update(step=number, text=text)
    if ckpt := active_checkpoint():
        ckpt.set_step(number, text)
    print(f"\n[STEP {number}/{STEPS}] {text} (at {_RUN})")


def full_pipeline():
    from analyzer import analyze_offers
    from evaluated_cache import CACHE_TTL_DAYS, cache_db_path, record_evaluated_offers
    from file_management import load_user_profile, save_list, save_output
    from llm import LLMError, describe_totals, ensure_ai_ready, reset_totals
    from preselection import preselect_offers
    from report_checks import check_report
    from WebScrappers.web_scrapper import add_descriptions, fetch_jobs

    global _RUN
    _RUN = Stopwatch()
    CURRENT.update(step=0, text="")
    reset_totals()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")   # names both files of this run
    checkpoint = RunCheckpoint(
        stamp=stamp,
        profile_name=config.PROFILE_NAME or config.USER_PROFILE.name,
        websites=list(config.WEBSITES),
        settings={
            "offers_to_scrape": config.OFFERS_MAX_COUNT,
            "offers_in_report": config.SUMMARIZE_MAX_COUNT,
            "offers_in_list": config.LIST_MAX_COUNT,
            "min_offers_for_report": config.ANALYSIS_THRESHOLD,
            "preselection_model": config.PRESELECTION_MODEL,
            "analysis_model": config.ANALYSIS_MODEL,
            "batch": config.BATCH,
        },
    )

    with use_checkpoint(checkpoint):
        try:
            # 1. Profil i ustawienia (najpierw, żeby błąd w nich nie czekał na pobranie ofert)
            step(1, f"Reading your profile ({config.USER_PROFILE.parent.name}/{config.USER_PROFILE.name}), settings and websites")
            user_profile = load_user_profile()
            print(f"[INFO] Looking for: {user_profile['stanowisko']} ({user_profile['lokalizacja']}, {', '.join(user_profile['tryb_pracy'])})")
            print(f"[INFO] Websites: {', '.join(config.WEBSITES)}")
            listed = f", {config.LIST_MAX_COUNT} kept in all" if config.LIST_MAX_COUNT > config.SUMMARIZE_MAX_COUNT else ""
            batch = f" (batch {config.BATCH}: offers not given before)" if config.BATCH > 1 else ""
            print(f"[INFO] Settings: {config.OFFERS_MAX_COUNT} offers to scrape{batch}, {config.SUMMARIZE_MAX_COUNT} kept for the report{listed}, "
                  f"models: {config.PRESELECTION_MODEL} (preselection), {config.ANALYSIS_MODEL} (report)")
            if problem := ensure_ai_ready():   # before minutes of scraping; a logged-out CLI gets its login window
                raise RuntimeError(f"the AI is not ready, so nothing was searched: {problem}")
            print("[INFO] AI: ready (logged in)")

            # 2. Pobranie ofert
            step(2, "Fetching offers from the websites")
            offers = fetch_jobs(user_profile)
            checkpoint.record_found_offers(offers)
            if not offers:
                raise RuntimeError("no offers could be fetched from any job board (see the messages above)")

            # 3. Preselekcja przez AI – filtracja
            step(3, "Preselecting the offers closest to your profile")
            filtered_offers = preselect_offers(offers, user_profile)
            checkpoint.set_preselected_offers(filtered_offers)
            if len(filtered_offers) < config.ANALYSIS_THRESHOLD:
                raise RuntimeError(f"preselection kept {len(filtered_offers)} offers, fewer than min_offers_for_report "
                                   f"({config.ANALYSIS_THRESHOLD}): no report. Scrape more offers or lower that setting.")
            listed_only = filtered_offers[config.SUMMARIZE_MAX_COUNT:]   # offers_in_list: past the report, no summary
            filtered_offers = filtered_offers[:config.SUMMARIZE_MAX_COUNT]
            if listed_only:   # saved now, so a failure in a later step does not lose them
                save_list(listed_only, config.SUMMARIZE_MAX_COUNT + 1, stamp)

            # 4. Pełne opisy ofert
            step(4, "Reading the kept offers' full descriptions")
            checkpoint.set_described_offers(filtered_offers)
            described = add_descriptions(filtered_offers)
            if isinstance(described, list) and all(isinstance(o, dict) for o in described):
                filtered_offers = described
            checkpoint.set_described_offers(filtered_offers)
            if not any(offer["opis"] for offer in filtered_offers):
                print("[WARNING] No offer page gave a description: the report is based on the listings only")

            # 5. Analiza przez model
            step(5, "Ranking and describing the offers")
            report, result = analyze_offers(filtered_offers, user_profile)
            if report is not None:
                problems = check_report(report, filtered_offers)
                for problem in problems:
                    print(f"[WARNING] Report check: {problem}")
                print(f"[INFO] Report check: {len(report.get('raport') or [])} offers in the report, "
                      + (f"{len(problems)} problem(s) above" if problems else "everything matches the scraped offers"))
                saved_cache = record_evaluated_offers(filtered_offers, user_profile)
                if saved_cache:
                    print(f"[INFO] Evaluated cache: saved {saved_cache} offer(s) to {cache_db_path()} (kept {CACHE_TTL_DAYS} days)")

            # 6. Zapisz
            step(6, "Saving the report")
            save_output(result, stamp)

            print(f"\n[INFO] AI usage: {describe_totals()}")
            print(f"[INFO] Done in {_RUN}")
        except LLMError as e:
            checkpoint_path = checkpoint.save(e)
            raise CheckpointAbort(e, checkpoint_path) from e


if __name__ == "__main__":
    from cli import main

    raise SystemExit(main())
