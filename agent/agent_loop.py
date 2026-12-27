"""
agent/agent_loop.py: the conversation between our code and the AI model.

HOW ONE CUSTOMER MESSAGE IS ANSWERED
------------------------------------
    1. Send the system prompt, the earlier messages, the new message and the
       list of tools to the model (hosted by Groq).
    2. The model answers in one of two ways:
         a) with text           -> this is the reply, we are done
         b) with tool calls     -> "please run get_tracking_details(1001)"
    3. For (b), WE run the tool, add the result to the messages and go back
       to step 1, so the model can use the result.

The model never touches the database. It can only ask, and tool_executor.py
decides what is allowed.

The model also remembers nothing between calls. That is why the full history
is sent every time, and why we return the updated history to be saved.

The roles in the messages:
    system      our instructions (not saved in the history)
    user        what the customer said
    assistant   what the model said, or which tools it wants
    tool        the result of a tool. tool_call_id says which call it answers.

TWO WAYS TO USE IT
------------------
    run_stream()   gives events while the reply is still being written. Use
                   this for voice: speak each event as soon as it arrives.
    run()          waits and returns only the final result. Good for tests.

Every sentence goes through reply_guard.py before it is spoken. If it had to
replace one, result["guarded"] says which and why. If the AI model did not
answer, result["error"] says why.

The events of run_stream():
    {"type": "filler",   "text": ...}   "One moment...", a tool has started
    {"type": "sentence", "text": ...}   the next sentence of the reply
    {"type": "done",     ...}           always last: the final result

HOW WE KEEP THE SILENCE SHORT
-----------------------------
    - reasoning_effort="low": the model thinks less before it answers
    - streaming: the first sentence is spoken while the rest is being written
    - a filler sentence covers the time a tool needs
    - several tools run at the same time
    - warm_up() opens the connection to Groq before the first question
    - result["timings"] shows where the time went, so measure before you change
"""

import os
import json
import asyncio
import logging
import re
import time

from dotenv import load_dotenv
from httpx2 import Limits
from openai.types import CompletionUsage

from agent import tracing
from agent.prompts import SYSTEM_PROMPT
from agent.reply_guard import check_sentence
from agent.sentence_splitter import SentenceSplitter
from agent.tool_definitions import TOOL_DEFINITIONS
from agent.tool_executor import ToolExecutor

load_dotenv()

logger = logging.getLogger(__name__)


# Spoken when a tool starts. Later these can be recorded once as audio, so they
# play instantly.
TOOL_FILLERS = {
    "get_order_details": "Let me check that order for you.",
    "get_tracking_details": "Let me check where your package is.",
    "check_cancellation_eligibility":
        "Let me check if that order can be cancelled.",
    "check_refund_eligibility": "Let me check the refund for you."
}

# Also used for the submit tools. Do not say "I'm sending it" there, because the
# request can still be refused.
DEFAULT_FILLER = "One moment, please."


