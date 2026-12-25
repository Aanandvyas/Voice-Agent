import { useEffect, useRef, useState } from "react";
import "./App.css";

type ConnectionStatus =
  | "connecting"
  | "ready"
  | "recording"
  | "thinking"
  | "speaking"
  | "disconnected";

type VoiceMessage = {
  type: "user" | "assistant" | "error";
  text: string;
};

export default function App() {
  const ws = useRef<WebSocket | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const [messages, setMessages] = useState<VoiceMessage[]>([]);

  useEffect(() => {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${protocol}//${window.location.hostname}:8000/ws`);
    socket.binaryType = "blob";
    socket.onopen = () => setStatus("ready");
    socket.onclose = () => {
      if (ws.current === socket) setStatus("disconnected");
    };
    socket.onerror = () => setStatus("disconnected");
    socket.onmessage = (e) => {
      if (typeof e.data === "string") {
        try {
          const msg = JSON.parse(e.data) as VoiceMessage;
          setMessages((m) => [...m, msg]);
          if (msg.type === "error") setStatus("ready");
        } catch {
          setMessages((m) => [
            ...m,
            { type: "error", text: "Received an invalid response." },
          ]);
          setStatus("ready");
        }
        return;
      }
      const url = URL.createObjectURL(new Blob([e.data], { type: "audio/mpeg" }));
      const audio = new Audio(url);
      const finish = () => { URL.revokeObjectURL(url); setStatus("ready"); };
      audio.onended = finish;
      audio.onerror = finish;
      setStatus("speaking");
      audio.play().catch(finish);
    };
    ws.current = socket;
    return () => { ws.current = null; socket.close(); };
  }, []);

  async function toggle() {
    if (status === "recording") {
      recorder.current?.stop();
      setStatus("thinking");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      rec.ondataavailable = (e) => chunks.push(e.data);
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        if (ws.current?.readyState === WebSocket.OPEN) {
          ws.current.send(new Blob(chunks, { type: rec.mimeType }));
        } else {
          setMessages((m) => [
            ...m,
            { type: "error", text: "Connection lost. Please reconnect." },
          ]);
          setStatus("disconnected");
        }
      };
      recorder.current = rec;
      rec.start();
      setStatus("recording");
    } catch {
      setMessages((m) => [...m, { type: "error", text: "Microphone unavailable." }]);
    }
  }

  return (
    <main className="app-shell">
      <section className="voice-card" aria-label="Weather voice agent">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">W</span>
          <span>Weather Assistant</span>
        </div>

        <h1>How's the weather?</h1>
        <p className="subtitle">Ask me about the current conditions in any city.</p>

        <div className={`orb ${status}`} aria-hidden="true">
          <span className="orb-core" />
        </div>

        <button
          className={`talk-button ${status === "recording" ? "is-recording" : ""}`}
          onClick={toggle}
          disabled={!["ready", "recording"].includes(status)}
          type="button"
        >
          <span className="mic-icon" aria-hidden="true" />
          {status === "recording" ? "Stop & send" : "Start talking"}
        </button>

        <p className="status" role="status" aria-live="polite">
          <span className={`status-dot ${status}`} />
          {status === "ready" && "Ready"}
          {status === "connecting" && "Connecting"}
          {status === "recording" && "Listening"}
          {status === "thinking" && "Finding weather"}
          {status === "speaking" && "Speaking"}
          {status === "disconnected" && "Disconnected"}
        </p>

        {messages.length > 0 && (
          <div className="conversation" aria-live="polite">
            {messages.map((message, index) => (
              <div className={`message ${message.type}`} key={`${message.type}-${index}`}>
                <span>{message.type === "user" ? "You" : message.type === "assistant" ? "Assistant" : "Error"}</span>
                <p>{message.text}</p>
              </div>
            ))}
          </div>
        )}
      </section>
    </main>
  );
}