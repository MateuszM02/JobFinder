# import time
# import numpy as np

# from configuration import EMBED_MODEL, EMBEDDING_THRESHOLD, SUMMARIZE_MAX_COUNT


# def embed(client, text):
#     response = client.embeddings.create(
#         model=EMBED_MODEL,
#         input=text
#     )

#     return np.array(response.data[0].embedding), response.usage.total_tokens


# def similarity(a, b):
#     return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))


# def filter_offers_by_embedding(client, offers, profile):
#     # 1. Jednolity embedding profilu — tylko wartości, w tej samej kolejności
#     profile_text = " ".join([
#         profile["stanowisko"],
#         " ".join(profile["technologie"]),
#         profile["wynagrodzenie"],
#         profile["lokalizacja"],
#         profile["tryb_pracy"]
#     ])

#     print(f"[DEBUG] Sending OpenAI API request to analyze {len(offers)} offers")
#     start_time = time.perf_counter()

#     profile_emb, tokens_used = embed(client, profile_text)

#     filtered = []
#     filtered_count = 0
#     total_tokens_used = tokens_used

#     for offer in offers:
#         # 2. Jednolity embedding oferty — te same pola, ta sama kolejność
#         offer_text = " ".join([
#             offer["stanowisko"],
#             " ".join(offer["technologie"]),
#             offer["wynagrodzenie"],
#             offer["lokalizacja"],
#             offer["tryb_pracy"]
#         ])

#         offer_emb, tokens_used = embed(client, offer_text)
#         score = similarity(profile_emb, offer_emb)

#         total_tokens_used += tokens_used

#         if score >= EMBEDDING_THRESHOLD:
#             filtered.append(offer)
#             filtered_count += 1

#             if filtered_count >= SUMMARIZE_MAX_COUNT:
#                 break

#     duration = time.perf_counter() - start_time

#     print(f"[INFO] Embeddings retained {len(filtered)}/{len(offers)} offers and used {total_tokens_used} tokens.")
#     print(f"[INFO] OpenAI embeddings took {duration:.2f} seconds")

#     return filtered


import math
import numpy as np
import asyncio
import time

from configuration import EMBED_MODEL, EMBEDDING_THRESHOLD, SUMMARIZE_MAX_COUNT


# -----------------------------
# 1. Async embedding
# -----------------------------
async def embed_async(client, texts):
    if isinstance(texts, str):
        texts = [texts]

    loop = asyncio.get_running_loop()

    # Run the blocking API call in a thread
    response = await loop.run_in_executor(
        None,
        lambda: client.embeddings.create( model=EMBED_MODEL, input=texts )
    )

    embeddings = [
        np.array(item.embedding)
        for item in response.data
    ]

    return embeddings, response.usage.total_tokens


# -----------------------------
# 2. Cosine similarity
# -----------------------------
def similarity(a, b):
    return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))


# -----------------------------
# 3. Dynamic batch size (no ifs)
# -----------------------------
def dynamic_batch_size(n):
    return math.ceil(4 * math.sqrt(n))


# -----------------------------
# 4. Main filtering function
# -----------------------------
async def filter_offers_by_embedding_async(client, offers, profile):
    profile_text = " ".join([
        profile["stanowisko"],
        " ".join(profile["technologie"]),
        profile["wynagrodzenie"],
        profile["lokalizacja"],
        profile["tryb_pracy"]
    ])

    # Embed profile
    profile_emb_list, total_tokens_used = await embed_async(client, profile_text)
    profile_emb = profile_emb_list[0]

    # Dynamic batching
    n = len(offers)
    batch_size = dynamic_batch_size(n)

    print(f"[DEBUG] Offers: {n}, dynamic batch size: {batch_size}")

    start_time = time.perf_counter()

    filtered = []
    filtered_count = 0
    embedded_count = 0

    # Process batches
    for i in range(0, n, batch_size):
        batch = offers[i:i + batch_size]

        batch_texts = [
            " ".join([
                offer["stanowisko"],
                " ".join(offer["technologie"]),
                offer["wynagrodzenie"],
                offer["lokalizacja"],
                offer["tryb_pracy"]
            ])
            for offer in batch
        ]

        batch_embs, tokens_used = await embed_async(client, batch_texts)
        total_tokens_used += tokens_used

        for offer, emb in zip(batch, batch_embs):
            score = similarity(profile_emb, emb)
            embedded_count += 1

            if score >= EMBEDDING_THRESHOLD:
                filtered.append(offer)
                filtered_count += 1

                if filtered_count >= SUMMARIZE_MAX_COUNT:
                    break

        if filtered_count >= SUMMARIZE_MAX_COUNT:
            break

    duration = time.perf_counter() - start_time

    print(f"[INFO] Embeddings retained {filtered_count}/{len(offers)} offers.")
    print(f"[INFO] Total tokens used: {total_tokens_used}")
    print(f"[INFO] Async embedding took {duration:.2f} seconds")

    return filtered

# -----------------------------
# 5. Embeddings wrapper
# -----------------------------
def filter_offers_by_embedding(client, offers, user_profile):
    return asyncio.run(filter_offers_by_embedding_async(client, offers, user_profile))
