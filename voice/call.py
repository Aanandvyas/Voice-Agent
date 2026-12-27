"""
voice/call.py: one voice call, from "hello" to hanging up.

    browser --audio--> speech to text --text--> agent --sentences-->
    text to speech --audio--> browser

Several things happen at the same time in a call: listening, thinking, speaking
and saving. Each has its own task (a function that runs in the background), and
they pass work to each other through queues:

    _listen      reads what Deepgram heard          -> puts it in questions
    _answer      takes a question, runs the agent   -> puts sentences in speech
    _speak       takes a sentence, sends its audio to the browser
    _save        writes finished turns to the database
    _read_browser  reads the microphone audio and the buttons of the page

WHEN THE CUSTOMER INTERRUPTS
----------------------------
The browser stops the sound and reports which sentences were really heard. Only
those stay in the history. This matters: if the agent was cut off before
"Shall I send the cancellation request?", a "yes" was not an answer to that.

The agent itself is not stopped, only muted. It needs less than a second to
finish, and the history then knows what it did, for example that a request was
sent.

MESSAGES TO THE PAGE (JSON): status, customer, agent, audio_start, audio_end,
stop_audio, wait, log. Everything in bytes is audio.
"""

import asyncio
import json
import logging
import time

from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect

from agent import tracing
from agent.agent_loop import AgentLoop
from agent.backend_client import BackendClient
from agent.prompts import OFF_TOPIC
from agent.session_repository import SessionRepository
from agent.tool_executor import ToolExecutor
from database import SessionLocal
from services import usage_limits
from voice.speech_to_text import SpeechToText
from voice.text_to_speech import TextToSpeech

logger = logging.getLogger(__name__)


GREETING = "Hello, this is customer support. How can I help you?"

# Deepgram is paid per minute, so a forgotten browser tab must not run all day
MAX_CALL_SECONDS = 15 * 60


