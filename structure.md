# Project Structure

This is a FastAPI customer-support voice agent with a browser-based voice
interface, PostgreSQL storage, Groq for conversation/tool calling, and Deepgram
for speech-to-text and text-to-speech.

## Top-level layout

```text
voice-agent/
|-- README.md                 Project setup and run instructions
|-- structure.md              This file map
|-- .gitignore                Files excluded from Git
|-- .env                      Local API keys and database settings (private)
|-- requirements.txt          Python dependencies
|
|-- main.py                   FastAPI app entry point
|-- database.py               SQLAlchemy engine, sessions, and DB dependencies
|-- models.py                 SQLAlchemy table definitions
|-- schemas.py                Pydantic API request/response shapes
|-- crud.py                   Shared database queries and writes
|-- seed.py                   Inserts sample customers and orders
|-- setup/
|   `-- schema.sql            PostgreSQL table and index definitions
|
|-- chat.py                   Text-based terminal chat client
|
|-- routers/                  HTTP and WebSocket endpoints
|-- services/                 Business rules and eligibility decisions
|-- agent/                    AI model, tools, prompts, and conversation state
|-- voice/                    Speech-to-text, text-to-speech, and call handling
|-- evals/                    Automatic test conversations and their scores
|-- frontend/                 Browser voice UI
|
|-- env/                      Local Python virtual environment (generated)
`-- __pycache__/              Python cache (generated)
```

`env/`, `__pycache__/`, and `.env` are local/generated files and are intentionally
excluded from normal source code changes.

## Application entry points

- `main.py` creates the FastAPI application, registers all routers, mounts the
  frontend at `/app/`, and checks the database during startup.
- `chat.py` runs a text conversation from the terminal. It is useful for testing
  the agent without speech.
- `python -m evals.run` plays the test conversations and scores them.
- The normal server command is:
  `python -m uvicorn main:app --reload`

## Backend data layers

### `database.py`

Creates the PostgreSQL SQLAlchemy engine and database session factories.
It also provides:

- `get_db()` for operations that can change data
- `get_read_db()` for read-only operations
- Connection idle checks that avoid unnecessarily pinging the database

### `models.py`

Defines SQLAlchemy models for:

- Customers and orders
- Order items and payments
- Shipments and tracking events
- Refund policies and refund requests
- Cancellation requests
- Conversation sessions and stored messages

### `schemas.py`

Defines Pydantic models that validate API input and control API output. It keeps
database models separate from JSON responses and excludes sensitive or internal
fields from responses.

### `crud.py`

Contains reusable SQLAlchemy queries and writes. It does not decide business
rules. Examples include finding a customer's order, loading tracking data,
locking an order for a request, and creating cancellation/refund rows.

### `setup/schema.sql`

Creates the PostgreSQL schema. Run it once for an empty database, then run
`python seed.py` to insert sample customers and orders.

### `seed.py`

Creates repeatable sample data for local demos. It skips data that is already
present.

## HTTP and WebSocket routers

### `routers/orders.py`

- `GET /orders/{order_number}`
- Returns order details for the requested customer.

### `routers/tracking.py`

- `GET /tracking/{order_number}`
- Returns shipment status and tracking events.

### `routers/cancellations.py`

- `GET /cancellations/{order_number}/eligibility`
- `POST /cancellations/{order_number}/requests`
- Checks whether cancellation is allowed, then saves a confirmed request.

### `routers/refunds.py`

- `GET /refunds/{order_number}/eligibility`
- `POST /refunds/{order_number}/requests`
- Checks whether a refund is allowed, then records a confirmed request.
- It records refund requests only; it does not transfer money.

### `routers/voice.py`

- `WS /voice/call`
- Accepts browser WebSocket connections for a voice call.
- Restricts connections to the same browser origin.

## Business services

The `services/` directory contains rules that sit behind the routers:

- `services/order_service.py`
  Loads and formats order details.
- `services/tracking_service.py`
  Loads and formats shipment/tracking details.
- `services/cancellation_service.py`
  Checks cancellation eligibility and creates cancellation requests.
- `services/refund_service.py`
  Checks payment, delivery, policy, time-window, and existing-request rules,
  then creates refund requests.
- `services/usage_limits.py`
  Limits the number of questions.

