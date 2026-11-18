import asyncio

import pytest
from fastapi.testclient import TestClient

from app.features import ClockSync, aggregate_session, compute_turn_features, detect_speech_bounds
from app.main import app
from app.scorer import scorer
from app.session import VerificationSession
from app.simulator import run_simulation


@pytest.fixture(scope="module", autouse=True)
def _model():
    scorer.load(train_if_missing=True)


def test_turn_features_and_variance():
    t = [compute_turn_features(i, "math", 1000, 1000 + d, 2000 + d, "eight", 1.0) for i, d in
         enumerate([400, 600, 800])]
    f = aggregate_session(t)
    assert f["mean_ttfs_ms"] == 600 and round(f["latency_variance"]) == 26667
    assert compute_turn_features(0, "math", None, None, None, "", 0).no_speech


def test_clock_sync_and_server_vad():
    c = ClockSync()
    c.add_sample(1000, 6050, 1100)  # client is 5 s behind, rtt 100
    assert c.offset_ms == 5000 and c.rtt_ms == 100
    frames = [(t, 0.005) for t in range(0, 500, 50)] + [(t, 0.2) for t in range(500, 1000, 50)] + \
             [(t, 0.005) for t in range(1000, 2000, 50)]
    assert detect_speech_bounds(frames, after_ms=0) == (500, 950)


@pytest.mark.parametrize("mode,expected", [("sim_human", "PASS"), ("sim_replay", "BLOCK"), ("sim_llm", "BLOCK")])
def test_simulated_attacks_are_classified(mode, expected):
    tiers = []
    n = 20
    for seed in range(n):
        s = VerificationSession(f"t-{mode}-{seed}")
        s.mode = mode
        sent = []

        async def send(m):
            sent.append(m)

        v = asyncio.run(run_simulation(s, send, scorer, seed=seed))
        assert sent[-1]["type"] == "verdict"
        tiers.append(v["risk_tier"])
    if expected == "BLOCK":
        assert tiers.count("BLOCK") >= n - 1, tiers
    else:  # a human is never blocked; ambiguous ones go to REVIEW (~87% PASS measured over 200 runs)
        assert "BLOCK" not in tiers and tiers.count("PASS") >= 14, tiers


def test_block_requires_hard_evidence():
    """Human-like latency + correct answers must never be auto-blocked on cadence alone."""
    f = {"mean_ttfs_ms": 580, "min_ttfs_ms": 470, "max_ttfs_ms": 690, "latency_variance": 6500, "ttfs_cv": 0.14,
         "mean_correctness": 1.0, "min_correctness": 1.0, "mean_speech_duration_ms": 1500, "duration_cv": 0.4,
         "speech_rate_std": 0.01}
    v = scorer.score(f)
    assert v["risk_tier"] in ("PASS", "REVIEW")


def test_websocket_sim_and_rest():
    with TestClient(app) as client:
        assert client.get("/api/health").json()["model_loaded"]
        sid = client.post("/api/sessions").json()["session_id"]
        with client.websocket_connect(f"/ws/verify/{sid}") as ws:
            assert ws.receive_json()["type"] == "session"
            ws.send_json({"type": "hello", "mode": "sim_replay"})
            while (m := ws.receive_json())["type"] != "verdict":
                pass
        assert m["risk_tier"] == "BLOCK"
        assert any(r["code"] == "R04_FAILED_CHALLENGES" for r in m["reason_codes"])
        assert client.get(f"/api/sessions/{sid}").json()["status"] == "complete"


def test_websocket_mic_protocol_with_clock_offset():
    """Drive the real-mic protocol the way the browser does, with a skewed client clock."""
    import time

    skew = -3_000_000.0  # client clock is way off; sync must correct it
    now = lambda: time.time() * 1000 + skew  # noqa: E731
    answers = {"math": None, "repeat": None, "category": None}
    with TestClient(app) as client:
        with client.websocket_connect("/ws/verify/mic-test") as ws:
            ws.receive_json()
            ws.send_json({"type": "hello", "mode": "human"})
            samples = []
            for _ in range(3):
                t_send = now()
                ws.send_json({"type": "sync", "t_client": t_send})
                ack = ws.receive_json()
                samples.append([t_send, ack["t_server"], now()])
            ws.send_json({"type": "sync_report", "samples": samples})
            assert ws.receive_json()["type"] == "clock"
            ws.send_json({"type": "start"})
            from app.session import store

            while True:
                m = ws.receive_json()
                if m["type"] == "verdict":
                    break
                if m["type"] != "challenge":
                    continue
                turn = m["turn"]
                ch = store.get("mic-test").turns[turn].challenge
                answers[ch.category] = ch.canonical_answer()
                ws.send_json({"type": "prompt_end", "turn": turn, "t_client": now()})
                time.sleep(0.55 + 0.1 * turn)  # the "human" thinks, then speaks
                ws.send_json({"type": "speech_start", "turn": turn, "t_client": now()})
                time.sleep(0.3)
                ws.send_json({"type": "speech_end", "turn": turn, "t_client": now()})
                ws.send_json({"type": "turn_complete", "turn": turn, "transcript": answers[ch.category]})
    assert not any(r["code"] == "R08_TIMESTAMP_ANOMALY" for r in m["reason_codes"]), m["reason_codes"]
    assert m["features"]["mean_correctness"] == 1.0
    assert 500 < m["features"]["mean_ttfs_ms"] < 700
    assert m["risk_tier"] in ("PASS", "REVIEW")


def test_future_timestamp_is_flagged():
    s = VerificationSession("tamper")
    s.clock.add_sample(1000, 1000, 1010)
    s.challenge_message()
    import time

    s.record("speech_start", 0, time.time() * 1000 + 60_000, t_arrival=time.time() * 1000)
    assert s.anomalies
