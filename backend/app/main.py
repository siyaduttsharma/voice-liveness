"""FastAPI entrypoint: REST API + WebSocket pipeline + the built React SPA.

Run locally:   cd backend && uvicorn app.main:app --reload
In production: one Uvicorn worker serves everything (Render free tier, 512 MB).
"""

from __future__ import annotations

import logging
import resource
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:  # lets `ml.train` import when started from anywhere
    sys.path.insert(0, str(BACKEND_DIR))

from .config import settings  # noqa: E402
from .features import FEATURE_NAMES  # noqa: E402
from .scorer import scorer  # noqa: E402
from .session import store  # noqa: E402
from .ws import router as ws_router  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STARTED = time.time()


@asynccontextmanager
async def lifespan(_: FastAPI):
    scorer.load(train_if_missing=True)
    yield


app = FastAPI(title="Voice Liveness & Caller Fraud Detection", version="1.0.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
app.include_router(ws_router)


def _rss_mb() -> float:
    # ru_maxrss is KB on Linux (peak RSS) - good enough to prove we're far below 512 MB.
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "model_loaded": scorer.loaded, "uptime_s": round(time.time() - STARTED, 1),
            "peak_rss_mb": _rss_mb(), "active_sessions": len(store), "stt_provider": settings.stt_provider}


@app.get("/api/model")
def model_info() -> dict:
    return scorer.info()


@app.post("/api/sessions")
def create_session() -> dict:
    s = store.create()
    return {"session_id": s.session_id, "n_turns": len(s.turns), "ws_path": f"/ws/verify/{s.session_id}"}


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    s = store.get(session_id)
    if s is None:
        raise HTTPException(404, "session not found or expired")
    return s.summary()


class ScoreRequest(BaseModel):
    features: dict[str, float] = Field(..., description=f"Keys: {', '.join(FEATURE_NAMES)}")


@app.post("/api/score")
def score(req: ScoreRequest) -> dict:
    """Score precomputed session features (B2B integration / batch back-testing)."""
    missing = [f for f in FEATURE_NAMES if f not in req.features]
    if missing:
        raise HTTPException(422, f"missing features: {missing}")
    return scorer.score({k: req.features[k] for k in FEATURE_NAMES})


# ------------------------------------------------------------------ SPA hosting
static_dir = settings.static_dir
if (static_dir / "index.html").exists():
    if (static_dir / "assets").exists():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith(("api/", "ws/")):
            raise HTTPException(404)
        candidate = (static_dir / full_path).resolve()
        if full_path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(static_dir / "index.html")
else:

    @app.get("/", include_in_schema=False)
    def no_frontend():
        return JSONResponse({"message": "API running. Frontend not built - run ./build.sh build, "
                                        "or use the Vite dev server on :5173.", "docs": "/docs"})
