"""
agent/backend_client.py: calls our own FastAPI backend over HTTP.

The backend must be running (uvicorn main:app), at the address given by
BACKEND_API_URL in .env. There is one method per endpoint.

async / await: while we wait for an answer, Python can do other work, such as
handling the audio of the call.

Every problem becomes a BackendAPIError, so other files only need to handle
one kind of error.
"""

import os
import httpx

from dotenv import load_dotenv
from typing import Any
from urllib.parse import quote


load_dotenv()

BACKEND_API_URL = os.getenv(
    "BACKEND_API_URL"
)


class BackendAPIError(Exception):
    pass


class BackendClient:

    def __init__(self):
        if not BACKEND_API_URL:
            raise ValueError(
                "BACKEND_API_URL is missing from environment variables."
            )

        self.base_url = BACKEND_API_URL.rstrip("/")

        # One client for the whole call, so the connection is reused. uvicorn
        # closes an idle connection after 5 seconds. We stop using it after 4,
        # so we never send a request just as it is being closed.
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=10.0,
            limits=httpx.Limits(keepalive_expiry=4.0)
        )

    # Call this once at the end, when the backend is no longer needed
    async def close(self):
        await self.client.aclose()

    # Shared by all methods below. The _ means: only for use inside this class.
    async def _request(
        self,
        method: str,
        path: str,
        customer_id: int,
        body: dict | None = None
    ) -> dict[str, Any]:

        try:
            response = await self.client.request(
                method=method,
                url=path,
                params={
                    "customer_id": customer_id
                },
                json=body
            )

        except httpx.TimeoutException as exc:
            raise BackendAPIError(
                "Backend API request timed out."
            ) from exc

        except httpx.RequestError as exc:
            raise BackendAPIError(
                "Could not connect to the backend API."
            ) from exc

        try:
            result = response.json()
        except ValueError:
            result = {"detail": response.text}

        # is_error is True for every 4xx and 5xx answer
        if response.is_error:
            detail = (
                result.get("detail", "Unknown API error")
                if isinstance(result, dict)
                else result
            )

            raise BackendAPIError(
                f"HTTP {response.status_code}: {detail}"
            )

        return result

    # quote() makes text safe inside a URL. Without it, a / in the order number
    # would change which endpoint is called.

    # 1. Get order details
    async def get_order_details(
        self,
        order_number: str,
        customer_id: int
    ):
        return await self._request(
            "GET",
            f"/orders/{quote(order_number, safe='')}",
            customer_id
        )

    # 2. Get tracking details
    async def get_tracking_details(
        self,
        order_number: str,
        customer_id: int
    ):
        return await self._request(
            "GET",
            f"/tracking/{quote(order_number, safe='')}",
            customer_id
        )

    # 3. Check cancellation eligibility
    async def check_cancellation_eligibility(
        self,
        order_number: str,
        customer_id: int
    ):
        return await self._request(
            "GET",
            f"/cancellations/{quote(order_number, safe='')}/eligibility",
            customer_id
        )

    # 4. Submit cancellation request
    async def submit_cancellation_request(
        self,
        order_number: str,
        customer_id: int,
        confirmed: bool,
        reason: str | None = None
    ):
        return await self._request(
            "POST",
            f"/cancellations/{quote(order_number, safe='')}/requests",
            customer_id,
            {
                "confirmed": confirmed,
                "reason": reason
            }
        )

    # 5. Check refund eligibility
    async def check_refund_eligibility(
        self,
        order_number: str,
        customer_id: int
    ):
        return await self._request(
            "GET",
            f"/refunds/{quote(order_number, safe='')}/eligibility",
            customer_id
        )

    # 6. Submit refund request
    async def submit_refund_request(
        self,
        order_number: str,
        customer_id: int,
        confirmed: bool,
        reason: str | None = None
    ):
        return await self._request(
            "POST",
            f"/refunds/{quote(order_number, safe='')}/requests",
            customer_id,
            {
                "confirmed": confirmed,
                "reason": reason
            }
        )
