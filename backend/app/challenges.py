"""Active challenge-response engine.

Generates unpredictable, low-friction voice challenges and scores a caller's
spoken answer against them. The *expected answer never leaves the server*:
clients only receive the prompt text, so a scripted bot cannot pre-compute it.

Three challenge categories (one of each per 3-turn session, shuffled order):

1. ``math``       - simple mental arithmetic ("What is 14 minus 6?")
2. ``repeat``     - random 3-word repetition ("Say the words: blue, hammer, seven")
3. ``category``   - quick category prompt ("Name a fruit that starts with the letter M")
"""

from __future__ import annotations

import re
import secrets
import uuid
from dataclasses import dataclass, field
from typing import Any

from rapidfuzz import fuzz, process

_rng = secrets.SystemRandom()  # cryptographically unpredictable challenge selection

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

REPEAT_WORDS: list[str] = [
    # Short, phonetically distinct, unambiguous for browser STT.
    "blue", "green", "orange", "purple", "silver", "yellow",
    "hammer", "pencil", "rocket", "window", "garden", "bottle", "ladder", "candle",
    "tiger", "rabbit", "falcon", "turtle", "monkey", "dolphin",
    "river", "mountain", "island", "forest", "desert", "valley",
    "seven", "three", "twelve", "ninety", "forty",
    "coffee", "pepper", "butter", "cookie", "lemon",
    "piano", "guitar", "camera", "jacket", "basket", "wallet",
]

CATEGORY_LEXICON: dict[str, list[str]] = {
    "fruit": [
        "apple", "apricot", "avocado", "banana", "blackberry", "blueberry", "cherry",
        "coconut", "cranberry", "date", "dragonfruit", "fig", "grape", "grapefruit",
        "guava", "kiwi", "lemon", "lime", "lychee", "mango", "melon", "mandarin",
        "nectarine", "orange", "olive", "papaya", "peach", "pear", "pineapple", "plum",
        "pomegranate", "raspberry", "strawberry", "tangerine", "watermelon",
    ],
    "animal": [
        "alligator", "ant", "bear", "bee", "beaver", "camel", "cat", "cheetah", "cow",
        "crocodile", "deer", "dog", "dolphin", "donkey", "duck", "eagle", "elephant",
        "fox", "frog", "giraffe", "goat", "gorilla", "hippo", "horse", "hamster",
        "kangaroo", "koala", "lion", "leopard", "lizard", "monkey", "mouse", "moose",
        "owl", "otter", "ostrich", "panda", "penguin", "pig", "rabbit", "rat", "shark",
        "sheep", "snake", "tiger", "turtle", "whale", "wolf", "zebra",
    ],
    "color": [
        "black", "blue", "brown", "beige", "crimson", "cyan", "gold", "gray", "grey",
        "green", "indigo", "lavender", "lime", "magenta", "maroon", "navy", "orange",
        "pink", "purple", "red", "silver", "teal", "turquoise", "violet", "white", "yellow",
    ],
    "country": [
        "argentina", "australia", "austria", "belgium", "brazil", "canada", "chile",
        "china", "colombia", "denmark", "egypt", "france", "germany", "greece", "india",
        "indonesia", "ireland", "italy", "japan", "kenya", "mexico", "morocco", "nepal",
        "netherlands", "nigeria", "norway", "peru", "poland", "portugal", "russia",
        "spain", "sweden", "switzerland", "thailand", "turkey", "ukraine", "vietnam",
    ],
}

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
         "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
         "seventeen", "eighteen", "nineteen"]
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
         "seventy": 70, "eighty": 80, "ninety": 90}
_WORD_TO_NUM: dict[str, int] = {w: i for i, w in enumerate(_ONES)} | _TENS
# Common browser-STT homophones, used only when no real number is present.
_HOMOPHONES = {"to": 2, "too": 2, "for": 4, "fore": 4, "ate": 8, "won": 1, "tree": 3,
               "nein": 9, "sex": 6, "tin": 10}

_MATH_TEMPLATES = ["What is {a} {op} {b}?", "Quick one: what's {a} {op} {b}?",
                   "Please tell me, what is {a} {op} {b}?"]
_REPEAT_TEMPLATES = ["Say the words: {w}.", "Please repeat after me: {w}.",
                     "Repeat these three words: {w}."]
_CATEGORY_TEMPLATES = ["Name a {cat} that starts with the letter {L}.",
                       "Tell me any {cat} beginning with the letter {L}."]


