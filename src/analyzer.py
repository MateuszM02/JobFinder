import json
import time

from configuration import ANALYSIS_MODEL, SYSTEM_PROMPT
from file_management import load_from_file


def analyze_offers(client, offers, user_profile):
    system_prompt = load_from_file(SYSTEM_PROMPT)

    print(f"[DEBUG] Sending OpenAI API request to analyze {len(offers)} offers")
    start_time = time.perf_counter()

    response = client.responses.create(
        model=ANALYSIS_MODEL,
        input=[
            {"role": "system",
             "content": system_prompt
            },
            {"role": "user",
             "content": json.dumps({
                "user_profile": user_profile,
                "offers": offers
            })}
        ]
    )

    duration = time.perf_counter() - start_time

    total = response.usage.total_tokens
    input = response.usage.input_tokens
    output = response.usage.output_tokens

    print(f"[INFO] Total tokens used for {len(offers)} offer analysis: {total} (input: {input}, output: {output})")
    print(f"[INFO] OpenAI analysis took {duration:.2f} seconds")

    return response.output_text
