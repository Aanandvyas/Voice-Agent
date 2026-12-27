"""
agent/session_repository.py: saves chats in PostgreSQL.

Uses two tables (see models.py):
    conversation_sessions   one row per chat: who, status, when it expires
    conversation_messages   one row per message, in order of sequence_no

TWO WAYS TO SAVE, choose one per message:
    save_history      give it the COMPLETE history. Deletes the old messages
                      and writes all of them again. Simple.
    append_messages   give it ONLY the new messages. Less work in a long chat,
                      and nothing is lost if two are saved at the same time.
                      New messages = result["conversation_history"][len(history):]

A chat expires after 30 minutes without activity. Each save starts the 30
minutes again.

A chat goes from "active" to "closed" (close_session) or "expired" (too late).
Neither can become active again: start a new chat instead.

GIVE THE CONNECTION BACK
------------------------
"session" here means a chat. self.db is the DATABASE session. It borrows one of
only 15 connections with its first query, and keeps it until commit or rollback.
A call lasts minutes and is mostly talking, so every method below ends with one
of the two. If not, the 16th caller at the same time gets an error.

After reading we use rollback. There is nothing to undo, it only gives the
connection back.
"""

from datetime import datetime, timezone, timedelta
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models import ConversationSession, ConversationMessage


class SessionRepository:

    def __init__(self, db: Session):
        self.db = db

    def _parse_session_id(self, session_id: str):

        try:
            return UUID(str(session_id))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("Invalid session ID.")

    # Find a chat, but only if it belongs to this customer. Someone else's chat
    # gives the same error as one that does not exist.
    # lock=True makes others wait until we commit (used when saving).
    def _get_owned_session(
        self,
        session_id: str,
        customer_id: int,
        lock: bool = False
    ):

        session_uuid = self._parse_session_id(session_id)

        query = (
            self.db.query(ConversationSession)
            .filter(
                ConversationSession.session_id == session_uuid,
                ConversationSession.customer_id == customer_id
            )
            # Use the newest values from the database, not a copy that SQLAlchemy
            # remembers. Another server may have closed this chat meanwhile.
            .populate_existing()
        )

        if lock:
            query = query.with_for_update()

        session = query.first()

        if session is None:
            raise ValueError("Session not found.")

        return session

    # Same, but also refuses chats that are closed or expired
    def _get_active_session(
        self,
        session_id: str,
        customer_id: int,
        lock: bool = False
    ):

        session = self._get_owned_session(session_id, customer_id, lock)

        if session.status != "active":
            raise ValueError("Session is not active.")

        now = datetime.now(timezone.utc)

        if session.expires_at <= now:

            session.status = "expired"
            self.db.commit()

            raise ValueError(
                "Session expired. Please start a new session."
            )

        return session

    # Create a new session
    def create_session(
        self,
        customer_id: int,
        ttl_seconds: int = 1800
    ):

        if (
            not isinstance(customer_id, int)
            or isinstance(customer_id, bool)
            or customer_id <= 0
        ):
            raise ValueError("Invalid customer ID.")

        if ttl_seconds <= 0:
            raise ValueError("Session TTL must be positive.")

        now = datetime.now(timezone.utc)
        session_id = uuid4()

        session = ConversationSession(
            session_id=session_id,
            customer_id=customer_id,
            status="active",
            created_at=now,
            updated_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds)
        )

        try:
            self.db.add(session)
            self.db.commit()

            return str(session_id)

        # The foreign key refuses a customer that does not exist
        except IntegrityError as exc:
            self.db.rollback()
            raise ValueError("Customer not found.") from exc

        except Exception:
            self.db.rollback()
            raise

    # Retrieve session information
    def get_session(self, session_id: str, customer_id: int):

        # finally always runs, also after return and after an error
        try:

            session = self._get_active_session(
                session_id,
                customer_id
            )

            return {
                "session_id": str(session.session_id),
                "customer_id": session.customer_id,
                "status": session.status,
                "created_at": session.created_at,
                "updated_at": session.updated_at,
                "expires_at": session.expires_at
            }

        finally:
            self.db.rollback()

    # Retrieve conversation history
    def get_history(self, session_id: str, customer_id: int):

        try:

            session = self._get_active_session(
                session_id,
                customer_id
            )

            messages = (
                self.db.query(ConversationMessage)
                .filter(
                    ConversationMessage.session_id == session.session_id
                )
                .order_by(ConversationMessage.sequence_no.asc())
                .all()
            )

            return [message.message for message in messages]

        finally:
            self.db.rollback()

    # Replace stored history with the latest complete history
    def save_history(
        self,
        session_id: str,
        customer_id: int,
        messages: list,
        ttl_seconds: int = 1800
    ):

        if not isinstance(messages, list):
            raise ValueError("Messages must be a list.")

        if ttl_seconds <= 0:
            raise ValueError("Session TTL must be positive.")

        # Delete and insert are one transaction: if anything fails, rollback
        # brings the old messages back.
        try:

            session = self._get_active_session(
                session_id,
                customer_id,
                lock=True
            )

            now = datetime.now(timezone.utc)

            self.db.query(ConversationMessage).filter(
                ConversationMessage.session_id == session.session_id
            ).delete(synchronize_session=False)

            new_messages = []

            for sequence_no, message in enumerate(messages):

                if not isinstance(message, dict):
                    raise ValueError("Each message must be a dictionary.")

                new_messages.append(
                    ConversationMessage(
                        session_id=session.session_id,
                        sequence_no=sequence_no,
                        message=message
                    )
                )

            self.db.add_all(new_messages)

            session.updated_at = now
            session.expires_at = now + timedelta(seconds=ttl_seconds)

            self.db.commit()

            return len(new_messages)

        except Exception:
            self.db.rollback()
            raise

    # Add only the new messages to the end of the history
    def append_messages(
        self,
        session_id: str,
        customer_id: int,
        messages: list,
        ttl_seconds: int = 1800
    ):

        if not isinstance(messages, list):
            raise ValueError("Messages must be a list.")

        if ttl_seconds <= 0:
            raise ValueError("Session TTL must be positive.")

        try:

            session = self._get_active_session(
                session_id,
                customer_id,
                lock=True
            )

            # Find the next available sequence number
            last_sequence = (
                self.db.query(ConversationMessage.sequence_no)
                .filter(
                    ConversationMessage.session_id == session.session_id
                )
                .order_by(
                    ConversationMessage.sequence_no.desc()
                )
                .first()
            )

            next_sequence = (
                last_sequence[0] + 1
                if last_sequence
                else 0
            )

            now = datetime.now(timezone.utc)

            # Insert only the new messages
            new_messages = []

            for index, message in enumerate(messages):

                if not isinstance(message, dict):
                    raise ValueError(
                        "Each message must be a dictionary."
                    )

                new_messages.append(
                    ConversationMessage(
                        session_id=session.session_id,
                        sequence_no=next_sequence + index,
                        message=message
                    )
                )

            self.db.add_all(new_messages)

            session.updated_at = now
            session.expires_at = now + timedelta(
                seconds=ttl_seconds
            )

            self.db.commit()

            return len(new_messages)

        except Exception:
            self.db.rollback()
            raise

    # Close a conversation. Call this when the customer hangs up.
    def close_session(self, session_id: str, customer_id: int):

        try:

            session = self._get_owned_session(
                session_id,
                customer_id,
                lock=True
            )

            # An expired chat stays expired, so we can still see what happened
            if session.status == "active":
                session.status = "closed"

            self.db.commit()

            return True

        except Exception:
            self.db.rollback()
            raise

    # Mark expired sessions. Nothing calls this yet. It only tidies up, since
    # _get_active_session already refuses expired chats.
    def expire_sessions(self):

        now = datetime.now(timezone.utc)

        try:

            count = (
                self.db.query(ConversationSession)
                .filter(
                    ConversationSession.status == "active",
                    ConversationSession.expires_at <= now
                )
                .update(
                    {"status": "expired"},
                    synchronize_session=False
                )
            )

            self.db.commit()

            return count

        except Exception:
            self.db.rollback()
            raise