def number_to_words(n: int) -> str:
    if 0 <= n < 20:
        return _ONES[n]
    if 20 <= n < 100:
        tens = {v: k for k, v in _TENS.items()}[n // 10 * 10]
        return tens if n % 10 == 0 else f"{tens} {_ONES[n % 10]}"
    return str(n)


def normalize(text: str) -> str:
    text = text.lower().replace("-", " ")
    return re.sub(r"[^a-z0-9 ]+", " ", text).strip()


def tokens(text: str) -> list[str]:
    return [t for t in normalize(text).split() if t]


def extract_numbers(text: str) -> list[int]:
    """Parse digits and number words ("twenty one", "8") in spoken order."""
    toks = tokens(text)
    out: list[int] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.isdigit():
            out.append(int(t))
        elif t in _TENS:
            val = _TENS[t]
            if i + 1 < len(toks) and toks[i + 1] in _WORD_TO_NUM and _WORD_TO_NUM[toks[i + 1]] < 10:
                val += _WORD_TO_NUM[toks[i + 1]]
                i += 1
            out.append(val)
        elif t in _WORD_TO_NUM:
            out.append(_WORD_TO_NUM[t])
        i += 1
    if not out:
        out = [_HOMOPHONES[t] for t in toks if t in _HOMOPHONES]
    return out


# ---------------------------------------------------------------------------
# Challenge model
# ---------------------------------------------------------------------------


@dataclass
class Challenge:
    challenge_id: str
    category: str  # math | repeat | category
    prompt: str
    expected: dict[str, Any] = field(repr=False)  # server-side only

    def public(self) -> dict[str, Any]:
        """What the client is allowed to see (never the expected answer)."""
        return {"challenge_id": self.challenge_id, "category": self.category, "prompt": self.prompt}

    def canonical_answer(self) -> str:
        """A correct answer phrase (used by the bot simulator / tests only)."""
        if self.category == "math":
            return number_to_words(self.expected["answer"])
        if self.category == "repeat":
            return " ".join(self.expected["words"])
        return _rng.choice(self.expected["valid"])


def _make_math() -> Challenge:
    op = _rng.choice(["plus", "minus", "times"])
    if op == "plus":
        # Kept to quick mental sums: the test is reaction, not arithmetic.
        a, b = _rng.randint(2, 9), _rng.randint(2, 9)
        ans = a + b
    elif op == "minus":
        a = _rng.randint(8, 15)
        b = _rng.randint(2, 6)
        ans = a - b
    else:
        a, b = _rng.randint(2, 5), _rng.randint(2, 5)
        ans = a * b
    if ans in (a, b):  # avoid answers that equal an operand (ambiguous echo)
        return _make_math()
    prompt = _rng.choice(_MATH_TEMPLATES).format(a=a, op=op, b=b)
    return Challenge(uuid.uuid4().hex[:12], "math", prompt, {"answer": ans, "a": a, "b": b, "op": op})


def _make_repeat() -> Challenge:
    words = _rng.sample(REPEAT_WORDS, 3)
    prompt = _rng.choice(_REPEAT_TEMPLATES).format(w=", ".join(words))
    return Challenge(uuid.uuid4().hex[:12], "repeat", prompt, {"words": words})


def _make_category() -> Challenge:
    cat = _rng.choice(list(CATEGORY_LEXICON))
    by_letter: dict[str, list[str]] = {}
    for w in CATEGORY_LEXICON[cat]:
        by_letter.setdefault(w[0], []).append(w)
    letter = _rng.choice([L for L, ws in by_letter.items() if len(ws) >= 2])
    prompt = _rng.choice(_CATEGORY_TEMPLATES).format(cat=cat, L=letter.upper())
    return Challenge(uuid.uuid4().hex[:12], "category", prompt,
                     {"category": cat, "letter": letter, "valid": by_letter[letter]})


GENERATORS = {"math": _make_math, "repeat": _make_repeat, "category": _make_category}


def generate_challenge_set(n_turns: int = 3) -> list[Challenge]:
    """One challenge per category, in an unpredictable order."""
    cats = list(GENERATORS)
    _rng.shuffle(cats)
    while len(cats) < n_turns:
        cats.append(_rng.choice(list(GENERATORS)))
    return [GENERATORS[c]() for c in cats[:n_turns]]


# ---------------------------------------------------------------------------
# Correctness scoring  (0.0 - 1.0)
# ---------------------------------------------------------------------------


def score_math(ch: Challenge, transcript: str) -> float:
    nums = extract_numbers(transcript)
    if not nums:
        return 0.0
    ans = ch.expected["answer"]
    if nums[-1] == ans:
        return 1.0  # final number spoken is the answer ("14 minus 6 is 8")
    if ans in nums:
        return 0.7  # answer present but followed by something else (self-correction)
    if any(abs(n - ans) == 1 for n in nums[-1:]):
        return 0.2  # off-by-one: probably a genuine human slip, not a bot
    return 0.0


def score_repeat(ch: Challenge, transcript: str) -> float:
    # Normalise digits to words so "7" matches "seven".
    toks = [number_to_words(int(t)) if t.isdigit() and int(t) < 100 else t for t in tokens(transcript)]
    toks = " ".join(toks).split()
    if not toks:
        return 0.0
    total = 0.0
    for target in ch.expected["words"]:
        best = process.extractOne(target, toks, scorer=fuzz.ratio)
        r = (best[1] / 100.0) if best else 0.0
        total += r if r >= 0.6 else 0.0
    return round(total / len(ch.expected["words"]), 3)


def score_category(ch: Challenge, transcript: str) -> float:
    cat, letter = ch.expected["category"], ch.expected["letter"]
    lex = CATEGORY_LEXICON[cat]
    toks = tokens(transcript)
    candidates = toks + [f"{a}{b}" for a, b in zip(toks, toks[1:])]  # "dragon fruit"
    best = 0.0
    for tok in candidates:
        if len(tok) < 3:
            continue
        match = process.extractOne(tok, lex, scorer=fuzz.ratio, score_cutoff=85)
        if match:
            best = max(best, 1.0 if match[0].startswith(letter) else 0.25)
        elif tok.startswith(letter):
            best = max(best, 0.4)  # plausible but not in our lexicon
    return best


SCORERS = {"math": score_math, "repeat": score_repeat, "category": score_category}


def score_answer(ch: Challenge, transcript: str) -> float:
    if not transcript or not transcript.strip():
        return 0.0
    return float(SCORERS[ch.category](ch, transcript))
