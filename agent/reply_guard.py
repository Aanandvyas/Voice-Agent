"""
agent/reply_guard.py: checks every sentence before the customer hears it.

The prompt asks the model to be honest, but a model does not always listen. This
code is the safety net. It replaces a sentence that:

    promise     says we will do something later ("I'll let you know")
    not_done    says something is cancelled or refunded, and no tool said so
    not_sent    says a request was sent, and no tool said so
    internals   talks about our instructions or tools
    off_topic   has nothing to do with orders ("The capital of France is Paris")

HOW OFF TOPIC WORKS
-------------------
There are two layers:
    1. The prompt tells the model to answer OFF_TOPIC to such a question. We say
       a fixed sentence instead.
    2. If the model answers the question anyway, the reply is not about support.
       So if no tool was used in this turn, every sentence must contain a word
       from SUPPORT_WORDS, or something that a tool said earlier in the call.
If a good sentence is stopped by mistake, add its word to SUPPORT_WORDS.

It is only pattern matching, so it takes no noticeable time and no Groq request.
It also cannot catch everything: it knows these patterns, in English. Each time
it steps in, you see it in the logs and in Langfuse. If that happens often, fix
the prompt.

IMPORTANT: a replacement must never be a question. After a check, the customer's
"yes" to our question would count as a yes to sending the request (see
confirmation.py).
"""

import json
import re

from agent.prompts import OFF_TOPIC


PROMISE = re.compile(
    r"\b(I'll|I will|we'll|we will)\s+"
    r"((also|then|be sure to|make sure to|personally)\s+)?"
    r"(let you know|text|notify|message|email|remind|alert|update you|inform"
    r"|contact|call you|keep you|keep an eye|watch|monitor|follow up"
    r"|get back|send you (a|an) (text|message|email|reminder|notification"
    r"|update|alert))"
    r"|\b(you'll|you will)\s+(be (notified|informed|contacted|updated)"
    r"|(get|receive) (a|an) (\w+ )?(text|message|email|call|reminder"
    r"|notification|update|alert))",
    re.IGNORECASE
)

DONE = re.compile(
    r"\b(has been|have been|was|were|is now|I've|I have)\s+"
    r"((now|already|successfully|just)\s+)*(cancell?ed|refunded)\b",
    re.IGNORECASE
)

SENT = re.compile(
    r"\brequest\s+(has been|was|is|is now)\s+"
    r"((now|already|successfully|just)\s+)*(sent|submitted|recorded|placed)\b"
    r"|\b(I've|I have|I)\s+((now|already|successfully|just)\s+)*"
    r"(sent|submitted|placed)\b",
    re.IGNORECASE
)

INTERNALS = re.compile(
    r"system prompt|\b(get_order_details|get_tracking_details"
    r"|check_\w+_eligibility|submit_\w+_request)\b",
    re.IGNORECASE
)

# "If it was cancelled..." or "it has not been cancelled" claims nothing
NO_CLAIM = re.compile(
    r"\?|\b(not|never|cannot|nothing|no request|if|once|when|whether|until"
    r"|unless)\b|n't\b",
    re.IGNORECASE
)

# Beginnings of words that belong in a support call: "deliver" also finds
# "delivery" and "delivered"
SUPPORT_WORDS = re.compile(
    r"\b(order|package|parcel|shipment|shipp|ship\b|ships\b|deliver|dispatch|track"
    r"|courier|arriv|transit|cancel|refund|return|money|rupee|paid|pay\b|payment"
    r"|price|total|amount|item|product|quantity|request|eligib|number|digit"
    r"|account|customer|status|pending|processing"
    # talking about the call itself
    r"|help|assist|support|sorry|apolog|thank|welcome|hello|hi\b|hey|bye"
    r"|goodbye|good (morning|afternoon|evening|day)|repeat|say\b|said|hear"
    r"|heard|catch|understand|clarif|confirm|check|send|sent|look (up|into)"
    r"|let me know|take your time|go ahead|anything else|one moment"
    r"|I('m| am) (still )?here|can't|cannot|can not|unable|not able|don't"
    r"|didn't|couldn't|won't)",
    re.IGNORECASE
)

