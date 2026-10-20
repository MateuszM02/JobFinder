"""The six steps of a JobFinder run. Start it with the `job-finder` command (cli.py), which applies its
options to the settings first; the steps import their modules only when they run, so they see them."""
import configuration as config
from timing import Stopwatch

STEPS = 6


def step(number, text):
    print(f"\n[STEP {number}/{STEPS}] {text}")


def full_pipeline():
    from analyzer import analyze_offers  # noqa: PLC0415
    from file_management import load_user_profile, save_output  # noqa: PLC0415
    from preselection import preselect_offers  # noqa: PLC0415
    from WebScrappers.web_scrapper import add_descriptions, fetch_jobs  # noqa: PLC0415

    watch = Stopwatch()

    # 1. Profil i ustawienia (najpierw, żeby błąd w nich nie czekał na pobranie ofert)
    step(1, f"Reading your profile ({config.USER_PROFILE.parent.name}/{config.USER_PROFILE.name}), settings and websites")
    user_profile = load_user_profile()
    print(f"[INFO] Looking for: {user_profile['stanowisko']} ({user_profile['lokalizacja']}, {user_profile['tryb_pracy']})")
    print(f"[INFO] Websites: {', '.join(website['name'] for website in config.WEBSITES)}")

    # 2. Pobranie ofert
    step(2, "Fetching offers from the websites")
    offers = fetch_jobs()
    if not offers:
        raise RuntimeError("no offers could be fetched from any job board (see the messages above)")

    # 3. Preselekcja przez Claude – filtracja
    step(3, "Preselecting the offers closest to your profile")
    filtered_offers = preselect_offers(offers, user_profile)

    if len(filtered_offers) < config.ANALYSIS_THRESHOLD:
        print(f"[WARNING] Not enough offers to analyze for chatbot, expected at least {config.ANALYSIS_THRESHOLD}, got {len(filtered_offers)}")
        return

    # 4. Pełne opisy ofert
    step(4, "Reading the kept offers' full descriptions")
    add_descriptions(filtered_offers)

    # 5. Analiza przez model
    step(5, "Ranking and describing the offers")
    result = analyze_offers(filtered_offers, user_profile)

    # 6. Zapisz
    step(6, "Saving the report")
    save_output(result)

    print(f"\n[INFO] Done in {watch}")


if __name__ == "__main__":
    from cli import main  # noqa: PLC0415

    raise SystemExit(main())
