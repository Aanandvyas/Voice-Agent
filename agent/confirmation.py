"""
agent/confirmation.py: did the customer really say yes?

Submitting a cancellation or refund is the only thing the agent can do that has
consequences. The prompt tells the model to ask first, but a model can make
mistakes or be talked into something. So the CODE checks it as well, by looking
at the conversation itself.

ALL of this must be true before a request is sent:

    1. In the turn just before, a tool found that this order can be cancelled
       (or refunded).
    2. That was the only thing offered. After two offers, it would not be clear
       what the "yes" was for.
    3. The agent then asked a question.
    4. The customer's answer is a clear yes: a word like "yes", no word like
       "no" or "wait", and not a question.

Example that is accepted:
    customer  Can I cancel order 1001?
    agent     (checks: eligible) Yes. Shall I send the cancellation request?
    customer  Yes, please.
    agent     (submits)

If we are not sure, we ask again. Asking once too often is a small problem.
Cancelling an order by accident is a big one.
"""

import json


# Which tool looks, and which tool submits
CHECK_ACTIONS = {
    "check_cancellation_eligibility": "cancellation",
    "check_refund_eligibility": "refund"
}

SUBMIT_ACTIONS = {
    "submit_cancellation_request": "cancellation",
    "submit_refund_request": "refund"
}

# English, and Hindi as speech to text may write it
YES_WORDS = {
    "yes", "yeah", "yep", "yup", "yah", "ya", "sure", "ok", "okay",
    "confirm", "confirmed", "proceed", "definitely", "absolutely",
    "haan", "haa", "ji", "हाँ", "हां", "जी"
}

YES_PHRASES = ("go ahead", "please do", "do it")

# One of these is enough to ask again, also in "yes, but wait"
DOUBT_WORDS = {
    "no", "nope", "nah", "not", "dont", "cannot", "never", "wait", "stop",
    "hold", "later", "maybe", "but", "actually", "instead", "unless",
    "nahi", "nahin", "mat", "ruko", "नहीं", "मत", "रुको", "लेकिन"
}


# Is this text a clear yes?
def is_clear_yes(text: str) -> bool:

    text = text.lower().replace("\u2019", "'")

    if "?" in text:
        return False

    for mark in ".,!;:-\u0964\"":
        text = text.replace(mark, " ")

    words = text.split()

    # n't covers don't, can't, won't, didn't and so on
    if any(word in DOUBT_WORDS or word.endswith("n't") for word in words):
        return False

    if any(word in YES_WORDS for word in words):
        return True

    # Spaces around it, so "do it" is not found inside other words
    sentence = f" {' '.join(words)} "

    return any(f" {phrase} " in sentence for phrase in YES_PHRASES)


# What was offered to the customer in one turn, as (action, order number)
def _find_offers(turn: list) -> set:

    tool_names = {}
    offers = set()

    for message in turn:

        for call in message.get("tool_calls") or []:
            tool_names[call["id"]] = call["function"]["name"]

        if message.get("role") != "tool":
            continue

        try:
            result = json.loads(message["content"])
        except (json.JSONDecodeError, TypeError):
            continue

        name = tool_names.get(message.get("tool_call_id"))

        # A check that said: yes, this is possible
        if name in CHECK_ACTIONS and result.get("ok"):

            data = result["data"]

            if data.get("eligible") is True:
                offers.add((CHECK_ACTIONS[name], data["order_number"]))

        # We asked before, but the answer was not clear, so we asked again
        if name in SUBMIT_ACTIONS and result.get("needs_confirmation"):
            offers.add((SUBMIT_ACTIONS[name], result["order_number"]))

    return offers


# Returns None if the request may be sent. Otherwise it returns the tool result
# that tells the model what to do instead.
def check_confirmation(
    action: str,
    order_number: str,
    messages: list | None
) -> dict | None:

    messages = messages or []

    # A turn starts with a user message. The last one is what the customer just
    # said, the part between the last two is the turn before.
    starts = [
        index
        for index, message in enumerate(messages)
        if message.get("role") == "user"
    ]

    previous_turn = (
        messages[starts[-2]:starts[-1]]
        if len(starts) >= 2
        else []
    )

    offers = _find_offers(previous_turn)

    if (action, order_number) not in offers:
        return {
            "ok": False,
            "error": (
                f"Not sent. First use check_{action}_eligibility for this "
                "order, tell the customer the result and ask if you should "
                "send the request. Submit only after they say yes."
            )
        }

    last_reply = previous_turn[-1].get("content") or ""
    answer = messages[starts[-1]].get("content") or ""

    if len(offers) == 1 and "?" in last_reply and is_clear_yes(answer):
        return None

    return {
        "ok": False,
        "needs_confirmation": True,
        "order_number": order_number,
        "error": (
            "Not sent, because the customer has not clearly said yes. If they "
            "still want this, ask one short yes or no question about the "
            f"{action} of order {order_number} only."
        )
    }
