from openai import OpenAI

from analyzer import analyze_offers
from configuration import ANALYSIS_THRESHOLD, OPENAI_API_KEY_FILE
from embeddings import filter_offers_by_embedding
from file_management import load_from_file, load_user_profile, save_output
from WebScrappers.web_scrapper import add_descriptions, fetch_jobs


def full_pipeline():
    # 1. Pobranie ofert i innych danych
    offers = fetch_jobs()
    if not offers:
        raise ValueError("Nie udało się pobrać ofert!")

    client = OpenAI(api_key=load_from_file(OPENAI_API_KEY_FILE))
    user_profile = load_user_profile()

    # 2. Embedding – filtracja

    filtered_offers = filter_offers_by_embedding(client, offers, user_profile)

    if len(filtered_offers) < ANALYSIS_THRESHOLD:
        print(f"[WARNING] Not enough offers to analyze for chatbot, expected at least {ANALYSIS_THRESHOLD}, got {len(filtered_offers)}")
        return

    add_descriptions(filtered_offers)

    # 3. Analiza przez model
    result = analyze_offers(client, filtered_offers, user_profile)

    # 4. Zapisz
    save_output(result)


if __name__ == "__main__":
    full_pipeline()
