"""Server-side attack simulator: makes the demo work with no microphone at all.

Each profile drives the *same* VerificationSession pipeline a real caller does
(timestamps -> features -> model) and streams synthetic mic energy + live
transcript to the dashboard so the waveform and transcript animate in real time.

Profiles
  sim_human   - natural 400-900 ms reactions, slower on math, occasional "um".
  sim_replay  - scripted replay bot: fires the same pre-recorded clip ~120 ms
                after every prompt, regardless of what was asked.
  sim_llm     - LLM + TTS voice bot: correct, verbose answers after a
                1.3-2.3 s ASR -> LLM -> TTS round trip, metronome cadence.
"""

from __future__ import annotations

import asyncio
import math
import random
from typing import Awaitable, Callable

from .challenges import Challenge, number_to_words
from .config import settings
from .session import VerificationSession, now_ms

Send = Callable[[dict], Awaitable[None]]
FRAME_MS = 50.0  # 20 Hz energy telemetry, same as the browser client

REPLAY_CLIPS = [
    "Yes, this is the account holder, please go ahead.",
    "Hi, I'm calling about my recent transaction.",
    "Correct, that's me. I'd like to reset my password.",
]
HUMAN_FILLERS = ["", "", "", "um ", "uh ", "okay ", "so "]


def _human_answer(ch: Challenge, rng: random.Random) -> str:
    slip = rng.random() < 0.1
    if ch.category == "math":
        ans = ch.expected["answer"] + (rng.choice([-1, 1]) if slip else 0)
        return rng.choice(HUMAN_FILLERS) + (str(ans) if rng.random() < 0.6 else number_to_words(ans))
    if ch.category == "repeat":
        words = list(ch.expected["words"])
        if slip:
            words[rng.randrange(3)] = rng.choice(["uh", "the", "what"])
        return ", ".join(words)
    return rng.choice(HUMAN_FILLERS) + rng.choice(ch.expected["valid"])


def _llm_answer(ch: Challenge, rng: random.Random) -> str:
    e = ch.expected
    if ch.category == "math":
        return f"{e['a']} {e['op']} {e['b']} equals {e['answer']}."
    if ch.category == "repeat":
        return "Sure. " + ", ".join(w.capitalize() for w in e["words"]) + "."
    art = "An" if e["category"][0] in "aeiou" else "A"
    return f"{art} {e['category']} that starts with {e['letter'].upper()} is {rng.choice(e['valid'])}."


class Profile:
    def __init__(self, mode: str, rng: random.Random) -> None:
        self.mode, self.rng = mode, rng
        self.replay_clip = rng.choice(REPLAY_CLIPS)
        self.replay_latency = rng.uniform(90, 180)
        self.llm_latency = rng.uniform(1350, 2100)
        self.llm_rate = rng.uniform(2.7, 3.1)  # words / second
        self.human_base = rng.uniform(430, 700)
        self.human_rate = rng.uniform(2.0, 3.2)  # words / second, varies per person
        self.human_wobble = rng.uniform(0.05, 0.3)

    def plan(self, ch: Challenge) -> tuple[float, float, str]:
        """-> (ttfs_ms, speech_duration_ms, transcript)"""
        r = self.rng
        if self.mode == "sim_replay":
            text = self.replay_clip
            return self.replay_latency + r.gauss(0, 8), len(text.split()) / 2.6 * 1000, text
        if self.mode == "sim_llm":
            text = _llm_answer(ch, r)
            return (self.llm_latency + r.gauss(0, 140),
                    len(text.split()) / self.llm_rate * 1000 + 150, text)
        text = _human_answer(ch, r)
        load = {"math": r.uniform(120, 320), "category": r.uniform(60, 260), "repeat": -r.uniform(0, 60)}
        rate = max(1.2, self.human_rate * (1 + r.gauss(0, self.human_wobble)))
        dur = len(text.split()) / rate * 1000 + r.uniform(150, 400)
        return max(280.0, self.human_base + load[ch.category] + r.gauss(0, 70)), dur, text

    def energy(self, t_rel: float, dur: float) -> float:
        """Synthetic RMS envelope while 'speaking'."""
        r = self.rng
        if self.mode == "sim_llm":  # TTS: regular syllable rhythm, constant loudness
            return 0.11 + 0.07 * abs(math.sin(t_rel / 1000 * math.pi * self.llm_rate * 1.6))
        if self.mode == "sim_replay":  # recorded clip: speaker-ish, slight codec flatness
            return 0.09 + 0.08 * abs(math.sin(t_rel / 140.0)) + r.uniform(-0.01, 0.01)
        fade = min(1.0, t_rel / 150.0, max(0.0, (dur - t_rel) / 200.0))
        return max(0.03, (0.06 + r.uniform(0, 0.2) * abs(math.sin(t_rel / r.uniform(90, 200)))) * (0.5 + fade))


def _prompt_duration_ms(prompt: str) -> float:
    return len(prompt.split()) * 330.0 + 250.0  # ~ browser TTS speaking rate


async def run_simulation(session: VerificationSession, send: Send, scorer, seed: int | None = None) -> dict:
    rng = random.Random(seed)
    profile = Profile(session.mode, rng)
    scale = settings.sim_time_scale

    async def sleep(ms: float) -> None:
        if scale > 0:
            await asyncio.sleep(ms * scale / 1000.0)

    while not session.done:
        turn = session.turn
        await send(session.challenge_message())
        await sleep(_prompt_duration_ms(turn.challenge.prompt))

        t0 = now_ms()
        session.record("prompt_end", turn.index, t0, trusted=True)
        await send({"type": "telemetry", "event": "prompt_end", "turn": turn.index, "t_server": t0})
        ttfs, dur, text = profile.plan(turn.challenge)
        words = text.split()

        # silence (noise floor) until speech onset, then speech, streamed in real time
        frames: list[list[float]] = []
        t = 0.0
        speech_started = False
        while t < ttfs + dur + 300:
            in_speech = ttfs <= t <= ttfs + dur
            rms = profile.energy(t - ttfs, dur) if in_speech else rng.uniform(0.003, 0.012)
            frames.append([round(t0 + t, 1), round(rms, 4)])
            if in_speech and not speech_started:
                speech_started = True
                session.record("speech_start", turn.index, t0 + ttfs, trusted=True)
                await send({"type": "telemetry", "event": "speech_start", "turn": turn.index,
                            "t_server": round(t0 + ttfs, 1)})
            if len(frames) >= 4:  # batch 4 frames (200 ms) per message, like the browser
                session.add_energy(turn.index, frames, trusted=True)
                await send({"type": "energy", "turn": turn.index, "frames": frames})
                if in_speech:
                    k = max(1, math.ceil(len(words) * min(1.0, (t - ttfs) / dur)))
                    await send({"type": "transcript", "turn": turn.index, "text": " ".join(words[:k]),
                                "is_final": False})
                frames = []
                await sleep(4 * FRAME_MS)
            t += FRAME_MS

        session.record("speech_end", turn.index, t0 + ttfs + dur, trusted=True)
        await send({"type": "telemetry", "event": "speech_end", "turn": turn.index,
                    "t_server": round(t0 + ttfs + dur, 1)})
        await send({"type": "transcript", "turn": turn.index, "text": text, "is_final": True})
        features = session.finalize_turn(text)
        await send(session.turn_result_message(features))
        await sleep(350)

    verdict = session.finish(scorer)
    await send({"type": "verdict", **verdict})
    return verdict
