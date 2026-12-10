# voice liveness

A B2B caller-verification service that decides whether a live human is on the line. It does this with **active challenge-response**: the caller gets three unpredictable spoken prompts, and the system scores *how fast* and *how correctly* they answer. It does not try to tell from the audio alone whether a voice is synthetic.

It ships as **one free Render Web Service**: a FastAPI service serves the REST API, the WebSocket pipeline and the built React dashboard, and stays well under 512 MB of RAM.

> **Status:** demo-ready MVP. The model is trained on **synthetic** behavioural data (see [Limitations](#limitations--honest-caveats)). Treat its scores as a demo until it is calibrated on real call data.

---

## 1. Problem statement: active liveness vs passive deepfake detection

| | Passive deepfake detection | **Active challenge-response (this project)** |
|---|---|---|
| Question asked | "Does this audio *sound* synthetic?" | "Can this caller *think and respond like a human, right now*?" |
| Signal | Spectral artefacts, vocoder fingerprints | Reaction latency, answer correctness, timing variance |
| Arms race | Every new TTS model erases yesterday's artefacts | A bot must hear, understand, reason and speak within the human ~0.3–1.1 s window, *and* be right |
| Compute | Heavy audio models (GPU/large RAM) | A few timestamps and a 10-feature classifier, so it runs on a free 512 MB instance |
| Replay attacks | Clean replays of a real voice pass | A recording cannot answer "What is 14 minus 6?" |

Fraudsters now use two kinds of automated callers:

1. **Scripted replay bots** play pre-recorded clips or soundboards on a timer. They respond **unnaturally fast and with fixed timing**, and they **can't answer dynamic prompts**.
2. **LLM + TTS voice agents** chain ASR → LLM → TTS. They answer **correctly** but pay a **1.2–2.5 s processing delay** and speak at a **metronome-steady cadence**.

Humans sit in between: they react in roughly **350–900 ms**, slow down on mental math, vary from turn to turn, and are usually (not always) correct. The challenge-response loop puts the caller in that gap.

---

## 2. System design

```mermaid
flowchart LR
  subgraph Browser["Browser (React + TypeScript)"]
    TTS["speechSynthesis<br/>speaks prompt"]
    VAD["Web Audio RMS VAD<br/>speech start/end"]
    STT["SpeechRecognition<br/>live transcript"]
    UI["Fraud dashboard<br/>waveform · latency chart · verdict"]
  end

  subgraph Render["Single Render Web Service (FastAPI + Uvicorn, 1 worker)"]
    WS["/ws/verify/{session_id}<br/>ws.py"]
    CH["Challenge engine<br/>challenges.py"]
    SES["Session + clock sync<br/>session.py"]
    FE["Feature extraction<br/>features.py"]
    SC["Scorer (joblib RF)<br/>scorer.py"]
    SIM["Attack simulator<br/>simulator.py"]
    ADP["STT adapter<br/>browser | deepgram | gemini"]
    STATIC["React dist/ (static)"]
    REST["/api/health · /api/model<br/>/api/sessions · /api/score"]
  end

  TTS -- prompt_end ts --> WS
  VAD -- speech_start/end ts + energy frames --> WS
  STT -- transcript --> WS
  WS --> SES --> CH
  WS --> ADP --> SES
  SES --> FE --> SC
  SIM -. synthetic caller .-> SES
  WS -- challenge · telemetry · turn_result · verdict --> UI
  STATIC --> UI
```

### Why STT, TTS and VAD run in the browser

Render's free tier has **512 MB RAM**. Whisper or any PyTorch audio model would run out of memory, so the heavy lifting happens on the caller's device:

| Function | Where | API |
|---|---|---|
| Text-to-speech (prompt) | Browser | `window.speechSynthesis` |
| Speech-to-text | Browser | `SpeechRecognition` / `webkitSpeechRecognition` (Chrome, Edge) |
| Voice activity detection | Browser | Web Audio `AnalyserNode` RMS, adaptive threshold |
| Challenges, timing, features, ML, verdict | Server | FastAPI + scikit-learn |

The server never trusts the client blindly. It:
- **keeps expected answers server-side only** (the client gets the prompt text and nothing more),
- **syncs clocks** NTP-style and rejects impossible timestamps (`R08_TIMESTAMP_ANOMALY`),
- **re-derives speech boundaries** from streamed energy frames if VAD events go missing,
- routes every transcript through a **`SpeechToTextAdapter`** (`backend/app/adapters/stt.py`). Switching to server-side transcription (`STT_PROVIDER=deepgram`, or the `gemini` stub) is a config change.

### Repository layout

```
voice-liveness/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI app: REST, WebSocket router, SPA static hosting
│   │   ├── ws.py            # /ws/verify/{session_id} protocol handler
│   │   ├── challenges.py    # challenge generation + correctness scoring (rapidfuzz)
│   │   ├── features.py      # per-turn + session features, server VAD, clock sync
│   │   ├── session.py       # VerificationSession + bounded LRU/TTL SessionStore
│   │   ├── scorer.py        # loads joblib model, risk tiers, reason codes
│   │   ├── simulator.py     # Scripted Replay Bot / LLM+TTS Bot / Human simulators
│   │   ├── config.py        # env-driven settings
│   │   └── adapters/stt.py  # Browser | Deepgram | Gemini STT adapter interface
│   ├── ml/train.py          # synthetic dataset + LR vs RF training + metrics
│   ├── models/              # liveness_model.joblib (built), metrics.json
│   ├── tests/               # pytest: scoring, features, simulations, WS protocol
│   └── requirements.txt
├── frontend/                # React + TS + Vite dashboard
│   └── src/{App.tsx, components/*, lib/{socket,audio,speech,micRunner,meter,types}.ts}
├── scripts/generate_explainer_pdf.py   # builds the private explainer PDF (git-ignored output)
├── build.sh                 # build | start | all
└── render.yaml              # Render Blueprint (free web service)
```

---

## 3. End-to-end data flow

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant S as FastAPI /ws/verify/{id}
  B->>S: hello {mode: "human"}
  loop 5x clock sync
    B->>S: sync {t_client}
    S-->>B: sync_ack {t_client, t_server}
  end
  B->>S: sync_report [[t_send, t_server, t_recv] ...]
  B->>S: start
  loop 3 turns
    S-->>B: challenge {turn, category, prompt}   (answer stays on server)
    Note over B: TTS speaks prompt
    B->>S: prompt_end {t_client}
    Note over B: VAD armed, STT listening
    B->>S: energy {frames [[t, rms] ...]} (every 200 ms)
    B->>S: speech_start {t_client}
    B->>S: speech_end {t_client}
    B->>S: turn_complete {transcript, confidence}
    S-->>B: turn_result {ttfs_ms, speech_duration_ms, correctness_score ...}
  end
  S-->>B: verdict {liveness_score, risk_tier, reason_codes, features}
```

Simulation modes (`sim_human`, `sim_replay`, `sim_llm`) skip the browser audio and run a **server-side simulator** that feeds the same `VerificationSession` pipeline and streams synthetic energy and transcripts, so the dashboard animates the same way. The demo needs no microphone.

### Timestamp model

Every timing event is stamped **on the device where it happens** (`performance.timeOrigin + performance.now()`, sub-millisecond). The stamp travels with the event, so network jitter never affects the latency features. The server converts each stamp to its own clock with the min-RTT clock offset and flags any event that claims to have happened in the future (more than max(250 ms, 2×RTT) ahead) or arrives more than 6 s late.

| Timestamp | Captured when |
|---|---|
| `t_prompt_end` | `SpeechSynthesisUtterance.onend` fires (TTS finished) |
| `t_speech_start` | first frame of a ≥75 ms run above the adaptive RMS threshold |
| `t_speech_end` | last voiced frame before 900 ms of silence |

### Latency budget (per turn)

| Stage | Budget | Notes |
|---|---|---|
| WebSocket challenge delivery | 20–80 ms | one JSON frame; does not affect features |
| TTS prompt playback | 2–4 s | not measured (ends at `t_prompt_end`) |
| VAD frame resolution | 25 ms (+75 ms onset confirm, back-dated) | onset timestamp is back-dated to the first voiced frame |
| **Human time-to-first-speech** | **350–900 ms** | what we measure |
| End-of-speech hangover | 900 ms | waits for the caller to finish |
| STT finalisation | 150–1200 ms | browser recogniser |
| Server feature + model inference | **< 5 ms** | 150-tree forest, 10 features |
| **Total per turn** | ~5–7 s | **~15–20 s for a full 3-turn verification** |

---

## 4. ML feature engineering and scoring

### Per-turn features (`features.py`)

| Feature | Definition |
|---|---|
| `ttfs_ms` | `t_speech_start − t_prompt_end` |
| `speech_duration_ms` | `t_speech_end − t_speech_start` |
| `correctness_score` | 0–1 from rules and fuzzy matching (below) |
| `speech_rate_wps` | words ÷ duration |

### Correctness scoring (`challenges.py`, `rapidfuzz`)

| Category | Example | Rule |
|---|---|---|
| Math | "What is 14 minus 6?" | Parse digits and number words; **1.0** if the *last* number spoken is the answer ("14 minus 6 is 8"), 0.7 if the answer appears earlier, 0.2 if off by one, else 0 |
| Repeat | "Say the words: blue, hammer, seven" | Per target word, best `fuzz.ratio` against transcript tokens (digits are normalised to words), counted if ≥ 60; averaged |
| Category | "Name a fruit that starts with M" | Fuzzy lexicon match (≥ 85): **1.0** if valid and starts with the right letter; 0.25 if valid but wrong letter; 0.4 if unknown word with the right letter |

### Session features (model input, `FEATURE_NAMES`)

`mean_ttfs_ms`, `min_ttfs_ms`, `max_ttfs_ms`, **`latency_variance`** (variance of `ttfs_ms` across the 3 turns), `ttfs_cv`, `mean_correctness`, `min_correctness`, `mean_speech_duration_ms`, `duration_cv`, `speech_rate_std`

### Training data (`ml/train.py`)

Each synthetic session runs through the **same** `features.py` code used in production, so training and serving cannot drift apart.

| Class | Latency | Correctness | Hard cases included |
|---|---|---|---|
| `human` | 380–820 ms base, +60–260 ms on math, ±90 ms per turn | 85% high, 10% partial, 5% miss | 10% slow humans (0.8–1.15 s); 8% "struggling" (accent, noisy line); duration = words ÷ personal speaking rate (1.8–3.4 wps) with 4–35% wobble, so steady talkers exist too |
| `replay_bot` | 40–320 ms, ±15 ms | ~0, with occasional lucky hits | 30% add human-looking 300–800 ms delays |
| `llm_bot` | 1.2–2.5 s, ±120 ms | 90–100% | 15% filler-streaming agents (0.55–1.0 s); 10% fast pipelines |

Global noise: ±60 ms VAD/network jitter per turn and 1.5% label noise.

### Results (held-out 25%, 7,500 sessions in total)

| Model | ROC-AUC (macro OvR) | Human-vs-bot AUC |
|---|---|---|
| Logistic Regression (scaled) | 0.989 | 0.988 |
| **Random Forest** (150 trees, depth 10), selected | **0.992** | **0.992** |

| Class | Precision | Recall |
|---|---|---|
| human | 0.960 | 0.965 |
| replay_bot | 0.990 | 0.992 |
| llm_bot | 0.963 | 0.957 |

At the default thresholds, from model scores alone (before the policy guards below), **94.5% of humans PASS** (2.9% BLOCK) and **96.7% of bots are BLOCKED** (1.1% PASS). Over 200 end-to-end runs of each simulator, with the guards applied: simulated humans get 87.5% PASS, 12.5% REVIEW and **0% BLOCK**; replay and LLM bots get **100% BLOCK**. Run `python -m ml.train` to reproduce; full numbers are written to `backend/models/metrics.json`.

### Verdict and thresholds (`scorer.py`)

`liveness_score = P(human)` from the classifier.

| Tier | Rule | Suggested action |
|---|---|---|
| **PASS** | `liveness_score ≥ 0.70` | proceed |
| **REVIEW** | `0.35 ≤ score < 0.70` | step-up auth / human agent |
| **BLOCK** | `score < 0.35` | terminate or deflect |

Deterministic guards on top of the model:
- **≥ 2 silent turns → BLOCK**.
- Any timestamp anomaly, or one silent turn, **caps the tier at REVIEW**.
- **BLOCK needs hard evidence.** If the model says BLOCK but none of R01, R02, R03, R04, R07 or R08 fired (the latency is human-like and the answers are correct), the call is downgraded to **REVIEW** with `G01_SOFT_EVIDENCE_ONLY`. A steady-cadence human and a filler-streaming LLM agent can look identical on these features, and that ambiguity belongs with a human reviewer.

### Reason codes (explainability)

| Code | Fires when |
|---|---|
| `R01_SUPERHUMAN_LATENCY` | mean TTFS < 300 ms |
| `R02_PIPELINE_DELAY` | mean TTFS > 1100 ms **and** correct, matching an ASR→LLM→TTS pipeline |
| `R03_ROBOTIC_TIMING` | TTFS std < 45 ms across turns |
| `R04_FAILED_CHALLENGES` | mean correctness < 50% |
| `R05_UNIFORM_CADENCE` | speaking-rate std < 0.08 wps while correct (TTS) |
| `R06_BARGE_IN` | speech began before the prompt ended |
| `R07_NO_SPEECH` | a turn had no detected speech |
| `R08_TIMESTAMP_ANOMALY` | client timestamps were impossible (future or stale) |
| `G01_SOFT_EVIDENCE_ONLY` | the model leaned BLOCK on soft cadence features only, so the call was routed to REVIEW |
| `P01`–`P03` | positive evidence: human latency band, correct answers, natural variance |

---

## 5. Dashboard design

The console uses an editorial palette after Sanzo Wada's *A Dictionary of Color Combinations*: a warm paper canvas, white cards with hairline borders, no gradients and no glow.

| Role | Colour | Hex |
|---|---|---|
| Canvas / cards / borders | Paper / White / Hairline | `#F7F5F0` / `#FFFFFF` / `#E5E0D5` |
| Primary ink and buttons | Dark Tyrian Blue | `#0D2B52` |
| Waveform and telemetry | Dark Medici Blue | `#417777` |
| PASS | Andover Green | `#5C8A73` |
| REVIEW | Isabella Color | `#C3A55C` |
| BLOCK | Etruscan Red | `#C55347` |

Type: **IBM Plex Serif** for the lowercase `voice liveness` wordmark, the question and the verdict word, **IBM Plex Sans** for UI text, and **IBM Plex Mono** for every latency, score, ID and transcript. Status colours always appear with a text label and an icon, never as colour alone. The copy is plain and sentence-case: "Try it with your voice", "Replay bot", "AI voice bot", "What we heard", "Answers", "Signals".

Layout: a 60/40 two-column desktop grid.
- **Left:** the active challenge, then the per-turn VAD timeline. t = 0 is the end of the prompt; the timeline shows the VAD trigger, speech end and caller-response bracket, plus the live transcript with its fuzzy-match score.
- **Right:** the verdict stamp, the 3-turn challenge ledger and the ML feature breakdown.
- **Below a rule:** an "Under the hood" row with the latency chart, the WebSocket event stream and model metrics.

---

## 6. Local development

Prerequisites: Python 3.11+, Node 18+.

```bash
cd backend
```

```bash
python -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt
```

```bash
python -m ml.train
```

```bash
uvicorn app.main:app --reload --port 8000
```

In a second terminal:

```bash
cd frontend && npm install && npm run dev
```

Open http://localhost:5173. Vite proxies `/api` and `/ws` to `:8000`. Use **Chrome or Edge** for the mic mode (Web Speech API). The three simulation buttons work in any browser.

Production-style single process (builds the React app into `backend/static/` and serves everything from `:8000`):

```bash
./build.sh
```

Tests (14: scoring rules, features, clock sync, all 3 simulated attackers over 20 runs each, the hard-evidence BLOCK guard, the full WebSocket protocol with a skewed client clock, tamper detection):

```bash
cd backend && python -m pytest -q
```

### Configuration (env vars)

| Var | Default | Purpose |
|---|---|---|
| `PORT` | 8000 | HTTP port (Render sets it) |
| `STT_PROVIDER` | `browser` | `browser` \| `deepgram` \| `gemini` |
| `SIM_TIME_SCALE` | 1.0 | simulator speed (0 = instant, used by tests) |
| `N_TURNS` | 3 | challenges per session |
| `LISTEN_TIMEOUT_MS` | 8000 | client listen window per turn |
| `MAX_SESSIONS` / `SESSION_TTL_S` | 500 / 1800 | bounded in-memory session store |
| `CORS_ORIGINS` | `http://localhost:5173` | only needed for the dev server |

### REST API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness, model loaded, **peak RSS MB** |
| GET | `/api/model` | model name, thresholds, metrics, importances |
| POST | `/api/sessions` | create a session → `ws_path` |
| GET | `/api/sessions/{id}` | session status and verdict (B2B lookup) |
| POST | `/api/score` | score a precomputed feature dict (back-testing) |
| WS | `/ws/verify/{id}` | the verification pipeline |

---

## 7. One-click Render deployment

1. Push this repo to GitHub (done).
2. Render Dashboard → **New → Blueprint** → select this repo → **Apply**. `render.yaml` creates one **free** Python web service:
   - Build: `./build.sh build` (npm build → copy `dist/` to `backend/static/` → pip install → train and verify the model)
   - Start: `./build.sh start` (Uvicorn, **1 worker**, `$PORT`, WebSocket pings every 20 s)
   - Health check: `/api/health`
3. Open `https://<service>.onrender.com`. On HTTPS, the mic mode gets microphone permission automatically.

**Memory:** measured peak RSS is **~180 MB** after model load and several sessions (`/api/health → peak_rss_mb`), well under 512 MB. The model file is about 0.8 MB, and sessions are capped and evicted (LRU + TTL). Energy frames are capped per turn and freed once each turn is scored.

**Free-tier notes:** the service sleeps after 15 minutes idle, and the first request after that takes about 30–60 s (cold start), so open the page a minute before a demo. If the build image has no `npm`, `build.sh` downloads a portable Node into the build directory.

---

## Limitations & honest caveats

- **Synthetic training data.** Class distributions come from published human reaction-time ranges and typical ASR→LLM→TTS latencies, not labelled production calls. Expect real-world accuracy to be lower than the metrics above until the model is retrained on real data. v1.0 overweighted speaking-cadence steadiness (`speech_rate_std`) and blocked some steady human talkers. v1.1 fixed the human generator and added the hard-evidence guard; correctness and latency now lead the feature importances.
- **Client-side sensing.** The browser reports its own timestamps. Clock sync and anomaly checks catch crude tampering, but a determined attacker who controls the client can forge them. For a phone/IVR deployment, run VAD and STT server-side on the media stream (the adapter interface is ready for this).
- **Browser STT** only exists in Chrome and Edge. Elsewhere, mic mode still measures timing but has no transcript (correctness = 0, so the caller lands in REVIEW or BLOCK).
- **Accessibility and fairness.** Slow or non-native speakers, and people with speech impairments, can be pushed toward REVIEW. That is why REVIEW routes to a human and never auto-blocks.

---

## Changelog / evolution log

| Version | Date | Change |
|---|---|---|
| 1.0.0 | 2026-12-09 | Initial MVP: 3-category challenge engine with server-held answers; WebSocket pipeline with NTP-style clock sync and tamper flags; browser TTS/STT/VAD; synthetic 3-class dataset with adversarial variants (jittered replay, filler-streaming LLM, struggling humans); LR vs RF (RF selected, AUC 0.992); reason codes and policy guards; attack simulator; React dashboard; single-service Render deployment; pytest suite. |
| 1.1.0 | 2026-12-09 | Editorial redesign (Wada palette, IBM Plex, 60/40 layout, per-turn VAD timeline with speech markers, challenge ledger, feature breakdown, verdict stamp). Found during visual QA: steady-speaking simulated humans could be BLOCKED on cadence alone. Fixed the synthetic human generator (rate-based durations) and added the hard-evidence BLOCK guard (`G01_SOFT_EVIDENCE_ONLY`); simulated humans are never blocked now (0/200). |
| 1.2.0 | 2026-12-09 | Pared-back UI: lowercase `voice liveness` wordmark, no subtitle, sentence-case labels, plain-English buttons and reason messages, quieter verdict and answers table. |
| _next_ | — | Collect labelled real calls and recalibrate thresholds; server-side STT/VAD via Deepgram adapter for telephony (Twilio Media Streams); per-tenant threshold config; persistent session store (Redis/Postgres); barge-in prompts and harder challenge types; SHAP-style per-call attributions. |