# Milliseconds since start. perf_counter is a stopwatch: unlike the normal
# clock, it never jumps.
def _ms_since(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


# Turn an error of the AI model into one clear line for the logs. Groq says what
# is wrong in its answer, for example which limit was reached and when it ends.
def _explain(exc: Exception) -> str:

    status = getattr(exc, "status_code", None)

    if status is None:
        return f"No answer from Groq: {type(exc).__name__}: {exc}"

    body = getattr(exc, "body", None)
    message = body.get("message") if isinstance(body, dict) else None

    # The account ID does not have to be on the screen
    message = re.sub(r" in organization `?org_\w+`?", "", message or str(exc))

    hint = {
        401: "The GROQ_API_KEY in .env is wrong. ",
        404: "The GROQ_MODEL in .env does not exist. ",
        429: "Groq limit reached. "
    }.get(status, f"Groq error {status}. ")

    return hint + message


class AgentLoop:

    def __init__(
        self,
        tool_executor: ToolExecutor,
        max_tool_rounds: int = 5
    ):
        self.tool_executor = tool_executor
        self.max_tool_rounds = max_tool_rounds

        self.model = os.getenv(
            "GROQ_MODEL",
            "openai/gpt-oss-120b"
        )

        # Only the gpt-oss models are sure to accept "low", so other models do
        # not get this setting. Use "medium" if the answers become too careless.
        self.model_options = {}

        if self.model.startswith("openai/gpt-oss"):
            self.model_options["reasoning_effort"] = "low"

        api_key = os.getenv("GROQ_API_KEY")

        if not api_key:
            raise ValueError(
                "GROQ_API_KEY is missing from environment variables."
            )

        # Groq accepts the same requests as OpenAI, so we use the OpenAI library
        # and only change the address. The timeout is short because a customer
        # on a voice call will not wait a minute.
        openai = tracing.get_openai()

        self.client = openai.AsyncOpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=api_key,
            timeout=15.0,
            max_retries=1,
            # Opening a secure connection takes several trips to Groq. The
            # library normally drops it after 5 idle seconds, and a customer
            # often talks longer than that. So we keep it for 2 minutes.
            http_client=openai.DefaultAsyncHttpxClient(
                limits=Limits(keepalive_expiry=120.0)
            )
        )

    # Open the connection to Groq before it is needed. Call this once when the
    # call starts, for example while the greeting plays. Listing the models is
    # a small request that uses no tokens.
    async def warm_up(self):

        try:
            await self.client.models.list()
        except Exception:
            # Not a disaster: the first reply is only a little slower
            logger.warning("Could not warm up the AI model", exc_info=True)

    # Run one tool and measure it. Returns what goes into tools_used.
    async def _run_tool(
        self,
        tool_call: dict,
        customer_id: int,
        messages: list,
        turn: tracing.Turn
    ):

        start = time.perf_counter()
        tool_name = tool_call["function"]["name"]

        step = turn.step(
            tool_name,
            "tool",
            input=tool_call["function"]["arguments"]
        )

        # The arguments arrive as text and can be broken JSON. We report that
        # to the model, so it can try again.
        try:
            arguments = json.loads(tool_call["function"]["arguments"])
        except (json.JSONDecodeError, TypeError):
            arguments = {}
            tool_result = {
                "ok": False,
                "error": "Tool arguments were not valid JSON."
            }
        else:
            tool_result = await self.tool_executor.execute(
                tool_name=tool_name,
                arguments=arguments,
                customer_id=customer_id,
                messages=messages
            )

        step.end(
            tool_result,
            error=None if tool_result.get("ok") else tool_result.get("error")
        )

        return {
            "tool": tool_name,
            "arguments": arguments,
            "result": tool_result
        }, _ms_since(start)

    # A tool call also arrives in pieces: first the name, then the arguments
    # bit by bit. index says which call a piece belongs to. This joins them.
    @staticmethod
    def _collect_tool_calls(pieces, tool_calls: dict):

        for piece in pieces:

            call = tool_calls.setdefault(piece.index, {
                "id": "",
                "type": "function",
                "function": {"name": "", "arguments": ""}
            })

            if piece.id:
                call["id"] = piece.id

            if piece.function and piece.function.name:
                call["function"]["name"] = piece.function.name

            if piece.function and piece.function.arguments:
                call["function"]["arguments"] += piece.function.arguments

    # Groq can put the token count in its own field x_groq instead of usage.
    # Langfuse only looks in usage, so copy it there.
    @staticmethod
    def _fix_usage(chunk):

        extra = getattr(chunk, "x_groq", None)
        usage = extra.get("usage") if isinstance(extra, dict) else None

        if chunk.usage is None and usage:
            read = usage.get("prompt_tokens") or 0
            written = usage.get("completion_tokens") or 0

            chunk.usage = CompletionUsage(
                prompt_tokens=read,
                completion_tokens=written,
                total_tokens=read + written
            )

    # customer_id must come from our own session, never from the model or from
    # what the customer says.
    #
    # This is a generator: yield hands over one event and then continues here.
    # Read it with:   async for event in agent.run_stream(...)
    #
    # session_id is only used to group the turns of one call in Langfuse.
    async def run_stream(
        self,
        user_message: str,
        customer_id: int,
        conversation_history: list | None = None,
        session_id: str | None = None
    ):

        if not user_message.strip():
            raise ValueError("User message cannot be empty.")

        turn = tracing.Turn(user_message, customer_id, session_id)

        # finally also runs when the customer hangs up halfway
        try:
            async for event in self._run_turn(
                user_message,
                customer_id,
                conversation_history,
                turn
            ):
                yield event
        finally:
            turn.end()

    # The real work of run_stream. turn records it for Langfuse.
    async def _run_turn(
        self,
        user_message: str,
        customer_id: int,
        conversation_history: list | None,
        turn: tracing.Turn
    ):

        turn_start = time.perf_counter()

        # first_reply_ms is the silence the customer hears. Filler counts too.
        timings = {
            "first_reply_ms": None,
            "first_sentence_ms": None,
            "total_ms": None,
            "steps": []
        }

        messages = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT
            }
        ]

        if conversation_history:
            messages.extend(conversation_history)

        messages.append({
            "role": "user",
            "content": user_message
        })

        tools_used = []
        guarded = []

        # Check a sentence of the model. Returns what may be said, or None if
        # there is nothing left to say.
        def guard(sentence: str) -> str | None:

            # The rest of a joke or poem must not be said either
            if not tools_used and any(
                item["problem"] == "off_topic" for item in guarded
            ):
                return None

            safe, problem = check_sentence(sentence, messages)

            if problem is None:
                return sentence

            logger.warning("Reply guard (%s) stopped: %s", problem, sentence)
            turn.step("reply-guard", "guardrail", input=sentence).end(
                {"problem": problem, "said_instead": safe}
            )

            # Do not say the same replacement twice in one turn
            repeated = any(item["problem"] == problem for item in guarded)
            guarded.append({"problem": problem, "sentence": sentence})

            return None if repeated else safe

        # Build an event and note when the customer first heard something
        def speak(event_type: str, text: str):

            if timings["first_reply_ms"] is None:
                timings["first_reply_ms"] = _ms_since(turn_start)

            if (
                event_type == "sentence"
                and timings["first_sentence_ms"] is None
            ):
                timings["first_sentence_ms"] = _ms_since(turn_start)

            return {"type": event_type, "text": text}

        # Every reply ends here, also when something went wrong. This way the
        # history always contains the real reply. (Fillers are not saved.)
        # messages[1:] leaves out the system prompt.
        def finish(response: str, error: str | None = None):

            messages.append({
                "role": "assistant",
                "content": response
            })

            timings["total_ms"] = _ms_since(turn_start)
            logger.info("Turn timings: %s", timings)
            turn.end(response, timings)

            return {
                "type": "done",
                "response": response,
                "tools_used": tools_used,
                "guarded": guarded,
                "error": error,
                "conversation_history": messages[1:],
                "timings": timings,
                "trace_id": turn.trace_id
            }

        # The limit stops the model from asking for tools forever
        for round_number in range(1, self.max_tool_rounds + 1):

            round_start = time.perf_counter()
            first_token_ms = None

            splitter = SentenceSplitter()
            content = ""      # what the model wrote
            spoken = []       # what the customer hears of it
            tool_calls = {}
            already_guarded = len(guarded)

            try:
                with turn.recording():
                    stream = await self.client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        tools=TOOL_DEFINITIONS,
                        tool_choice="auto",
                        temperature=0,
                        stream=True,
                        **self.model_options,
                        **turn.request_options(round_number)
                    )

                # async with closes the connection, also if we stop early
                # because the customer interrupts
                async with stream:

                    async for chunk in stream:

                        self._fix_usage(chunk)

                        if not chunk.choices:
                            continue

                        delta = chunk.choices[0].delta

                        if (
                            first_token_ms is None
                            and (delta.content or delta.tool_calls)
                        ):
                            first_token_ms = _ms_since(round_start)

                        if delta.content:

                            content += delta.content

                            for sentence in splitter.add(delta.content):

                                sentence = guard(sentence)

                                if sentence:
                                    spoken.append(sentence)
                                    yield speak("sentence", sentence)

                        if delta.tool_calls:

                            self._collect_tool_calls(
                                delta.tool_calls,
                                tool_calls
                            )

                            # At most one filler per turn, and none if the
                            # customer already heard something
                            if timings["first_reply_ms"] is None:
                                name = tool_calls[
                                    delta.tool_calls[0].index
                                ]["function"]["name"]

                                yield speak(
                                    "filler",
                                    TOOL_FILLERS.get(name, DEFAULT_FILLER)
                                )

            # Covers timeouts, rate limits, a wrong API key and a connection
            # that breaks halfway. The customer gets a polite reply, and the
            # real error is written to the log.
            except Exception as exc:
                logger.exception("The AI model request failed")

                apology = (
                    "Sorry, I'm having a technical problem right now. "
                    "Please try again in a moment."
                )

                # An unfinished sentence was never spoken, so it is not in the
                # history either
                yield speak("sentence", apology)
                yield finish(" ".join([*spoken, apology]), _explain(exc))
                return

            timings["steps"].append({
                "step": f"model round {round_number}",
                "first_token_ms": first_token_ms,
                "ms": _ms_since(round_start)
            })

            last_sentence = splitter.finish()

            if last_sentence:
                last_sentence = guard(last_sentence)

            if last_sentence:
                spoken.append(last_sentence)
                yield speak("sentence", last_sentence)

            # The history must contain what was said, not what was stopped.
            # Otherwise the model would think that it made that promise.
            if len(guarded) > already_guarded:
                content = " ".join(spoken)

            # No tool calls, so this was the final reply
            if not tool_calls:

                if not content.strip():
                    content = (
                        "Sorry, I didn't catch that. "
                        "Could you say it again?"
                    )
                    yield speak("sentence", content)

                yield finish(content)
                return

            calls = [tool_calls[index] for index in sorted(tool_calls)]

            # The model's request must be in the history before the results
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": calls
            })

            # gather() runs all tools at the same time and returns the results
            # in the same order as the calls. Also safe for the submit tools:
            # the backend locks the order, so nothing is saved twice.
            results = await asyncio.gather(*[
                self._run_tool(call, customer_id, messages, turn)
                for call in calls
            ])

            for call, (used, tool_ms) in zip(calls, results):

                tools_used.append(used)

                timings["steps"].append({
                    "step": f"tool {used['tool']}",
                    "ms": tool_ms
                })

                # default=str turns dates and other types into text
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(
                        used["result"],
                        default=str
                    )
                })

            # Next round: the model now sees the tool results

        give_up = (
            "I couldn't complete your request after several tool calls. "
            "Please try again."
        )

        yield speak("sentence", give_up)
        yield finish(give_up)

    # Same work, but returns only the final result
    async def run(
        self,
        user_message: str,
        customer_id: int,
        conversation_history: list | None = None,
        session_id: str | None = None
    ):

        result = None

        async for event in self.run_stream(
            user_message,
            customer_id,
            conversation_history,
            session_id
        ):
            if event["type"] == "done":
                result = event

        return result

    async def close(self):
        await self.client.close()
