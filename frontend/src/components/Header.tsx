import type { Mode } from "../lib/types";

export type WsState = "idle" | "connecting" | "connected" | "closed";

interface Props {
  busy: boolean;
  mode: Mode | null;
  wsState: WsState;
  voiceOn: boolean;
  onVoice: (v: boolean) => void;
  onRun: (m: Mode) => void;
  onReset: () => void;
}

const MODES: { mode: Mode; label: string; title: string }[] = [
  { mode: "human", label: "Try it with your voice", title: "Answer three spoken questions (Chrome or Edge)" },
  { mode: "sim_replay", label: "Replay bot", title: "Plays the same recording right after every question" },
  { mode: "sim_llm", label: "AI voice bot", title: "Speech-to-text, then an LLM, then text-to-speech" },
  { mode: "sim_human", label: "Simulated person", title: "A person answering, no microphone needed" },
];

export function Header({ busy, mode, wsState, voiceOn, onVoice, onRun, onReset }: Props) {
  return (
    <header className="masthead">
      <div className="masthead-inner">
        <h1 className="wordmark">voice liveness</h1>

        <nav className="modes" aria-label="Who is calling">
          {MODES.map((m, i) => (
            <button key={m.mode} title={m.title} disabled={busy}
              className={`mode ${i === 0 ? "mode-primary" : ""} ${mode === m.mode ? "mode-active" : ""}`}
              onClick={() => onRun(m.mode)}>
              {m.label}
            </button>
          ))}
        </nav>

        <div className="masthead-actions">
          <span className={`conn conn-${wsState}`} title={`Connection: ${wsState}`} aria-label={`Connection ${wsState}`} />
          <label className="toggle" title="Play the questions and the bots' answers out loud in simulations">
            <input type="checkbox" checked={voiceOn} onChange={(e) => onVoice(e.target.checked)} /> Sound
          </label>
          <button className="link" onClick={onReset}>Reset</button>
        </div>
      </div>
    </header>
  );
}
