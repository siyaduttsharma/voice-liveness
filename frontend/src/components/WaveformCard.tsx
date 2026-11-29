import { useEffect, useRef, useState } from "react";
import { fmtMs, type TurnTrace } from "../lib/trace";
import type { Mode, TurnResult } from "../lib/types";
import type { TurnPhase } from "./ChallengeCard";

interface Props {
  trace: TurnTrace;
  phase: TurnPhase;
  mode: Mode | null;
  transcript: { text: string; final: boolean };
  liveTtfs: number | null;
  promptEndAt: number | null;
  result: TurnResult | null;
}

const COL_PX = 7; // one column (bar + gap) per 7 css px
const MIN_WINDOW_MS = 3000;

function css(el: Element, name: string): string {
  return getComputedStyle(el).getPropertyValue(name).trim();
}

function chip(g: CanvasRenderingContext2D, text: string, x: number, y: number, anchor: "left" | "right" | "center",
              ink: string, border: string, bg: string): [number, number] {
  g.font = "12px 'IBM Plex Mono', ui-monospace, monospace";
  const w = g.measureText(text).width + 14;
  const h = 22;
  const x0 = anchor === "left" ? x : anchor === "right" ? x - w : x - w / 2;
  g.fillStyle = bg;
  g.strokeStyle = border;
  g.lineWidth = 1;
  g.beginPath();
  g.roundRect(x0 + 0.5, y + 0.5, w, h, 4);
  g.fill();
  g.stroke();
  g.fillStyle = ink;
  g.textBaseline = "middle";
  g.fillText(text, x0 + 7, y + h / 2 + 1);
  return [x0, x0 + w];
}

/**
 * Per-turn VAD timeline. t = 0 is the moment the prompt finished playing; bars are
 * voiced energy, dots are silence, the shaded window is the detected speech segment.
 */
function draw(c: HTMLCanvasElement, tr: TurnTrace): void {
  const dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth, h = c.clientHeight;
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
  }
  const g = c.getContext("2d")!;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);

  const medici = css(c, "--medici");
  const ink = css(c, "--tyrian");
  const muted = css(c, "--muted");
  const line = css(c, "--line");
  const top = 34, bottom = h - 44; // waveform band
  const mid = (top + bottom) / 2;
  const amp = (bottom - top) / 2;

  if (tr.origin == null) {
    g.fillStyle = muted;
    g.font = "13px 'IBM Plex Sans', system-ui, sans-serif";
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText("The timeline starts when the question finishes", w / 2, mid);
    g.textAlign = "start";
    // idle dotted baseline
    g.fillStyle = line;
    for (let x = 4; x < w; x += COL_PX) g.fillRect(x, mid + 16, 2, 2);
    return;
  }

  const last = tr.lastT;
  // While listening the window grows from 3 s; once speech has ended, the turn is fitted edge to edge.
  const windowMs = tr.speechEnd != null
    ? Math.max(1500, Math.max(last, tr.speechEnd + 400) * 1.06)
    : Math.max(MIN_WINDOW_MS, last + 300);
  const xOf = (t: number) => (t / windowMs) * w;
  const cols = Math.floor(w / COL_PX);
  const msPerCol = windowMs / cols;
  const peaks = new Float32Array(cols).fill(-1);
  for (const s of tr.samples) {
    const i = Math.min(cols - 1, Math.floor(s.t / msPerCol));
    if (s.rms > peaks[i]) peaks[i] = s.rms;
  }
  // Telemetry (20-40 Hz) can be sparser than the columns: carry values forward up to the latest sample.
  const lastCol = Math.min(cols - 1, Math.floor(last / msPerCol));
  for (let i = 1; i <= lastCol; i++) if (peaks[i] < 0) peaks[i] = peaks[i - 1];

  // speech window shading
  if (tr.speechStart != null) {
    const x0 = xOf(tr.speechStart), x1 = xOf(tr.speechEnd ?? last);
    g.fillStyle = "rgba(65, 119, 119, 0.10)";
    g.fillRect(x0, top - 6, Math.max(1, x1 - x0), bottom - top + 12);
  }

  // bars / dots
  const thr = tr.threshold;
  const scale = (r: number) => Math.min(1, Math.sqrt(r / 0.28)) * amp;
  for (let i = 0; i < cols; i++) {
    const p = peaks[i];
    if (p < 0) continue; // not yet recorded
    const x = i * COL_PX + 2;
    g.fillStyle = medici;
    if (p >= thr * 0.9) {
      const a = Math.max(3, scale(p));
      g.beginPath();
      g.roundRect(x, mid - a, 3, a * 2, 1.5);
      g.fill();
    } else {
      g.beginPath();
      g.arc(x + 1.5, mid, 1.6, 0, Math.PI * 2);
      g.fill();
    }
  }

  // markers + chips
  g.setLineDash([4, 3]);
  g.strokeStyle = muted;
  g.lineWidth = 1;
  const chipBg = "#FFFFFF";
  let startChip: [number, number] | null = null;
  if (tr.speechStart != null) {
    const x = Math.round(xOf(tr.speechStart)) + 0.5;
    g.beginPath(); g.moveTo(x, 6); g.lineTo(x, bottom + 6); g.stroke();
    g.setLineDash([]);
    const label = `started +${Math.round(tr.speechStart).toLocaleString("en-US")} ms`;
    const anchor = x + 150 > w ? "right" : "left";
    startChip = chip(g, label, x, 4, anchor, ink, line, chipBg);
    g.setLineDash([4, 3]);
  }
  if (tr.speechEnd != null && tr.speechStart != null) {
    const x = Math.round(xOf(tr.speechEnd)) + 0.5;
    g.beginPath(); g.moveTo(x, 6); g.lineTo(x, bottom + 6); g.stroke();
    g.setLineDash([]);
    const label = `stopped +${Math.round(tr.speechEnd).toLocaleString("en-US")} ms`;
    g.font = "12px 'IBM Plex Mono', ui-monospace, monospace";
    const cw = g.measureText(label).width + 14;
    const anchor: "left" | "right" = x + cw > w ? "right" : "left";
    const x0 = anchor === "left" ? x : x - cw;
    const overlaps = startChip && x0 < startChip[1] + 8 && x0 + cw > startChip[0] - 8;
    chip(g, label, x, overlaps ? 30 : 4, anchor, ink, line, chipBg); // drop to a second row if chips collide

    // response-duration bracket
    const xs = Math.round(xOf(tr.speechStart)) + 0.5;
    const yb = h - 22;
    g.strokeStyle = muted;
    g.beginPath();
    g.moveTo(xs, yb - 5); g.lineTo(xs, yb + 5);
    g.moveTo(xs, yb); g.lineTo(x, yb);
    g.moveTo(x, yb - 5); g.lineTo(x, yb + 5);
    g.stroke();
    chip(g, `spoke for ${fmtMs(tr.speechEnd - tr.speechStart)}`, (xs + x) / 2, yb - 11, "center", ink, line, chipBg);
  }
  g.setLineDash([]);

  // origin tick
  g.fillStyle = muted;
  g.font = "11px 'IBM Plex Mono', ui-monospace, monospace";
  g.textBaseline = "alphabetic";
  if (tr.speechEnd == null) g.fillText("question ended", 2, h - 8);
}

