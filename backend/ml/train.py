"""Train the voice-liveness classifier on a synthetic, behaviourally grounded dataset.

Three classes:
  human       - 350-900 ms time-to-first-speech, extra delay on mental math,
                high but imperfect correctness, natural turn-to-turn variance.
  replay_bot  - pre-recorded audio fired on a timer: unnaturally fast and/or
                fixed latency, cannot answer dynamic prompts (low correctness).
  llm_bot     - ASR -> LLM -> TTS pipeline: 1.2-2.5 s processing delay, highly
                correct, metronome-steady TTS speaking rate.

Each synthetic *turn* goes through the exact same ``app.features`` code used at
serving time, so the model sees identical feature definitions in both places.

Usage (from ``backend/``):  python -m ml.train  [--n-per-class 2500] [--seed 7]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, confusion_matrix, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.features import FEATURE_NAMES, TurnFeatures, aggregate_session, feature_vector  # noqa: E402

MODEL_DIR = BACKEND_DIR / "models"
MODEL_PATH = MODEL_DIR / "liveness_model.joblib"
METRICS_PATH = MODEL_DIR / "metrics.json"
MODEL_VERSION = "1.0.0"
CLASSES = ["human", "replay_bot", "llm_bot"]
CATEGORIES = ["math", "repeat", "category"]
THRESHOLDS = {"pass": 0.70, "block": 0.35}  # liveness_score = P(human)

# Typical spoken-answer word counts per category: (human, llm_bot)
WORDS = {"math": ((1, 4), (3, 7)), "repeat": ((3, 4), (3, 5)), "category": ((1, 4), (2, 7))}


def _turn(i: int, cat: str, ttfs: float, dur: float, corr: float, words: int) -> TurnFeatures:
    dur = max(dur, 200.0)
    return TurnFeatures(i, cat, round(max(ttfs, 0.0), 1), round(dur, 1), round(float(np.clip(corr, 0, 1)), 3),
                        words, round(words / (dur / 1000.0), 3))


def sample_human(rng: np.random.Generator) -> list[TurnFeatures]:
    base = rng.uniform(800, 1150) if rng.random() < 0.10 else rng.uniform(380, 820)  # 10% slow-but-real
    # Duration follows from words / the person's own speaking rate. Some people are very steady talkers,
    # so humans must also cover low rate-variance (otherwise the model learns "steady cadence = bot").
    rate = rng.uniform(1.8, 3.4)  # words / second
    wobble = rng.uniform(0.04, 0.35)
    struggling = rng.random() < 0.08  # strong accent / noisy line / STT mis-hears
    cats = rng.permutation(CATEGORIES)
    turns = []
    for i, cat in enumerate(cats):
        load = {"math": rng.uniform(60, 260), "category": rng.uniform(30, 220), "repeat": -rng.uniform(0, 80)}[cat]
        ttfs = np.clip(base + load + rng.normal(0, 90), 250, 1700)
        u = rng.random()
        corr = rng.uniform(0.85, 1.0) if u < 0.85 else rng.uniform(0.4, 0.8) if u < 0.95 else rng.uniform(0, 0.25)
        if struggling:
            corr = rng.uniform(0.1, 0.75)
        words = int(rng.integers(WORDS[cat][0][0], WORDS[cat][0][1] + 1))
        r = max(1.2, rate * (1 + rng.normal(0, wobble)))
        dur = words / r * 1000 + rng.uniform(120, 450)  # + onset/offset and hesitation
        turns.append(_turn(i, cat, ttfs, dur, corr, words))
    return turns


def sample_replay(rng: np.random.Generator) -> list[TurnFeatures]:
    jittered = rng.random() < 0.30  # adversary adds human-looking delay
    lat = rng.uniform(300, 800) if jittered else rng.uniform(40, 320)
    jitter = 40 if jittered else 15
    clip_dur = rng.uniform(900, 2500)
    clip_words = int(rng.integers(3, 9))
    cats = rng.permutation(CATEGORIES)
    turns = []
    lucky = int(rng.integers(0, 3)) if rng.random() < 0.12 else -1
    for i, cat in enumerate(cats):
        corr = rng.uniform(0.33, 1.0) if i == lucky else rng.uniform(0, 0.25) * (rng.random() < 0.5)
        dur = clip_dur * (1 + rng.normal(0, 0.03))
        turns.append(_turn(i, cat, lat + rng.normal(0, jitter), dur, corr, clip_words))
    return turns


def sample_llm(rng: np.random.Generator) -> list[TurnFeatures]:
    u = rng.random()
    # 15%: streaming agents that emit an instant filler ("um, let me see...") to hide pipeline delay
    # 10%: fast pipelines; 75%: classic ASR -> LLM -> TTS round trip.
    lat = rng.uniform(550, 1000) if u < 0.15 else rng.uniform(850, 1250) if u < 0.25 else rng.uniform(1200, 2500)
    rate = rng.uniform(2.6, 3.3)  # TTS words/sec: steady
    cats = rng.permutation(CATEGORIES)
    turns = []
    for i, cat in enumerate(cats):
        corr = rng.uniform(0.9, 1.0) if rng.random() < 0.95 else rng.uniform(0.6, 0.8)
        words = int(rng.integers(WORDS[cat][1][0], WORDS[cat][1][1] + 1))
        dur = words / (rate + rng.normal(0, 0.05)) * 1000 + rng.uniform(100, 200)
        turns.append(_turn(i, cat, lat + rng.normal(0, 120), dur, corr, words))
    return turns


SAMPLERS = {"human": sample_human, "replay_bot": sample_replay, "llm_bot": sample_llm}


def generate_dataset(n_per_class: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    X, y = [], []
    for label, sampler in SAMPLERS.items():
        for _ in range(n_per_class):
            turns = sampler(rng)
            for t in turns:  # browser VAD onset error + network jitter on timestamps
                t.ttfs_ms = round(max(0.0, t.ttfs_ms + rng.normal(0, 60)), 1)
            X.append(feature_vector(aggregate_session(turns)))
            # ~1.5% label noise: mislabelled fraud reports / analyst errors
            y.append(CLASSES.index(label) if rng.random() > 0.015 else int(rng.integers(0, 3)))
    return np.asarray(X, dtype=np.float64), np.asarray(y, dtype=np.int64)


def _evaluate(name: str, model, X_te, y_te) -> dict:
    proba = model.predict_proba(X_te)
    pred = proba.argmax(axis=1)
    report = classification_report(y_te, pred, target_names=CLASSES, output_dict=True, zero_division=0)
    p_human = proba[:, CLASSES.index("human")]
    is_human = (y_te == CLASSES.index("human")).astype(int)
    tiers = np.where(p_human >= THRESHOLDS["pass"], "PASS", np.where(p_human < THRESHOLDS["block"], "BLOCK", "REVIEW"))
    return {
        "model": name,
        "roc_auc_ovr_macro": round(float(roc_auc_score(y_te, proba, multi_class="ovr", average="macro")), 4),
        "roc_auc_human_vs_bot": round(float(roc_auc_score(is_human, p_human)), 4),
        "per_class": {c: {k: round(report[c][k], 4) for k in ("precision", "recall", "f1-score")} for c in CLASSES},
        "accuracy": round(float(report["accuracy"]), 4),
        "confusion_matrix": confusion_matrix(y_te, pred).tolist(),
        "tier_rates": {
            "human_pass_rate": round(float(np.mean(tiers[is_human == 1] == "PASS")), 4),
            "human_block_rate": round(float(np.mean(tiers[is_human == 1] == "BLOCK")), 4),
            "bot_block_rate": round(float(np.mean(tiers[is_human == 0] == "BLOCK")), 4),
            "bot_pass_rate": round(float(np.mean(tiers[is_human == 0] == "PASS")), 4),
        },
    }


def train_and_save(n_per_class: int = 2500, seed: int = 7, out_path: Path = MODEL_PATH, verbose: bool = True) -> dict:
    t0 = time.time()
    X, y = generate_dataset(n_per_class, seed)
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.25, stratify=y, random_state=seed)

    candidates = {
        "logistic_regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, C=1.0)),
        "random_forest": RandomForestClassifier(n_estimators=150, max_depth=10, min_samples_leaf=3,
                                                n_jobs=1, random_state=seed),
    }
    results = {}
    for name, model in candidates.items():
        model.fit(X_tr, y_tr)
        results[name] = _evaluate(name, model, X_te, y_te)
        if verbose:
            r = results[name]
            print(f"\n=== {name} ===")
            print(f"  ROC-AUC (macro OvR): {r['roc_auc_ovr_macro']}   human-vs-bot AUC: {r['roc_auc_human_vs_bot']}")
            for c, m in r["per_class"].items():
                print(f"  {c:<11} precision={m['precision']:.3f} recall={m['recall']:.3f} f1={m['f1-score']:.3f}")
            print(f"  tier rates: {r['tier_rates']}")

    # The liveness_score is P(human), so select on human-vs-bot ROC-AUC (ties -> the forest, which captures
    # the non-monotonic latency band: too fast AND too slow are both suspicious).
    best = max(results, key=lambda n: (results[n]["roc_auc_human_vs_bot"], n == "random_forest"))
    model = candidates[best]
    importances = (dict(zip(FEATURE_NAMES, np.round(model.feature_importances_, 4).tolist()))
                   if hasattr(model, "feature_importances_") else {})

    bundle = {
        "model": model,
        "model_name": best,
        "version": MODEL_VERSION,
        "feature_names": FEATURE_NAMES,
        "classes": CLASSES,
        "thresholds": THRESHOLDS,
        "metrics": results[best],
        "feature_importances": importances,
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "n_train": int(len(y_tr)),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, out_path, compress=3)
    summary = {k: v for k, v in bundle.items() if k != "model"} | {"all_candidates": results}
    METRICS_PATH.write_text(json.dumps(summary, indent=2))
    if verbose:
        print(f"\nSelected: {best}  ->  {out_path}  ({out_path.stat().st_size / 1024:.0f} KB, {time.time() - t0:.1f}s)")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n-per-class", type=int, default=2500)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--verify-only", action="store_true", help="only check that a loadable model exists")
    args = ap.parse_args()
    if args.verify_only:
        bundle = joblib.load(MODEL_PATH)
        print(f"OK: {bundle['model_name']} v{bundle['version']} AUC={bundle['metrics']['roc_auc_ovr_macro']}")
        return
    train_and_save(args.n_per_class, args.seed)


if __name__ == "__main__":
    main()
