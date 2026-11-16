"""WebSocket endpoint: ``/ws/verify/{session_id}``.

Protocol (JSON text frames; all client times are epoch-ms from
``performance.timeOrigin + performance.now()``):

client -> server
  {"type":"hello", "mode":"human"|"sim_human"|"sim_replay"|"sim_llm"}
  {"type":"sync", "t_client":..}                       -> server replies sync_ack
  {"type":"sync_report", "samples":[[t_send,t_server,t_recv],..]}
  {"type":"start"}                                     -> first challenge
  {"type":"prompt_end"|"speech_start"|"speech_end", "turn":n, "t_client":..}
  {"type":"energy", "turn":n, "frames":[[t_client, rms],..], "threshold":0.02}
  {"type":"transcript", "turn":n, "text":"..", "is_final":bool}   (informational)
  {"type":"turn_complete", "turn":n, "transcript":"..", "confidence":0.9}

server -> client
  session, sync_ack, challenge, telemetry, energy, transcript (sim only),
  turn_result, verdict, error
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .adapters import get_stt_adapter
from .config import settings
from .scorer import scorer
from .session import VerificationSession, now_ms, store
from .simulator import run_simulation

log = logging.getLogger("liveness.ws")
router = APIRouter()
stt = get_stt_adapter(settings.stt_provider)

SIM_MODES = {"sim_human", "sim_replay", "sim_llm"}
VALID_MODES = SIM_MODES | {"human"}
MAX_MSG_BYTES = 64 * 1024


async def _send(ws: WebSocket, msg: dict[str, Any]) -> None:
    await ws.send_json(msg)


async def _complete_turn(ws: WebSocket, s: VerificationSession, transcript: str | None,
                         confidence: float | None = None) -> None:
    result = await stt.transcribe_turn(client_transcript=transcript, client_confidence=confidence)
    features = s.finalize_turn(result.text)
    await _send(ws, s.turn_result_message(features) | {"stt": {"provider": result.provider, "trust": result.trust}})
    if s.done:
        verdict = s.finish(scorer)
        await _send(ws, {"type": "verdict", **verdict})
    else:
        await _send(ws, s.challenge_message())


@router.websocket("/ws/verify/{session_id}")
async def verify(ws: WebSocket, session_id: str) -> None:
    await ws.accept()
    s = store.get_or_create(session_id[:64])
    sim_task: asyncio.Task | None = None
    await _send(ws, {"type": "session", "session_id": s.session_id, "n_turns": len(s.turns),
                     "t_server": now_ms(), "stt_provider": stt.name,
                     "model": {"name": scorer.bundle["model_name"], "version": scorer.bundle["version"]}})
    try:
        while True:
            try:
                raw = await asyncio.wait_for(ws.receive_text(), timeout=settings.server_turn_watchdog_s)
            except asyncio.TimeoutError:
                # Watchdog: a silent client mid-challenge is scored as "no speech" rather than hanging.
                if s.status == "in_progress" and not s.done and sim_task is None:
                    await _complete_turn(ws, s, None)
                continue
            t_arrival = now_ms()
            if len(raw) > MAX_MSG_BYTES:
                await _send(ws, {"type": "error", "message": "message too large"})
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                await _send(ws, {"type": "error", "message": "invalid JSON"})
                continue
            kind = msg.get("type")

            if kind == "hello":
                mode = msg.get("mode", "human")
                if mode not in VALID_MODES:
                    await _send(ws, {"type": "error", "message": f"unknown mode {mode}"})
                    continue
                s.mode = mode
                if mode in SIM_MODES and sim_task is None:
                    sim_task = asyncio.create_task(run_simulation(s, lambda m: _send(ws, m), scorer))
            elif kind == "sync":
                await _send(ws, {"type": "sync_ack", "t_client": msg.get("t_client"), "t_server": now_ms()})
            elif kind == "sync_report":
                for sample in msg.get("samples", [])[:20]:
                    if len(sample) == 3:
                        s.clock.add_sample(*map(float, sample))
                await _send(ws, {"type": "clock", **s.clock.to_dict()})
            elif kind == "start":
                if s.mode == "human" and s.status == "created":
                    await _send(ws, s.challenge_message())
            elif kind in ("prompt_end", "speech_start", "speech_end"):
                ts = s.record(kind, int(msg.get("turn", -1)), float(msg["t_client"]), t_arrival=t_arrival)
                if ts is not None:
                    await _send(ws, {"type": "telemetry", "event": kind, "turn": msg.get("turn"),
                                     "t_server": round(ts, 1)})
            elif kind == "energy":
                turn = int(msg.get("turn", -1))
                if turn == s.current and not s.done and "threshold" in msg:
                    s.turn.vad_threshold = float(msg["threshold"])
                s.add_energy(turn, msg.get("frames", []))
            elif kind == "transcript":
                pass  # interim text is rendered client-side; the final text arrives with turn_complete
            elif kind == "turn_complete":
                if int(msg.get("turn", -1)) == s.current and not s.done:
                    await _complete_turn(ws, s, msg.get("transcript"), msg.get("confidence"))
            elif kind == "ping":
                await _send(ws, {"type": "pong", "t_server": now_ms()})
            else:
                await _send(ws, {"type": "error", "message": f"unknown message type {kind}"})
    except WebSocketDisconnect:
        log.info("session %s disconnected (%s)", s.session_id, s.status)
    finally:
        if sim_task and not sim_task.done():
            sim_task.cancel()
