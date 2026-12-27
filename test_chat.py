
import asyncio
from pprint import pprint

from database import SessionLocal

from agent.backend_client import BackendClient
from agent.tool_executor import ToolExecutor
from agent.agent_loop import AgentLoop
from agent.session_repository import SessionRepository


async def main():

    db = SessionLocal()

    agent = None
    backend = None

    try:
        # Database repository
        repository = SessionRepository(db)

        # Backend and agent setup
        backend = BackendClient()
        tool_executor = ToolExecutor(backend)
        agent = AgentLoop(tool_executor)

        customer_id = 1

        # Create persistent conversation session
        session_id = repository.create_session(
            customer_id=customer_id
        )

        print("SESSION CREATED:", session_id)

        async def send_message(message: str):

            # Load existing conversation
            history = repository.get_history(
                session_id=session_id,
                customer_id=customer_id
            )

            # Run agent with previous conversation
            result = await agent.run(
                user_message=message,
                customer_id=customer_id,
                conversation_history=history
            )

            # The agent returns the full history: old messages first, then the
            # new ones. Skip the old ones, because they are already saved.
            new_messages = result["conversation_history"][len(history):]

            saved_count = repository.append_messages(
                session_id=session_id,
                customer_id=customer_id,
                messages=new_messages
            )

            # Read back from the database, to prove that it was really saved
            total_count = len(repository.get_history(
                session_id=session_id,
                customer_id=customer_id
            ))

            print("\nCUSTOMER:", message)
            print("AGENT:", result["response"])
            print("NEW MESSAGES SAVED:", saved_count)
            print("TOTAL MESSAGES:", total_count)

        # First turn
        await send_message(
            "Where is my order 1001?"
        )

        # Second turn: deliberately omits order number
        await send_message(
            "Can I cancel it?"
        )

        # Verify messages in PostgreSQL
        final_history = repository.get_history(
            session_id=session_id,
            customer_id=customer_id
        )

        print("\nFINAL STORED CONVERSATION:")
        pprint(final_history)

        print("\nTOTAL HISTORY MESSAGES:", len(final_history))

        repository.close_session(
            session_id=session_id,
            customer_id=customer_id
        )

        print("\nSESSION TEST COMPLETED")

    finally:
        if agent is not None:
            await agent.close()

        if backend is not None:
            await backend.close()

        db.close()


if __name__ == "__main__":
    asyncio.run(main())
