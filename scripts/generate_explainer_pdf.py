"""Generate the PRIVATE plain-English explainer PDF.

    python scripts/generate_explainer_pdf.py

Output: private_docs/voice_liveness_explainer.pdf

`private_docs/` is listed in .gitignore. The PDF is for you only and must never be
committed or pushed. This script (the source) is safe to keep in the repo.
Requires: pip install fpdf2
"""

from __future__ import annotations

import json
from pathlib import Path

from fpdf import FPDF

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "private_docs" / "voice_liveness_explainer.pdf"
METRICS = ROOT / "backend" / "models" / "metrics.json"

BLUE = (27, 100, 190)
INK = (30, 30, 30)
MUTED = (100, 100, 100)
GREEN, AMBER, RED = (10, 140, 35), (215, 150, 10), (205, 55, 55)
SOFT = (238, 243, 250)


def latin(s: str) -> str:
    """Core PDF fonts are Latin-1: swap typographic characters for safe ones."""
    table = {"—": "-", "–": "-", "→": "->", "‘": "'", "’": "'", "“": '"',
             "”": '"', "…": "...", "≈": "~", "≥": ">=", "≤": "<=", "×": "x"}
    for k, v in table.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


class Doc(FPDF):
    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 6, "Voice Liveness - Plain-English Explainer  |  PRIVATE, do not share or commit", align="L")
        self.ln(8)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 6, f"Page {self.page_no()}", align="C")

    # -- helpers --------------------------------------------------------
    def h1(self, text: str) -> None:
        if self.get_y() > 235:
            self.add_page()
        self.ln(3)
        self.set_font("Helvetica", "B", 16)
        self.set_text_color(*BLUE)
        self.multi_cell(0, 8, latin(text))
        self.set_draw_color(*BLUE)
        self.set_line_width(0.5)
        self.line(self.l_margin, self.get_y() + 1, self.l_margin + 30, self.get_y() + 1)
        self.ln(4)

    def h2(self, text: str) -> None:
        if self.get_y() > 250:
            self.add_page()
        self.ln(1)
        self.set_font("Helvetica", "B", 12)
        self.set_text_color(*INK)
        self.multi_cell(0, 6.5, latin(text))
        self.ln(1)

    def p(self, text: str) -> None:
        self.set_font("Helvetica", "", 10.5)
        self.set_text_color(*INK)
        self.multi_cell(0, 5.6, latin(text))
        self.ln(2)

    def bullets(self, items: list[str]) -> None:
        self.set_font("Helvetica", "", 10.5)
        self.set_text_color(*INK)
        for it in items:
            x = self.get_x()
            self.cell(6, 5.6, "-")
            self.multi_cell(0, 5.6, latin(it))
            self.set_x(x)
        self.ln(2)

    def callout(self, title: str, text: str) -> None:
        self.set_fill_color(*SOFT)
        self.set_draw_color(*BLUE)
        y0 = self.get_y()
        self.set_x(self.l_margin + 3)
        self.set_font("Helvetica", "B", 10.5)
        self.set_text_color(*BLUE)
        self.multi_cell(0, 6, latin(title), fill=True)
        self.set_x(self.l_margin + 3)
        self.set_font("Helvetica", "", 10.5)
        self.set_text_color(*INK)
        self.multi_cell(0, 5.6, latin(text), fill=True)
        self.set_line_width(1.2)
        self.line(self.l_margin + 1, y0, self.l_margin + 1, self.get_y())
        self.set_line_width(0.2)
        self.ln(4)

    def table(self, rows: list[tuple[str, str]], w0: float = 52) -> None:
        self.set_font("Helvetica", "", 9.5)
        for i, (a, b) in enumerate(rows):
            if self.get_y() > 262:
                self.add_page()
            self.set_fill_color(*(SOFT if i % 2 == 0 else (255, 255, 255)))
            y = self.get_y()
            self.set_xy(self.l_margin + w0, y)
            self.set_text_color(*INK)
            self.multi_cell(0, 5.2, latin(b), fill=True)
            h = self.get_y() - y
            self.set_xy(self.l_margin, y)
            self.set_font("Courier", "B", 9)
            self.set_text_color(*BLUE)
            self.multi_cell(w0, h, latin(a), fill=True)
            self.set_font("Helvetica", "", 9.5)
            self.set_xy(self.l_margin, y + h)
        self.ln(3)

    def latency_ruler(self) -> None:
        """Number line 0-2.6 s with the three zones."""
        x0, w, y = self.l_margin + 4, 170, self.get_y() + 4
        scale = w / 2600
        zones = [(0, 300, RED, "Replay bot", "too fast"), (300, 1100, GREEN, "Human", "just right"),
                 (1100, 2600, AMBER, "LLM + TTS bot", "too slow")]
        for a, b, col, label, sub in zones:
            self.set_fill_color(*col)
            self.rect(x0 + a * scale, y, (b - a) * scale, 9, "F")
            self.set_xy(x0 + a * scale, y + 10)
            self.set_font("Helvetica", "B", 9)
            self.set_text_color(*col)
            self.cell((b - a) * scale, 5, label, align="C")
            self.set_xy(x0 + a * scale, y + 15)
            self.set_font("Helvetica", "", 8.5)
            self.set_text_color(*MUTED)
            self.cell((b - a) * scale, 4, sub, align="C")
        self.set_font("Helvetica", "", 8)
        self.set_text_color(*MUTED)
        for ms in range(0, 2601, 500):
            self.set_xy(x0 + ms * scale - 8, y - 5)
            self.cell(16, 4, f"{ms / 1000:.1f}s", align="C")
        self.set_y(y + 24)


