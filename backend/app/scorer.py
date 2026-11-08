"""Loads the trained model once at startup and turns session features into a verdict.

Verdict = model probability (``liveness_score`` = P(human)) -> risk tier, plus a
small set of deterministic policy guards and human-readable reason codes so a
fraud analyst can see *why* a caller was flagged.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from .features import FEATURE_NAMES, TurnFeatures, feature_vector

log = logging.getLogger("liveness.scorer")

MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "liveness_model.joblib"

# Human reference band used for reason codes (matches the README).
HUMAN_TTFS_MIN_MS = 300.0
HUMAN_TTFS_MAX_MS = 1100.0
ROBOTIC_STD_MS = 45.0
# BLOCK must rest on at least one hard behavioural signal, never on soft cadence features alone.
HARD_RISK_CODES = {"R01_SUPERHUMAN_LATENCY", "R02_PIPELINE_DELAY", "R03_ROBOTIC_TIMING",
                   "R04_FAILED_CHALLENGES", "R07_NO_SPEECH", "R08_TIMESTAMP_ANOMALY"}


@dataclass(frozen=True)
class Reason:
    code: str
    severity: str  # "risk" | "info" | "positive"
    message: str

    def to_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "message": self.message}


class LivenessScorer:
    def __init__(self, model_path: Path = MODEL_PATH) -> None:
        self.model_path = model_path
        self._bundle: dict[str, Any] | None = None
        self._lock = threading.Lock()

    # -- lifecycle --------------------------------------------------------
    def load(self, train_if_missing: bool = True) -> None:
        with self._lock:
            if not self.model_path.exists():
                if not train_if_missing:
                    raise FileNotFoundError(self.model_path)
                log.warning("Model not found at %s - training a fresh one (takes a few seconds)", self.model_path)
                from ml.train import train_and_save  # local import keeps startup lean when model exists

                train_and_save(out_path=self.model_path, verbose=False)
            bundle = joblib.load(self.model_path)
            if list(bundle["feature_names"]) != FEATURE_NAMES:
                raise RuntimeError("Model feature schema does not match app.features.FEATURE_NAMES - retrain")
            self._bundle = bundle
            log.info("Loaded %s v%s (AUC %.3f)", bundle["model_name"], bundle["version"],
                     bundle["metrics"]["roc_auc_human_vs_bot"])

    @property
    def loaded(self) -> bool:
        return self._bundle is not None

    @property
    def bundle(self) -> dict[str, Any]:
        if self._bundle is None:
            raise RuntimeError("model not loaded")
        return self._bundle

    def info(self) -> dict[str, Any]:
        b = self.bundle
        return {k: b[k] for k in ("model_name", "version", "feature_names", "classes", "thresholds",
                                  "metrics", "feature_importances", "trained_at", "n_train")}

    # -- scoring ----------------------------------------------------------
    def predict_proba(self, features: dict[str, float]) -> dict[str, float]:
        b = self.bundle
        x = np.asarray([feature_vector(features)], dtype=np.float64)
        proba = b["model"].predict_proba(x)[0]
        return {cls: round(float(p), 4) for cls, p in zip(b["classes"], proba)}

    def score(self, features: dict[str, float], turns: list[TurnFeatures] | None = None,
              anomalies: list[str] | None = None) -> dict[str, Any]:
        turns = turns or []
        anomalies = anomalies or []
        thresholds = self.bundle["thresholds"]
        proba = self.predict_proba(features)
        liveness = proba["human"]

        if liveness >= thresholds["pass"]:
            tier = "PASS"
        elif liveness < thresholds["block"]:
            tier = "BLOCK"
        else:
            tier = "REVIEW"

        reasons = self.reason_codes(features, turns, anomalies)
        # --- deterministic policy guards (never let the model alone wave these through)
        no_speech = sum(t.no_speech for t in turns)
        if no_speech >= 2:
            tier = "BLOCK"
        elif (anomalies or no_speech == 1) and tier == "PASS":
            tier = "REVIEW"
        if tier == "BLOCK" and not any(r.code in HARD_RISK_CODES for r in reasons):
            tier = "REVIEW"
            reasons.insert(0, Reason("G01_SOFT_EVIDENCE_ONLY", "info",
                                     "The model leaned towards a bot, but the timing and answers look human, "
                                     "so a person should take a look instead of blocking."))

        predicted = max(proba, key=proba.get)
        return {
            "liveness_score": round(liveness, 4),
            "risk_tier": tier,
            "confidence": round(max(proba.values()), 4),
            "predicted_class": predicted,
            "class_probabilities": proba,
            "reason_codes": [r.to_dict() for r in reasons],
            "features": features,
            "thresholds": thresholds,
            "model": {"name": self.bundle["model_name"], "version": self.bundle["version"]},
        }

    @staticmethod
    def reason_codes(f: dict[str, float], turns: list[TurnFeatures], anomalies: list[str]) -> list[Reason]:
        r: list[Reason] = []
        std = float(np.sqrt(f["latency_variance"]))
        if f["mean_ttfs_ms"] < HUMAN_TTFS_MIN_MS:
            r.append(Reason("R01_SUPERHUMAN_LATENCY", "risk",
                            f"Answered in {f['mean_ttfs_ms']:.0f} ms on average. That's faster than a person "
                            "can hear a question and start talking."))
        if f["mean_ttfs_ms"] > HUMAN_TTFS_MAX_MS and f["mean_correctness"] >= 0.7:
            r.append(Reason("R02_PIPELINE_DELAY", "risk",
                            f"Answered correctly, but only after {f['mean_ttfs_ms']:,.0f} ms. That's the delay of "
                            "speech-to-text, an LLM and text-to-speech running one after another."))
        if std < ROBOTIC_STD_MS and len(turns) >= 2:
            r.append(Reason("R03_ROBOTIC_TIMING", "risk",
                            f"Reaction time barely changed between questions (±{std:.0f} ms). People vary much more."))
        if f["mean_correctness"] < 0.5:
            r.append(Reason("R04_FAILED_CHALLENGES", "risk",
                            f"Only {f['mean_correctness']:.0%} of the answers were right. A recording can't "
                            "answer questions it hasn't heard before."))
        if f["speech_rate_std"] < 0.08 and f["mean_correctness"] >= 0.7 and len(turns) >= 2:
            r.append(Reason("R05_UNIFORM_CADENCE", "info",
                            "Spoke at exactly the same pace every time, like synthetic speech."))
        if any(t.barge_in for t in turns):
            r.append(Reason("R06_BARGE_IN", "info", "Started talking before the question had finished."))
        if any(t.no_speech for t in turns):
            n = sum(t.no_speech for t in turns)
            r.append(Reason("R07_NO_SPEECH", "risk", f"Said nothing on {n} question{'s' if n > 1 else ''}."))
        for a in anomalies:
            r.append(Reason("R08_TIMESTAMP_ANOMALY", "risk", a))
        # Positive evidence (helps a reviewer trust a PASS)
        if HUMAN_TTFS_MIN_MS <= f["mean_ttfs_ms"] <= HUMAN_TTFS_MAX_MS:
            r.append(Reason("P01_HUMAN_LATENCY", "positive",
                            f"Answered in {f['mean_ttfs_ms']:.0f} ms on average, a normal human reaction time."))
        if f["mean_correctness"] >= 0.75:
            r.append(Reason("P02_ANSWERED_CORRECTLY", "positive",
                            f"Got the questions right ({f['mean_correctness']:.0%})."))
        if std >= ROBOTIC_STD_MS * 2 and f["mean_ttfs_ms"] <= HUMAN_TTFS_MAX_MS:
            r.append(Reason("P03_NATURAL_VARIANCE", "positive",
                            f"Reaction time varied naturally between questions (±{std:.0f} ms)."))
        return r


scorer = LivenessScorer()
