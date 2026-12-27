"""
chat.py: talk to the agent yourself, by typing.

Start the backend first (uvicorn main:app), then run:
    python chat.py        you are customer 1 (Asha, orders 1001 and 1004)
    python chat.py 3      you are customer 3 (Meera, order 1003)

Type "quit" to stop. Careful: if you say yes to a cancellation or refund, the
request is really saved in the database.
"""

import asyncio
import sys

from database import SessionLocal
from agent.session_repository import SessionRepository
from agent.backend_client import BackendClient
from agent.tool_executor import ToolExecutor
from agent import tracing
from agent.agent_loop import AgentLoop


async def main():

    customer_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1

    db = SessionLocal()
    repository = SessionRepository(db)
    backend = BackendClient()
    agent = AgentLoop(ToolExecutor(backend))

    try:
        session_id = repository.create_session(customer_id)
        await agent.warm_up()

        history = []

        print(f"You are customer {customer_id}. Type quit to stop.")

        while True:

            # input() waits for the keyboard, so it runs in the background
            message = (await asyncio.to_thread(input, "\nYOU: ")).strip()

            if message.lower() in {"quit", "exit"}:
                break

            if not message:
                continue

            async for event in agent.run_stream(
                message,
                customer_id,
                history,
                session_id
            ):
                if event["type"] != "done":
                    print("AGENT:", event["text"], flush=True)
                    continue

                if event["error"]:
                    print("  [AI model]", event["error"])

                for item in event["guarded"]:
                    print(f"  [stopped: {item['problem']}]", item["sentence"])

                for tool in event["tools_used"]:
                    result = tool["result"]
                    print(
                        f"  [{tool['tool']}]",
                        result.get("data") or result.get("error")
                    )

                new_messages = event["conversation_history"][len(history):]
                history = event["conversation_history"]

            await asyncio.to_thread(
                repository.append_messages,
                session_id,
                customer_id,
                new_messages
            )

        repository.close_session(session_id, customer_id)

    finally:
        await agent.close()
        await backend.close()
        db.close()
        tracing.flush()


if __name__ == "__main__":
    asyncio.run(main())