# Words that say nothing about the topic. A sentence with only these, such as
# "Yes, both of them." or "Okay, no problem.", is always fine.
PLAIN_WORDS = set("""
    a an the and or but so if then than as at by for from in into of off on out
    over to too until up with without about after before again also both all
    any each every few more most much many other only same some such very just
    now soon today tomorrow yesterday early late later already still yet once
    i me my mine we us our you your yours he him his she her it its they them
    their this that these those here there who what which when where why how
    am is are was were be been being do does did done have has had having can
    could will would shall should may might must not no nor yes yeah
    isn aren wasn weren doesn hasn haven hadn wouldn shouldn s t m d ll re ve
    ok okay sure right alright fine good great nice perfect certainly absolutely
    course got get gets give go going gone come take tell ask see know mean want
    need like think hope wrong possible part welcome please pleasure problem
    worries glad happy well understood moment went minute wait time day days week
    weeks monday tuesday wednesday thursday friday saturday sunday
""".split())

REPLACEMENTS = {
    "off_topic": "I can only help with your orders, like tracking, "
                 "cancellations and refunds.",
    "promise": "I can't contact you after this call, but I can check your "
               "order for you now.",
    "not_done": "To be clear, your order has not changed. I can only send a "
                "request.",
    "not_sent": "To be clear, no request has been sent yet.",
    "internals": "I can only help you with your orders."
}


# Everything the tools said in this conversation
def _tool_results(messages: list) -> list[dict]:

    results = []

    for message in messages:

        if message.get("role") != "tool":
            continue

        try:
            result = json.loads(message["content"])
        except (json.JSONDecodeError, TypeError):
            continue

        if result.get("ok") and isinstance(result.get("data"), dict):
            results.append(result["data"])

    return results


# Did a tool say that an order is already cancelled or refunded? Sample order
# 1006 is, and then the agent must be able to say so.
def _something_is_done(results: list[dict]) -> bool:

    for data in results:

        if "cancelled" in (data.get("status"), data.get("order_status")):
            return True

        if any(
            payment.get("status") in ("refunded", "partially_refunded")
            for payment in data.get("payments") or []
        ):
            return True

        if re.search(
            r"already been (cancelled|refunded)",
            data.get("reason") or ""
        ):
            return True

    return False


def _request_was_sent(results: list[dict]) -> bool:
    return any(
        data.get("request_sent") is True
        or "You have already asked" in (data.get("reason") or "")
        or "You have already asked" in (data.get("message") or "")
        for data in results
    )


# The words and numbers that do say something about the topic
def _topic_words(text: str) -> set:
    return set(re.findall(r"[a-z]+|\d+", text.lower())) - PLAIN_WORDS


def _is_off_topic(text: str, messages: list) -> bool:

    if OFF_TOPIC in text:
        return True

    # A tool was used after the last question, so this is about an order
    for message in reversed(messages):
        if message.get("role") == "user":
            break
        if message.get("role") == "tool":
            return False

    words = _topic_words(text)

    if SUPPORT_WORDS.search(text) or not words:
        return False

    # These patterns are English, so do not judge a reply in Hindi letters
    if not re.search(r"[a-z]", text, re.IGNORECASE):
        return False

    # "It has two notebooks" is fine if a tool said "Notebook" before
    known = _topic_words(json.dumps(_tool_results(messages)))

    # So is an order number that the customer said
    for message in messages:
        if message.get("role") == "user":
            known.update(re.findall(r"\d{4,}", message["content"]))

    # rstrip: the customer hears "mugs", the tool said "Mug"
    return not any(
        word in known or word.rstrip("s") in known
        for word in words
    )


# Returns (sentence to say, name of the problem or None)
def check_sentence(sentence: str, messages: list) -> tuple[str, str | None]:

    # The model often writes a curly apostrophe
    text = sentence.replace("\u2019", "'")
    problem = None

    if _is_off_topic(text, messages):
        problem = "off_topic"

    elif INTERNALS.search(text):
        problem = "internals"

    elif PROMISE.search(text):
        problem = "promise"

    elif not NO_CLAIM.search(text):

        results = _tool_results(messages)

        if DONE.search(text) and not _something_is_done(results):
            problem = "not_done"

        elif SENT.search(text) and not _request_was_sent(results):
            problem = "not_sent"

    if problem:
        return REPLACEMENTS[problem], problem

    return sentence, None
