"""
test.py: a short chat with the agent, to see the streaming and the timings.

Start the backend first (uvicorn main:app), then run:   python test.py
"""

import asyncio

from database import SessionLocal
from agent.session_repository import SessionRepository
from agent.backend_client import BackendClient
from agent.tool_executor import ToolExecutor
from agent.agent_loop import AgentLoop


def print_timings(timings: dict):

    print("\nTIMINGS")
    print("  silence before first words:", timings["first_reply_ms"], "ms")
    print("  first real sentence:       ", timings["first_sentence_ms"], "ms")
    print("  whole turn:                ", timings["total_ms"], "ms")

    for step in timings["steps"]:
        print(f"    {step['step']}: {step['ms']} ms")


async def main():
    db = SessionLocal()

    backend = BackendClient()
    repository = SessionRepository(db)
    tool_executor = ToolExecutor(backend)
    agent = AgentLoop(tool_executor)

    customer_id = 1
    session_id = repository.create_session(customer_id)

    print("SESSION CREATED:", session_id)

    # Do the slow preparation now, not when the customer is waiting. In the
    # voice version this happens while the greeting plays.
    #
    # The history is loaded once and then kept in memory. Loading it before
    # every reply would add silence. To continue an old chat after a restart,
    # this is also the place where it comes back from the database.
    #
    # The repository is not async, so it would block everything else while it
    # waits for the database. to_thread runs it in the background.
    history, _ = await asyncio.gather(
        asyncio.to_thread(
            repository.get_history,
            session_id=session_id,
            customer_id=customer_id
        ),
        agent.warm_up()
    )

    async def send_message(message: str):

        # nonlocal: change the history variable above, do not make a new one
        nonlocal history

        print("\nCUSTOMER:", message)

        result = None

        # Each part is printed as soon as it is ready. In the voice version,
        # send event["text"] to text to speech here instead.
        async for event in agent.run_stream(
            user_message=message,
            customer_id=customer_id,
            conversation_history=history
        ):
            if event["type"] == "done":
                result = event
            else:
                print(f"AGENT ({event['type']}):", event["text"], flush=True)

        print("\nTOOL EXECUTION DETAILS:")

        for tool in result["tools_used"]:
            print("\nTool:", tool["tool"])
            print("Arguments:", tool["arguments"])
            print("Result:", tool["result"])

        # Extract only messages generated during this turn
        new_messages = result["conversation_history"][len(history):]
        history = result["conversation_history"]

        # Save after the reply, so the customer does not wait for it
        saved_count = await asyncio.to_thread(
            repository.append_messages,
            session_id=session_id,
            customer_id=customer_id,
            messages=new_messages
        )

        print("\nNEW MESSAGES SAVED:", saved_count)
        print_timings(result["timings"])

    try:
        await send_message("Where is my order one zero zero one?")
        await send_message("Can I cancel it?")

        # The customer hangs up
        await asyncio.to_thread(
            repository.close_session,
            session_id=session_id,
            customer_id=customer_id
        )

    finally:
        await agent.close()
        await backend.close()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
