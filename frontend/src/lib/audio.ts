import { nowMs } from "./socket";
import { FRAME_MS, VadCore } from "./vadCore";

export interface VadEvents {
  onFrame?: (t: number, rms: number, threshold: number, speaking: boolean) => void;
  onSpeechStart?: (t: number) => void;
  onSpeechEnd?: (t: number) => void;
}

/**
 * Microphone + Web Audio RMS analysis feeding the VadCore state machine.
 * The mic is opened per verification session and released with stop().
 */
export class MicVad {
  private ctx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private analyser: AnalyserNode | null = null;
  private buf: Float32Array<ArrayBuffer> | null = null;
  private timer: number | null = null;
  readonly core = new VadCore();

  constructor(private events: VadEvents) {}

  get threshold(): number { return this.core.threshold; }
  get armed(): boolean { return this.core.armed; }
  get speaking(): boolean { return this.core.speaking; }

  async start(): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    this.ctx = new AudioContext();
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 1024;
    src.connect(this.analyser);
    this.buf = new Float32Array(new ArrayBuffer(this.analyser.fftSize * 4));
    this.timer = window.setInterval(() => this.tick(), FRAME_MS);
  }

  /** The question is about to play: measure how much of it leaks into the mic. */
  startPrompt(): void { this.core.startPrompt(); }
  /** The question finished: start listening for the answer. */
  arm(t: number = nowMs()): void { this.core.arm(t); }
  disarm(): void { this.core.disarm(); }

  forceEnd(): number | null {
    const ev = this.core.forceEnd();
    if (!ev) return null;
    this.events.onSpeechEnd?.(ev.t);
    return ev.t;
  }

  private tick(): void {
    if (!this.analyser || !this.buf) return;
    this.analyser.getFloatTimeDomainData(this.buf);
    let sum = 0;
    for (let i = 0; i < this.buf.length; i++) sum += this.buf[i] * this.buf[i];
    const rms = Math.sqrt(sum / this.buf.length);
    const t = nowMs();
    const ev = this.core.frame(t, rms);
    if (ev?.type === "start") this.events.onSpeechStart?.(ev.t);
    if (ev?.type === "end") this.events.onSpeechEnd?.(ev.t);
    this.events.onFrame?.(t, rms, this.core.threshold, this.core.speaking);
  }

  /** Release the microphone (the browser's recording indicator turns off). */
  stop(): void {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
    this.stream?.getTracks().forEach((tr) => tr.stop());
    void this.ctx?.close();
    this.ctx = this.analyser = this.stream = null;
  }
}
