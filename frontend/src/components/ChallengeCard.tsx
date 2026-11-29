import type { ChallengeMsg, TurnResult } from "../lib/types";

export type TurnPhase = "idle" | "prompt" | "listening" | "speaking" | "scoring" | "scored" | "complete";

interface Props {
  challenge: ChallengeMsg | null;
  phase: TurnPhase;
  nTurns: number;
  results: TurnResult[];
}

const PHASE_LINE: Record<TurnPhase, string> = {
  idle: "",
  prompt: "Asking…",
  listening: "Listening",
  speaking: "Hearing an answer",
  scoring: "Checking the answer",
  scored: "Next question coming",
  complete: "Done",
};

export function ChallengeCard({ challenge, phase, nTurns, results }: Props) {
  return (
    <article className="card challenge-card">
      <header className="card-head">
        <h2 className="card-title">{challenge ? `Question ${challenge.turn + 1} of ${nTurns}` : "Question"}</h2>
        {challenge && (
          <ol className="turn-dots" aria-label="Progress">
            {Array.from({ length: nTurns }, (_, i) => (
              <li key={i} className={results.some((r) => r.turn === i) ? "done" : challenge.turn === i ? "current" : ""} />
            ))}
          </ol>
        )}
      </header>
      {challenge ? (
        <>
          <p className="prompt">{challenge.prompt}</p>
          <p className={`phase-line ${phase === "prompt" || phase === "listening" || phase === "speaking" ? "live" : ""}`}>{PHASE_LINE[phase]}</p>
        </>
      ) : (
        <>
          <p className="prompt prompt-empty">Three quick questions. A person answers in about half a second. A bot is too fast, too slow, or wrong.</p>
          <p className="phase-line">Pick an option above to start.</p>
        </>
      )}
    </article>
  );
}
