"""
services/usage_limits.py: how many questions may be asked.

One question needs about 2 Groq requests, and a free Groq account has a daily
limit. This stops a forgotten or endless call from using all of them.

The count is kept in memory, so it starts from zero when the backend restarts.
You can change both numbers in .env, for example MAX_QUESTIONS_PER_DAY=200.
"""

import os
import threading
import time

from collections import deque

from dotenv import load_dotenv

load_dotenv()

DAY = 24 * 60 * 60


# Counts events in a sliding window: "at most 500 in the last 24 hours"
class RateLimit:

    def __init__(self, limit: int, seconds: int):
        self.limit = limit
        self.seconds = seconds
        self.times = deque()

        # Several questions can arrive at the same moment. The lock lets only
        # one of them count at a time.
        self.lock = threading.Lock()

    # True = go ahead (and count it), False = too often
    def allow(self) -> bool:

        now = time.monotonic()

        with self.lock:

            while self.times and self.times[0] <= now - self.seconds:
                self.times.popleft()

            if len(self.times) >= self.limit:
                return False

            self.times.append(now)
            return True


questions_per_day = RateLimit(
    int(os.getenv("MAX_QUESTIONS_PER_DAY") or 500),
    DAY
)

MAX_QUESTIONS_PER_CALL = int(os.getenv("MAX_QUESTIONS_PER_CALL") or 30)
