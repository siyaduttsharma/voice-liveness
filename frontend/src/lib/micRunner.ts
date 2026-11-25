import type { MicVad } from "./audio";
import { createRecognizer, speak, type SpeechRecognitionLike } from "./speech";
import type { VerifySocket } from "./socket";
import type { ChallengeMsg } from "./types";

export interface MicRunnerUi {
  onPromptStart: (turn: number) => void;
  onListening: (turn: number, tPromptEnd: number) => void;
  onInterim: (text: string) => void;
  onFinal: (text: string) => void;
}

const ENERGY_BATCH = 8; // 8 x 25 ms = 200 ms per telemetry message
const REC_END_GRACE_MS = 1200;
const MAX_ANSWER_MS = 7000;

/**
 * Drives one real-microphone challenge turn:
 *   speak prompt (TTS) -> prompt_end -> arm VAD + start STT
 *   -> speech_start / speech_end (VAD) + transcript (STT) -> turn_complete
 * Every timestamp is captured locally at the moment it happens and sent
 * with the event, so network jitter never pollutes the latency features.
 */
export class MicTurnRunner {
  private turn = -1;
  private rec: SpeechRecognitionLike | null = null;
  private timers: number[] = [];
  private frames: [number, number][] = [];
  private finalText = "";
  private interimText = "";
  private confidence: number | null = null;
  private speechStarted = false;
  private speechEnded = false;
  private recEnded = false;
  private completed = true;
  private promptEndAt = 0;

  constructor(private sock: VerifySocket, private vad: MicVad, private ui: MicRunnerUi) {}

  get listeningTurn(): number | null {
    return this.completed ? null : this.turn;
  }

  /** Called by the VAD on every analysis frame. */
  pushFrame(t: number, rms: number, threshold: number): void {
    if (this.completed || !this.vad.armed) return;
    this.frames.push([Math.round(t * 10) / 10, Math.round(rms * 10000) / 10000]);
    if (this.frames.length >= ENERGY_BATCH) this.flushEnergy(threshold);
  }

  onSpeechStart(t: number): void {
    if (this.completed || this.speechStarted) return;
    this.speechStarted = true;
    this.sock.send({ type: "speech_start", turn: this.turn, t_client: t });
    this.after(MAX_ANSWER_MS, () => {
      this.vad.forceEnd();
      this.complete();
    });
  }

  onSpeechEnd(t: number): void {
    if (this.completed || !this.speechStarted || this.speechEnded) return;
    this.speechEnded = true;
    this.sock.send({ type: "speech_end", turn: this.turn, t_client: t });
    // Give the recogniser a moment to deliver its final result.
    this.after(this.recEnded ? 150 : REC_END_GRACE_MS, () => this.complete());
  }

  async handleChallenge(ch: ChallengeMsg): Promise<void> {
    this.reset(ch.turn);
    this.ui.onPromptStart(ch.turn);
    // Measure how loudly the question leaks into the mic so its echo isn't taken for an answer.
    this.vad.startPrompt();
    const tPromptEnd = await speak(ch.prompt);
    if (this.turn !== ch.turn) return;
    this.promptEndAt = tPromptEnd;
    this.sock.send({ type: "prompt_end", turn: ch.turn, t_client: tPromptEnd });
    this.vad.arm(tPromptEnd);
    this.ui.onListening(ch.turn, tPromptEnd);
    this.startRecognizer();
    // Nobody spoke within the listen window -> complete as no-speech.
    this.after(ch.listen_timeout_ms, () => {
      if (!this.speechStarted) this.complete();
    });
  }

  private startRecognizer(): void {
    this.rec = createRecognizer({
      onInterim: (text) => {
        this.interimText = text;
        this.ui.onInterim(`${this.finalText} ${text}`.trim());
      },
      onFinal: (text, conf) => {
        this.finalText = (this.finalText + " " + text).trim();
        this.interimText = "";
        this.confidence = conf;
        this.ui.onFinal(this.finalText);
        this.sock.send({ type: "transcript", turn: this.turn, text: this.finalText, is_final: true }, true);
      },
      onEnd: () => {
        if (this.completed) return;
        // Chrome can end recognition on its own (silence, or after one phrase). Restart while the
        // caller is still talking or we are still waiting for an answer, so no words are dropped.
        const stillTalking = this.speechStarted && !this.speechEnded;
        const stillWaiting = !this.speechStarted && performance.timeOrigin + performance.now() - this.promptEndAt < 7000;
        if (stillTalking || stillWaiting) {
          try { this.rec?.start(); return; } catch { /* already started */ }
        }
        this.recEnded = true;
        if (this.speechStarted && !this.speechEnded) {
          this.after(REC_END_GRACE_MS, () => {
            this.vad.forceEnd();
            this.complete();
          });
        } else if (this.speechEnded || this.finalText) this.after(150, () => this.complete());
      },
    });
    try {
      this.rec?.start();
    } catch {
      /* recogniser unavailable - VAD + timeout still produce timing features */
    }
  }

  private flushEnergy(threshold: number): void {
    if (!this.frames.length) return;
    this.sock.send({ type: "energy", turn: this.turn, frames: this.frames, threshold }, true);
    this.frames = [];
  }

  private complete(): void {
    if (this.completed) return;
    this.completed = true;
    this.flushEnergy(this.vad.threshold);
    this.vad.disarm();
    this.clearTimers();
    try { this.rec?.abort(); } catch { /* noop */ }
    this.sock.send({
      type: "turn_complete",
      turn: this.turn,
      transcript: `${this.finalText} ${this.interimText}`.trim(), // final words + any still-pending tail
      confidence: this.confidence,
    });
  }

  private reset(turn: number): void {
    this.clearTimers();
    try { this.rec?.abort(); } catch { /* noop */ }
    Object.assign(this, {
      turn, frames: [], finalText: "", interimText: "", confidence: null,
      speechStarted: false, speechEnded: false, recEnded: false, completed: false,
    });
  }

  private after(ms: number, fn: () => void): void {
    this.timers.push(window.setTimeout(fn, ms));
  }

  private clearTimers(): void {
    this.timers.forEach(clearTimeout);
    this.timers = [];
  }

  dispose(): void {
    this.completed = true;
    this.clearTimers();
    try { this.rec?.abort(); } catch { /* noop */ }
  }
}
