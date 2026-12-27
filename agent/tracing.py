"""
agent/tracing.py: sends what the agent did to Langfuse, so we can look at it.

In Langfuse, one customer turn looks like this:

    customer-turn                          what was asked and answered
      ├── generate-response  (generation)  what the model got and said, tokens
      ├── get_tracking_details     (tool)  arguments and result
      └── generate-response  (generation)

Langfuse's own version of the OpenAI library records the generations (see
get_openai). This file records the turn and the tools.

All turns of one call are grouped by session_id.

It is OPTIONAL. Without LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY in .env, or
without the langfuse package, nothing is sent and everything else works. A problem with Langfuse must
never disturb a customer, so every function here catches its own errors.

It does not slow down the call: Langfuse sends in the background.

PRIVACY: the conversation leaves your computer. Email addresses and phone
numbers are hidden first (see _hide_private), but names and order details are
not.
"""

import contextlib
import functools
import logging
import os
import re
import sys

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d \-]{8,}\d")
BEARER = re.compile(r"(?i)(bearer\s+[A-Za-z0-9._~-]+)")
PRIVATE_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "deepgram_api_key",
    "groq_api_key",
    "langfuse_public_key",
    "langfuse_secret_key",
    "password",
    "secret",
    "token"
}


# Called by Langfuse for everything before it is sent
def _hide_private(*, data, **kwargs):

    if isinstance(data, str):
        return BEARER.sub(
            "[redacted]",
            PHONE.sub(
                "[phone]",
                EMAIL.sub("[email]", data)
            )
        )

    if isinstance(data, dict):
        return {
            key: (
                "[redacted]"
                if key.lower().replace("-", "_") in PRIVATE_KEYS
                else _hide_private(data=value)
            )
            for key, value in data.items()
        }

    if isinstance(data, (list, tuple)):
        return [_hide_private(data=value) for value in data]

    return data


# The Langfuse client, or None when it is not set up. lru_cache runs this only
# once and then remembers the answer.
@functools.lru_cache(maxsize=1)
def get_client():

    if not (
        os.getenv("LANGFUSE_PUBLIC_KEY")
        and os.getenv("LANGFUSE_SECRET_KEY")
    ):
        return None

    try:
        from langfuse import Langfuse

        return Langfuse(mask=_hide_private)

    except Exception:
        logger.exception("Langfuse could not start, so nothing is recorded")
        return None


# The OpenAI library. With Langfuse, this is Langfuse's version of it: it works
# the same, and also records every request to the model.
def get_openai():

    if get_client() is not None:
        try:
            from langfuse.openai import openai

            return openai
        except Exception:
            logger.exception("Model requests are not recorded in Langfuse")

    import openai

    return openai


# Put @_never_fail above a function: an error is logged and not passed on
def _never_fail(function):

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except Exception:
            logger.warning("Recording in Langfuse failed", exc_info=True)
            return None

    return wrapper


# One tool
class Step:

    def __init__(self, observation=None):
        self.observation = observation

    @_never_fail
    def end(self, output=None, error=None):

        if not self.observation:
            return

        details = {"output": output}

        if error:
            details["level"] = "ERROR"
            details["status_message"] = str(error)

        self.observation.update(**details)
        self.observation.end()


# One customer turn
class Turn:

    def __init__(self, user_message, customer_id, session_id=None):
        self.root = None
        self.trace_id = None

        # Langfuse adds these to everything recorded inside _with_attributes
        self.attributes = {
            "user_id": str(customer_id),
            "session_id": str(session_id) if session_id else None,
            "trace_name": "customer-turn",
            "tags": ["voice-support", "groq"],
            "metadata": {"feature": "voice-support"}
        }
        self._start(user_message)

    @_never_fail
    def _start(self, user_message):

        client = get_client()

        if client is None:
            return

        with self._with_attributes():
            self.root = client.start_observation(
                name="customer-turn",
                as_type="agent",
                input=user_message
            )

        self.trace_id = self.root.trace_id

    # Keep this "with" block short, and never put a yield inside it. If the
    # customer hangs up at a yield, Python may close the block in another task,
    # and Langfuse then reports an error.
    def _with_attributes(self):

        from langfuse import propagate_attributes

        return propagate_attributes(**self.attributes)

    # Use this around a request to the model:   with turn.recording():
    def recording(self):

        if self.root is None:
            return contextlib.nullcontext()

        return self._with_attributes()

    # Extra options for that request: its name, and which turn it belongs to.
    # Empty without Langfuse, because the normal OpenAI library refuses them.
    def request_options(self, round_number: int) -> dict:

        if self.root is None or "langfuse.openai" not in sys.modules:
            return {}

        return {
            "name": "generate-response",
            "metadata": {"round": round_number},
            "trace_id": self.trace_id,
            "parent_observation_id": self.root.id
        }

    def step(self, name, as_type, **details) -> Step:
        return self._step(name, as_type, details) or Step()

    @_never_fail
    def _step(self, name, as_type, details):

        if self.root is None:
            return None

        with self._with_attributes():
            return Step(self.root.start_observation(
                name=name,
                as_type=as_type,
                **details
            ))

    # Can be called twice: only the first time counts
    @_never_fail
    def end(self, response=None, timings=None):

        root, self.root = self.root, None

        if root:
            root.update(output=response, metadata={"timings": timings})
            root.end()


# Add a number to a turn afterwards, such as the silence the customer heard
@_never_fail
def score(trace_id, name: str, value: float):

    client = get_client()

    if client and trace_id:
        client.create_score(trace_id=trace_id, name=name, value=value)


# Send everything that is still waiting. Call it before a script ends.
@_never_fail
def flush():

    client = get_client()

    if client:
        client.flush()