## AI agent

### `agent/agent_loop.py`

Main Groq/OpenAI-compatible conversation loop. It streams model text and tool
calls, runs tools, measures response timing, and returns updated conversation
history.

### `agent/prompts.py`

Contains the system prompt: voice style, supported tasks, order-number handling,
and required confirmation behavior.

### `agent/tool_definitions.py`

Describes the tools exposed to the model in JSON Schema format.

### `agent/tool_executor.py`

Validates model tool arguments, applies customer context, checks confirmation
requirements, and dispatches allowed tools. Unknown tools and invalid arguments
are refused.

### `agent/backend_client.py`

Calls the local FastAPI endpoints from the agent using `httpx`.

### `agent/confirmation.py`

Performs the extra guard for cancellation/refund submissions. It checks recent
tool results and requires a clear customer "yes" in the previous conversation
turn.

### `agent/reply_guard.py`

Checks every sentence before it is spoken and replaces off-topic answers,
promises, and claims that no tool result supports.

### `agent/session_repository.py`

Persists conversation sessions and ordered messages in PostgreSQL, including
session expiry and close/expired states.

### `agent/session_manager.py`

Alternative in-memory session manager retained for tests or experiments.
`SessionRepository` is the active persistent implementation used by the app.

### `agent/sentence_splitter.py`

Splits streamed model text into sentences so the voice pipeline can start
speaking before the entire reply has arrived.

### `agent/tracing.py`

Creates optional Langfuse traces for each customer turn. It attaches session
and customer context, records a stable `customer-turn` agent trace, masks
credentials and common PII before export, and sends timing scores. The official
Langfuse OpenAI integration captures model generations and Groq/OpenAI-compatible
usage; tool calls are recorded as child tool observations.

## Voice pipeline

### `voice/call.py`

Coordinates one live voice call:

1. Creates a conversation session.
2. Connects Deepgram and the Groq agent.
3. Reads browser microphone or typed text.
4. Streams agent sentences to text-to-speech.
5. Saves heard/finished conversation turns.
6. Handles interruptions and call cleanup.

### `voice/speech_to_text.py`

Uses a Deepgram WebSocket to convert microphone audio into turn events and
partial/final text.

### `voice/text_to_speech.py`

Uses a Deepgram WebSocket to convert agent sentences into browser audio.

## Tests

### `evals/scenarios.py`

The test conversations: what the customer says and what must happen. Add a
conversation here when the agent does something wrong.

### `evals/run.py`

Plays the conversations with the real AI model, prints the scores and sends
them to Langfuse when keys are set.

### `evals/checks.py`

The scoring rules, plus an optional second AI call that looks for made-up
answers.

### `evals/recorded_backend.py`, `evals/recorded_responses.json`, `evals/record.py`

A pretend backend that answers with recordings of the real API, and the script
that makes new recordings. The tests therefore need no database.

## Browser frontend

### `frontend/index.html`

Page structure: customer selector, call button, status, conversation timeline,
logs, and optional text input.

### `frontend/app.js`

Coordinates the WebSocket, microphone, AudioWorklets, status updates, and
conversation timeline.

### `frontend/recorder.js`

Browser AudioWorklet that resamples microphone audio to 16 kHz linear16 and
send it as 80 ms chunks.

### `frontend/player.js`

Browser AudioWorklet that buffers, fades, and plays streamed agent audio while
reporting interruptions and playback gaps.

### `frontend/style.css`

Styles the call interface and conversation timeline.

## Typical request flow

### Normal API call

```text
Browser or agent
  -> main.py
  -> routers/
  -> services/
  -> crud.py
  -> models.py
  -> PostgreSQL
```

### Voice call

```text
Browser microphone
  -> recorder.js
  -> routers/voice.py
  -> voice/call.py
  -> voice/speech_to_text.py
  -> agent/agent_loop.py
  -> agent/tool_executor.py
  -> FastAPI backend
  -> agent/tool_executor.py
  -> agent/agent_loop.py
  -> voice/text_to_speech.py
  -> player.js
  -> browser speaker
```

The model never directly accesses PostgreSQL. It may only request registered
tools, and the tool executor adds the `customer_id` chosen on the page for
ownership checks.
