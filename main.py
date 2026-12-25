import json, os
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

load_dotenv()
DG = {"Authorization": f"Token {os.environ['DEEPGRAM_API_KEY']}"}
GROQ = {"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}

SYSTEM = {"role": "system", "content": (
    "You are a friendly voice weather assistant. Reply in English in one or two "
    "short spoken sentences, with no markdown, lists or emojis. Always use "
    "get_weather for current weather and never guess it. You only have current "
    "conditions, not forecasts. If no city is given, ask for one.")}

TOOLS = [{"type": "function", "function": {
    "name": "get_weather",
    "description": "Get the current weather for a city",
    "parameters": {"type": "object",
                   "properties": {"city": {"type": "string", "description": "City name only"}},
                   "required": ["city"]}}}]

CODES = {0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
         45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
         61: "light rain", 63: "rain", 65: "heavy rain", 71: "light snow", 73: "snow",
         75: "heavy snow", 80: "light showers", 81: "showers", 82: "violent showers",
         95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail"}

app = FastAPI()

async def stt(http, audio):
    r = await http.post("https://api.deepgram.com/v1/listen",
        params={"model": "nova-3", "smart_format": "true", "keyterm": "Jabalpur"},
        headers={**DG, "Content-Type": "audio/webm"}, content=audio)
    r.raise_for_status()
    return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]

async def get_weather(http, city):
    r = await http.get("https://geocoding-api.open-meteo.com/v1/search",
                       params={"name": city.split(",")[0].strip(), "count": 1})
    r.raise_for_status()
    places = r.json().get("results")
    if not places:
        return {"error": f"City not found: {city}"}
    p = places[0]
    r = await http.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": p["latitude"], "longitude": p["longitude"],
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"})
    r.raise_for_status()
    c = r.json()["current"]
    return {"city": p["name"], "country": p.get("country"),
            "temperature_c": c["temperature_2m"],
            "humidity_percent": c["relative_humidity_2m"],
            "wind_kmh": c["wind_speed_10m"],
            "conditions": CODES.get(c["weather_code"], "unknown")}

async def ask_llm(http, history):
    messages = [SYSTEM, *history]
    for _ in range(3):
        r = await http.post("https://api.groq.com/openai/v1/chat/completions",
            headers=GROQ, json={"model": "openai/gpt-oss-20b", "messages": messages,
                                "tools": TOOLS, "tool_choice": "auto"})
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        calls = msg.get("tool_calls")
        if not calls:
            return msg.get("content") or "Sorry, I didn't get an answer."
        messages.append({"role": "assistant", "content": msg.get("content") or "",
                         "tool_calls": calls})
        for call in calls:
            try:
                args = json.loads(call["function"]["arguments"])
                result = await get_weather(http, args["city"])
            except Exception as e:
                print("Tool error:", repr(e))
                result = {"error": "Weather lookup failed"}
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(result)})
    return "Sorry, I couldn't get the weather just now."

async def tts(http, text):
    r = await http.post("https://api.deepgram.com/v1/speak",
        params={"model": "aura-2-thalia-en"}, headers=DG, json={"text": text})
    r.raise_for_status()
    return r.content

@app.websocket("/ws")
async def voice(ws: WebSocket):
    await ws.accept()
    history = []
    async with httpx.AsyncClient(timeout=30) as http:
        try:
            while True:
                audio = await ws.receive_bytes()
                try:
                    text = await stt(http, audio)
                    if not text:
                        await ws.send_json({"type": "error", "text": "I didn't hear anything."})
                        continue
                    await ws.send_json({"type": "user", "text": text})
                    user = {"role": "user", "content": text}
                    reply = await ask_llm(http, history + [user])
                    # Keep three exchanges to stay under Groq's token limit
                    history = (history + [user, {"role": "assistant", "content": reply}])[-6:]
                    await ws.send_json({"type": "assistant", "text": reply})
                    await ws.send_bytes(await tts(http, reply))
                except httpx.HTTPStatusError as e:
                    print(e.response.status_code, e.response.text)
                    await ws.send_json({"type": "error",
                                        "text": f"Service error {e.response.status_code}"})
                except httpx.RequestError as e:
                    print(repr(e))
                    await ws.send_json({"type": "error", "text": "Network error, try again."})
        except WebSocketDisconnect:
            pass