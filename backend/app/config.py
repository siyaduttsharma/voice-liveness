"""Runtime configuration (12-factor: everything from environment variables)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    n_turns: int = int(os.getenv("N_TURNS", "3"))
    # Client-side listen window per turn; server watchdog adds slack on top.
    listen_timeout_ms: int = int(os.getenv("LISTEN_TIMEOUT_MS", "8000"))
    server_turn_watchdog_s: float = float(os.getenv("SERVER_TURN_WATCHDOG_S", "25"))
    # 1.0 = real time (demo). Tests set 0 to run simulations instantly.
    sim_time_scale: float = float(os.getenv("SIM_TIME_SCALE", "1.0"))
    stt_provider: str = os.getenv("STT_PROVIDER", "browser")
    max_sessions: int = int(os.getenv("MAX_SESSIONS", "500"))
    session_ttl_s: int = int(os.getenv("SESSION_TTL_S", "1800"))
    static_dir: Path = Path(os.getenv("STATIC_DIR", str(BACKEND_DIR / "static")))
    cors_origins: list[str] = field(
        default_factory=lambda: [o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o]
    )


settings = Settings()
