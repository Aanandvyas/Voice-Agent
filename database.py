"""
database.py: the connection to PostgreSQL. Everything else borrows it from here.

Three things to know:
    engine         manages the connections. There is one for the whole app.
    SessionLocal   makes sessions. A session is one conversation with the
                   database: it loads objects, tracks changes and saves them.
    Base           the parent class of every model in models.py.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv
import os

# Read the .env file, so that passwords stay out of the code and out of git
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

# pool_pre_ping tests a connection before using it. Hosted databases close idle
# connections, and without this the next request would fail.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True
)

# Create database sessions
# autocommit=False: nothing is saved until we call db.commit()
# autoflush=False:  pending changes are not sent before every query
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

# Base class for SQLAlchemy models
Base = declarative_base()


# Database dependency
# Routers ask for this with Depends(get_db). Each request gets its own session.
# The code pauses at yield while the request runs, then finally closes the
# session, even if there was an error.
def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()
