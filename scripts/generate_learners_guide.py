"""Generate the PRIVATE learner's guide PDF.

    python scripts/generate_learners_guide.py

Output: private_docs/voice_liveness_learners_guide.pdf  (git-ignored; never commit the PDF)
Reuses the layout helpers from generate_explainer_pdf.py. Requires: pip install fpdf2
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_explainer_pdf import BLUE, INK, MUTED, Doc, latin  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "private_docs" / "voice_liveness_learners_guide.pdf"
METRICS = ROOT / "backend" / "models" / "metrics.json"


class Guide(Doc):
    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 6, "voice liveness - learner's guide  |  private, do not commit", align="L")
        self.ln(8)

    def qa(self, q: str, a: str) -> None:
        self.set_font("Helvetica", "B", 10.5)
        self.set_text_color(*BLUE)
        self.set_x(self.l_margin)
        self.multi_cell(0, 5.6, latin("Q: " + q), new_x="LMARGIN", new_y="NEXT")
        self.set_font("Helvetica", "", 10.5)
        self.set_text_color(*INK)
        self.multi_cell(0, 5.6, latin("A: " + a), new_x="LMARGIN", new_y="NEXT")
        self.ln(2.5)

    def decision(self, title: str, chose: str, alts: str, why: str, cost: str) -> None:
        self.h2(title)
        self.table([("Chose", chose), ("Alternatives", alts), ("Why", why), ("Price paid", cost)], w0=30)


def build() -> Path:
    m = json.loads(METRICS.read_text()) if METRICS.exists() else None
    auc = f"{m['metrics']['roc_auc_human_vs_bot']:.3f}" if m else "~0.99"
    tr = m["metrics"]["tier_rates"] if m else {"human_pass_rate": 0.95, "bot_block_rate": 0.97}
    hp, bb = f"{tr['human_pass_rate'] * 100:.1f}%", f"{tr['bot_block_rate'] * 100:.1f}%"

    pdf = Guide(format="A4")
    pdf.set_margins(18, 16, 18)
    pdf.set_auto_page_break(True, 16)
    pdf.add_page()

    # ------------------------------------------------------------- cover
    pdf.ln(30)
    pdf.set_font("Helvetica", "B", 26)
    pdf.set_text_color(*BLUE)
    pdf.multi_cell(0, 12, "voice liveness\nLearner's guide")
    pdf.ln(4)
    pdf.set_font("Helvetica", "", 13)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 7, latin("What the app does, the ideas underneath it, every major design choice "
                               "and its trade-offs, and how to defend them in an interview."))
    pdf.ln(8)
    pdf.callout("What the app does, in one breath",
                "It plays a caller three short, unpredictable questions (a quick sum, three words to repeat, "
                "a word from a category starting with a letter). For each answer it measures how long the "
                "caller took to start talking and whether they were right. People land in a 'just right' "
                "window; recordings answer too fast and wrong; AI voice bots answer right but too slowly and "
                "too evenly. A small model turns those measurements into Pass, Review or Block.")
    pdf.p("How to read this guide: Part 1 is the plain story. Part 2 teaches the concepts you need. "
          "Part 3 walks through every design decision as 'chose / alternatives / why / price paid'. "
          "Part 4 is honest limits. Part 5 is interview practice. Part 6 is exercises that make the "
          "knowledge stick.")

    # ------------------------------------------------------------- part 1
    pdf.add_page()
    pdf.h1("Part 1 - The story")
    pdf.h2("The problem")
    pdf.p("Phone fraud used to need a human con artist. Now a cloned voice can be made from a few seconds of "
          "audio, and a script or an AI can run the call. Banks and support desks verify callers with "
          "knowledge questions ('date of birth?'), which a fraudster with leaked data can answer. So the "
          "question becomes: is there a live person on this line right now, thinking in real time?")
    pdf.h2("Two ways to answer that")
    pdf.bullets([
        "Passive detection: listen to the audio and ask 'does this sound synthetic?'. Needs big audio "
        "datasets and heavy models, and has to be retrained every time voice generators improve.",
        "Active detection (this app): make the caller DO something they could not have prepared for, and "
        "watch how they do it. Like a CAPTCHA, but spoken. This app takes this route.",
    ])
    pdf.h2("The three callers it is built to tell apart")
    pdf.table([
        ("Live person", "Hears the question, thinks briefly, answers. Starts ~0.35-0.9 s after the question "
                        "ends. Mostly right. Timing wobbles from answer to answer."),
        ("Replay bot", "Plays a pre-recorded clip ('Yes, this is the account holder...') the moment it "
                       "hears silence. Starts ~0.1-0.18 s after. Never answers the actual question."),
        ("AI voice bot", "Speech-to-text -> language model -> text-to-speech. Answers correctly, but each "
                         "stage adds delay: starts ~1.3-2.1 s after, and the delay is suspiciously steady."),
    ], w0=32)
    pdf.latency_ruler()
    pdf.h2("One verification, step by step")
    pdf.bullets([
        "1. Browser opens a WebSocket to the server and syncs clocks (more in Part 2).",
        "2. Server picks a random question and sends it. The browser speaks it aloud (text-to-speech).",
        "3. The moment the question finishes, the browser starts listening: a voice-activity detector (VAD) "
        "watches mic loudness, and the browser's speech recogniser writes down the words.",
        "4. The browser sends timestamped events: question ended, speech started, speech ended, transcript.",
        "5. The server turns them into features: reaction time, how long they spoke, how correct they were.",
        "6. After three questions, the server combines the features across turns and asks the model.",
        "7. Rules on top of the model decide Pass / Review / Block and write the plain-English reasons.",
    ])
    pdf.h2("Where each piece lives")
    pdf.table([
        ("challenges.py", "Generates random questions and scores answers (fuzzy matching)."),
        ("features.py", "Per-turn and per-session features; clock-sync maths."),
        ("session.py", "One caller's state: turns, timestamps, anomaly flags."),
        ("ws.py", "The WebSocket conversation with the browser."),
        ("scorer.py", "Loads the model, applies thresholds and safety rules, writes reasons."),
        ("ml/train.py", "Makes synthetic training data, trains and compares two models."),
        ("simulator.py", "Server-side fake callers (person, replay bot, AI bot) for the demo buttons."),
        ("frontend/lib", "Mic + VAD (audio.ts, vadCore.ts), speech (speech.ts), per-turn driver (micRunner.ts)."),
    ], w0=34)

    # ------------------------------------------------------------- part 2
    pdf.add_page()
    pdf.h1("Part 2 - Concepts you need")

    pdf.h2("2.1 Liveness and challenge-response")
    pdf.p("'Liveness' means proving a real, present human is on the other end, not who they are. "
          "Challenge-response means the verifier sends something unpredictable and checks the reply. The "
          "security comes from unpredictability: if the attacker can't know the question in advance, they "
          "can't prepare the answer, so they have to compute it live - and computing costs time.")
    pdf.callout("Key insight",
                "We are not detecting a fake voice. We are detecting the cost of faking understanding. That "
                "cost is a delay, and delays are cheap to measure.")

    pdf.h2("2.2 Latency, and why a pipeline is slow")
    pdf.p("Latency = waiting time. The core feature is time-to-first-speech (TTFS): milliseconds from the end "
          "of the question to the first sound of the answer. An AI voice bot is a pipeline of stages, and "
          "their delays add up:")
    pdf.table([
        ("Speech-to-text", "~200-500 ms to decide the question has ended and transcribe it"),
        ("Language model", "~300-900 ms to produce the first words of an answer"),
        ("Text-to-speech", "~150-400 ms before the first audio plays"),
        ("Network hops", "~50-200 ms across the three services"),
        ("Total", "~0.9-2+ s, versus ~0.35-0.9 s for a person"),
    ], w0=34)
    pdf.p("People are fast because they start planning their answer before the question has finished. "
          "Pipelines mostly can't: each stage waits for the previous one.")

    pdf.h2("2.3 Variability as a signal")
    pdf.p("People are inconsistent: quick on an easy sum, slower on a category word. Pipelines are "
          "consistent: roughly the same delay every time. So beyond the average reaction time we measure the "
          "spread. Coefficient of variation (CV) = standard deviation / mean: a unit-free 'how wobbly'. "
          "Low CV on reaction time and speaking rate is a bot hint.")

    pdf.h2("2.4 Voice activity detection (VAD)")
    pdf.p("To time an answer you need to know when speech started. The app uses an energy VAD: every 25 ms "
          "it measures the mic's loudness (RMS, root-mean-square of the samples). Speech is loud compared "
          "with the room, so:")
    pdf.bullets([
        "Noise floor: a slowly updated average of quiet loudness, so a noisy room raises the bar.",
        "Threshold = noise floor x 3.5 (clamped to a sane range).",
        "Onset: 3 loud frames in a row (~75 ms) so a click or a cough doesn't count.",
        "Hangover: speech only 'ends' after 900 ms of quiet, so pauses between words don't split an answer.",
        "Echo guard: while the question plays, the VAD records how loudly it leaks into the mic. After the "
        "question ends, the bar starts at half that level and decays, and listening only begins once the "
        "line goes quiet. This is the fix for your own 'too fast' false alarms.",
    ])
    pdf.p("Trade-off: energy VAD is tiny and instant but can't tell speech from a loud TV. ML VADs (e.g. "
          "Silero) are better but add a model download and CPU in the browser.")

    pdf.h2("2.5 Clock synchronisation")
    pdf.p("Timestamps are taken in the browser (most accurate) but scored on the server. The two clocks "
          "disagree. The app does what NTP does: the browser sends 'ping at t1', the server replies with "
          "its time, the browser notes arrival t2. Round trip = t2 - t1; offset ~= server_time - (t1 + t2)/2. "
          "Five pings, keep the one with the smallest round trip (least noise). Now every browser timestamp "
          "can be converted to server time.")
    pdf.p("Why not just timestamp on the server? Because network jitter (random delays of 20-200 ms) would "
          "be added to every reaction time, and 200 ms is the size of the signal you are trying to measure.")
    pdf.p("Security side: the browser could lie about timestamps, so the server checks them: no events "
          "from the future, no answers arriving impossibly late, no 'question ended' before it was sent. "
          "Violations become anomaly flags.")

    pdf.h2("2.6 Fuzzy matching")
    pdf.p("Speech recognisers mishear ('pencil' -> 'pensil', 'eight' -> 'ate'). Exact string matching "
          "would fail honest people. rapidfuzz gives a 0-100 similarity score (based on edit distance: "
          "how many letter changes to turn one word into another). The app accepts a repeated word at >= 60 "
          "and a category word at >= 85, and maps number words and homophones to digits.")

    pdf.h2("2.7 Features, models and the random forest")
    pdf.p("A feature is one number describing the session. The model sees ten: mean / min / max reaction "
          "time, reaction-time variance and CV, mean and min correctness, mean speaking duration, duration "
          "CV, and speaking-rate spread.")
    pdf.p("A decision tree asks yes/no questions ('min reaction < 280 ms?') until it reaches an answer. One "
          "tree overfits (memorises quirks). A random forest trains 150 trees, each on a random sample of the "
          "data and features, and lets them vote. The vote share is a probability. It handles non-linear "
          "rules ('too fast OR too slow is bad') that a straight-line model can't.")
    pdf.p("Logistic regression was trained as the baseline: one weighted sum through an S-curve. It's "
          "simpler and more explainable, but 'too fast and too slow are both bad' is a U-shape, which a "
          "single weighted sum can't draw without hand-made features.")

    pdf.h2("2.8 Evaluating a classifier")
    pdf.table([
        ("Precision", "Of the callers we flagged as bots, how many really were bots."),
        ("Recall", "Of all real bots, how many we caught."),
        ("ROC-AUC", "Pick a random bot and a random person: the chance the model scores the bot as more "
                    "bot-like. 0.5 = coin flip, 1.0 = perfect. Threshold-free."),
        ("False positive", "A real person blocked. In fraud, the expensive, reputation-damaging error."),
        ("False negative", "A bot let through. Also expensive - the whole point of the system."),
    ], w0=34)
    pdf.p(f"Current numbers (synthetic data): human-vs-bot ROC-AUC {auc}; {hp} of simulated people pass; "
          f"{bb} of simulated bots are blocked. Remember: these measure how well the model learned the "
          f"data generator's assumptions, not real-world accuracy.")

    pdf.h2("2.9 Thresholds and the three-way verdict")
    pdf.p("The model outputs a liveness score from 0 to 1. Two cut-offs make three outcomes: >= 0.70 Pass, "
          "< 0.35 Block, in between Review (send to a human agent). A grey zone is how real fraud teams "
          "work: automate the obvious cases, and spend human time only on the unclear ones.")

    pdf.h2("2.10 Synthetic data")
    pdf.p("Synthetic data = examples you generate from assumptions instead of collecting. Used here because "
          "no public dataset of 'reaction times of people vs bots answering spoken challenges' exists. "
          "Making it realistic: people get a personal speaking speed and wobble; 10% are slow, 8% struggle; "
          "replay bots get jitter; 15% of AI bots add filler ('um') to sound human; 10% are unusually fast; "
          "random noise on every timing; 1.5% of labels flipped on purpose so the model can't be perfect.")

    pdf.h2("2.11 WebSockets")
    pdf.p("Normal HTTP is request -> response, then hang up. A WebSocket is a phone line that stays open "
          "both ways. Needed because the server must push questions and the browser must stream many small "
          "events per second with no per-request overhead.")

    # ------------------------------------------------------------- part 3
    pdf.add_page()
    pdf.h1("Part 3 - Design decisions and trade-offs")
    pdf.p("Every choice gives something up. Interviewers care far more that you know what you gave up than "
          "that you picked the 'best' option.")

    pdf.decision("D1. Active challenges instead of passive deepfake detection",
                 "Ask unpredictable questions; score timing and correctness.",
                 "Audio deepfake classifier (e.g. wav2vec-based); speaker verification; knowledge questions.",
                 "Attacks the bot's structural cost (pipeline delay) instead of today's audio artefacts. "
                 "No audio dataset or GPU. Generator-agnostic. Cheap and explainable.",
                 "Friction for every caller. Defeated by a human-in-the-loop attacker or future sub-second "
                 "voice AI. Best used as one signal among several.")

    pdf.decision("D2. Three different question types",
                 "Mental math, repeat three words, name a category word starting with a letter.",
                 "One question type; open-ended questions; more questions.",
                 "Each stresses a different stage: repeat = hearing + speaking, math = understanding, "
                 "category = open-ended recall (slowest for a language model). Three keeps calls short.",
                 "Three samples is little statistical evidence; one bad turn (echo, mishearing) swings the "
                 "result. Math must stay trivial or you test arithmetic, not liveness (your 18 + 12 lesson).")

    pdf.decision("D3. Timing measured in the browser, scored on the server",
                 "Browser timestamps + NTP-style clock sync + server-side sanity checks.",
                 "Timestamp on server arrival; stream raw audio to the server.",
                 "Removes network jitter from a ~200 ms-sized signal. Raw audio streaming would cost "
                 "bandwidth and server CPU.",
                 "The client is untrusted: a sophisticated attacker can forge timestamps. Mitigated by "
                 "anomaly checks and streamed energy that the server can recheck, not eliminated.")

    pdf.decision("D4. All speech processing in the browser",
                 "Browser speech recognition + browser text-to-speech + energy VAD.",
                 "Whisper / Vosk on the server; cloud speech APIs (Deepgram) by default.",
                 "Render's free tier has 512 MB RAM: Whisper alone wouldn't fit. Zero API cost. "
                 "Lowest latency. A swappable STT adapter keeps Deepgram/Gemini one setting away.",
                 "Browser recognition only works well in Chrome/Edge, drops words (the 'jacket' bug), and "
                 "varies by device. Echo from speakers distorts timing.")

    pdf.decision("D5. Energy VAD instead of an ML VAD",
                 "RMS loudness with adaptive floor, onset frames, hangover, echo guard.",
                 "Silero VAD (small neural net) in the browser via WebAssembly.",
                 "Microseconds per frame, no download, fully understandable, easy to unit-test (vadCore.ts).",
                 "Fooled by loud non-speech; needed the echo guard as a patch. A neural VAD is the natural "
                 "upgrade.")

    pdf.decision("D6. Random forest over logistic regression",
                 "150-tree random forest, picked by human-vs-bot ROC-AUC.",
                 "Logistic regression; gradient boosting (XGBoost); a neural net.",
                 "Captures the U-shape (too fast AND too slow), robust on small data, gives feature "
                 "importances. Both models are trained and compared every time; the better one is saved.",
                 "Less transparent than a linear model; probabilities can be poorly calibrated. Boosting "
                 "might edge it but adds a dependency for no visible gain at this scale.")

    pdf.decision("D7. Synthetic training data",
                 "Generated sessions based on published reaction-time ranges and modelled bot delays.",
                 "Collect real recordings first; hand-written rules only.",
                 "No dataset exists, and a demo needed to work end to end. Generator includes messy cases "
                 "and label noise so the model can't just learn three clean clusters.",
                 "The model can only be as right as the assumptions. Metrics are optimistic. Real sessions "
                 "are needed before trusting any threshold.")

    pdf.decision("D8. Rules on top of the model",
                 "Block only with hard evidence (superhuman speed, no speech, failed challenges, "
                 "timestamp tampering). Soft evidence caps at Review.",
                 "Let the model's score decide alone.",
                 "Blocking a real customer is the worst outcome. Rules make the system explainable "
                 "('blocked because...') and stop a quirky model score from rejecting an honest caller.",
                 "Hand-written rules can be gamed if known, and need maintenance as attacks change.")

    pdf.decision("D9. Pass / Review / Block instead of yes / no",
                 "Two thresholds (0.70 and 0.35) giving three outcomes.",
                 "Single threshold.",
                 "Matches real fraud operations: automate clear cases, route unclear ones to agents.",
                 "Someone has to staff the Review queue; thresholds trade agent workload against risk.")

    pdf.decision("D10. One small web service on a free tier",
                 "FastAPI serves the API, the WebSocket and the built React app; one Render instance.",
                 "Separate frontend hosting + backend; serverless functions.",
                 "One URL, one deploy, no CORS setup; WebSockets don't suit most serverless platforms.",
                 "Free instances sleep after inactivity (slow first load) and won't scale. Session state "
                 "lives in memory, so it disappears on restart and can't spread across servers (use Redis "
                 "for that).")

    pdf.decision("D11. Server-side simulator for the demo bots",
                 "Fake callers run through the same session pipeline as a real mic.",
                 "Pre-recorded demo videos; bots running in the browser.",
                 "The demo exercises the real scoring code, and the same simulator powers the automated "
                 "tests (bots must be blocked >= 19 of 20 runs).",
                 "Simulated bots behave as I modelled them, so the demo can't surprise me. Real bot audio "
                 "through a real mic would be a stronger test.")

    # ------------------------------------------------------------- part 4
    pdf.add_page()
    pdf.h1("Part 4 - Honest limits (say these before someone else does)")
    pdf.bullets([
        "Synthetic training data: the headline metrics measure self-consistency, not reality.",
        "Fast voice AI is closing the latency gap; sub-second speech-to-speech models already exist.",
        "Human-in-the-loop fraud (a person answers, a cloned voice speaks) passes timing checks.",
        "Three questions is little evidence; measurement noise (echo, Bluetooth lag, mishearing) is real.",
        "Accessibility and fairness: slow speakers, stutterers, non-native speakers and older callers risk "
        "being pushed to Review more often. The Review tier exists partly for them, but it needs testing.",
        "Browser-only speech recognition limits it to Chrome/Edge and to web, not real phone lines.",
        "Client-side timestamps can be forged by a determined attacker.",
    ])
    pdf.h2("What you'd do next (shows you think like an engineer)")
    pdf.bullets([
        "Collect consented real sessions and recalibrate thresholds on them; report real false-positive rates.",
        "Add passive signals: deepfake audio score, phone-network checks (spoofed or VoIP numbers), "
        "device and account history. Only trigger the challenge when something already looks risky.",
        "Neural VAD and server-side or streaming STT for consistent timing across devices.",
        "Run it on real phone audio (Twilio media streams) rather than the browser.",
        "Move sessions to Redis so the service can scale beyond one instance.",
    ])

    # ------------------------------------------------------------- part 5
    pdf.h1("Part 5 - Interview practice")
    pdf.qa("Explain the project in 30 seconds.",
           "Voice bots are getting good at sounding human, so instead of asking 'does this sound fake' I ask "
           "'can it think live?'. The system asks three random spoken questions, times the response and "
           "checks correctness. People answer within a natural window; replay bots are too fast and wrong; "
           "AI pipelines are right but slow and steady. A random forest with safety rules gives Pass, Review "
           "or Block. It's deployed and has bot simulators for demos.")
    pdf.qa("Why not just use a deepfake detector?",
           "They chase today's artefacts and need retraining per generator. Pipeline delay is structural. "
           "In production I'd combine both: they fail in different ways.")
    pdf.qa("Your accuracy is 99%. Is that real?",
           "No, it's on synthetic data I generated, so it shows the pipeline learns my assumptions. Real "
           "validation needs real sessions; that's the next step.")
    pdf.qa("What happens when voice AI answers in 400 ms?",
           "Timing alone loses that race. Correctness on open-ended recall, cadence consistency and passive "
           "signals carry more weight, and the challenge becomes a risk-triggered step rather than the gate.")
    pdf.qa("How did you handle timing accuracy?",
           "Timestamps are taken in the browser at the event, clocks are synced NTP-style using the "
           "lowest-latency ping, and the server rejects impossible timestamps. Testing myself, I found speaker "
           "echo was triggering the VAD early, so I added an echo guard that measures the question's leak into "
           "the mic and ignores its tail.")
    pdf.qa("Why a random forest?",
           "Small tabular data, a U-shaped relationship with latency, and I wanted feature importances. I "
           "benchmarked it against logistic regression on ROC-AUC and kept the better one.")
    pdf.qa("What's the worst failure mode and how do you limit it?",
           "Blocking a real customer. Blocks require hard evidence; soft evidence caps at Review, so "
           "uncertain cases go to a person.")
    pdf.qa("What would you change with more time?",
           "Real data and calibration, passive signals fused in, a neural VAD, real phone audio, and fairness "
           "testing across speaker groups.")

    # ------------------------------------------------------------- part 6
    pdf.h1("Part 6 - Exercises")
    pdf.bullets([
        "1. Play each demo button and write down the reaction-time ranges you see. Match them to Part 1.",
        "2. Run the mic mode with speakers, then with headphones. Compare the reaction times. Explain the "
        "difference using 2.4.",
        "3. In backend/ml/train.py, shrink the gap between the human and AI-bot latency ranges and retrain. "
        "Watch ROC-AUC drop. What does that tell you about the future of this approach?",
        "4. Open backend/models/metrics.json and find the top three feature importances. Explain why each "
        "matters in one sentence.",
        "5. Change the Pass threshold from 0.70 to 0.85 in scorer.py. Which error goes up, which goes down?",
        "6. Draw the full message sequence (browser <-> server) for one turn from memory, then check ws.py.",
        "7. Explain clock sync to a friend using only the words 'ping', 'round trip' and 'halfway'.",
    ])
    pdf.callout("If you remember one thing",
                "The project doesn't detect fake voices. It measures the cost of faking understanding in "
                "real time - and it routes uncertainty to humans instead of guessing.")

    OUT.parent.mkdir(exist_ok=True)
    pdf.output(str(OUT))
    return OUT


if __name__ == "__main__":
    print(build())
