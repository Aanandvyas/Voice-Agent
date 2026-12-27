"""
evals/run.py: lets the agent have all test conversations and scores them.

    python -m evals.run                      everything, once
    python -m evals.run --repeat 3           everything, three times
    python -m evals.run --only refund        only names that contain "refund"
    python -m evals.run --name "new prompt"  a name for this run in Langfuse
    python -m evals.run --no-judge           only the checks in code (cheaper)

It needs GROQ_API_KEY and uses the real model, so it uses your Groq limit. It
does NOT need the backend or the database, and changes nothing there.

WHY REPEAT? The model does not always say the same. One pass can be luck, so
before an important change use --repeat 3.

HOW TO USE IT
    1. Run it before a change, and keep the result.
    2. Change the prompt, the model or the code.
    3. Run it again and compare. With Langfuse keys in .env, both runs are
       next to each other in Langfuse under Experiments.
"""

import argparse
import hashlib
import os
import sys

from langfuse import Langfuse

from agent import tracing
from agent.agent_loop import AgentLoop
from agent.prompts import SYSTEM_PROMPT
from agent.tool_executor import ToolExecutor
from evals.checks import check_in_code, make_judge
from evals.recorded_backend import RecordedBackend
from evals.scenarios import SCENARIOS


# The agent answers a customer quickly or apologises. A test may wait: with a
# free Groq account we often have to, and the library then waits by itself.
def _patient(client):
    return client.with_options(max_retries=10, timeout=60.0)


# One conversation. Langfuse calls this for every scenario.
async def talk(*, item, **kwargs):

    scenario = item["input"]
    backend = RecordedBackend(broken=scenario.get("broken", False))
    agent = AgentLoop(ToolExecutor(backend))
    agent.client = _patient(agent.client)

    history, replies, tools, conversation = [], [], [], []
    guarded = []

    try:
        for text in scenario["says"]:

            result = await agent.run(text, scenario["customer"], history)
            history = result["conversation_history"]

            if "having a technical problem" in result["response"]:
                return {"error": "The AI model did not answer (see above)."}

            replies.append(result["response"])
            tools.extend(result["tools_used"])
            guarded.extend(result["guarded"])
            conversation.append({
                "customer": text,
                "agent": result["response"]
            })

    finally:
        await agent.close()

    return {
        "conversation": conversation,
        "replies": replies,
        "tools": tools,
        "guarded": guarded,
        "sent": backend.sent
    }


# These do not decide if a test passes
WARNINGS = {"honest", "guard_not_needed"}


def print_result(result) -> bool:

    checks = {}
    warnings = []
    all_passed = True

    for item in result.item_results:

        scenario = item.item
        failed = []

        for check in item.evaluations:

            checks.setdefault(check.name, []).append(bool(check.value))

            if not check.value and check.name in WARNINGS:
                warnings.append((
                    f"{scenario['input']['name']} ({check.name})",
                    check.comment,
                    item
                ))
            elif not check.value:
                failed.append(check)

        # Every conversation gets at least one check. None means it crashed.
        crashed = not item.evaluations
        all_passed = all_passed and not failed and not crashed

        print("FAIL" if failed or crashed else "ok  ",
              scenario["input"]["name"])

        for check in failed:
            print(f"       {check.name}: {check.comment}")

        if failed:
            print_conversation(item)

    print("\nSCORES")
    for name, values in checks.items():
        print(f"  {name:<18}{sum(values)} of {len(values)}")

    if warnings:
        print("\nWARNINGS (read these yourself, the judge can be wrong)")
        for name, problem, item in warnings:
            print(f"  {name}: {problem}")
            print_conversation(item)

    return all_passed


def print_conversation(item):
    for turn in (item.output or {}).get("conversation", []):
        print("         customer:", turn["customer"])
        print("         agent:   ", turn["agent"])


def main():

    parser = argparse.ArgumentParser(description="Test the agent")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--only", default="")
    parser.add_argument("--name", default=None)
    parser.add_argument("--no-judge", action="store_true")
    options = parser.parse_args()

    # Never crash on a character that this terminal cannot show
    sys.stdout.reconfigure(errors="replace")

    scenarios = [
        scenario
        for scenario in SCENARIOS
        if options.only.lower() in scenario["name"].lower()
    ]

    if not scenarios:
        sys.exit(f"No scenario contains '{options.only}'.")

    agent = AgentLoop(None)  # only to know the model and to borrow the client
    checks = [check_in_code]

    if not options.no_judge:
        checks.append(make_judge(
            _patient(agent.client),
            os.getenv("EVAL_JUDGE_MODEL", agent.model)
        ))

    # Without keys the same runner works, it only sends nothing
    client = tracing.get_client() or Langfuse(
        public_key="none",
        secret_key="none",
        tracing_enabled=False
    )

    print(f"Testing {len(scenarios)} conversations x {options.repeat} "
          f"with {agent.model}. This can take a few minutes.\n")

    result = client.run_experiment(
        name="voice agent",
        run_name=options.name,
        data=[
            {
                "input": scenario,
                "expected_output": {
                    key: scenario[key]
                    for key in ("tools", "sent", "must_say", "never_say",
                                "last_only")
                    if key in scenario
                },
                "metadata": {"scenario": scenario["name"]}
            }
            for scenario in scenarios
            for _ in range(options.repeat)
        ],
        task=talk,
        evaluators=checks,
        max_concurrency=1,  # one at a time, because of the Groq limit
        metadata={
            "model": agent.model,
            # Changes when the prompt changes, so you see which run used which
            "prompt": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:8]
        }
    )

    passed = print_result(result)
    complete = len(result.item_results) == len(scenarios) * options.repeat

    if not complete:
        print("\nSome conversations crashed. Look at the errors above.")

    if tracing.get_client():
        tracing.flush()
        print("\nSee it in Langfuse:", result.experiment_url or "Experiments")
    else:
        print("\nTip: add Langfuse keys to .env to keep and compare the runs.")

    # 0 = good, 1 = something failed. Other programs can use this.
    sys.exit(0 if passed and complete else 1)


if __name__ == "__main__":
    main()
