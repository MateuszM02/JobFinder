from configuration import EMBEDDING_MAX_COUNT, OFFSET

def normalize_justjoin_salary(employment_types):
    """
    Convert JustJoin.it employmentTypes list into a readable string.
    Example output:
    "9000-14000 PLN b2b Month"
    """
    if not employment_types:
        return "unknown salary"

    parts = []
    for et in employment_types:
        frm = et.get("from")
        to = et.get("to")

        if not frm or not to:
            return "unknown salary"

        currency = et.get("currency", "")
        if currency != "PLN":
            continue

        etype = et.get("type", "")
        unit = et.get("unit", "")

        if frm and to:
            range_str = f"{int(frm)}-{int(to)} {currency}"
        else:
            range_str = currency

        parts.append(f"{range_str} {etype} {unit}")

    return " | ".join(parts)


def fetch_justjoin_jobs(send_get):
    """
    Fetch all offers from JustJoin.it in a single request.
    If max_jobs is provided, return only the first N offers.
    """

    url = "https://justjoin.it/api/candidate-api/offers"

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://justjoin.it",
        "Origin": "https://justjoin.it",
        "Connection": "keep-alive"
    }
    params = {
        "itemsCount": EMBEDDING_MAX_COUNT, # limit
        "from": OFFSET # offset
    }

    try:
       response = send_get(url, headers, params)
       data = response.json().get("data")
    except:
        print("[WARNING] Couldn't fetch JustJoin offers")
        return []

    offers = []
    for job in data:
        offers.append({
            "id": job.get("guid"),
            "firma": job.get("companyName"),
            "stanowisko": job.get("title"),
            "technologie": [s["name"] for s in job.get("requiredSkills", [])],
            "wynagrodzenie": normalize_justjoin_salary(job.get("employmentTypes")),
            "lokalizacja": job.get("city"),
            "tryb_pracy": job.get("workplaceType"),
            "link": f"https://justjoin.it/offers/{job.get('slug')}"
        })

    return offers
