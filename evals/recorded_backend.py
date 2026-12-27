"""
evals/recorded_backend.py: a pretend backend for the tests.

It answers with recordings of the real API (recorded_responses.json). So a test
always gets the same data, needs no database, and can never send a real
cancellation. Everything else is the real code: the agent, the tools and
confirmation.py.

If you change the API or the sample data, make new recordings:
    python -m evals.record
"""

import json

from pathlib import Path

from agent.backend_client import BackendAPIError, BackendClient

RECORDINGS = Path(__file__).with_name("recorded_responses.json")

SENT_MESSAGES = {
    "cancellation": "Cancellation request recorded successfully. "
                    "The order has not yet been cancelled.",
    "refund": "Refund request recorded successfully. "
              "The money has not yet been refunded."
}

OPEN_MESSAGES = {
    "cancellation": "You have already asked to cancel this order, "
                    "and that request is still open.",
    "refund": "You have already asked for a refund on this order, "
              "and that request is still open."
}


class RecordedBackend(BackendClient):

    def __init__(self, broken: bool = False):
        # No super().__init__(): that would open a real connection
        data = json.loads(RECORDINGS.read_text(encoding="utf-8"))

        self.owners = data["owners"]
        self.responses = data["responses"]
        self.broken = broken
        self.sent = []  # (action, order number)

    async def close(self):
        pass

    # All methods of BackendClient go through _request, so this is enough
    async def _request(self, method, path, customer_id, body=None):

        if self.broken:
            raise BackendAPIError("Could not connect to the backend API.")

        kind, order_number = path.strip("/").split("/")[:2]

        if self.owners.get(order_number) != customer_id:
            raise BackendAPIError("HTTP 404: Order not found")

        if kind in ("orders", "tracking"):
            return self.responses[path]

        action = kind.removesuffix("s")
        check = self.responses[f"/{kind}/{order_number}/eligibility"]

        if (action, order_number) in self.sent:
            check = {
                "order_number": order_number,
                "eligible": False,
                "reason": OPEN_MESSAGES[action]
            }

            if action == "refund":
                check |= {
                    "payment_id": None,
                    "policy_id": None,
                    "requested_amount": None
                }

        if method == "GET":
            return check

        if check["eligible"]:
            self.sent.append((action, order_number))
            result = {
                "order_number": order_number,
                "request_id": len(self.sent),
                "status": (
                    "confirmed" if action == "cancellation" else "submitted"
                ),
                "message": SENT_MESSAGES[action]
            }
        else:
            result = {
                "order_number": order_number,
                "request_id": None,
                "status": "not_eligible",
                "message": check["reason"]
            }

        if action == "refund":
            result["requested_amount"] = check["requested_amount"]

        return result
