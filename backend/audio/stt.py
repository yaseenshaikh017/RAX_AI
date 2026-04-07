"""
RAX Speech-to-Text Engine
==========================
Local-first STT using faster-whisper (CTranslate2 backend).
Optimized for Apple Silicon. Falls back to base model if resources constrained.
"""

from __future__ import annotations

import time
from typing import Optional

from core.config import settings
from core.logger import get_logger
from memory.history import history

logger = get_logger("STT")


class STTEngine:
    """
    Local speech-to-text using faster-whisper.

    NOTE: Requires `pip install faster-whisper`.
    Model is loaded lazily on first transcription to avoid startup delay.
    """

    def __init__(self) -> None:
        self._model = None
        self._model_loaded = False

    def _ensure_model(self) -> None:
        """Lazy-load the Whisper model on first use."""
        if self._model_loaded:
            return

        try:
            from faster_whisper import WhisperModel
            self._model = WhisperModel(
                settings.stt_model_size,
                device=settings.stt_device,
                compute_type=settings.stt_compute_type,
            )
            self._model_loaded = True
            logger.info(f"STT model loaded: {settings.stt_model_size}")
        except ImportError:
            logger.error(
                "faster-whisper not installed. "
                "Install with: pip install faster-whisper"
            )
        except Exception as e:
            logger.error(f"Failed to load STT model: {e}", exc_info=True)

    def transcribe(self, audio_path: str) -> Optional[str]:
        """
        Transcribe an audio file to text.

        Args:
            audio_path: Path to the audio file (WAV, 16kHz mono).

        Returns:
            Transcribed text, or None on failure.
        """
        self._ensure_model()
        if not self._model:
            return None

        start = time.perf_counter()
        try:
            segments, info = self._model.transcribe(
                audio_path,
                language="en",
                beam_size=3,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500},
            )

            text = " ".join(seg.text.strip() for seg in segments).strip()
            elapsed = (time.perf_counter() - start) * 1000

            logger.info(f"Transcribed in {elapsed:.0f}ms: '{text[:80]}'")
            history.log_telemetry("stt", elapsed)

            return text if text else None

        except Exception as e:
            logger.error(f"Transcription failed: {e}", exc_info=True)
            return None

    def transcribe_buffer(self, audio_buffer) -> Optional[str]:
        """
        Transcribe from an in-memory numpy audio buffer.

        Args:
            audio_buffer: numpy array of float32 audio samples at 16kHz.
        """
        self._ensure_model()
        if not self._model:
            return None

        start = time.perf_counter()
        try:
            segments, info = self._model.transcribe(
                audio_buffer,
                language="en",
                beam_size=3,
                vad_filter=True,
            )

            text = " ".join(seg.text.strip() for seg in segments).strip()
            elapsed = (time.perf_counter() - start) * 1000

            logger.info(f"Buffer transcribed in {elapsed:.0f}ms: '{text[:80]}'")
            history.log_telemetry("stt", elapsed)

            return text if text else None

        except Exception as e:
            logger.error(f"Buffer transcription failed: {e}", exc_info=True)
            return None

    def transcribe_quick(self, audio_buffer) -> Optional[str]:
        """
        Fast transcription for wake-phrase scanning.
        Uses beam_size=1 with no VAD overhead — optimized for short 2s chunks.
        Returns raw text or None. Does NOT log telemetry (called in tight loop).
        """
        self._ensure_model()
        if not self._model:
            return None

        try:
            segments, _ = self._model.transcribe(
                audio_buffer,
                language="en",
                beam_size=1,
                vad_filter=False,
                no_speech_threshold=0.5,
                log_prob_threshold=-1.0,
            )
            return " ".join(s.text.strip() for s in segments).strip() or None
        except Exception as e:
            logger.debug(f"Quick transcription error: {e}")
            return None


# Singleton
stt_engine = STTEngine()
