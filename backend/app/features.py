"""Feature extraction for the liveness model.

Per-turn features come from three timestamps (all expressed on the *server*
clock after clock-offset correction) plus the transcript:

    t_prompt_end   - the moment the challenge prompt finished playing
    t_speech_start - first voiced frame after the prompt (energy VAD)
    t_speech_end   - last voiced frame of the answer

Session-level features aggregate the turns; they are the model's input vector.
The SAME functions are used by the synthetic data generator in ``ml/train.py``,
so training and serving can never drift apart.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from statistics import mean, pstdev, pvariance
from typing import Iterable, Sequence

# Order matters: this is the model's input vector.
FEATURE_NAMES: list[str] = [
    "mean_ttfs_ms",
    "min_ttfs_ms",
    "max_ttfs_ms",
    "latency_variance",
    "ttfs_cv",
    "mean_correctness",
    "min_correctness",
    "mean_speech_duration_ms",
    "duration_cv",
    "speech_rate_std",
]

NO_SPEECH_TTFS_MS = 8000.0  # assigned when the caller never spoke (listen window)


@dataclass
class TurnFeatures:
    turn: int
    category: str
    ttfs_ms: float
    speech_duration_ms: float
    correctness_score: float
    word_count: int
    speech_rate_wps: float
    no_speech: bool = False
    barge_in: bool = False  # speech started before the prompt had finished

    def to_dict(self) -> dict:
        return asdict(self)


def compute_turn_features(
    turn: int,
    category: str,
    t_prompt_end: float | None,
    t_speech_start: float | None,
    t_speech_end: float | None,
    transcript: str,
    correctness: float,
) -> TurnFeatures:
    words = len(transcript.split()) if transcript else 0
    if t_prompt_end is None or t_speech_start is None:
        return TurnFeatures(turn, category, NO_SPEECH_TTFS_MS, 0.0, 0.0, 0, 0.0, no_speech=True)

    ttfs = t_speech_start - t_prompt_end
    barge_in = ttfs < 0
    end = t_speech_end if (t_speech_end is not None and t_speech_end > t_speech_start) else t_speech_start
    duration = max(0.0, end - t_speech_start)
    rate = words / (duration / 1000.0) if duration > 150 else 0.0
    return TurnFeatures(
        turn=turn,
        category=category,
        ttfs_ms=round(max(ttfs, 0.0), 1),
        speech_duration_ms=round(duration, 1),
        correctness_score=round(float(correctness), 3),
        word_count=words,
        speech_rate_wps=round(rate, 3),
        barge_in=barge_in,
    )


def _cv(values: Sequence[float]) -> float:
    m = mean(values)
    return float(pstdev(values) / m) if m > 1e-9 else 0.0


def aggregate_session(turns: Iterable[TurnFeatures]) -> dict[str, float]:
    turns = list(turns)
    if not turns:
        raise ValueError("no turns to aggregate")
    ttfs = [t.ttfs_ms for t in turns]
    corr = [t.correctness_score for t in turns]
    dur = [t.speech_duration_ms for t in turns]
    rate = [t.speech_rate_wps for t in turns]
    return {
        "mean_ttfs_ms": round(mean(ttfs), 2),
        "min_ttfs_ms": round(min(ttfs), 2),
        "max_ttfs_ms": round(max(ttfs), 2),
        "latency_variance": round(pvariance(ttfs), 2),
        "ttfs_cv": round(_cv(ttfs), 4),
        "mean_correctness": round(mean(corr), 4),
        "min_correctness": round(min(corr), 4),
        "mean_speech_duration_ms": round(mean(dur), 2),
        "duration_cv": round(_cv(dur), 4),
        "speech_rate_std": round(pstdev(rate), 4),
    }


def feature_vector(features: dict[str, float]) -> list[float]:
    return [float(features[name]) for name in FEATURE_NAMES]


# ---------------------------------------------------------------------------
# Server-side energy VAD (cross-checks the client's own VAD events)
# ---------------------------------------------------------------------------


def detect_speech_bounds(
    frames: Sequence[tuple[float, float]],
    after_ms: float,
    threshold: float = 0.02,
    min_run: int = 2,
    hangover_ms: float = 600.0,
) -> tuple[float | None, float | None]:
    """Find (speech_start, speech_end) from streamed (t_ms, rms) frames.

    Speech starts at the first run of ``min_run`` frames above ``threshold``
    after ``after_ms``; it ends at the last voiced frame before a silence
    longer than ``hangover_ms``.
    """
    voiced = [(t, r >= threshold) for t, r in frames if t >= after_ms]
    start = end = None
    run = 0
    for i, (t, v) in enumerate(voiced):
        if v:
            run += 1
            if start is None and run >= min_run:
                start = voiced[i - min_run + 1][0]
            if start is not None:
                end = t
        else:
            run = 0
            if start is not None and end is not None and t - end > hangover_ms:
                break
    return start, end


# ---------------------------------------------------------------------------
# Clock sync (NTP-style, min-RTT sample)
# ---------------------------------------------------------------------------


@dataclass
class ClockSync:
    offset_ms: float = 0.0  # add to a client timestamp to get server time
    rtt_ms: float = math.inf
    samples: int = 0

    def add_sample(self, t_client_send: float, t_server: float, t_client_recv: float) -> None:
        rtt = t_client_recv - t_client_send
        if rtt < 0:
            return
        self.samples += 1
        if rtt < self.rtt_ms:  # lowest-RTT sample has the least asymmetry error
            self.rtt_ms = rtt
            self.offset_ms = t_server - (t_client_send + rtt / 2.0)

    def to_server(self, t_client: float) -> float:
        return t_client + self.offset_ms

    def to_dict(self) -> dict:
        return {"offset_ms": round(self.offset_ms, 2),
                "rtt_ms": None if math.isinf(self.rtt_ms) else round(self.rtt_ms, 2),
                "samples": self.samples}
