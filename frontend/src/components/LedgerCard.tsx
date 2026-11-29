import { condensePrompt, turnReason, turnStatus } from "../lib/format";
import { fmtMs } from "../lib/trace";
import type { ChallengeMsg, TurnResult } from "../lib/types";
import type { TurnPhase } from "./ChallengeCard";

interface Props {
  results: TurnResult[];
  challenge: ChallengeMsg | null;
  phase: TurnPhase;
  nTurns: number;
}

export function LedgerCard({ results, challenge, phase, nTurns }: Props) {
  return (
    <article className="card">
      <header className="card-head"><h2 className="card-title">Answers</h2></header>
      <table className="ledger">
        <thead>
          <tr><th>Asked</th><th>Heard</th><th className="num">Reaction</th><th className="num">Match</th><th /></tr>
        </thead>
        <tbody>
          {Array.from({ length: nTurns }, (_, i) => {
            const r = results.find((x) => x.turn === i);
            if (!r) {
              const live = challenge?.turn === i && phase !== "idle" && phase !== "complete";
              return (
                <tr key={i} className={live ? "row-live" : "row-empty"}>
                  <td>{live && challenge ? condensePrompt(challenge.category, challenge.prompt) : "—"}</td>
                  <td className="muted">{live ? "…" : ""}</td>
                  <td /><td /><td />
                </tr>
              );
            }
            const f = r.features;
            const st = turnStatus(f);
            return (
              <tr key={i}>
                <td>{condensePrompt(f.category, r.prompt)}</td>
                <td className="mono heard" title={r.transcript}>{f.no_speech ? <em>silence</em> : r.transcript || <em>no words</em>}</td>
                <td className="num mono">{fmtMs(f.ttfs_ms)}</td>
                <td className="num mono">{(f.correctness_score * 100).toFixed(0)}%</td>
                <td className="num"><span className={`tag tag-${st.toLowerCase()}`}>{turnReason(f)}</span></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </article>
  );
}
