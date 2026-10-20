export interface TraceSample {
  t: number; // ms since prompt end
  rms: number;
}

/**
 * Energy timeline of the CURRENT turn, measured from the moment the prompt finished
 * (t = 0). Read by the waveform canvas on every animation frame - no React re-render.
 */
export class TurnTrace {
  origin: number | null = null;
  samples: TraceSample[] = [];
  speechStart: number | null = null;
  speechEnd: number | null = null;
  threshold = 0.02;
  level = 0; // latest RMS, any time (for the live meter)
  private readonly cap = 900;

  reset(): void {
    this.origin = null;
    this.samples = [];
    this.speechStart = this.speechEnd = null;
  }

  begin(tPromptEnd: number): void {
    this.reset();
    this.origin = tPromptEnd;
  }

  push(tAbs: number, rms: number, threshold?: number): void {
    this.level = rms;
    if (threshold != null) this.threshold = threshold;
    if (this.origin == null || tAbs < this.origin || this.samples.length >= this.cap) return;
    this.samples.push({ t: tAbs - this.origin, rms });
  }

  markStart(tAbs: number): void {
    if (this.origin != null && this.speechStart == null) this.speechStart = Math.max(0, tAbs - this.origin);
  }

  markEnd(tAbs: number): void {
    if (this.origin != null && this.speechStart != null) this.speechEnd = Math.max(this.speechStart, tAbs - this.origin);
  }

  get lastT(): number {
    return this.samples.length ? this.samples[this.samples.length - 1].t : 0;
  }
}

export const fmtMs = (ms: number): string => `${Math.round(ms).toLocaleString("en-US")} ms`;
