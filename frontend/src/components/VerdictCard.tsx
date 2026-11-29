import { pct } from "../lib/format";
import type { Verdict } from "../lib/types";

interface Props {
  verdict: Verdict | null;
  status: string;
  done: number;
  nTurns: number;
}

const WORD = { PASS: "Pass", REVIEW: "Review", BLOCK: "Block" };
const MEANING = {
  PASS: "A real person is on the line.",
  REVIEW: "Not sure. Hand this caller to a person.",
  BLOCK: "This caller is automated.",
};
const ICON = { PASS: "✓", REVIEW: "?", BLOCK: "✕" };
const CLASS_LABEL: Record<string, string> = { human: "Person", replay_bot: "Replay bot", llm_bot: "AI voice bot" };

function narrative(v: Verdict): string {
  const lead = v.reason_codes.filter((r) => (v.risk_tier === "PASS" ? r.severity === "positive" : r.severity !== "positive"));
  return (lead.length ? lead : v.reason_codes).slice(0, 2).map((r) => r.message).join(" ");
}

export function VerdictCard({ verdict, status, done, nTurns }: Props) {
  const running = status === "running" || status === "connecting";
  return (
    <article className="card verdict-card">
      <header className="card-head">
        <h2 className="card-title">Verdict</h2>
      </header>

      {!verdict ? (
        <div className="verdict-empty">
          <p className="verdict-word muted">{running ? `${done} of ${nTurns}` : "—"}</p>
          <p className="verdict-meaning">{running ? "answered. The verdict comes after the last question." : "Nothing to judge yet."}</p>
        </div>
      ) : (
        <>
          <div className={`verdict verdict-${verdict.risk_tier.toLowerCase()}`} role="status">
            <p className="verdict-word"><span className="verdict-icon" aria-hidden>{ICON[verdict.risk_tier]}</span>{WORD[verdict.risk_tier]}</p>
            <p className="verdict-meaning">{MEANING[verdict.risk_tier]}</p>
            <p className="verdict-numbers mono">liveness {verdict.liveness_score.toFixed(2)} · {pct(verdict.confidence)} confident</p>
            <div className="scale" aria-hidden>
              <div className="scale-track">
                <span className="zone zone-block" style={{ width: pct(verdict.thresholds.block) }} />
                <span className="zone zone-review" style={{ width: pct(verdict.thresholds.pass - verdict.thresholds.block) }} />
                <span className="zone zone-pass" style={{ width: pct(1 - verdict.thresholds.pass) }} />
                <span className="needle" style={{ left: pct(verdict.liveness_score) }} />
              </div>
              <div className="scale-labels mono">
                <span>block</span><span>review</span><span>pass</span>
              </div>
            </div>
          </div>
          <p className="verdict-narrative">{narrative(verdict)}</p>

          <details className="why">
            <summary>Why</summary>
            <ul>
              {verdict.reason_codes.map((r) => (
                <li key={r.code + r.message} className={`reason reason-${r.severity}`}>
                  <p>{r.message}</p>
                  <code className="mono">{r.code}</code>
                </li>
              ))}
            </ul>
            <div className="probs">
              {Object.entries(verdict.class_probabilities).map(([k, v]) => (
                <div key={k} className={`prob ${k === verdict.predicted_class ? "prob-top" : ""}`}>
                  <span>{CLASS_LABEL[k] ?? k}</span>
                  <span className="track"><span className="fill" style={{ width: pct(v) }} /></span>
                  <span className="mono">{pct(v)}</span>
                </div>
              ))}
            </div>
          </details>
        </>
      )}
    </article>
  );
}
