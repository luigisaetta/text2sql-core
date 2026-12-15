"""
Author: L. Saetta
Date last modified: 2026-12-15
License: MIT
Description: Tests of the voice questions of the agent (experimental) with a fake speech model.
"""

from __future__ import annotations

import io
import wave
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from locus.testing import FunctionModel, text
from text2sql_agent import voice
from text2sql_agent.server import API_KEY_VARIABLE, create_app, max_wav_bytes
from text2sql_agent.voice import Transcriber, check_wav, voice_unavailable

from text2sql_core.config import AgentConfig, VoiceConfig, check_known_keys

from .test_agent import ROWS, FakeText2SQL


def wav(seconds=1.0, rate=16_000, channels=1):
    """Build a silent 16-bit WAV."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\x00\x00" * channels * int(seconds * rate))
    return buffer.getvalue()


class FakeSpeechModel:
    """Speech model that records its calls and returns a fixed text."""

    def __init__(self, text="  Quanto abbiamo venduto nel 2001?  "):
        """Set the text returned by generate."""
        self.text = text
        self.calls = []

    def generate(self, path, **options):
        """Record the call and return the text."""
        with open(path, "rb") as audio:
            self.calls.append((audio.read(), options))
        return SimpleNamespace(text=self.text)


def answering_model(messages, tools_offered):
    """Agent model that answers without tools."""
    return text("ok")


def voice_app(monkeypatch, transcriber=None, max_seconds=30):
    """Build the agent app with the given transcriber, without a key."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    agent = AgentConfig(voice=VoiceConfig(enabled=True, max_seconds=max_seconds))
    t2sql = FakeText2SQL(ROWS, agent=agent)
    return create_app(t2sql, FunctionModel(answering_model), transcriber=transcriber)


def test_voice_section_is_read_from_the_agent_section():
    """[agent.voice] is accepted and its typos are reported."""
    check_known_keys({"agent": {"max_rows": 10, "voice": {"enabled": True, "language": "en"}}})
    with pytest.raises(ValueError, match=r"\[agent.voice\]: lang"):
        check_known_keys({"agent": {"voice": {"lang": "en"}}})
    with pytest.raises(ValueError, match="must be a section"):
        check_known_keys({"agent": {"voice": True}})


def test_voice_is_off_unless_enabled_and_installed(monkeypatch):
    """Voice questions need the setting, macOS on Apple Silicon and mlx-audio."""
    assert "disabled" in voice_unavailable(VoiceConfig())
    monkeypatch.setattr(voice.sys, "platform", "linux")
    assert "macOS" in voice_unavailable(VoiceConfig(enabled=True))
    monkeypatch.setattr(voice.sys, "platform", "darwin")
    monkeypatch.setattr(voice.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(voice.importlib.util, "find_spec", lambda name: None)
    assert "uv sync --group voice" in voice_unavailable(VoiceConfig(enabled=True))


def test_check_wav_accepts_only_short_mono_16khz():
    """The recording must be the WAV the UI sends, within the length allowed."""
    assert check_wav(wav(2.0), max_seconds=30) == 2.0
    with pytest.raises(ValueError, match="mono 16-bit WAV at 16 kHz"):
        check_wav(wav(1.0, rate=44_100), max_seconds=30)
    with pytest.raises(ValueError, match="mono 16-bit WAV at 16 kHz"):
        check_wav(wav(1.0, channels=2), max_seconds=30)
    with pytest.raises(ValueError, match="longer than 3 seconds"):
        check_wav(wav(5.0), max_seconds=3)
    with pytest.raises(ValueError, match="not a WAV"):
        check_wav(b"not audio", max_seconds=30)


def test_transcriber_passes_the_language_and_strips_the_text():
    """The model reads the recording in the configured language, in clean mode."""
    model = FakeSpeechModel()
    transcriber = Transcriber(VoiceConfig(enabled=True, language="it"), model=model)
    recording = wav(1.0)
    transcript = transcriber.transcribe(recording)
    assert transcript.text == "Quanto abbiamo venduto nel 2001?"
    assert model.calls == [(recording, {"language": "it", "transcript_mode": "clean"})]


def test_info_says_whether_voice_is_available(monkeypatch):
    """The UI shows the microphone only when the server can transcribe."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    with TestClient(create_app(FakeText2SQL(ROWS), FunctionModel(answering_model))) as client:
        assert client.get("/info").json()["voice"] is False
    transcriber = Transcriber(VoiceConfig(enabled=True), model=FakeSpeechModel())
    with TestClient(voice_app(monkeypatch, transcriber, max_seconds=20)) as client:
        info = client.get("/info").json()
    assert info["voice"] is True
    assert info["voice_max_seconds"] == 20


def test_transcribe_returns_the_text(monkeypatch):
    """A valid recording comes back as text, with its length."""
    transcriber = Transcriber(VoiceConfig(enabled=True), model=FakeSpeechModel())
    with TestClient(voice_app(monkeypatch, transcriber)) as client:
        response = client.post("/transcribe", content=wav(1.5))
    assert response.status_code == 200
    assert response.json()["text"] == "Quanto abbiamo venduto nel 2001?"
    assert response.json()["seconds"] == 1.5


def test_transcribe_rejects_what_it_cannot_read(monkeypatch):
    """Voice off, bad audio and too large bodies are rejected before the model."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    with TestClient(create_app(FakeText2SQL(ROWS), FunctionModel(answering_model))) as client:
        response = client.post("/transcribe", content=wav(1.0))
        assert response.status_code == 503
        assert "disabled" in response.json()["detail"]
    model = FakeSpeechModel()
    transcriber = Transcriber(VoiceConfig(enabled=True), model=model)
    with TestClient(voice_app(monkeypatch, transcriber, max_seconds=2)) as client:
        assert client.post("/transcribe", content=b"not audio").status_code == 400
        too_large = b"\x00" * (max_wav_bytes(2) + 1)
        assert client.post("/transcribe", content=too_large).status_code == 413
    assert model.calls == []


def test_transcribe_needs_the_key(monkeypatch):
    """With a key set, /transcribe rejects calls without it."""
    monkeypatch.setenv(API_KEY_VARIABLE, "secret-key")
    agent = AgentConfig(voice=VoiceConfig(enabled=True))
    transcriber = Transcriber(agent.voice, model=FakeSpeechModel())
    app = create_app(FakeText2SQL(ROWS, agent=agent), FunctionModel(answering_model), transcriber)
    with TestClient(app) as client:
        assert client.post("/transcribe", content=wav(1.0)).status_code == 401
        headers = {"Authorization": "Bearer secret-key"}
        assert client.post("/transcribe", content=wav(1.0), headers=headers).status_code == 200
