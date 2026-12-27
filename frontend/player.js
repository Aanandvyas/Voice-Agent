// player.js: plays the agent's voice, in the browser's audio thread.
//
// WHY A CUSHION?
// Sound must never stop, but pieces come over the internet at uneven times. If
// we play each piece at once, the smallest delay gives a gap. So we first
// collect a little sound (the cushion) and only then start. A late piece then
// eats from the cushion, and nobody hears it.
//
//     bigger cushion = smoother, but the agent answers a little later
//
// If it still runs out, we wait until the cushion is full again and make it
// bigger for the rest of the call. The page writes this in the logs.
//
// WHY FADES?
// Sound that starts or stops suddenly gives a click. So it fades in and out
// over a few milliseconds.

const CUSHION = 0.2;      // seconds
const CUSHION_STEP = 0.15; // added every time the sound runs out
const CUSHION_MAX = 0.5;

const FADE_IN = 1 / (0.005 * sampleRate); // 5 ms
const FADE_OUT = 0.98;                    // times this for every sample

class Player extends AudioWorkletProcessor {

  constructor() {
    super();
    this.sentences = []; // waiting or playing, the first one is playing
    this.cushion = CUSHION * sampleRate;
    this.playing = false;
    this.volume = 0;
    this.last = 0;       // the last sample, to fade out from
    this.ranOutAt = null;

    this.port.onmessage = ({ data }) => this[data.type](data);
  }

  // ---------- Messages from app.js ----------

  start({ id }) {
    this.sentences.push({
      id, pieces: [], offset: 0, arrived: 0, played: 0, complete: false
    });
  }

  piece({ samples }) {
    const sentence = this.sentences.at(-1);
    if (!sentence || sentence.complete) return;
    sentence.pieces.push(samples);
    sentence.arrived += samples.length;
  }

  end({ id }) {
    const sentence = this.sentences.find((item) => item.id === id);
    if (sentence) sentence.complete = true;
  }

  // The customer interrupts. Report how far each sentence was played.
  stop() {
    this.port.postMessage({
      type: "stopped",
      sentences: this.sentences.map(({ id, arrived, played, complete }) => ({
        id,
        part: complete && arrived ? played / arrived : 0
      }))
    });
    this.sentences = [];
    this.playing = false;
    this.ranOutAt = null;
  }

  // ---------- Playing ----------

  // Is there enough sound to start?
  ready(sentence) {
    const waiting = sentence.arrived - sentence.played;
    return waiting > 0 && (sentence.complete || waiting >= this.cushion);
  }

  // The next sample, or null for silence
  next() {
    let sentence = this.sentences[0];

    // Finished: report it and go on with the next one
    while (sentence?.complete && sentence.played === sentence.arrived) {
      this.port.postMessage({ type: "finished", id: sentence.id });
      this.sentences.shift();
      this.playing = false;
      sentence = this.sentences[0];
    }

    if (!sentence) return null;

    if (!this.playing) {
      if (!this.ready(sentence)) return null;

      this.playing = true;

      if (this.ranOutAt !== null) {
        this.port.postMessage({
          type: "gap",
          id: sentence.id,
          ms: Math.round((currentTime - this.ranOutAt) * 1000)
        });
        this.ranOutAt = null;
      }
    }

    if (sentence.played === sentence.arrived) {
      // Ran out in the middle of a sentence
      this.playing = false;
      this.ranOutAt = currentTime;
      this.cushion = Math.min(
        this.cushion + CUSHION_STEP * sampleRate,
        CUSHION_MAX * sampleRate
      );
      return null;
    }

    const sample = sentence.pieces[0][sentence.offset++];
    sentence.played += 1;

    if (sentence.offset === sentence.pieces[0].length) {
      sentence.pieces.shift();
      sentence.offset = 0;
    }

    return sample / 32768;
  }

  process(inputs, outputs) {
    const output = outputs[0][0];

    for (let i = 0; i < output.length; i++) {
      const sample = this.next();

      if (sample === null) {
        this.last *= FADE_OUT;
        this.volume = 0;
      } else {
        this.volume = Math.min(1, this.volume + FADE_IN);
        this.last = sample * this.volume;
      }

      output[i] = this.last;
    }

    return true; // keep running
  }
}

registerProcessor("player", Player);
