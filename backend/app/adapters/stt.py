"""Speech-to-text adapter interface.

The MVP runs STT *in the browser* (Web Speech API) so the server needs no heavy
model and stays far below Render's 512 MB limit. Every transcript still flows
through this adapter layer, so swapping in a server-side provider (Deepgram,
Gemini Audio, Whisper on a GPU box) is a config change, not a rewrite:

    STT_PROVIDER=browser | deepgram | gemini

Server-side providers need raw audio. The client would then stream 16 kHz PCM
frames over the same WebSocket (``{"type": "audio", ...}`` binary frames) and the
WebSocket handler passes the buffered bytes to ``transcribe_turn``.
"""

from __future__ import annotations

import json
import os
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class TranscriptResult:
    text: str
    confidence: float | None
    provider: str
    trust: str  # "client" (reported by the caller's browser) | "server" (we transcribed the audio)


class SpeechToTextAdapter(ABC):
    name: str = "base"
    requires_audio: bool = False

    @abstractmethod
    async def transcribe_turn(self, *, client_transcript: str | None, client_confidence: float | None = None,
                              audio: bytes | None = None, sample_rate: int = 16000) -> TranscriptResult:
        """Return the transcript for one challenge turn."""


class BrowserSTTAdapter(SpeechToTextAdapter):
    """Pass-through: the browser's SpeechRecognition already produced the text."""

    name = "browser"

    async def transcribe_turn(self, *, client_transcript, client_confidence=None, audio=None, sample_rate=16000):
        return TranscriptResult((client_transcript or "").strip(), client_confidence, self.name, "client")


class DeepgramSTTAdapter(SpeechToTextAdapter):
    """Server-side transcription via Deepgram's pre-recorded REST API.

    Set ``DEEPGRAM_API_KEY``. Falls back to the client transcript when no audio
    was streamed (e.g. while the frontend still runs browser STT).
    """

    name = "deepgram"
    requires_audio = True
    url = "https://api.deepgram.com/v1/listen?model=nova-2&smart_format=true&numerals=true"

    async def transcribe_turn(self, *, client_transcript, client_confidence=None, audio=None, sample_rate=16000):
        key = os.getenv("DEEPGRAM_API_KEY")
        if not audio or not key:
            return TranscriptResult((client_transcript or "").strip(), client_confidence, "browser-fallback", "client")
        import asyncio

        def _call() -> dict:
            req = urllib.request.Request(
                self.url, data=audio, method="POST",
                headers={"Authorization": f"Token {key}",
                         "Content-Type": f"audio/l16;rate={sample_rate};channels=1"})
            with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - fixed https URL
                return json.loads(resp.read())

        data = await asyncio.to_thread(_call)
        alt = data["results"]["channels"][0]["alternatives"][0]
        return TranscriptResult(alt.get("transcript", ""), alt.get("confidence"), self.name, "server")


class GeminiAudioSTTAdapter(SpeechToTextAdapter):
    """Placeholder for Gemini audio understanding.

    Implementation sketch: buffer the turn's PCM, wrap it as WAV, and send it
    with a short instruction ("Transcribe verbatim") to the Gemini API using
    ``GEMINI_API_KEY``. Kept as a stub so the MVP has zero cloud dependencies.
    """

    name = "gemini"
    requires_audio = True

    async def transcribe_turn(self, *, client_transcript, client_confidence=None, audio=None, sample_rate=16000):
        if audio is None or not os.getenv("GEMINI_API_KEY"):
            return TranscriptResult((client_transcript or "").strip(), client_confidence, "browser-fallback", "client")
        raise NotImplementedError("Gemini audio transcription is not wired up yet - see docstring.")


_ADAPTERS = {a.name: a for a in (BrowserSTTAdapter, DeepgramSTTAdapter, GeminiAudioSTTAdapter)}


def get_stt_adapter(name: str) -> SpeechToTextAdapter:
    try:
        return _ADAPTERS[name.lower()]()
    except KeyError as exc:
        raise ValueError(f"Unknown STT_PROVIDER '{name}'. Options: {sorted(_ADAPTERS)}") from exc
