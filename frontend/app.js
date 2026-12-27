// app.js: the page. It records the microphone, plays the agent's voice and
// shows what happens. All decisions are made in the backend (voice/call.py).
//
// Text from the backend is always added with textContent, never innerHTML, so
// a customer cannot put code into the page by typing it.

const SAMPLE_RATE = 24000; // same as in voice/text_to_speech.py

// A sentence counts as heard when this much of it was played
const HEARD = 0.8;

const page = {
  call: document.getElementById("call"),
  customer: document.getElementById("customer"),
  showLogs: document.getElementById("show-logs"),
  status: document.getElementById("status"),
  timeline: document.getElementById("timeline"),
  typing: document.getElementById("typing"),
  message: document.getElementById("message")
};

let socket = null;
let player = null;
let microphone = null;
let failed = false; // an error message is shown, so do not replace it


function setStatus(text, kind = "") {
  page.status.textContent = text;
  page.status.className = kind;
}

function add(parent, tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  parent.append(element);
  return element;
}


// ---------- Timeline ----------

let turns = new Map();     // turn number -> the elements of that row
let sentences = new Map(); // sentence id -> its element
let partial = null;        // the row that shows words while they are spoken

// Follow the conversation, but not if the person scrolled up to read
function follow(change) {
  const root = document.documentElement;
  const atBottom = root.scrollHeight - root.scrollTop - root.clientHeight < 80;
  change();
  if (atBottom) root.scrollTop = root.scrollHeight;
}

function getTurn(number) {
  if (!turns.has(number)) {
    const row = add(page.timeline, "section", "turn");
    turns.set(number, {
      said: add(row, "div", "said"),
      logs: add(row, "ul", "logs")
    });
    // Keep the row with unfinished words at the end
    if (partial) page.timeline.append(partial.row);
  }
  return turns.get(number);
}

function showPartial(text) {
  if (!text) {
    partial?.row.remove();
    partial = null;
    return;
  }
  if (!partial) {
    const row = add(page.timeline, "section", "turn");
    partial = { row, text: add(add(row, "div", "said"), "p", "customer partial") };
  }
  partial.text.textContent = text;
}

function showAgent({ turn, id, text, kind }) {
  const { said } = getTurn(turn);
  const line = add(said, "p", kind === "filler" ? "agent filler" : "agent", text);
  sentences.set(id, line);
}

function showWait({ turn, ms }) {
  const { said } = getTurn(turn);
  const wait = document.createElement("div");
  wait.className = "wait";
  add(wait, "span").style.width = `${ms / 10}px`;
  add(wait, "span", "", `${(ms / 1000).toFixed(1)} s of silence`);

  // Right after what the customer said
  const customer = said.querySelector(".customer");
  if (customer) customer.after(wait);
}

function showLog({ turn, source, text, ms, detail, level }) {
  const item = add(getTurn(turn).logs, "li", level === "error" ? "error" : "");
  add(item, "span", "source", source);
  add(item, "span", "text", text);
  add(item, "span", "ms", ms === undefined ? "" : `${ms} ms`);

  if (detail) {
    const details = add(item, "details");
    add(details, "summary", "", "Details");
    add(details, "pre", "", JSON.stringify(detail, null, 2));
  }
}


// ---------- Playing the agent's voice ----------

class Player {

  constructor() {
    this.context = new AudioContext({ sampleRate: SAMPLE_RATE });
    this.nextStart = 0;     // when the next piece must start
    this.pieces = new Set(); // pieces that are playing or waiting
    this.current = null;    // the sentence that is arriving now
    this.waiting = [];      // sentences not yet reported to the backend
  }

  startSentence(id) {
    this.current = { id, start: null, end: null, complete: false };
    this.waiting.push(this.current);
  }

  endSentence(id) {
    const sentence = this.waiting.find((item) => item.id === id);
    if (sentence) sentence.complete = true;
  }

  play(bytes) {
    if (!this.current || !bytes.byteLength) return;

    const samples = new Int16Array(bytes);
    const buffer = this.context.createBuffer(1, samples.length, SAMPLE_RATE);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;

    const piece = this.context.createBufferSource();
    piece.buffer = buffer;
    piece.connect(this.context.destination);

    // Each piece starts exactly when the one before it ends
    const start = Math.max(this.nextStart, this.context.currentTime + 0.03);
    piece.start(start);
    this.nextStart = start + buffer.duration;

    this.current.start ??= start;
    this.current.end = this.nextStart;

    this.pieces.add(piece);
    piece.onended = () => this.pieces.delete(piece);
  }

