"""
routers/voice.py: the WebSocket for voice calls, used by the page in frontend/.

    WS /voice/call

A WebSocket stays open during the whole call. The page sends microphone audio
and gets back audio, text and logs. See voice/call.py for what happens inside.

FOR TESTING ONLY: the page chooses the customer_id, so there is no proof of who
is calling. Do not put this on the internet before callers are verified.
"""

import logging

from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from voice.call import Call

logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/voice",
    tags=["Voice"]
)


# Browsers let ANY website open a WebSocket to your computer. Without this
# check, a bad website in another tab could talk to the agent as a customer.
def _is_our_page(browser: WebSocket) -> bool:

    origin = browser.headers.get("origin")

    return origin is not None and (
        urlsplit(origin).netloc == browser.headers.get("host")
    )


@router.websocket("/call")
async def voice_call(browser: WebSocket):

    if not _is_our_page(browser):
        await browser.close(code=1008)
        return

    await browser.accept()

    try:
        await Call(browser).run()
    except Exception:
        logger.exception("The voice call ended with an error")

    try:
        await browser.close()
    except (RuntimeError, WebSocketDisconnect):
        pass  # already closed by the page
