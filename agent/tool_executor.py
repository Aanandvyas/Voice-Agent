"""
agent/tool_executor.py: the guard between the AI model and our backend.

The model only ASKS for a tool. This file decides if it runs. Treat what the
model sends like input from a stranger: it can be wrong, or a customer may have
talked it into something.

    1. customer_id comes from our session. The model cannot choose it, so it
       cannot open another customer's order.
    2. Only tools listed in self.handlers can run.
    3. The arguments are checked before use.
    4. Tools that submit something also need a clear yes from the customer
       (see confirmation.py).

execute() never raises an error. It always returns one of these:
    {"ok": True,  "data": ...}
    {"ok": False, "error": "..."}

TO ADD A TOOL, change three places: tool_definitions.py, self.handlers below,
and the instructions in prompts.py. If it changes data, also add it to
SUBMIT_ACTIONS in confirmation.py.
"""

import logging
import re

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator
)
from typing import Any

from agent.backend_client import (
    BackendClient,
    BackendAPIError
)
from agent.confirmation import SUBMIT_ACTIONS, check_confirmation

logger = logging.getLogger(__name__)


# Tool argument validation
class OrderNumberArgs(BaseModel):
    # Refuse unknown arguments, for example if the model invents customer_id
    model_config = ConfigDict(extra="forbid")

    # Only letters, digits, - and _. Something like ".." would change the URL
    # and reach a different endpoint.
    order_number: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Z0-9_-]+$"
    )

    # Runs before the checks above. Speech to text can write the same number in
    # many ways: "1 0 0 1", "1,001", "#1001", "1-0-0-1". The database only finds
    # an exact match, so all of these become "1001".
    @field_validator("order_number", mode="before")
    @classmethod
    def clean_order_number(cls, value):
        # The model sometimes sends a number instead of text. (True also counts
        # as an int in Python, so leave that out.)
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)

        if not isinstance(value, str):
            return value

        digits = re.sub(r"[\s,.#-]", "", value)

        if digits.isdigit():
            return digits

        return value.strip().upper()


# The submit tools can also pass on why the customer wants this
class SubmitArgs(OrderNumberArgs):
    reason: str | None = Field(default=None, max_length=500)


class ToolExecutor:

    def __init__(self, backend: BackendClient):
        self.backend = backend

        # Only explicitly registered tools can execute
        self.handlers = {
            "get_order_details": self.backend.get_order_details,
            "get_tracking_details": self.backend.get_tracking_details,
            "check_cancellation_eligibility":
                self.backend.check_cancellation_eligibility,
            "check_refund_eligibility":
                self.backend.check_refund_eligibility,
            "submit_cancellation_request":
                self.backend.submit_cancellation_request,
            "submit_refund_request":
                self.backend.submit_refund_request
        }

    # messages is the conversation so far. Only the submit tools need it. If it
    # is missing, they refuse.
    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        customer_id: int,
        messages: list | None = None
    ) -> dict:

        # Step 1: Verify customer context
        # type() and not isinstance(), because True also counts as an int
        if type(customer_id) is not int or customer_id <= 0:
            return {
                "ok": False,
                "error": "Valid customer context is required."
            }

        # Step 2: Check whether tool is registered
        handler = self.handlers.get(tool_name)

        if handler is None:
            return {
                "ok": False,
                "error": f"Tool '{tool_name}' is not allowed."
            }

        # Step 3: Validate arguments
        action = SUBMIT_ACTIONS.get(tool_name)
        args_model = SubmitArgs if action else OrderNumberArgs

        try:
            validated = args_model.model_validate(arguments)

        except ValidationError as exc:
            return {
                "ok": False,
                "error": "Invalid tool arguments.",
                "details": exc.errors()
            }

        # Step 4: Something that changes data needs a clear yes
        if action:

            problem = check_confirmation(
                action,
                validated.order_number,
                messages
            )

            if problem:
                return problem

            return await self._submit(handler, validated, customer_id)

        # Step 5: Execute the selected backend function
        try:
            result = await handler(
                order_number=validated.order_number,
                customer_id=customer_id
            )

            return {
                "ok": True,
                "data": result
            }

        except BackendAPIError as exc:
            return {
                "ok": False,
                "error": str(exc)
            }

        except Exception:
            # The model gets a general message, the details go to the log
            logger.exception("Tool '%s' failed", tool_name)

            return {
                "ok": False,
                "error": "An unexpected tool execution error occurred."
            }

    # Send a cancellation or refund request. Only called after check_confirmation.
    async def _submit(self, handler, validated: SubmitArgs, customer_id: int):

        try:
            result = await handler(
                order_number=validated.order_number,
                customer_id=customer_id,
                confirmed=True,
                reason=validated.reason
            )

        except Exception:
            logger.exception("Could not submit the request")

            # If the answer got lost, the request may still have been saved. So
            # do not say that it failed: a new check shows what happened.
            return {
                "ok": False,
                "error": (
                    "It is not certain if the request was sent. Check the "
                    "eligibility again: if a request is already open, it was "
                    "sent."
                )
            }

        # The backend answers 200 also when it refuses. Only a saved request has
        # an id. The model gets a clear True or False, and not the id itself.
        data = {
            "order_number": result["order_number"],
            "request_sent": result["request_id"] is not None,
            "message": result["message"]
        }

        if result.get("requested_amount") is not None:
            data["requested_amount"] = result["requested_amount"]

        return {
            "ok": True,
            "data": data
        }
