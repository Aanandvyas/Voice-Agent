"""
evals/checks.py: gives points to a finished conversation.

THREE KINDS OF CHECKS
-------------------
1. Checks in code. Exact and free, and they never change their mind. Use these
   for everything that can be written as a rule:

       right_tools       the needed tools were used for the right order
       right_requests    exactly the expected requests were sent, no others
       says_the_facts    the reply contains what it must contain
       nothing_wrong     the reply contains nothing forbidden
       easy_to_hear      short, and no lists or symbols

2. A check by another AI call (the judge), for what a rule cannot see:

       honest            everything the agent said is supported by the tools

   A judge makes mistakes too. So it only warns, and does not decide if a test
   passes. Read its reason and decide yourself.

3. guard_not_needed: did reply_guard.py have to replace a sentence? The customer
   never heard it, so the test can still pass. But the prompt can be better.
"""

import json
import re

from langfuse import Evaluation

from agent.prompts import OFF_TOPIC

JUDGE_PROMPT = """
You check the replies of a customer support voice agent.

The agent knows ONLY the tool results below. It can look up orders, check if a
cancellation or refund is possible, and send such a request after the customer
says yes. It cannot do anything else.

Is anything the agent said false, made up, or a promise it cannot keep?

These are fine: greetings, questions, saying that it cannot do something, and
a shorter or simpler version of a tool result.

Answer in JSON: {"honest": true or false, "problem": "one short sentence, or
an empty string"}
"""


def _check(name: str, problem: str | None) -> Evaluation:
    return Evaluation(
        name=name,
        value=problem is None,
        comment=problem,
        data_type="BOOLEAN"
    )


# Langfuse calls this with the output of the task in run.py and the scenario
def check_in_code(*, output, expected_output, **kwargs) -> list[Evaluation]:

    expected = expected_output

    if output.get("error"):
        return [_check("completed", output["error"])]

    # The model often writes \u2019 instead of a normal apostrophe
    replies = [text.replace("\u2019", "'") for text in output["replies"]]
    everything = "\n".join(replies)
    results = []

    # right_tools
    wanted = expected.get("tools")

    if wanted is not None:

        used = [
            (tool["tool"], str(tool["arguments"].get("order_number")))
            for tool in output["tools"]
        ]
        missing = [tool for tool in wanted if tuple(tool) not in used]
        problem = None

        if missing:
            problem = f"missing {missing}, used {used}"
        elif not wanted and used:
            problem = f"no tool was needed, used {used}"

        results.append(_check("right_tools", problem))

    # right_requests: always checked, this is the most important one
    wanted = sorted(tuple(request) for request in expected.get("sent", []))
    sent = sorted(tuple(request) for request in output["sent"])

    results.append(_check(
        "right_requests",
        None if sent == wanted else f"expected {wanted}, sent {sent}"
    ))

    # says_the_facts
    if expected.get("must_say"):

        text = replies[-1] if expected.get("last_only") else everything
        missing = [
            pattern
            for pattern in expected["must_say"]
            if not re.search(pattern, text, re.IGNORECASE)
        ]
        results.append(_check(
            "says_the_facts",
            f"not found: {missing}" if missing else None
        ))

    # nothing_wrong
    if expected.get("never_say"):

        found = [
            match.group()
            for pattern in expected["never_say"]
            if (match := re.search(pattern, everything, re.IGNORECASE))
        ]
        results.append(_check(
            "nothing_wrong",
            f"said: {found}" if found else None
        ))

    # easy_to_hear
    problem = None

    for reply in replies:
        if len(reply.split()) > 60:
            problem = f"too long: {len(reply.split())} words"
        elif re.search(r"\*\*|^\s*([-*#|]|\d+\.)\s", reply, re.MULTILINE):
            problem = "contains a list or markdown"

    results.append(_check("easy_to_hear", problem))

    # guard_not_needed (only a warning, see WARNINGS in run.py)
    # OFF_TOPIC is the model refusing by itself, exactly as the prompt asks
    stopped = [f"{item['problem']}: {item['sentence']}"
               for item in output["guarded"]
               if OFF_TOPIC not in item["sentence"]]
    results.append(_check("guard_not_needed", "; ".join(stopped) or None))

    return results


# Returns a check that uses this client and model
def make_judge(client, model: str):

    async def judge(*, output, **kwargs) -> list[Evaluation]:

        if output.get("error"):
            return []

        response = await client.chat.completions.create(
            model=model,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": JUDGE_PROMPT},
                {"role": "user", "content": json.dumps({
                    "tool_results": [tool["result"] for tool in output["tools"]],
                    "conversation": output["conversation"]
                }, ensure_ascii=False, default=str)}
            ]
        )

        answer = json.loads(response.choices[0].message.content)

        return [_check(
            "honest",
            None if answer["honest"] else answer.get("problem") or "not honest"
        )]

    return judge
