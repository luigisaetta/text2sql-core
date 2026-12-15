"""
Author: L. Saetta
Date last modified: 2026-12-15
License: MIT
Description: Voice questions (experimental, macOS on Apple Silicon): local speech-to-text.

The UI records a question as a mono WAV at 16 kHz and posts it to /transcribe. The audio is
transcribed on the Mac by the [agent.voice] model (Cohere Transcribe 2.0 nano by default)
with mlx-audio, on the GPU: no audio leaves the machine. mlx-audio is in the uv group
`voice`, not installed by default, so it is imported only when the model is loaded.
"""

from __future__ import annotations

import importlib.util
import io
import logging
import platform
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from typing import Any

from text2sql_core.config import VoiceConfig

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000


@dataclass(frozen=True)
class Transcript:
    """The text of a recording and the time the model took."""

    text: str
    elapsed_s: float


def voice_unavailable(config: VoiceConfig) -> str | None:
    """Say why voice questions cannot be used, if they cannot.

    Args:
        config: The [agent.voice] settings.

    Returns:
        None when voice questions can be used, else the reason, for people.
    """
    if not config.enabled:
        return "disabled in config.toml ([agent.voice] enabled = false)"
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return "supported only on macOS with Apple Silicon"
    if importlib.util.find_spec("mlx_audio") is None:
        return "mlx-audio is not installed: run `uv sync --group voice`"
    return None


def check_wav(data: bytes, max_seconds: int) -> float:
    """Check that a recording is a mono 16-bit WAV at 16 kHz, not longer than allowed.

    Args:
        data: The body of the request.
        max_seconds: The longest recording accepted.

    Returns:
        The length of the recording, in seconds.

    Raises:
        ValueError: If the data is not such a WAV, or is too long.
    """
    try:
        with wave.open(io.BytesIO(data)) as audio:
            channels, width, rate = audio.getnchannels(), audio.getsampwidth(), audio.getframerate()
            seconds = audio.getnframes() / rate
    except (wave.Error, EOFError) as error:
        raise ValueError(f"not a WAV file: {error}") from error
    if (channels, width, rate) != (1, 2, SAMPLE_RATE):
        raise ValueError("the recording must be a mono 16-bit WAV at 16 kHz")
    if seconds > max_seconds + 1:  # one second of margin for the stop of the recording
        raise ValueError(f"the recording is longer than {max_seconds} seconds")
    return seconds


class Transcriber:
    """The speech model of [agent.voice], loaded once and used by one request at a time."""

    def __init__(self, config: VoiceConfig, model: Any = None):
        """Prepare the transcriber; the model is loaded by load() or at the first use.

        Args:
            config: The [agent.voice] settings: model name and language.
            model: A ready model with generate(path, language=...); tests pass a double.
        """
        self.config = config
        self._model = model
        # MLX models are not meant for concurrent calls: one transcription at a time
        self._lock = threading.Lock()

    def load(self) -> None:
        """Load the model (downloaded from Hugging Face the first time)."""
        with self._lock:
            self._load()

    def _load(self) -> Any:
        """Load the model if needed; the caller holds the lock.

        Returns:
            The model.
        """
        if self._model is None:
            from mlx_audio.stt import load  # the voice group is optional

            started = time.perf_counter()
            self._model = load(self.config.model)
            elapsed = time.perf_counter() - started
            logger.info("voice model %s loaded in %.1fs", self.config.model, elapsed)
        return self._model

    def transcribe(self, wav: bytes) -> Transcript:
        """Transcribe a recording checked by check_wav.

        Args:
            wav: The WAV file, mono at 16 kHz.

        Returns:
            The text, without leading and trailing spaces, and the time taken.
        """
        with self._lock:
            model = self._load()
            started = time.perf_counter()
            # mlx-audio reads audio from a file path
            with tempfile.NamedTemporaryFile(suffix=".wav") as audio:
                audio.write(wav)
                audio.flush()
                # clean: the question without fillers and repetitions
                result = model.generate(
                    audio.name, language=self.config.language, transcript_mode="clean"
                )
            return Transcript(text=result.text.strip(), elapsed_s=time.perf_counter() - started)
