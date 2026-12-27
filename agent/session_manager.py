"""
agent/session_manager.py: keeps chats in memory (a Python dictionary).

NOT USED AT THE MOMENT. session_repository.py does the same job but saves to
the database.

    session_manager      fast and simple, good for tests. Everything is lost
                         when the server restarts.
    session_repository   survives restarts and works with several servers.

deepcopy returns a full copy, so changing the result does not change the stored
chat by accident.
"""

from datetime import datetime, timezone, timedelta
from uuid import uuid4
from copy import deepcopy


class SessionManager:

    def __init__(self, session_ttl_seconds: int = 1800):

        if session_ttl_seconds <= 0:
            raise ValueError("Session TTL must be positive.")

        self.sessions = {}
        self.session_ttl = timedelta(seconds=session_ttl_seconds)

    def create_session(self, customer_id: int):

        if (
            not isinstance(customer_id, int)
            or isinstance(customer_id, bool)
            or customer_id <= 0
        ):
            raise ValueError("Invalid customer ID.")

        session_id = str(uuid4())
        now = datetime.now(timezone.utc)

        self.sessions[session_id] = {
            "session_id": session_id,
            "customer_id": customer_id,
            "messages": [],
            "created_at": now,
            "updated_at": now
        }

        return session_id

    def _get_owned_session(self, session_id: str, customer_id: int):

        session = self.sessions.get(session_id)

        if session is None:
            raise ValueError("Session not found.")

        if session["customer_id"] != customer_id:
            raise PermissionError(
                "You are not authorized to access this session."
            )

        now = datetime.now(timezone.utc)

        if now - session["updated_at"] >= self.session_ttl:

            del self.sessions[session_id]

            raise ValueError(
                "Session expired. Please start a new session."
            )

        return session

    def get_session(self, session_id: str, customer_id: int):

        session = self._get_owned_session(session_id, customer_id)

        return deepcopy(session)

    def get_history(self, session_id: str, customer_id: int):

        session = self._get_owned_session(session_id, customer_id)

        return deepcopy(session["messages"])

    def touch_session(self, session_id: str, customer_id: int):

        session = self._get_owned_session(session_id, customer_id)

        session["updated_at"] = datetime.now(timezone.utc)

    def update_history(
        self,
        session_id: str,
        customer_id: int,
        messages: list
    ):

        if not isinstance(messages, list):
            raise ValueError("Messages must be a list.")

        session = self._get_owned_session(session_id, customer_id)

        session["messages"] = deepcopy(messages)
        session["updated_at"] = datetime.now(timezone.utc)

    def delete_session(self, session_id: str, customer_id: int):

        self._get_owned_session(session_id, customer_id)

        del self.sessions[session_id]

        return True

    def cleanup_expired(self):

        now = datetime.now(timezone.utc)

        expired_sessions = [
            session_id
            for session_id, session in self.sessions.items()
            if now - session["updated_at"] >= self.session_ttl
        ]

        for session_id in expired_sessions:
            del self.sessions[session_id]

        return len(expired_sessions)
