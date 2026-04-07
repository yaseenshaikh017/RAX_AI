"""
RAX Text-to-Speech Engine
==========================
Local-first TTS using macOS native `say` command.
Supports multiple voices, rate control, and mode-specific behavior.
Falls back gracefully if no voice available.
"""

from __future__ import annotations

import asyncio
import subprocess
import time
from typing import Optional

from core.config import settings
from core.state import assistant_state, AssistantPhase
from core.events import EventBus, Event, EventType
from core.logger import get_logger
from memory.history import history

logger = get_logger("TTS")


class TTSEngine:
    """
    Local text-to-speech using macOS `say` command.
    Zero dependencies, zero cost, very low latency.

    In production, this can be upgraded to piper-tts for better voices.
    """

    def __init__(self, event_bus: Optional[EventBus] = None) -> None:
        self.bus = event_bus
        self._process: Optional[asyncio.subprocess.Process] = None

    async def speak(self, text: str, voice: Optional[str] = None) -> None:
        """
        Speak text aloud using the configured TTS engine.

        Args:
            text: The text to speak.
            voice: Override voice name (default from config).
        """
        if assistant_state.muted:
            logger.debug(f"Muted — not speaking: '{text[:50]}'")
            return

        if assistant_state.mode in ("silent", "privacy"):
            logger.debug(f"Silent/privacy mode — not speaking: '{text[:50]}'")
            return

        voice = voice or settings.tts_voice
        rate = settings.tts_rate
        start = time.perf_counter()

        # Notify UI we're speaking
        assistant_state.set_phase(AssistantPhase.SPEAKING)
        assistant_state.tts_active = True
        if self.bus:
            await self.bus.publish(Event(
                type=EventType.TTS_START,
                data={"text": text},
            ))

        try:
            # Use macOS `say` command
            self._process = await asyncio.create_subprocess_exec(
                "say", "-v", voice, "-r", str(rate), text,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await self._process.wait()

            elapsed = (time.perf_counter() - start) * 1000
            logger.info(f"Spoke in {elapsed:.0f}ms: '{text[:60]}'")
            history.log_telemetry("tts", elapsed)

        except Exception as e:
            logger.error(f"TTS failed: {e}", exc_info=True)
        finally:
            assistant_state.tts_active = False
            self._process = None
            if self.bus:
                await self.bus.publish(Event(type=EventType.TTS_DONE, data={}))

    async def stop(self) -> None:
        """Stop any current TTS playback."""
        if self._process:
            try:
                self._process.terminate()
            except ProcessLookupError:
                pass
            self._process = None
            assistant_state.tts_active = False

    @staticmethod
    def get_available_voices() -> list[str]:
        """List available macOS voices."""
        try:
            result = subprocess.run(
                ["say", "-v", "?"],
                capture_output=True, text=True, timeout=5,
            )
            voices = []
            for line in result.stdout.strip().split("\n"):
                if line:
                    name = line.split()[0]
                    voices.append(name)
            return voices
        except Exception:
            return ["Daniel", "Samantha", "Alex"]
