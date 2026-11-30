import { pct } from "../lib/format";
import type { TurnResult, Verdict } from "../lib/types";

interface Props {
  results: TurnResult[];
  verdict: Verdict | null;
}

interface Row {
  label: string;
  value: string;
  note: string;
  fill: number | null;
  band?: [number, number];
  tone?: "ok" | "warn" | "bad";
}

const LAT_MAX = 2500;
const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;

export function FeatureBreakdown({ results, verdict }: Props) {
  const ttfs = results.filter((r) => !r.features.no_speech).map((r) => r.features.ttfs_ms);
  const corr = results.map((r) => r.features.correctness_score);
  const m = ttfs.length ? mean(ttfs) : null;
  const std = ttfs.length >= 2 ? Math.sqrt(mean(ttfs.map((x) => (x - m!) ** 2))) : null;
  const acc = corr.length ? mean(corr) : null;
  const p = verdict?.class_probabilities;

  const rows: Row[] = [
    {
      label: "Reaction time",
      value: m != null ? `${Math.round(m).toLocaleString("en-US")} ms` : "—",
      note: m == null ? "people: 350–900 ms" : m < 300 ? "too fast for a person" : m > 1100 ? "slow, like an AI pipeline" : "people: 350–900 ms",
      fill: m != null ? Math.min(1, m / LAT_MAX) : null,
      band: [350 / LAT_MAX, 900 / LAT_MAX],
      tone: m == null ? undefined : m < 300 || m > 1100 ? "bad" : "ok",
    },
    {
      label: "Variation",
      value: std != null ? `±${Math.round(std)} ms` : "—",
      note: std == null ? "after two answers" : std < 45 ? "too regular" : "natural",
      fill: std != null ? Math.min(1, std / 400) : null,
      tone: std == null ? undefined : std < 45 ? "bad" : "ok",
    },
    {
      label: "Accuracy",
      value: acc != null ? pct(acc) : "—",
      note: acc == null ? "" : `${corr.filter((c) => c >= 0.7).length} of ${corr.length} right`,
      fill: acc,
      tone: acc == null ? undefined : acc >= 0.7 ? "ok" : acc >= 0.4 ? "warn" : "bad",
    },
    {
      label: "Looks like an AI bot",
      value: p ? pct(p.llm_bot) : "—",
      note: p ? "" : "after the last answer",
      fill: p ? p.llm_bot : null,
      tone: p ? (p.llm_bot >= 0.5 ? "bad" : "ok") : undefined,
    },
    {
      label: "Looks like a replay",
      value: p ? pct(p.replay_bot) : "—",
      note: p ? "" : "after the last answer",
      fill: p ? p.replay_bot : null,
      tone: p ? (p.replay_bot >= 0.5 ? "bad" : "ok") : undefined,
    },
  ];

  return (
    <article className="card">
      <header className="card-head"><h2 className="card-title">Signals</h2></header>
      <div className="features">
        {rows.map((r) => (
          <div key={r.label} className="feature">
            <div className="feature-line">
              <span className="feature-label">{r.label}</span>
              <span className="feature-note">{r.note}</span>
              <span className="feature-value mono">{r.value}</span>
            </div>
            <div className="fbar" aria-hidden>
              {r.band && <span className="bar-band" style={{ left: pct(r.band[0]), width: pct(r.band[1] - r.band[0]) }} />}
              {r.fill != null && <span className={`bar-fill tone-${r.tone ?? "ok"}`} style={{ width: pct(Math.max(0.01, r.fill)) }} />}
            </div>
          </div>
        ))}
      </div>
    </article>
  );
}
