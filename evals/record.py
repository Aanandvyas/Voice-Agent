"""
evals/record.py: records the answers of the real API for the tests.

Only needed after a change to the API or the sample data. It only reads. Start
the backend with FRESH sample data (python seed.py on an empty database), then:
    python -m evals.record
"""

import asyncio
import json

from agent.backend_client import BackendClient
from evals.recorded_backend import RECORDINGS

# Which customer owns which order, see seed.py
OWNERS = {
    "1001": 1, "1004": 1,
    "1002": 2, "1007": 2,
    "1003": 3,
    "1005": 4,
    "1006": 5, "1008": 5
}


async def main():

    backend = BackendClient()
    responses = {}

    try:
        for order_number, customer_id in OWNERS.items():
            for path in (
                f"/orders/{order_number}",
                f"/tracking/{order_number}",
                f"/cancellations/{order_number}/eligibility",
                f"/refunds/{order_number}/eligibility"
            ):
                responses[path] = await backend._request(
                    "GET",
                    path,
                    customer_id
                )
    finally:
        await backend.close()

    RECORDINGS.write_text(
        json.dumps({"owners": OWNERS, "responses": responses}, indent=2),
        encoding="utf-8"
    )

    print("Recorded", len(responses), "answers in", RECORDINGS.name)


if __name__ == "__main__":
    asyncio.run(main())
