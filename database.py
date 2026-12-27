"""
database.py: the connection to PostgreSQL. Everything else borrows it from here.

Three things to know:
    engine         manages the connections. There is one for the whole app.
    SessionLocal   makes sessions. A session is one conversation with the
                   database: it loads objects, tracks changes and saves them.
    Base           the parent class of every model in models.py.
"""

from sqlalchemy import create_engine, event, exc
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv
import os
import time

# Read the .env file, so that passwords stay out of the code and out of git
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

# WHY WE COUNT TRIPS
# Every message to the database travels there and back. That takes about 150 ms
# to Sydney, so the number of trips matters more than how fast the query is. One
# simple lookup used to need 4: test the connection, BEGIN, the query, ROLLBACK.
# The two parts below bring that down to 1.
engine = create_engine(DATABASE_URL)


# PART 1: test a connection only when it has been idle for a while.
# Hosted databases close idle connections, and using a closed one gives an
# error. pool_pre_ping=True tests every time, which costs a trip each time. A
# connection that was used a few seconds ago is almost certainly still fine.
TEST_AFTER_IDLE_SECONDS = 30


# Runs when a connection goes back to the pool: note the time
@event.listens_for(engine, "checkin")
def remember_last_use(dbapi_connection, connection_record):
    connection_record.info["last_used"] = time.monotonic()


# Runs when a connection is taken from the pool
@event.listens_for(engine, "checkout")
def test_if_idle(dbapi_connection, connection_record, connection_proxy):

    last_used = connection_record.info.get("last_used")

    # A brand new connection has no last_used and needs no test
    if (
        last_used is None
        or time.monotonic() - last_used < TEST_AFTER_IDLE_SECONDS
    ):
        return

    try:
        engine.dialect.do_ping(dbapi_connection)
    except engine.dialect.dbapi.Error as error:
        # A new connection starts without a last_used time
        connection_record.info.pop("last_used", None)

        # This error tells SQLAlchemy to open a new connection and try again
        raise exc.DisconnectionError() from error

# Create database sessions
# autocommit=False: nothing is saved until we call db.commit()
# autoflush=False:  pending changes are not sent before every query
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

# PART 2: sessions that only read.
# A transaction (BEGIN ... COMMIT) is needed when several changes must succeed
# or fail together. A lookup changes nothing, so it can do without, and that
# saves two trips. AUTOCOMMIT means: no transaction.
ReadSessionLocal = sessionmaker(
    autoflush=False,
    bind=engine.execution_options(isolation_level="AUTOCOMMIT")
)

# Base class for SQLAlchemy models
Base = declarative_base()


# Database dependency for endpoints that change data (POST)
# Routers ask for this with Depends(get_db). Each request gets its own session.
# The code pauses at yield while the request runs, then finally closes the
# session, even if there was an error.
def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


# The same for endpoints that only look something up (GET). Never save anything
# with this one: without a transaction, a rollback cannot undo it.
def get_read_db():
    db = ReadSessionLocal()

    try:
        yield db
    finally:
        db.close()
