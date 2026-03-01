import aiohttp
import asyncio
from bs4 import BeautifulSoup
from pathlib import PurePosixPath
import requests

from configuration import TIMEOUT
from WebScrappers.bulldogjob import fetch_bulldog_jobs
from WebScrappers.just_join import fetch_justjoin_jobs

def send_get(url, headers, params):
    try:
        response = requests.get(url=url, headers=headers, params=params)
        response.raise_for_status()
        return response
    except requests.HTTPError as e:
        print(f"[ERROR] GET HTTP error: {repr(e)}")
        if e.response is not None:
            print(f"[ERROR] Status: {e.response.status_code}")
            print(f"[ERROR] Body: {e.response.text[:500]}")
        raise
    except Exception as e:
        print(f"[ERROR] GET request failed: {repr(e)}")
        raise


def send_post(url, headers, payload):
    try:
        response = requests.post(url=url, headers=headers, json=payload, timeout=TIMEOUT)
        response.raise_for_status()
        return response
    except requests.HTTPError as e:
        print(f"[ERROR] POST HTTP error: {repr(e)}")
        if e.response is not None:
            print(f"[ERROR] Status: {e.response.status_code}")
            print(f"[ERROR] Body: {e.response.text[:500]}")
        raise
    except Exception as e:
        print(f"[ERROR] POST request failed: {repr(e)}")
        raise


def fetch_jobs():
    return fetch_bulldog_jobs(send_post)


async def fetch_description(session, offer):
    link = offer["link"]
    offer_id = PurePosixPath(link).name
    url = f"https://justjoin.it/api/candidate-api/offers/{offer_id}"

    try:
        async with session.get(url, timeout=TIMEOUT) as resp:
            data = await resp.json()
            html = data.get("body", "")
    except:
        offer["opis"] = ""
        return offer

    soup = BeautifulSoup(html, "html.parser")
    offer["opis"] = soup.get_text(separator="\n").strip()
    return offer


async def add_descriptions_async(offers):
    connector = aiohttp.TCPConnector(limit=20)  # up to 20 parallel connections
    timeout = aiohttp.ClientTimeout(total=TIMEOUT)

    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        tasks = [fetch_description(session, offer) for offer in offers]
        return await asyncio.gather(*tasks)


def add_descriptions(offers):
    return asyncio.run(add_descriptions_async(offers))
