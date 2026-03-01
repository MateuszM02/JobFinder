import asyncio
import aiohttp
import math
from configuration import EMBEDDING_MAX_COUNT


GRAPHQL_URL = "https://bulldogjob.pl/graphql"
PER_PAGE_LIMIT = 50          # backend hard limit
MAX_CONCURRENT_REQUESTS = 10 # do not overload server

CITY_FILTER = {"city": ["Wrocław", "Remote"]}


QUERY = """
query searchJobs($page: Int, $perPage: Int, $filters: JobFilters, $order: JobsSearchOrderBy, $language: LocaleEnum, $country: String, $boostWhere: BoostWhere, $exclude: [ID!]) {
  searchJobs(
    page: $page
    perPage: $perPage
    filters: $filters
    order: $order
    language: $language
    country: $country
    boostWhere: $boostWhere
    exclude: $exclude
  ) {
    totalCount
    nodes {
      id
      company { name logo { url(style: "list") } }
      denominatedSalaryLong { money currency hidden }
      environment { remotePossible }
      redirectTo
      city
      experienceLevel
      employmentType
      position
      remote
      technologyTags
      contractB2b
      contractEmployment
      contractOther
      locale
    }
  }
}
"""


def normalize_bulldog_salary(salary):
    if not salary or salary.get("hidden"):
        return "unknown salary"
    money = salary.get("money")
    currency = salary.get("currency", "")
    if not money:
        return "unknown salary"
    return f"{money} {currency}"


def fetch_first_page(send_post):
    """Fetch first page synchronously to get totalCount."""
    variables = {
        "page": 1,
        "perPage": PER_PAGE_LIMIT,
        "filters": CITY_FILTER,
        "language": "pl",
        "country": "PL"
    }

    headers = {
        "User-Agent": "Mozilla/5.0",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

    response = send_post(GRAPHQL_URL, headers, {"query": QUERY, "variables": variables})
    response.raise_for_status()

    data = response.json()
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")

    root = data["data"]["searchJobs"]
    return root["totalCount"], root["nodes"]


async def fetch_page_async(session, page):
    """Fetch a single page asynchronously."""
    payload = {
        "query": QUERY,
        "variables": {
            "page": page,
            "perPage": PER_PAGE_LIMIT,
            "filters": CITY_FILTER,
            "language": "pl",
            "country": "PL"
        }
    }

    async with session.post(GRAPHQL_URL, json=payload) as resp:
        if resp.status != 200:
            print(f"[WARNING] Page {page} failed: HTTP {resp.status}")
            return []

        data = await resp.json()
        if "errors" in data:
            print(f"[WARNING] GraphQL errors on page {page}: {data['errors']}")
            return []

        return data["data"]["searchJobs"]["nodes"]


async def fetch_remaining_pages(total_count):
    """Fetch remaining pages asynchronously with concurrency limit."""
    pages_needed = math.ceil(total_count / PER_PAGE_LIMIT)
    pages_needed = min(pages_needed, math.ceil(EMBEDDING_MAX_COUNT / PER_PAGE_LIMIT))

    if pages_needed <= 1:
        return []

    print(f"[INFO] Bulldogjob: fetching {pages_needed} pages asynchronously")

    connector = aiohttp.TCPConnector(limit=MAX_CONCURRENT_REQUESTS)
    timeout = aiohttp.ClientTimeout(total=20)

    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        tasks = [
            fetch_page_async(session, page)
            for page in range(2, pages_needed + 1)
        ]
        results = await asyncio.gather(*tasks)

    # flatten
    offers = []
    for r in results:
        offers.extend(r)

    return offers


def fetch_bulldog_jobs(send_post):
    """Main entry point: fetch EMBEDDING_MAX_COUNT offers asynchronously."""

    try:
        total_count, first_page = fetch_first_page(send_post)
    except Exception as e:
        print(f"[ERROR] Bulldogjob first page failed: {repr(e)}")
        return []

    print(f"[INFO] Bulldogjob total offers: {total_count}")

    # async fetch remaining pages
    remaining = asyncio.run(fetch_remaining_pages(total_count))

    all_nodes = first_page + remaining
    all_nodes = all_nodes[:EMBEDDING_MAX_COUNT]

    # normalize
    offers = []
    for job in all_nodes:
        company = job.get("company") or {}
        offers.append({
            "id": job.get("id"),
            "firma": company.get("name", ""),
            "stanowisko": job.get("position"),
            "technologie": job.get("technologyTags") or [],
            "wynagrodzenie": normalize_bulldog_salary(job.get("denominatedSalaryLong")),
            "lokalizacja": job.get("city"),
            "tryb_pracy": "remote" if job.get("remote") else "office",
            "link": job.get("redirectTo") or f"https://bulldogjob.pl/companies/jobs/{job.get('id')}"
        })

    return offers