  // Silence now. Returns the ids that were heard and those that were not.
  stop() {
    const now = this.context.currentTime;
    const heard = [];
    const unheard = [];

    for (const { id, start, end, complete } of this.waiting) {
      const enough = complete && now >= start + (end - start) * HEARD;
      (enough ? heard : unheard).push(id);
    }

    for (const piece of this.pieces) piece.stop();

    this.pieces.clear();
    this.waiting = [];
    this.current = null;
    this.nextStart = 0;

    return { heard, unheard };
  }

  close() {
    this.stop();
    this.context.close();
  }
}


// ---------- Microphone ----------

async function openMicrophone() {
  // echoCancellation: otherwise the agent hears itself and stops talking
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true
    }
  });

  const context = new AudioContext();

  try {
    await context.audioWorklet.addModule("recorder.js");
  } catch (error) {
    stream.getTracks().forEach((track) => track.stop());
    context.close();
    throw error;
  }

  const recorder = new AudioWorkletNode(context, "recorder", {
    numberOfOutputs: 0
  });
  context.createMediaStreamSource(stream).connect(recorder);

  recorder.port.onmessage = ({ data }) => {
    if (socket?.readyState === WebSocket.OPEN && microphone?.ready) {
      socket.send(data);
    }
  };

  return {
    ready: false, // becomes true when the backend is ready to listen
    close() {
      stream.getTracks().forEach((track) => track.stop());
      context.close();
    }
  };
}


// ---------- The call ----------

function onMessage({ data }) {

  if (data instanceof ArrayBuffer) {
    player?.play(data);
    return;
  }

  const message = JSON.parse(data);

  switch (message.type) {

    case "status":
      if (message.state === "ready") {
        page.typing.hidden = false;
        if (microphone && message.listening) {
          microphone.ready = true;
          setStatus("Connected. Just talk.", "live");
        } else if (microphone) {
          setStatus("Connected, but listening is not available. Type a message.", "live");
        } else {
          setStatus("Connected, but without a microphone. Type a message.", "live");
        }
      } else {
        failed = true;
        setStatus(message.text, "problem");
      }
      break;

    case "stop_audio": {
      const { heard, unheard } = player.stop();
      for (const id of unheard) sentences.get(id)?.classList.add("unheard");
      socket.send(JSON.stringify({ type: "stopped", heard }));
      break;
    }

    case "audio_start": player.startSentence(message.id); break;
    case "audio_end": player.endSentence(message.id); break;

    case "customer_partial": follow(() => showPartial(message.text)); break;
    case "agent": follow(() => showAgent(message)); break;
    case "wait": follow(() => showWait(message)); break;
    case "log": follow(() => showLog(message)); break;

    case "customer":
      follow(() => add(getTurn(message.turn).said, "p", "customer", message.text));
      break;
  }
}

async function startCall() {
  page.call.disabled = true;
  page.customer.disabled = true;
  page.timeline.replaceChildren();
  turns = new Map();
  sentences = new Map();
  partial = null;
  failed = false;
  setStatus("Connecting");

  // Browsers only allow sound after a click, so this must happen here
  player = new Player();
  player.context.resume();

  try {
    microphone = await openMicrophone();
  } catch (error) {
    console.warn(error);
    microphone = null; // typing still works
  }

  const protocol = location.protocol === "https:" ? "wss" : "ws";
  socket = new WebSocket(`${protocol}://${location.host}/voice/call`);
  socket.binaryType = "arraybuffer";

  socket.onopen = () => {
    socket.send(JSON.stringify({
      customer_id: Number(page.customer.value),
      microphone: microphone !== null
    }));
    page.call.textContent = "End call";
    page.call.classList.add("in-call");
    page.call.disabled = false;
  };

  socket.onmessage = onMessage;
  socket.onclose = endCall;
}

// Also runs when the backend ends the call
function endCall() {
  if (!socket) return;

  socket.onclose = null;
  socket.close();
  socket = null;

  microphone?.close();
  microphone = null;
  player.close();
  player = null;

  showPartial("");
  page.typing.hidden = true;
  page.call.textContent = "Start call";
  page.call.classList.remove("in-call");
  page.call.disabled = false;
  page.customer.disabled = false;

  if (!failed) setStatus("Call ended.");
}

page.call.onclick = () => (socket ? endCall() : startCall());

page.showLogs.onchange = () => {
  document.body.classList.toggle("no-logs", !page.showLogs.checked);
};

page.typing.onsubmit = (event) => {
  event.preventDefault();
  const text = page.message.value.trim();
  if (!text || !socket) return;
  socket.send(JSON.stringify({ type: "text", text }));
  page.message.value = "";
};