def build() -> Path:
    m = json.loads(METRICS.read_text()) if METRICS.exists() else None
    auc = f"{m['metrics']['roc_auc_human_vs_bot']:.3f}" if m else "~0.99"
    tr = m["metrics"]["tier_rates"] if m else {"human_pass_rate": 0.97, "bot_block_rate": 0.99}

    pdf = Doc(format="A4")
    pdf.set_margins(18, 16, 18)
    pdf.set_auto_page_break(True, 16)
    pdf.add_page()

    # ---------------- cover
    pdf.ln(30)
    pdf.set_font("Helvetica", "B", 26)
    pdf.set_text_color(*BLUE)
    pdf.multi_cell(0, 12, "Voice Liveness &\nCaller Fraud Detection")
    pdf.ln(4)
    pdf.set_font("Helvetica", "", 14)
    pdf.set_text_color(*INK)
    pdf.multi_cell(0, 7, "The whole system, explained in plain English.\nNo jargon left unexplained.")
    pdf.ln(10)
    pdf.callout("The one-sentence version",
                "We ask a caller three quick, unpredictable questions out loud, and we time how fast "
                "they start answering and check whether they got it right. Humans answer in a 'just right' "
                "window. Recordings answer too fast and wrong. AI voice bots answer right but too slowly.")
    pdf.ln(50)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*MUTED)
    pdf.multi_cell(0, 5, "PRIVATE DOCUMENT - lives in private_docs/ which is git-ignored. Never commit or push it.")

    # ---------------- 1
    pdf.add_page()
    pdf.h1("1. The big idea: the bouncer's pop quiz")
    pdf.p("Picture a nightclub bouncer who suspects some 'people' in the queue are cardboard cut-outs "
          "with a speaker attached (recordings) or robots with a walkie-talkie to a very smart friend far away (AI bots).")
    pdf.p("The bouncer could stare at each face for ages, trying to spot fakes from how they look. That is "
          "'passive deepfake detection', and fakes get more realistic every month.")
    pdf.p("Or the bouncer can just ask a surprise question: 'What's 14 minus 6?' That is "
          "'active challenge-response', and it is what we built.")
    pdf.bullets([
        "A cut-out with a recording blurts out its pre-recorded line instantly, and it's the wrong answer.",
        "The robot relays the question to its smart friend, waits for the answer, and says it perfectly, "
        "but there is an awkward pause first.",
        "A real person pauses for a natural beat (about half a second), then answers, and is usually right.",
    ])
    pdf.callout("Why this is clever", "We don't need to know what a fake voice sounds like. We only test "
                "something every bot struggles with: thinking AND speaking inside the human time window.")

    # ---------------- 2
    pdf.h1("2. Why latency catches bots (the Goldilocks zone)")
    pdf.p("'Latency' just means waiting time. We measure the gap between the moment our question finishes "
          "playing and the moment the caller starts speaking. We call it TTFS, time-to-first-speech.")
    pdf.latency_ruler()
    pdf.bullets([
        "Too fast (under ~0.3 s): no human can hear a question, understand it and start talking that fast. "
        "That's a machine pressing 'play'.",
        "Just right (~0.35-0.9 s, up to ~1.1 s): a real brain at work. People are a bit slower on maths than "
        "on repeating words, and the delay wobbles from question to question.",
        "Too slow (1.2-2.5 s), yet perfectly correct: the AI bot has to turn our audio into text, send it to an "
        "AI model, wait for an answer, and turn that back into speech. Each step adds delay.",
    ])
    pdf.p("We also look at how much the delay wobbles. Humans wobble naturally. A replay bot is spookily "
          "consistent (same delay every time, like a metronome). That wobble is the 'latency_variance' feature.")
    pdf.p("Finally, correctness: a recording can't know today's random question, so it fails. That is why the "
          "answer never leaves our server. The caller's browser only gets the question.")

    # ---------------- 3
    pdf.h1("3. How WebSockets work here")
    pdf.p("Normal web pages work like sending letters: the browser posts a request, waits for a reply, done. "
          "A WebSocket is more like a phone call that stays open. Both sides can talk at any moment without redialling.")
    pdf.p("We need the phone call because a verification is a fast back-and-forth conversation:")
    pdf.table([
        ("server -> browser", "'Here is challenge 1: What is 14 minus 6?'"),
        ("browser -> server", "'The prompt finished playing at exactly 10:00:01.250'"),
        ("browser -> server", "'Mic loudness samples...' (5 times a second)"),
        ("browser -> server", "'Caller started speaking at 10:00:01.810'"),
        ("browser -> server", "'Caller stopped speaking; they said: eight'"),
        ("server -> browser", "'Turn scored: 560 ms, 100% correct. Here is challenge 2...'"),
        ("server -> browser", "'Final verdict: PASS, liveness 0.98, here's why...'"),
    ], w0=40)
    pdf.callout("The timing trick", "The browser writes the time on each event the moment it happens, like "
                "postmarking a letter. A slow internet connection then doesn't matter: we compare the postmarks, "
                "not when the letters arrived.")
    pdf.h2("Clock sync, simply")
    pdf.p("The caller's computer clock might be off by seconds. So first we play 'ping-pong' 5 times: the browser "
          "says 'my clock says X', the server replies 'mine says Y', and the browser notes when the reply came "
          "back. From the fastest round trip we work out the difference between the two clocks. After that we "
          "can translate the browser's postmarks into server time. If a postmark is impossible (an event 'from the "
          "future'), we flag it as possible tampering.")

    # ---------------- 4
    pdf.h1("4. How the ML model scores a caller")
    pdf.p("After 3 questions we boil the call down to 10 numbers, for example average delay, fastest delay, "
          "slowest delay, how much the delay wobbled, average correctness, and how steady the speaking speed was.")
    pdf.p("The model is a 'Random Forest'. Think of it as a panel of 150 judges. Each judge learned a slightly "
          "different set of rules of thumb ('if the average delay is under 300 ms and correctness is low, it's a "
          "replay bot'). Each judge votes human, replay bot or AI bot. The share of 'human' votes is the "
          "liveness score, from 0.0 to 1.0.")
    pdf.p("Where did the judges learn? We had no real fraud calls, so we generated 7,500 realistic pretend "
          "calls (humans, replay bots, AI bots), including tricky ones: slow humans, humans on bad lines, replay "
          "bots that add fake human-like pauses, and AI bots that say 'um, let me see' instantly to hide their "
          "delay. The pretend calls go through the exact same feature code as real calls.")
    pdf.p(f"On calls it had never seen, it separates humans from bots with ROC-AUC {auc} (1.0 = perfect, 0.5 = "
          f"coin flip). About {tr['human_pass_rate']:.0%} of humans pass and {tr['bot_block_rate']:.0%} of bots are "
          "blocked. These are pretend calls, so real-world numbers will be lower until we retrain on real data.")
    pdf.h2("Turning the score into a decision")
    pdf.table([
        ("PASS  (>= 0.70)", "Looks like a live human. Let them through."),
        ("REVIEW (0.35-0.70)", "Unsure. Hand to a human agent or ask for extra verification. Never auto-block."),
        ("BLOCK (< 0.35)", "Very likely automated. End the call or deflect it."),
    ], w0=44)
    pdf.p("Safety rails apply on top of the model: silence on 2 or more questions means BLOCK, and a suspicious "
          "timestamp can never get a PASS (REVIEW at best). Most importantly, the model is never allowed to BLOCK "
          "someone on a hunch. A BLOCK needs a hard, explainable reason: answered impossibly fast, answered after an "
          "AI-pipeline delay, robotic identical timing, failed the questions, stayed silent, or sent tampered "
          "timestamps. If the caller was quick and correct and only 'sounded too steady', they go to REVIEW (a human "
          "checks) with the code G01_SOFT_EVIDENCE_ONLY.")
    pdf.h2("Reason codes: the 'why'")
    pdf.p("A fraud analyst won't trust a bare number, so every verdict comes with plain reasons, e.g. "
          "R01 SUPERHUMAN_LATENCY ('answered in 120 ms, faster than a human can'), R02 PIPELINE_DELAY ('correct "
          "but after 2 s, like an AI pipeline'), R04 FAILED_CHALLENGES ('didn't answer the questions'), plus "
          "positive ones such as P01 HUMAN_LATENCY.")

    # ---------------- 5
    pdf.h1("5. How every file fits together")
    pdf.p("Think of a restaurant: the dining room (frontend), the waiter (WebSocket), the kitchen (backend), "
          "the recipe book (model).")
    pdf.table([
        ("frontend/src/App.tsx", "The dining room. Runs the dashboard and decides what to do with each message."),
        ("lib/speech.ts", "The browser's mouth and ears: speaks the question (TTS), listens for words (STT)."),
        ("lib/audio.ts", "Loudness meter. Decides 'someone is talking now' (voice activity detection)."),
        ("lib/micRunner.ts", "Runs one question: speak, listen, time it, report back."),
        ("lib/socket.ts", "The open phone line to the server, plus the clock ping-pong."),
        ("components/*", "The screens: question, what we heard (timeline), verdict, answers, signals, messages."),
        ("backend/app/main.py", "Front door of the server. Also serves the website files."),
        ("backend/app/ws.py", "The waiter: handles every WebSocket message in order."),
        ("backend/app/challenges.py", "Invents random questions and grades answers (fuzzy matching forgives 'blew' for 'blue')."),
        ("backend/app/session.py", "Remembers each caller's 3 questions, timestamps and clock offset."),
        ("backend/app/features.py", "Turns timestamps into the 10 numbers the model reads."),
        ("backend/app/scorer.py", "Asks the model, applies thresholds and safety rails, writes reason codes."),
        ("backend/app/simulator.py", "Pretend callers (human, replay bot, AI bot) for mic-free demos."),
        ("backend/app/adapters/stt.py", "Plug socket for a future server-side transcriber (Deepgram/Gemini)."),
        ("backend/ml/train.py", "School for the model: makes pretend calls, trains, reports grades, saves it."),
        ("build.sh / render.yaml", "Recipe for Render: build the website, install Python, train, start."),
    ], w0=58)

    # ---------------- 6
    pdf.h1("6. Why it fits on a free 512 MB server")
    pdf.bullets([
        "The heavy audio work (speech-to-text, text-to-speech, voice detection) happens in the caller's browser, for free.",
        "The server only handles small text messages and a tiny model (under 1 MB). It uses about 180 MB of memory in total.",
        "One server process does everything: website, API and WebSocket. One free service, no database.",
        "Old sessions are forgotten automatically, so memory stays flat.",
    ])

    # ---------------- 7
    pdf.h1("7. The 2-minute live demo script")
    steps = [
        ("0:00-0:20  Set the scene",
         "'Voice fraud has gone automated: replay bots and AI voice agents. Detecting fake-sounding audio is an "
         "arms race we lose. So we don't listen for fakes. We give the caller a pop quiz and time it.'"),
        ("0:20-0:50  Be the human",
         "Click 'Try it with your voice' (use Chrome). Answer the 3 questions. Point at the timeline: the dotted "
         "line is silence, the shaded box is your answer, and the 'started +600 ms' label is your reaction time. "
         "Watch 'Answers' fill with green 'ok' marks. Verdict: a green 'Pass'."),
        ("0:50-1:15  Replay attack",
         "Click 'Replay bot'. 'It fires the same recording ~100 ms after every question.' The 'started' "
         "label sits almost on top of zero, and 'Answers' shows the same sentence three times, marked 'fail'. "
         "Red 'Block': superhuman latency, robotic timing, failed challenges."),
        ("1:15-1:40  AI voice bot",
         "Click 'AI voice bot'. 'This one is smart and answers every question correctly, but listen "
         "to the gap.' Speech starts around +1,500-2,000 ms; every answer is 100% right but marked 'check'. "
         "BLOCK: pipeline delay, uniform cadence. 'Being right isn't enough. "
         "It has to be right at human speed.'"),
        ("1:40-2:00  Close",
         "Scroll to 'Under the hood': the event log ('every timestamp streams over a WebSocket') and the model card. 'It runs on a "
         "free 512 MB server, explains every decision, and REVIEW sends edge cases to a human, never an auto-block.'"),
    ]
    for title, body in steps:
        pdf.h2(title)
        pdf.p(body)
    pdf.callout("Demo-day checklist",
                "Open the Render URL 1-2 minutes early (free tier sleeps and takes ~30-60 s to wake). Use Chrome "
                "or Edge for the mic. Allow microphone access. If the room is noisy or the mic fails, the bot and simulated-person "
                "buttons work everywhere with no mic. Tick 'Sound' so the room "
                "can hear the bots.")

    # ---------------- 8
    pdf.h1("8. Questions you'll probably get")
    qa = [
        ("Can't an AI bot just get faster?",
         "It's getting faster, which is why we score several signals together: speed, correctness, wobble and "
         "speaking steadiness. Each 3-question quiz is random, so a bot can't pre-compute answers. To beat us "
         "it has to be a genuinely fast real-time agent, which raises the attacker's cost."),
        ("What about slow or non-native speakers?",
         "They may land in REVIEW, which sends them to a human agent, never to an automatic block. Thresholds "
         "can be tuned per customer."),
        ("Is the model trained on real fraud?",
         "Not yet. It's trained on realistic synthetic calls. The next step is collecting labelled real calls and "
         "recalibrating. Be upfront about this."),
        ("Could someone hack the browser to fake timings?",
         "Crude tampering is flagged by clock sync. A determined attacker controlling the browser could forge "
         "times. For phone lines (IVR) we'd move listening to the server, and the code already has an adapter slot for it."),
    ]
    for q, a in qa:
        pdf.h2("Q: " + q)
        pdf.p(a)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(OUT))
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"Wrote {path} ({path.stat().st_size / 1024:.0f} KB) - private_docs/ is git-ignored, do not commit.")