export function WaveformCard({ trace, phase, mode, transcript, liveTtfs, promptEndAt, result }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const levelRef = useRef<HTMLSpanElement>(null);
  const [, tick] = useState(0);

  useEffect(() => {
    let raf = 0;
    const loop = () => {
      if (canvasRef.current) draw(canvasRef.current, trace);
      if (levelRef.current) {
        const db = 20 * Math.log10(Math.max(trace.level, 1e-4));
        levelRef.current.textContent = `${db.toFixed(0)} dBFS`;
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [trace]);

  // live stopwatch while waiting for speech
  const waiting = phase === "listening" && liveTtfs == null && promptEndAt != null;
  useEffect(() => {
    if (!waiting) return;
    const id = setInterval(() => tick((n) => n + 1), 60);
    return () => clearInterval(id);
  }, [waiting]);
  const ttfs = liveTtfs ?? (waiting && promptEndAt != null ? performance.now() - promptEndAt : null);

  const f = result?.features;
  const sim = mode != null && mode !== "human";
  const shownText = transcript.text || (phase === "listening" ? "" : result?.transcript ?? "");

  return (
    <article className="card wave-card">
      <header className="card-head">
        <h2 className="card-title">What we heard</h2>
        {phase === "speaking" && <span className="live-dot">speaking</span>}
      </header>

      <canvas ref={canvasRef} className="wave" aria-label="Timeline of the answer to the current question" />

      <div className="transcript">
        <p className={`transcript-text mono ${transcript.final || result ? "final" : "interim"}`}>
          {shownText ? shownText : <span className="placeholder">{phase === "listening" ? "Waiting for an answer…" : "Nothing yet"}</span>}
        </p>
        <div className="stats mono">
          <span>reaction {ttfs != null ? `${Math.round(ttfs).toLocaleString("en-US")} ms${liveTtfs == null ? "…" : ""}` : "—"}</span>
          <span>spoke for {f ? fmtMs(f.speech_duration_ms) : "—"}</span>
          {f && <span className={`match match-${f.correctness_score >= 0.7 ? "ok" : f.correctness_score >= 0.3 ? "mid" : "bad"}`}>{(f.correctness_score * 100).toFixed(0)}% match</span>}
          {mode && <span className="stats-right">{sim ? "simulated" : "your mic"} <span ref={levelRef} /></span>}
        </div>
      </div>
    </article>
  );
}
