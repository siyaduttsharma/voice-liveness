import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ChallengeCard, type TurnPhase } from "./components/ChallengeCard";
import { EventLog } from "./components/EventLog";
import { FeatureBreakdown } from "./components/FeatureBreakdown";
import { Header, type WsState } from "./components/Header";
import { LatencyChart } from "./components/LatencyChart";
import { LedgerCard } from "./components/LedgerCard";
import { ModelCard } from "./components/ModelCard";
import { VerdictCard } from "./components/VerdictCard";
import { WaveformCard } from "./components/WaveformCard";
import { MicVad } from "./lib/audio";
import { MicTurnRunner } from "./lib/micRunner";
import { VerifySocket } from "./lib/socket";
import { primeSpeech, speak, stopSpeaking, sttSupported } from "./lib/speech";
import { TurnTrace } from "./lib/trace";
import type { ChallengeMsg, LogEntry, Mode, ModelInfo, ServerMsg, TurnResult, Verdict } from "./lib/types";

interface State {
  status: "idle" | "connecting" | "running" | "done" | "error";
  mode: Mode | null;
  sessionId: string | null;
  nTurns: number;
  challenge: ChallengeMsg | null;
  challengeAt: number | null; // epoch ms when the challenge arrived (display)
  phase: TurnPhase;
  promptEndAt: number | null; // local performance.now() at prompt end (live stopwatch)
  promptEndServer: number | null; // server-clock prompt_end (exact readout)
  liveTtfs: number | null;
  transcript: { text: string; final: boolean };
  results: TurnResult[];
  verdict: Verdict | null;
  log: LogEntry[];
  error: string | null;
  clock: { offset_ms: number; rtt_ms: number | null } | null;
}

const initial: State = {
  status: "idle", mode: null, sessionId: null, nTurns: 3, challenge: null, challengeAt: null, phase: "idle",
  promptEndAt: null, promptEndServer: null, liveTtfs: null, transcript: { text: "", final: false }, results: [],
  verdict: null, log: [], error: null, clock: null,
};

type Action =
  | { type: "start"; mode: Mode; sessionId: string }
  | { type: "reset" }
  | { type: "status"; status: State["status"]; error?: string }
  | { type: "challenge"; challenge: ChallengeMsg }
  | { type: "phase"; phase: TurnPhase }
  | { type: "prompt_end"; tServer?: number }
  | { type: "speech_start"; tServer?: number }
  | { type: "transcript"; text: string; final: boolean }
  | { type: "turn_result"; result: TurnResult }
  | { type: "verdict"; verdict: Verdict }
  | { type: "clock"; clock: State["clock"] }
  | { type: "log"; dir: LogEntry["dir"]; text: string };

let logId = 0;

function reducer(s: State, a: Action): State {
  switch (a.type) {
    case "start":
      return { ...initial, status: "connecting", mode: a.mode, sessionId: a.sessionId, log: s.log };
    case "reset":
      return { ...initial, log: s.log };
    case "status":
      return { ...s, status: a.status, error: a.error ?? null, phase: a.status === "error" ? "idle" : s.phase };
    case "challenge":
      return { ...s, status: "running", challenge: a.challenge, challengeAt: Date.now(), nTurns: a.challenge.n_turns,
               phase: "prompt", transcript: { text: "", final: false }, promptEndAt: null, promptEndServer: null, liveTtfs: null };
    case "phase":
      return { ...s, phase: a.phase };
    case "prompt_end":
      return { ...s, phase: s.phase === "prompt" ? "listening" : s.phase, promptEndAt: s.promptEndAt ?? performance.now(),
               promptEndServer: a.tServer ?? s.promptEndServer };
    case "speech_start": {
      // Prefer exact server-clock timestamps; fall back to the local stopwatch.
      const exact = a.tServer != null && s.promptEndServer != null ? a.tServer - s.promptEndServer : null;
      return { ...s, phase: "speaking", liveTtfs: exact ?? s.liveTtfs ?? (s.promptEndAt ? performance.now() - s.promptEndAt : null) };
    }
    case "transcript":
      return { ...s, transcript: { text: a.text, final: a.final } };
    case "turn_result": {
      const prompt = s.challenge?.turn === a.result.turn ? s.challenge.prompt : undefined;
      return { ...s, phase: "scored", liveTtfs: a.result.features.ttfs_ms,
               results: [...s.results.filter((r) => r.turn !== a.result.turn), { ...a.result, prompt }] };
    }
    case "verdict":
      return { ...s, status: "done", verdict: a.verdict, phase: "complete" };
    case "clock":
      return { ...s, clock: a.clock };
    case "log":
      return { ...s, log: [...s.log.slice(-199), { id: ++logId, t: Date.now(), dir: a.dir, text: a.text }] };
  }
}

