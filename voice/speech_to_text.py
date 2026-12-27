"""
voice/speech_to_text.py: turns the customer's voice into text (Deepgram Flux).

A WebSocket is a connection that stays open, so both sides can send at any time.
We send small pieces of audio all the time, and Deepgram sends back events:

    StartOfTurn   the customer started talking  -> the agent must stop talking
    Update        the text so far               -> shown on the page
    EndOfTurn     the customer has finished     -> the agent may answer

Deciding when someone has finished is the hard part. Flux listens to the words
as well as the silence, so "I want to cancel... order 1001" stays one turn.
"""

import json
import os

from urllib.parse import urlencode
from websockets.asyncio.client import connect


class SpeechToText:

    def __init__(self):
        self.api_key = os.getenv("DEEPGRAM_API_KEY")
        self.base_url = os.getenv("DEEPGRAM_URL", "wss://api.deepgram.com")
        self.model = os.getenv("DEEPGRAM_STT_MODEL", "flux-general-en")
        self.ws = None

    async def connect(self):

        if not self.api_key:
            raise ValueError(
                "DEEPGRAM_API_KEY is missing from environment variables."
            )

        # linear16 = plain audio, 16 bits per sample, 16000 samples per second.
        # numerals: write "one zero zero one" as digits.
        options = urlencode({
            "model": self.model,
            "encoding": "linear16",
            "sample_rate": 16000,
            "numerals": "true"
        })

        self.ws = await connect(
            f"{self.base_url}/v2/listen?{options}",
            additional_headers={"Authorization": f"Token {self.api_key}"},
            open_timeout=10
        )

    async def send_audio(self, audio: bytes):
        await self.ws.send(audio)

    # Gives (event, text) until the connection closes
    async def events(self):

        async for raw in self.ws:

            message = json.loads(raw)

            if message["type"] == "TurnInfo":
                yield message["event"], message.get("transcript", "")

            elif message["type"] == "Error":
                raise ConnectionError(message.get("description", "Unknown"))

    async def close(self):
        if self.ws is not None:
            await self.ws.close()
