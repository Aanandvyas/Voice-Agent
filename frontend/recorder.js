// recorder.js: runs next to the page in the browser's audio thread.
//
// The microphone gives 44100 or 48000 samples per second as numbers from -1 to
// 1. Deepgram wants 16000 per second as whole numbers (16 bits). This converts
// them and sends pieces of 80 ms, the size Deepgram recommends.

const OUTPUT_RATE = 16000;
const PIECE = 1280; // 80 ms of 16000 samples per second

class Recorder extends AudioWorkletProcessor {

  constructor() {
    super();
    this.step = sampleRate / OUTPUT_RATE; // input samples per output sample
    this.sum = 0;
    this.count = 0;
    this.position = 0;
    this.piece = new Int16Array(PIECE);
    this.filled = 0;
  }

  process(inputs) {
    const channel = inputs[0][0];

    if (!channel) return true;

    for (const sample of channel) {
      // Average the input samples that belong to one output sample
      this.sum += sample;
      this.count += 1;
      this.position += 1;

      if (this.position < this.step) continue;

      const average = Math.max(-1, Math.min(1, this.sum / this.count));
      this.piece[this.filled++] = average * 32767;

      this.position -= this.step;
      this.sum = 0;
      this.count = 0;

      if (this.filled === PIECE) {
        this.port.postMessage(this.piece.slice().buffer);
        this.filled = 0;
      }
    }

    return true; // keep running
  }
}

registerProcessor("recorder", Recorder);
