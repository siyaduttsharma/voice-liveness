"""Per-caller verification session state + bounded in-memory session store."""

from __future__ import annotations

import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from .challenges import Challenge, generate_challenge_set, score_answer
from .config import settings
from .features import ClockSync, TurnFeatures, aggregate_session, compute_turn_features, detect_speech_bounds

MAX_ENERGY_FRAMES_PER_TURN = 600  # ~30 s at 20 Hz - bounds memory per session


def now_ms() -> float:
    return time.time() * 1000.0


@dataclass
class TurnState:
    index: int
    challenge: Challenge
    t_challenge_sent: float | None = None
    t_prompt_end: float | None = None
    t_speech_start: float | None = None
    t_speech_end: float | None = None
    transcript: str = ""
    vad_threshold: float = 0.02
    energy: list[tuple[float, float]] = field(default_factory=list)
    features: TurnFeatures | None = None

    def timestamps(self) -> dict[str, float | None]:
        r = lambda v: None if v is None else round(v, 1)  # noqa: E731
        return {"t_challenge_sent": r(self.t_challenge_sent), "t_prompt_end": r(self.t_prompt_end),
                "t_speech_start": r(self.t_speech_start), "t_speech_end": r(self.t_speech_end)}


class VerificationSession:
    """A 3-turn active challenge-response verification for one caller.

    All timestamps are stored on the SERVER clock. Client-reported times are
    converted with the NTP-style ``ClockSync`` offset and sanity-checked against
    their arrival time, so a tampered client cannot invent impossible timings.
    """

    def __init__(self, session_id: str, n_turns: int = settings.n_turns) -> None:
        self.session_id = session_id
        self.created_at = time.time()
        self.mode = "human"
        self.clock = ClockSync()
        self.turns = [TurnState(i, ch) for i, ch in enumerate(generate_challenge_set(n_turns))]
        self.current = 0
        self.anomalies: list[str] = []
        self.verdict: dict[str, Any] | None = None
        self.status = "created"  # created -> in_progress -> complete

    # ---------------------------------------------------------------- turns
    @property
    def turn(self) -> TurnState:
        return self.turns[self.current]

    @property
    def done(self) -> bool:
        return self.current >= len(self.turns)

    def challenge_message(self) -> dict[str, Any]:
        t = self.turn
        t.t_challenge_sent = now_ms()
        self.status = "in_progress"
        return {"type": "challenge", "turn": t.index, "n_turns": len(self.turns), **t.challenge.public(),
                "t_server_sent": round(t.t_challenge_sent, 1), "listen_timeout_ms": settings.listen_timeout_ms}

    # ------------------------------------------------------------ telemetry
    def _flag(self, msg: str) -> None:
        if msg not in self.anomalies:
            self.anomalies.append(msg)

    def to_server_time(self, t_client: float, t_arrival: float, trusted: bool) -> float:
        if trusted:
            return t_client
        t = self.clock.to_server(t_client)
        if self.clock.samples:
            tol = max(250.0, (self.clock.rtt_ms or 0) * 2)
            if t > t_arrival + tol:
                self._flag(f"The browser reported an event {t - t_arrival:.0f} ms in the future. Its clock may have been tampered with.")
            elif t_arrival - t > 6000:
                self._flag(f"Timing data arrived {t_arrival - t:.0f} ms late. It may have been buffered or replayed.")
        return t

    def record(self, event: str, turn: int, t_client: float, *, trusted: bool = False,
               t_arrival: float | None = None) -> float | None:
        if turn != self.current or self.done:
            return None  # stale event for an already-finalised turn
        ts = self.to_server_time(float(t_client), t_arrival or now_ms(), trusted)
        t = self.turn
        if event == "prompt_end":
            if t.t_challenge_sent and ts < t.t_challenge_sent - 250 and not trusted:
                self._flag("The browser said the question finished before it was even sent.")
            t.t_prompt_end = ts
        elif event == "speech_start":
            if t.t_speech_start is None:
                t.t_speech_start = ts
        elif event == "speech_end":
            t.t_speech_end = ts
        return ts

    def add_energy(self, turn: int, frames: list[list[float]], trusted: bool = False) -> None:
        if turn != self.current or self.done:
            return
        buf = self.turn.energy
        for t_c, rms in frames[: MAX_ENERGY_FRAMES_PER_TURN - len(buf)]:
            buf.append((t_c if trusted else self.clock.to_server(float(t_c)), float(rms)))

    # ------------------------------------------------------------- finalise
    def finalize_turn(self, transcript: str) -> TurnFeatures:
        t = self.turn
        t.transcript = (transcript or "").strip()
        # Fallback: derive speech bounds server-side from streamed energy if VAD events were lost.
        if t.t_speech_start is None and t.energy and t.t_prompt_end is not None:
            s, e = detect_speech_bounds(t.energy, after_ms=t.t_prompt_end, threshold=t.vad_threshold)
            t.t_speech_start, t.t_speech_end = s, e
        correctness = score_answer(t.challenge, t.transcript)
        t.features = compute_turn_features(t.index, t.challenge.category, t.t_prompt_end, t.t_speech_start,
                                           t.t_speech_end, t.transcript, correctness)
        t.energy = []  # free memory once used
        self.current += 1
        return t.features

    def turn_result_message(self, f: TurnFeatures) -> dict[str, Any]:
        t = self.turns[f.turn]
        return {"type": "turn_result", "turn": f.turn, "features": f.to_dict(), "transcript": t.transcript,
                "timestamps": t.timestamps()}

    def session_features(self) -> dict[str, float]:
        return aggregate_session([t.features for t in self.turns if t.features])

    def finish(self, scorer) -> dict[str, Any]:
        turns = [t.features for t in self.turns if t.features]
        verdict = scorer.score(self.session_features(), turns, self.anomalies)
        verdict.update({"session_id": self.session_id, "mode": self.mode,
                        "turns": [t.to_dict() for t in turns], "clock_sync": self.clock.to_dict(),
                        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        self.verdict = verdict
        self.status = "complete"
        return verdict

    def summary(self) -> dict[str, Any]:
        return {"session_id": self.session_id, "status": self.status, "mode": self.mode,
                "turns_completed": sum(t.features is not None for t in self.turns),
                "n_turns": len(self.turns), "verdict": self.verdict}


class SessionStore:
    """LRU + TTL bounded dict: memory stays flat no matter how many callers hit the demo."""

    def __init__(self, max_sessions: int = settings.max_sessions, ttl_s: int = settings.session_ttl_s) -> None:
        self._items: OrderedDict[str, VerificationSession] = OrderedDict()
        self.max_sessions, self.ttl_s = max_sessions, ttl_s

    def _purge(self) -> None:
        cutoff = time.time() - self.ttl_s
        for sid in [k for k, s in self._items.items() if s.created_at < cutoff]:
            del self._items[sid]
        while len(self._items) > self.max_sessions:
            self._items.popitem(last=False)

    def create(self, session_id: str | None = None) -> VerificationSession:
        self._purge()
        sid = session_id or uuid.uuid4().hex
        s = VerificationSession(sid)
        self._items[sid] = s
        return s

    def get(self, session_id: str) -> VerificationSession | None:
        return self._items.get(session_id)

    def get_or_create(self, session_id: str) -> VerificationSession:
        s = self.get(session_id)
        if s is None or s.status == "complete":
            s = self.create(session_id)  # a completed id restarts cleanly with fresh challenges
        return s

    def __len__(self) -> int:
        return len(self._items)


store = SessionStore()
