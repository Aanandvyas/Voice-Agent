"""
voice/text_to_speech.py: turns the agent's sentences into sound (Deepgram).

The connection stays open during the whole call. For each sentence:

    we send       Speak (the text), then Flush ("that is all, start now")
    we get back   SpeechStarted, many small pieces of audio, SpeechMetadata

We send one sentence at a time and wait until its audio is complete. Audio is
made much faster than it is played, so the customer hears no gap, and when the
customer interrupts there is only one sentence to stop.
"""

import asyncio
import json
import os

from urllib.parse import urlencode
from websockets.asyncio.client import connect


# Also used by the page, see frontend/app.js
SAMPLE_RATE = 24000

# If Deepgram is silent for this long, something is wrong
TIMEOUT_SECONDS = 10


class TextToSpeech:

    def __init__(self):
        self.api_key = os.getenv("DEEPGRAM_API_KEY")
        self.base_url = os.getenv("DEEPGRAM_URL", "wss://api.deepgram.com")

        # Meena is an Indian English voice made for customer service. Another
        # one: flux-naveen-en (male).
        self.voice = os.getenv("DEEPGRAM_TTS_MODEL", "flux-meena-en")

        self.ws = None
        self.speaking = False

    async def connect(self):

        if not self.api_key:
            raise ValueError(
                "DEEPGRAM_API_KEY is missing from environment variables."
            )

        options = urlencode({
            "model": self.voice,
            "encoding": "linear16",
            "sample_rate": SAMPLE_RATE
        })

        self.ws = await connect(
            f"{self.base_url}/v2/speak?{options}",
            additional_headers={"Authorization": f"Token {self.api_key}"},
            open_timeout=10
        )

    # Say one sentence. on_audio is called with every piece of audio.
    async def speak(self, text: str, on_audio):

        # Deepgram may have closed the connection (it does after one hour)
        if self.ws is None:
            await self.connect()

        self.speaking = True
        finished = False

        try:
            await self.ws.send(json.dumps({"type": "Speak", "text": text}))
            await self.ws.send(json.dumps({"type": "Flush"}))

            started = False
            leftover = b""

            while True:

                message = await asyncio.wait_for(
                    self.ws.recv(),
                    TIMEOUT_SECONDS
                )

                # Bytes are audio, text is a message
                if isinstance(message, bytes):

                    if started:
                        # One sample is 2 bytes. If a piece ends in the middle
                        # of a sample, keep that byte for the next piece.
                        audio = leftover + message
                        end = len(audio) - len(audio) % 2
                        leftover = audio[end:]

                        await on_audio(audio[:end])

                    continue

                message = json.loads(message)

                if message["type"] == "SpeechStarted":
                    started = True

                elif message["type"] == "Error":
                    raise ConnectionError(
                        message.get("description", "Unknown")
                    )

                elif message["type"] == "SpeechInterrupted" or (
                    message["type"] == "SpeechMetadata" and started
                ):
                    finished = True
                    return

        finally:
            self.speaking = False

            # Stopped halfway (error or timeout), so old audio may still arrive.
            # Start with a clean connection next time.
            if not finished:
                await self.close()

    # The customer started talking: stop making audio
    async def interrupt(self):
        if self.speaking and self.ws is not None:
            await self.ws.send(json.dumps({"type": "Interrupt"}))

    async def close(self):

        ws, self.ws = self.ws, None

        if ws is not None:
            await ws.close()
