export type Mode = "human" | "sim_human" | "sim_replay" | "sim_llm";
export type RiskTier = "PASS" | "REVIEW" | "BLOCK";

export interface ChallengeMsg {
  type: "challenge";
  turn: number;
  n_turns: number;
  challenge_id: string;
  category: "math" | "repeat" | "category";
  prompt: string;
  t_server_sent: number;
  listen_timeout_ms: number;
}

export interface TurnFeatures {
  turn: number;
  category: string;
  ttfs_ms: number;
  speech_duration_ms: number;
  correctness_score: number;
  word_count: number;
  speech_rate_wps: number;
  no_speech: boolean;
  barge_in: boolean;
}

export interface TurnResult {
  turn: number;
  features: TurnFeatures;
  transcript: string;
  prompt?: string;
}

export interface ReasonCode {
  code: string;
  severity: "risk" | "info" | "positive";
  message: string;
}

export interface Verdict {
  liveness_score: number;
  risk_tier: RiskTier;
  confidence: number;
  predicted_class: "human" | "replay_bot" | "llm_bot";
  class_probabilities: Record<string, number>;
  reason_codes: ReasonCode[];
  features: Record<string, number>;
  thresholds: { pass: number; block: number };
  model: { name: string; version: string };
  session_id: string;
  mode: Mode;
  clock_sync: { offset_ms: number; rtt_ms: number | null; samples: number };
}

export interface ModelInfo {
  model_name: string;
  version: string;
  thresholds: { pass: number; block: number };
  metrics: {
    roc_auc_ovr_macro: number;
    roc_auc_human_vs_bot: number;
    per_class: Record<string, { precision: number; recall: number; "f1-score": number }>;
    tier_rates: Record<string, number>;
  };
  feature_importances: Record<string, number>;
}

export type ServerMsg =
  | { type: "session"; session_id: string; n_turns: number; t_server: number; stt_provider: string; model: { name: string; version: string } }
  | { type: "sync_ack"; t_client: number; t_server: number }
  | { type: "clock"; offset_ms: number; rtt_ms: number | null; samples: number }
  | ChallengeMsg
  | { type: "telemetry"; event: "prompt_end" | "speech_start" | "speech_end"; turn: number; t_server: number }
  | { type: "energy"; turn: number; frames: [number, number][] }
  | { type: "transcript"; turn: number; text: string; is_final: boolean }
  | ({ type: "turn_result" } & TurnResult)
  | ({ type: "verdict" } & Verdict)
  | { type: "error"; message: string }
  | { type: "pong"; t_server: number };

export interface LogEntry {
  id: number;
  t: number;
  dir: "in" | "out" | "sys";
  text: string;
}