function summarize(msg: ServerMsg): string | null {
  switch (msg.type) {
    case "energy":
    case "sync_ack":
    case "pong":
      return null;
    case "transcript":
      return msg.is_final ? `transcript (final): "${msg.text}"` : null;
    case "challenge":
      return `challenge ${msg.turn + 1}/${msg.n_turns} [${msg.category}] "${msg.prompt}"`;
    case "telemetry":
      return `telemetry ${msg.event} (turn ${msg.turn + 1}) @ ${msg.t_server.toFixed(0)}`;
    case "turn_result":
      return `turn_result ${msg.turn + 1}: ttfs=${msg.features.ttfs_ms.toFixed(0)}ms correctness=${msg.features.correctness_score.toFixed(2)}`;
    case "verdict":
      return `VERDICT ${msg.risk_tier} liveness=${msg.liveness_score.toFixed(3)} (${msg.predicted_class})`;
    case "clock":
      return `clock sync: offset=${msg.offset_ms.toFixed(1)}ms rtt=${msg.rtt_ms?.toFixed(1)}ms`;
    default:
      return JSON.stringify(msg).slice(0, 160);
  }
}

export default function App() {
  const [s, dispatch] = useReducer(reducer, initial);
  const [voiceOn, setVoiceOn] = useState(true);
  const [model, setModel] = useState<ModelInfo | null>(null);
  const [wsState, setWsState] = useState<WsState>("idle");
  const trace = useRef(new TurnTrace()).current;
  const sockRef = useRef<VerifySocket | null>(null);
  const vadRef = useRef<MicVad | null>(null);
  const runnerRef = useRef<MicTurnRunner | null>(null);
  const voiceRef = useRef(voiceOn);
  voiceRef.current = voiceOn;

  useEffect(() => {
    fetch("/api/model").then((r) => r.json()).then(setModel).catch(() => undefined);
  }, []);

  const teardown = useCallback(() => {
    runnerRef.current?.dispose();
    runnerRef.current = null;
    sockRef.current?.close();
    sockRef.current = null;
    stopSpeaking();
    vadRef.current?.stop(); // release the mic so the browser stops recording
    vadRef.current = null;
    setWsState("idle");
  }, []);

  useEffect(() => () => teardown(), [teardown]);

  const log = (dir: LogEntry["dir"], text: string) => dispatch({ type: "log", dir, text });

  const run = useCallback(async (mode: Mode) => {
    teardown();
    trace.reset();
    primeSpeech();
    const sessionId = crypto.randomUUID().replace(/-/g, "");
    dispatch({ type: "start", mode, sessionId });
    log("sys", `new session ${sessionId.slice(0, 8)}… mode=${mode}`);

    if (mode === "human") {
      try {
        const vad = new MicVad({
          onFrame: (t, rms, thr) => {
            trace.push(t, rms, thr);
            runnerRef.current?.pushFrame(t, rms, thr);
          },
          onSpeechStart: (t) => {
            if (runnerRef.current?.listeningTurn == null) return;
            trace.markStart(t);
            dispatch({ type: "phase", phase: "speaking" });
            runnerRef.current.onSpeechStart(t);
          },
          onSpeechEnd: (t) => {
            if (runnerRef.current?.listeningTurn != null) trace.markEnd(t);
            runnerRef.current?.onSpeechEnd(t);
          },
        });
        await vad.start();
        vadRef.current = vad;
      } catch {
        dispatch({ type: "status", status: "error", error: "Microphone permission denied or unavailable. Use a simulation mode instead." });
        return;
      }
    }

    const sock = new VerifySocket(sessionId);
    sockRef.current = sock;
    setWsState("connecting");
    sock.onClose = () => setWsState("closed");
    sock.onSend = (m) => log("out", `${m.type}${"turn" in m ? ` (turn ${(m.turn as number) + 1})` : ""}`);
    sock.on((msg) => {
      if (sockRef.current !== sock) return;
      const line = summarize(msg);
      if (line) log("in", line);
      const sim = mode !== "human";
      switch (msg.type) {
        case "challenge":
          trace.reset();
          dispatch({ type: "challenge", challenge: msg });
          if (!sim) void runnerRef.current?.handleChallenge(msg);
          else if (voiceRef.current) void speak(msg.prompt, { queue: true });
          break;
        case "telemetry":
          if (msg.event === "prompt_end") {
            if (sim) trace.begin(msg.t_server);
            dispatch({ type: "prompt_end", tServer: msg.t_server });
          }
          if (msg.event === "speech_start") {
            if (sim) trace.markStart(msg.t_server);
            dispatch({ type: "speech_start", tServer: msg.t_server });
          }
          if (msg.event === "speech_end") {
            if (sim) trace.markEnd(msg.t_server);
            dispatch({ type: "phase", phase: "scoring" });
          }
          break;
        case "energy":
          if (sim) msg.frames.forEach(([t, rms]) => trace.push(t, rms, 0.02));
          break;
        case "transcript":
          if (sim) {
            dispatch({ type: "transcript", text: msg.text, final: msg.is_final });
            if (msg.is_final && voiceRef.current) {
              void speak(msg.text, mode === "sim_llm" ? { rate: 1.1, pitch: 0.8, voiceIndex: 1, queue: true }
                : mode === "sim_replay" ? { rate: 1.0, pitch: 1.2, voiceIndex: 2, queue: true } : { voiceIndex: 3, queue: true });
            }
          }
          break;
        case "turn_result":
          dispatch({ type: "turn_result", result: msg });
          break;
        case "verdict":
          dispatch({ type: "verdict", verdict: msg });
          runnerRef.current?.dispose();
          vadRef.current?.stop();
          vadRef.current = null;
          break;
        case "clock":
          dispatch({ type: "clock", clock: { offset_ms: msg.offset_ms, rtt_ms: msg.rtt_ms } });
          break;
        case "error":
          log("sys", `server error: ${msg.message}`);
          break;
      }
    });

    try {
      await sock.connect();
      setWsState("connected");
    } catch (e) {
      setWsState("closed");
      dispatch({ type: "status", status: "error", error: (e as Error).message });
      return;
    }
    if (mode === "human") {
      runnerRef.current = new MicTurnRunner(sock, vadRef.current!, {
        onPromptStart: () => dispatch({ type: "phase", phase: "prompt" }),
        onListening: (_turn, tPromptEnd) => {
          trace.begin(tPromptEnd);
          dispatch({ type: "prompt_end" });
        },
        onInterim: (text) => dispatch({ type: "transcript", text, final: false }),
        onFinal: (text) => dispatch({ type: "transcript", text, final: true }),
      });
      sock.hello("human");
      await sock.syncClock(5);
      sock.send({ type: "start" });
    } else {
      sock.hello(mode);
    }
  }, [teardown, trace]);

  const reset = () => {
    teardown();
    trace.reset();
    dispatch({ type: "reset" });
  };

  const busy = s.status === "connecting" || s.status === "running";
  const currentResult = s.challenge ? s.results.find((r) => r.turn === s.challenge!.turn) ?? null : null;

  return (
    <div className="app">
      <Header busy={busy} mode={s.mode} wsState={wsState}
        voiceOn={voiceOn} onVoice={setVoiceOn} onRun={run} onReset={reset} />

      <div className="page">
        {s.error && <div className="banner banner-block">{s.error}</div>}
        {s.mode === "human" && s.status === "running" && (
          <p className="hint">Headphones help: through speakers the question can leak into your mic.</p>
        )}
        {!sttSupported && (
          <div className="banner banner-review">
            Speech recognition needs Chrome or Edge. The simulated callers work in any browser.
          </div>
        )}

        <main className="layout">
          <section className="col">
            <ChallengeCard challenge={s.challenge} phase={s.phase} nTurns={s.nTurns} results={s.results} />
            <WaveformCard trace={trace} phase={s.phase} mode={s.mode} transcript={s.transcript}
              liveTtfs={s.liveTtfs} promptEndAt={s.promptEndAt} result={currentResult} />
          </section>
          <aside className="col">
            <VerdictCard verdict={s.verdict} status={s.status} done={s.results.length} nTurns={s.nTurns} />
            <LedgerCard results={s.results} challenge={s.challenge} phase={s.phase} nTurns={s.nTurns} />
            <FeatureBreakdown results={s.results} verdict={s.verdict} />
          </aside>
        </main>

        <section className="details">
          <div className="details-head">
            <h2 className="card-title">Under the hood</h2>
            <span className="rule" />
          </div>
          <div className="details-grid">
            <LatencyChart results={s.results} nTurns={s.nTurns} />
            <EventLog entries={s.log} sessionId={s.sessionId} clock={s.clock} />
            <ModelCard model={model} />
          </div>
        </section>
      </div>
    </div>
  );
}
