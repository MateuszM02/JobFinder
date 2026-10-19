from analyzer import analyze_offers
from configuration import ANALYSIS_THRESHOLD
from file_management import load_user_profile, save_output
from preselection import preselect_offers
from WebScrappers.web_scrapper import add_descriptions, fetch_jobs


def full_pipeline():
    # 1. Pobranie ofert i innych danych
    offers = fetch_jobs()
    if not offers:
        raise ValueError("Nie udało się pobrać ofert!")

    user_profile = load_user_profile()

    # 2. Preselekcja przez Claude – filtracja

    filtered_offers = preselect_offers(offers, user_profile)

    if len(filtered_offers) < ANALYSIS_THRESHOLD:
        print(f"[WARNING] Not enough offers to analyze for chatbot, expected at least {ANALYSIS_THRESHOLD}, got {len(filtered_offers)}")
        return

    add_descriptions(filtered_offers)

    # 3. Analiza przez model
    result = analyze_offers(filtered_offers, user_profile)

    # 4. Zapisz
    save_output(result)


if __name__ == "__main__":
    full_pipeline()
