# Customer-Support-Voice-Agent

This is a small customer-support voice agent with a browser interface. It uses
FastAPI for the backend, PostgreSQL for orders and chat history, Groq for the
agent, and Deepgram for speech recognition and speech output.

The agent can look up order and tracking details, check cancellation or refund
eligibility, and submit a request after the customer confirms. A submitted
refund request is only recorded; this application does not send money.

## What you need

- Python 3.11
- A PostgreSQL database (the setup instructions use Supabase)
- A Groq API key
- A Deepgram API key for voice calls

## Set up on Windows

Open PowerShell in the project folder:

```powershell
cd "W:\voice agent"
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Create a `.env` file in the project folder and add your own values:

```dotenv
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/DATABASE
BACKEND_API_URL=http://127.0.0.1:8000
GROQ_API_KEY=your-groq-api-key
DEEPGRAM_API_KEY=your-deepgram-api-key

# Optional; these are the defaults used by the app.
GROQ_MODEL=openai/gpt-oss-120b
DEEPGRAM_STT_MODEL=flux-general-en
DEEPGRAM_TTS_MODEL=flux-meena-en
```

Use the connection string provided by your PostgreSQL host. If the password
contains special characters, URL-encode them in the connection string. Keep
`.env` private; it contains credentials.

## Set up the database

For a new, empty database, run `setup/schema.sql` in the database provider's SQL
editor. Then, from the activated virtual environment, add the sample customers
and orders:

```powershell
python seed.py
```

The seed script skips adding the sample data if it is already present.

## Demo note

The customer selector in the browser is for testing, not login. The customer ID
is not proof of identity, so do not expose this app publicly until customer
authentication is in place. The agent asks for confirmation before submitting a
cancellation or refund request.

## Start the application

From the project folder, with the virtual environment activated:

```powershell
python -m uvicorn main:app --reload
```

Open the browser interface at <http://127.0.0.1:8000/app/>. The API docs are at
<http://127.0.0.1:8000/docs>. Allow microphone access in the browser to speak
with the agent. The frontend is served by FastAPI; no npm install is needed.

## Test the agent

The conversations in `evals/scenarios.py` are played with the real AI model and
scored automatically. The tests use recorded backend answers, so they do not
need the database and never send a real request.

```powershell
python -m evals.run
python -m evals.run --repeat 3 --name "new prompt"
```

Run them before and after every change to the prompt, the model or the tools.

### Langfuse (optional)

With these keys in `.env`, every call and every test run is recorded in
Langfuse. Create a free project at <https://langfuse.com> to get them. Use the
base URL of the region that you chose.

```dotenv
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

Live tracing uses one trace per customer turn, with model generations and tool
calls nested under the turn. Conversations are grouped by session and attributed
to the server-known customer ID. Langfuse masking redacts API keys, authorization
headers, email addresses and phone numbers before upload. Names and order details
may still be present, so only enable Langfuse tracing for environments that
have consent for AI observability data.
