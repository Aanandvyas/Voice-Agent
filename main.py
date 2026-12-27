"""
main.py: the starting point of the API.

Start it with:   uvicorn main:app --reload
Voice page:      http://127.0.0.1:8000/app/   (the files in frontend/)
Try the API at:  http://127.0.0.1:8000/docs   (FastAPI builds this page for us)

HOW ONE REQUEST TRAVELS THROUGH THE CODE
----------------------------------------
Example: POST /refunds/1004/requests?customer_id=1

    main.py       sends the request to the right router
      |
    routers/      the front door: reads the URL, returns 404 if not found
      |           (schemas.py checks the incoming data here)
    services/     the brain: business rules, e.g. "is a refund allowed?"
      |
    crud.py       the only place that builds database queries
      |
    models.py     describes the tables, so SQLAlchemy can write the SQL
      |
    PostgreSQL    (the connection is set up in database.py)

The answer goes back up the same way, and schemas.py checks it again on the
way out.

Why so many layers? Each file has one job. If a refund rule changes, only
services/refund_service.py changes. If a query is slow, look in crud.py. The
voice agent can also call the services directly, without going through HTTP.
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from database import engine
from routers import (
    orders,
    tracking,
    cancellations,
    refunds,
    voice
)

logger = logging.getLogger("uvicorn.error")


# Runs once: the part before yield when the server starts, the part after it
# when the server stops.
#
# Opening the first database connection takes seconds. We do it here, so that
# the first customer does not have to wait for it.
@asynccontextmanager
async def lifespan(app: FastAPI):

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        logger.info("Database connection is ready")

    except Exception:
        # Start anyway: the database may be back when the first request comes
        logger.exception("Could not connect to the database")

    yield

    engine.dispose()


app = FastAPI(
    title="Customer Support Voice Agent API",
    description="Backend APIs for customer support operations",
    version="1.0.0",
    lifespan=lifespan
)


# Register all routers. A router that is not listed here does not exist for the
# API: every one of its URLs returns 404.
app.include_router(orders.router)
app.include_router(tracking.router)
app.include_router(cancellations.router)
app.include_router(refunds.router)
app.include_router(voice.router)

# The voice page: sends the files in frontend/ to the browser as they are
app.mount(
    "/app",
    StaticFiles(directory=Path(__file__).parent / "frontend", html=True)
)


# Simple check that the server is running. It does not touch the database.
@app.get("/")
def home():
    return {
        "message": "Customer Support API is running"
    }
