/**
 * Pure energy-VAD state machine (no Web Audio), so it can be unit-tested.
 *
 * Echo problem: the question is spoken through the speakers, and its tail (playback buffer +
 * room reverb) reaches the mic for a few hundred ms after `onend`. Counting that as the caller
 * would make every answer look ~0 ms fast. Two defences:
 *   1. While the prompt plays we record how loud it is in the mic (`bleedPeak`). After the prompt
 *      ends, the onset threshold starts at half that level and decays away (~200 ms time constant).
 *   2. Onset detection only begins once the line has gone quiet (3 quiet frames) after the prompt,
 *      or after QUIET_WAIT_MAX_MS if it never does (a genuine barge-in / constant noise).
 */

export const FRAME_MS = 25;
const START_FRAMES = 3; // ~75 ms of voice to confirm onset
const HANGOVER_MS = 900; // silence that ends an answer
const QUIET_FRAMES = 3;
const QUIET_WAIT_MAX_MS = 700;
const ECHO_DECAY_MS = 200;

export type VadEvent = { type: "start" | "end"; t: number } | null;

export class VadCore {
  noiseFloor = 0.008;
  armed = false;
  prompting = false;
  speaking = false;
  bleedPeak = 0;
  private armedAt = 0;
  private quietRun = 0;
  private quietSeen = false;
  private run = 0;
  private runStart = 0;
  private lastVoiced = 0;

  get threshold(): number {
    return Math.min(0.12, Math.max(0.015, this.noiseFloor * 3.5));
  }

  /** Threshold for detecting an onset right now (raised while the prompt's echo dies away). */
  onsetThreshold(t: number): number {
    const echo = this.bleedPeak * 0.5 * Math.exp(-(t - this.armedAt) / ECHO_DECAY_MS);
    return Math.max(this.threshold, echo);
  }

  startPrompt(): void {
    this.prompting = true;
    this.armed = false;
    this.bleedPeak = 0;
  }

  arm(t: number): void {
    this.prompting = false;
    this.armed = true;
    this.armedAt = t;
    this.speaking = false;
    this.quietRun = 0;
    this.quietSeen = false;
    this.run = 0;
    this.lastVoiced = 0;
  }

  disarm(): void {
    this.armed = false;
    this.prompting = false;
  }

  forceEnd(): VadEvent {
    if (!this.speaking) return null;
    this.speaking = false;
    return { type: "end", t: this.lastVoiced };
  }

  /** Feed one analysis frame; returns an onset/offset event if one happened. */
  frame(t: number, rms: number): VadEvent {
    if (this.prompting) {
      this.bleedPeak = Math.max(this.bleedPeak, rms);
      return null;
    }
    if (!this.speaking && rms < this.threshold) this.noiseFloor = this.noiseFloor * 0.97 + rms * 0.03;
    if (!this.armed) return null;

    if (!this.speaking) {
      const thr = this.onsetThreshold(t);
      const voiced = rms >= thr;
      if (!this.quietSeen) {
        this.quietRun = voiced ? 0 : this.quietRun + 1;
        if (this.quietRun >= QUIET_FRAMES || t - this.armedAt >= QUIET_WAIT_MAX_MS) this.quietSeen = true;
        else return null;
      }
      if (voiced) {
        if (this.run === 0) this.runStart = t - FRAME_MS / 2;
        this.run++;
        if (this.run >= START_FRAMES) {
          this.speaking = true;
          this.lastVoiced = t;
          return { type: "start", t: this.runStart };
        }
      } else this.run = 0;
      return null;
    }
    if (rms >= this.threshold) this.lastVoiced = t;
    else if (t - this.lastVoiced > HANGOVER_MS) {
      this.speaking = false;
      return { type: "end", t: this.lastVoiced };
    }
    return null;
  }
}
