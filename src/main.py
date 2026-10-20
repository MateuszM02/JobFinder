import time

from analyzer import analyze_offers
from configuration import ANALYSIS_THRESHOLD, SETTINGS_FILE, USER_PROFILE
from file_management import load_user_profile, save_output
from preselection import preselect_offers
from WebScrappers.web_scrapper import add_descriptions, fetch_jobs

STEPS = 6


def step(number, text):
    print(f"\n[STEP {number}/{STEPS}] {text}")


def full_pipeline():
    start_time = time.perf_counter()

    # 1. Profil i ustawienia (najpierw, żeby błąd w nich nie czekał na pobranie ofert)
    step(1, f"Reading your profile ({USER_PROFILE.parent.name}/{USER_PROFILE.name}) and settings ({SETTINGS_FILE.name})")
    user_profile = load_user_profile()
    print(f"[INFO] Looking for: {user_profile['stanowisko']} ({user_profile['lokalizacja']}, {user_profile['tryb_pracy']})")

    # 2. Pobranie ofert
    step(2, "Fetching offers from the job boards")
    offers = fetch_jobs()
    if not offers:
        raise ValueError("Nie udało się pobrać ofert!")

    # 3. Preselekcja przez Claude – filtracja
    step(3, "Preselecting the offers closest to your profile")
    filtered_offers = preselect_offers(offers, user_profile)

    if len(filtered_offers) < ANALYSIS_THRESHOLD:
        print(f"[WARNING] Not enough offers to analyze for chatbot, expected at least {ANALYSIS_THRESHOLD}, got {len(filtered_offers)}")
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

    print(f"\n[INFO] Done in {(time.perf_counter() - start_time) / 60:.1f} min")


if __name__ == "__main__":
    full_pipeline()