def _ms_since(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


LIMIT_REACHED = {
    "call": "We have talked for a while, so I have to end this call now. "
            "You can call again. Goodbye.",
    "day": "We are very busy today, so I have to end this call now. "
           "Please try again tomorrow. Goodbye."
}


# What the agent said in one turn
@dataclass
class Reply:
    turn: int
    sentences: list = field(default_factory=list)   # (id, text)
    interrupted: bool = False
    result: dict | None = None                      # the "done" event
    wait_ms: int | None = None                      # silence before the answer


class Call:

    def __init__(self, browser: WebSocket):
        self.browser = browser
        self.send_lock = asyncio.Lock()

        self.db = SessionLocal()
        self.repository = SessionRepository(self.db)
        self.backend = BackendClient()
        self.agent = AgentLoop(ToolExecutor(self.backend))

        # These stay None when voice is not available. Typing still works.
        self.stt = None
        self.tts = None

        self.customer_id = None
        self.hang_up = asyncio.Event()  # we end the call ourselves
        self.session_id = None
        self.history = []

        self.turn = 0
        self.reply = None
        self.next_sentence_id = 0

        self.questions = asyncio.Queue()
        self.speech = asyncio.Queue()
        self.saves = asyncio.Queue()

        # Filled by the browser after stop_audio
        self.heard = set()
        self.browser_stopped = asyncio.Event()

    # ---------- Talking to the page ----------

    async def _send(self, message: dict):
        # The lock keeps messages from different tasks from mixing
        async with self.send_lock:
            await self.browser.send_text(json.dumps(message, default=str))

    async def _log(self, source: str, text: str, turn=None, **extra):
        await self._send({
            "type": "log",
            "turn": self.turn if turn is None else turn,
            "source": source,
            "text": text,
            **extra
        })

    # ---------- The call ----------

    async def run(self):

        tasks = []

        try:
            # The page says which customer is calling, once. It stays the same
            # for the whole call: nothing that is said can change it.
            start = json.loads(await self.browser.receive_text())
            self.customer_id = start["customer_id"]

            await self._prepare(use_microphone=bool(start.get("microphone")))

            tasks = [
                asyncio.create_task(self._answer()),
                asyncio.create_task(self._speak()),
                asyncio.create_task(self._save())
            ]

            if self.stt:
                tasks.append(asyncio.create_task(self._listen()))

            await self._send({
                "type": "status",
                "state": "ready",
                "listening": self.stt is not None
            })
            await self._say(GREETING, kind="greeting")

            async with asyncio.timeout(MAX_CALL_SECONDS):
                await self._until_the_end()

        except WebSocketDisconnect:
            pass

        except TimeoutError:
            await self._end_with_error("The call reached its time limit.")

        except ValueError as exc:
            # Our own clear messages, such as "Customer not found."
            await self._end_with_error(str(exc))

        except Exception:
            logger.exception("The call failed")
            await self._end_with_error(
                "Something went wrong. Look at the backend terminal."
            )

        finally:
            await self._finish(tasks)

    # Until the customer hangs up, or we do
    async def _until_the_end(self):

        reader = asyncio.create_task(self._read_browser())
        stopper = asyncio.create_task(self.hang_up.wait())

        try:
            await asyncio.wait(
                {reader, stopper},
                return_when=asyncio.FIRST_COMPLETED
            )

            if reader.done():
                reader.result()  # raises the error, if there was one
            else:
                await self._send({
                    "type": "status",
                    "state": "error",
                    "text": "The call has ended. You can call again later."
                })

        finally:
            reader.cancel()
            stopper.cancel()
            await asyncio.gather(reader, stopper, return_exceptions=True)

    # Returns the limit that is reached, or None
    def _limit_reached(self) -> str | None:

        if self.turn > usage_limits.MAX_QUESTIONS_PER_CALL:
            return "call"

        if not usage_limits.questions_per_day.allow():
            return "day"

        return None

    # Say goodbye, give the voice time to finish, and hang up
    async def _say_goodbye(self, limit: str):

        await self._log("Limit", f"Questions per {limit} reached", level="error")
        await self._say(LIMIT_REACHED[limit], kind="goodbye")
        await asyncio.sleep(9)

        self.hang_up.set()

    async def _end_with_error(self, text: str):
        try:
            await self._send({"type": "status", "state": "error", "text": text})
        except Exception:
            pass  # the page is already gone

    # Do everything slow at the same time, before the customer talks
    async def _prepare(self, use_microphone: bool):

        start = time.perf_counter()

        self.session_id = await asyncio.to_thread(
            self.repository.create_session,
            self.customer_id
        )

        async def connect(service, name):
            try:
                await service.connect()
                return service
            except Exception as exc:
                logger.warning("Could not connect %s: %s", name, exc)
                await self._log(
                    "Error",
                    f"{name} is not available: {exc}",
                    level="error"
                )
                return None

        async def nothing():
            return None

        self.stt, self.tts, _ = await asyncio.gather(
            connect(SpeechToText(), "Listening")
            if use_microphone else nothing(),
            connect(TextToSpeech(), "Speaking"),
            self.agent.warm_up()
        )

        await self._log("Call", "Connected", ms=_ms_since(start))

    async def _read_browser(self):

        while True:

            message = await self.browser.receive()

            if message["type"] == "websocket.disconnect":
                return

            if message.get("bytes"):

                if self.stt:
                    try:
                        await self.stt.send_audio(message["bytes"])
                    except Exception:
                        self.stt = None  # _listen reports the problem

                continue

            data = json.loads(message["text"])

            if data["type"] == "stopped":
                self.heard.update(data["heard"])
                self.browser_stopped.set()

            elif data["type"] == "text" and data["text"].strip():
                await self._interrupt()
                self.questions.put_nowait(
                    (data["text"].strip()[:1000], time.perf_counter())
                )

            elif data["type"] == "hang_up":
                return

    # ---------- Listening ----------

    async def _listen(self):

        try:
            async for event, text in self.stt.events():

                if event == "StartOfTurn":
                    await self._interrupt()

                if event == "EndOfTurn":
                    await self._send({"type": "customer_partial", "text": ""})

                    if text.strip():
                        self.questions.put_nowait(
                            (text.strip(), time.perf_counter())
                        )

                elif text:
                    await self._send({"type": "customer_partial", "text": text})

            problem = "the connection closed"

        except Exception as exc:
            logger.warning("Speech to text stopped", exc_info=True)
            problem = str(exc)

        self.stt = None
        await self._log(
            "Error",
            f"Listening stopped: {problem}. Type, or start a new call.",
            level="error"
        )

    async def _interrupt(self):

        if self.reply:
            self.reply.interrupted = True

        # Throw away sentences that were not spoken yet
        while not self.speech.empty():
            self.speech.get_nowait()

        self.browser_stopped.clear()
        await self._send({"type": "stop_audio"})

        if self.tts:
            try:
                await self.tts.interrupt()
            except Exception:
                pass  # speak() notices and opens a new connection

    # ---------- Thinking ----------

    async def _answer(self):

        while True:

            text, start = await self.questions.get()

            await self._finish_reply()

            self.turn += 1
            await self._send({
                "type": "customer",
                "turn": self.turn,
                "text": text
            })

            limit = self._limit_reached()

            if limit:
                await self._say_goodbye(limit)
                return

            reply = Reply(turn=self.turn)
            self.reply = reply

            # Another question is already waiting, so nobody hears this one
            reply.interrupted = not self.questions.empty()

            try:
                async for event in self.agent.run_stream(
                    text,
                    self.customer_id,
                    self.history,
                    self.session_id
                ):
                    if event["type"] == "done":
                        reply.result = event
                    else:
                        await self._say(
                            event["text"],
                            kind=event["type"],
                            reply=reply,
                            start=start
                        )

                self._score_wait(reply)
                await self._log_result(reply)

            except WebSocketDisconnect:
                raise

            except Exception:
                logger.exception("The agent failed")
                await self._log(
                    "Error",
                    "The agent failed. Look at the backend terminal.",
                    level="error"
                )

    # Send the silence to Langfuse. It needs both the wait and the trace_id, and
    # either can come first, so this is called after both.
    def _score_wait(self, reply: Reply):
        if reply.result and reply.wait_ms is not None:
            tracing.score(
                reply.result["trace_id"],
                "silence_seconds",
                reply.wait_ms / 1000
            )

    async def _show_wait(self, reply: Reply, turn: int, start: float):
        reply.wait_ms = _ms_since(start)
        await self._send({"type": "wait", "turn": turn, "ms": reply.wait_ms})
        self._score_wait(reply)

    async def _log_result(self, reply: Reply):

        result = reply.result

        # The customer only hears an apology, so show the real reason here
        if result["error"]:
            await self._log(
                "AI model",
                result["error"],
                turn=reply.turn,
                level="error"
            )

        for item in result["guarded"]:

            # The agent refused by itself, so nothing went wrong
            if item["problem"] == "off_topic" and OFF_TOPIC in item["sentence"]:
                await self._log("Topic", "Not about an order", turn=reply.turn)
                continue

            await self._log(
                "Guard",
                f"Stopped ({item['problem']}): {item['sentence']}",
                turn=reply.turn,
                level="error"
            )

        tools = iter(result["tools_used"])

        for step in result["timings"]["steps"]:

            if step["step"].startswith("tool "):

                tool = next(tools)

                await self._log(
                    "Tool",
                    tool["tool"],
                    turn=reply.turn,
                    ms=step["ms"],
                    detail={
                        "arguments": tool["arguments"],
                        "result": tool["result"]
                    },
                    level="info" if tool["result"].get("ok") else "error"
                )
            else:
                await self._log(
                    "AI model",
                    step["step"].replace("model round", "Round"),
                    turn=reply.turn,
                    ms=step["ms"]
                )

    # Keep only what the customer heard, then save the turn. This happens when
    # the next question arrives, because only then we know what was heard.
    async def _finish_reply(self, wait_for_browser: bool = True):

        reply, self.reply = self.reply, None

        if reply is None or reply.result is None:
            return

        messages = reply.result["conversation_history"]

        if self.tts and wait_for_browser:

            try:
                await asyncio.wait_for(self.browser_stopped.wait(), 0.5)
            except TimeoutError:
                pass  # no answer: count only what we know was heard

            self._keep_what_was_heard(reply, messages)

        new_messages = messages[len(self.history):]
        self.history = messages
        self.saves.put_nowait(new_messages)

    def _keep_what_was_heard(self, reply: Reply, messages: list):

        # Sentences from before a tool call are in another message
        final = [
            (sentence_id, text)
            for sentence_id, text in reply.sentences
            if text in reply.result["response"]
        ]

        heard = [text for sentence_id, text in final if sentence_id in self.heard]

        if len(heard) < len(final):
            # "..." shows the model that it was cut off
            messages[-1] = {
                "role": "assistant",
                "content": " ".join([*heard, "..."])
            }

    # ---------- Speaking ----------

    # Show a sentence on the page and put it in line to be spoken
    async def _say(self, text, kind, reply=None, start=None):

        self.next_sentence_id += 1
        sentence_id = self.next_sentence_id

        # Fillers are not part of the history
        if reply and kind == "sentence":
            reply.sentences.append((sentence_id, text))

        if reply and reply.interrupted:
            return

        turn = reply.turn if reply else self.turn

        await self._send({
            "type": "agent",
            "turn": turn,
            "id": sentence_id,
            "text": text,
            "kind": kind
        })

        if self.tts:
            self.speech.put_nowait((sentence_id, text, reply, turn, start))

        elif start and reply.wait_ms is None:
            # No voice: the text is the first thing the customer notices
            await self._show_wait(reply, turn, start)

    async def _speak(self):

        while True:

            sentence_id, text, reply, turn, start = await self.speech.get()
            speak_start = time.perf_counter()
            first = True

            async def on_audio(audio: bytes):
                nonlocal first

                if reply and reply.interrupted:
                    return

                if first:
                    first = False

                    # The silence the customer heard, from the end of the
                    # question to the first sound of the answer
                    if reply and reply.wait_ms is None:
                        await self._show_wait(reply, turn, start)
                        await self._log(
                            "Voice",
                            "First sound",
                            turn=turn,
                            ms=_ms_since(speak_start)
                        )

                    await self._send({"type": "audio_start", "id": sentence_id})

                async with self.send_lock:
                    await self.browser.send_bytes(audio)

            try:
                await self.tts.speak(text, on_audio)

                if not first and not (reply and reply.interrupted):
                    await self._send({"type": "audio_end", "id": sentence_id})

            except WebSocketDisconnect:
                raise

            except Exception as exc:
                logger.warning("Text to speech failed", exc_info=True)
                await self._log(
                    "Error",
                    f"Could not speak this sentence: {exc}",
                    turn=turn,
                    level="error"
                )

    # ---------- Saving ----------

    async def _save(self):

        while True:

            messages = await self.saves.get()

            try:
                await asyncio.to_thread(
                    self.repository.append_messages,
                    self.session_id,
                    self.customer_id,
                    messages
                )
            except Exception:
                logger.exception("Could not save the conversation")

            finally:
                self.saves.task_done()

    # Always runs, also after an error: save, close the chat, close connections
    async def _finish(self, tasks: list):

        # tasks[2] is _save. Let it finish what is in the queue first.
        for task in tasks[:2] + tasks[3:]:
            task.cancel()

        await self._finish_reply(wait_for_browser=False)

        if tasks:
            await self.saves.join()
            tasks[2].cancel()

        await asyncio.gather(*tasks, return_exceptions=True)

        if self.session_id:
            try:
                await asyncio.to_thread(
                    self.repository.close_session,
                    self.session_id,
                    self.customer_id
                )
            except Exception:
                logger.exception("Could not close the chat")

        for service in (self.stt, self.tts, self.agent, self.backend):
            if service:
                try:
                    await service.close()
                except Exception:
                    logger.warning("Could not close a connection", exc_info=True)

        await asyncio.to_thread(self.db.close)
