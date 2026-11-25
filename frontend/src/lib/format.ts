import type { RiskTier, TurnFeatures } from "./types";

export const CATEGORY_LABEL: Record<string, string> = {
  math: "Mental Math",
  repeat: "Word Repeat",
  category: "Category",
};

const OP: Record<string, string> = { plus: "+", minus: "−", times: "×" };

/** "What is 14 minus 6?" -> "14 − 6"; "Say the words: a, b, c." -> "a, b, c"; category -> "Fruit starting with M". */
export function condensePrompt(category: string, prompt?: string): string {
  if (!prompt) return "—";
  if (category === "math") {
    const m = prompt.match(/(\d+)\s+(plus|minus|times)\s+(\d+)/);
    if (m) return `${m[1]} ${OP[m[2]]} ${m[3]}`;
  }
  if (category === "repeat") {
    const i = prompt.indexOf(":");
    if (i >= 0) return prompt.slice(i + 1).replace(/[.\s]+$/, "").trim();
  }
  if (category === "category") {
    const m = prompt.match(/(?:a|any)\s+(\w+)\s+(?:that starts with|beginning with)\s+the letter\s+(\w)/i);
    if (m) return `${/^[aeiou]/i.test(m[1]) ? "an" : "a"} ${m[1]} starting with ${m[2].toUpperCase()}`;
  }
  return prompt;
}

/** Per-turn status chip: a turn "passes" when it is both human-timed and correct. */
export function turnStatus(f: TurnFeatures): RiskTier {
  if (f.no_speech || f.correctness_score < 0.3 || f.ttfs_ms < 300) return "BLOCK";
  if (f.correctness_score >= 0.7 && f.ttfs_ms <= 1100) return "PASS";
  return "REVIEW";
}

/** Short, specific reason for a turn's status (shown instead of a bare "fail"). */
export function turnReason(f: TurnFeatures): string {
  if (f.no_speech) return "no answer";
  if (f.ttfs_ms < 300) return "too fast";
  if (f.correctness_score < 0.3) return "wrong";
  if (f.correctness_score < 0.7) return "partly right";
  if (f.ttfs_ms > 1100) return "slow";
  return "ok";
}

export const pct = (v: number, digits = 0) => `${(v * 100).toFixed(digits)}%`;
