import { nowMs } from "./socket";

// ---- Minimal Web Speech API typings (not in lib.dom for all TS versions) ----
interface SRAlternative { transcript: string; confidence: number }
interface SRResult { isFinal: boolean; 0: SRAlternative; length: number }
interface SREvent { resultIndex: number; results: { length: number; [i: number]: SRResult } }
export interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((e: SREvent) => void) | null;
  onend: (() => void) | null;
  onerror: ((e: { error: string }) => void) | null;
}

type SRCtor = new () => SpeechRecognitionLike;
const SR: SRCtor | undefined =
  (window as unknown as { SpeechRecognition?: SRCtor }).SpeechRecognition ??
  (window as unknown as { webkitSpeechRecognition?: SRCtor }).webkitSpeechRecognition;

export const sttSupported = Boolean(SR);
export const ttsSupported = typeof window !== "undefined" && "speechSynthesis" in window;

function pickVoice(preferIndex = 0): SpeechSynthesisVoice | undefined {
  const voices = speechSynthesis.getVoices().filter((v) => v.lang.startsWith("en"));
  return voices[preferIndex % Math.max(voices.length, 1)];
}

/** Call inside a click handler: unlocks speech on Safari/iOS. */
export function primeSpeech(): void {
  if (!ttsSupported) return;
  speechSynthesis.cancel();
  speechSynthesis.speak(new SpeechSynthesisUtterance(""));
}

/**
 * Speak text and resolve with the high-res timestamp at which playback ended.
 * Includes a watchdog because some browsers occasionally never fire `onend`.
 */
export function speak(text: string, opts: { rate?: number; pitch?: number; voiceIndex?: number; queue?: boolean } = {}): Promise<number> {
  return new Promise((resolve) => {
    if (!ttsSupported) {
      // No TTS: show the prompt and give the caller a reading window instead.
      setTimeout(() => resolve(nowMs()), 600 + text.length * 35);
      return;
    }
    let done = false;
    const finish = () => {
      if (!done) {
        done = true;
        resolve(nowMs());
      }
    };
    const u = new SpeechSynthesisUtterance(text);
    u.rate = opts.rate ?? 1.0;
    u.pitch = opts.pitch ?? 1.0;
    const v = pickVoice(opts.voiceIndex ?? 0);
    if (v) u.voice = v;
    u.onend = finish;
    u.onerror = finish;
    // queue: wait for whatever is playing (e.g. a simulated bot answering after the question).
    if (!opts.queue) speechSynthesis.cancel();
    speechSynthesis.speak(u);
    setTimeout(finish, (opts.queue ? 8000 : 2500) + text.split(/\s+/).length * 450);
  });
}

export function stopSpeaking(): void {
  if (ttsSupported) speechSynthesis.cancel();
}

export interface RecognizerHandlers {
  onInterim: (text: string) => void;
  onFinal: (text: string, confidence: number) => void;
  onEnd: () => void;
}

export function createRecognizer(h: RecognizerHandlers): SpeechRecognitionLike | null {
  if (!SR) return null;
  const r = new SR();
  r.lang = "en-US";
  r.continuous = true; // keep listening through short pauses ("jacket ... pencil ... blue")
  r.interimResults = true;
  r.maxAlternatives = 1;
  r.onresult = (e) => {
    let interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const res = e.results[i];
      if (res.isFinal) h.onFinal(res[0].transcript, res[0].confidence);
      else interim += res[0].transcript;
    }
    if (interim) h.onInterim(interim);
  };
  r.onerror = () => undefined; // "no-speech" / "aborted" are handled by onend + turn timeout
  r.onend = h.onEnd;
  return r;
}
