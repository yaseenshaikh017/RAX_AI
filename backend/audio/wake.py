"""
RAX Wake Word Detector
=======================
Stub module kept for interface compatibility.
Actual wake-phrase detection is handled by VoicePipeline (audio/pipeline.py)
via STT-based chunk scanning — no model file required.

To swap in a real openwakeword model later:
  1. Train/download a "hey_rax" .onnx model
  2. Set RAX_WAKE_MODEL_PATH=/path/to/hey_rax.onnx in .env
  3. VoicePipeline._scan_for_wake_phrase() checks for this path and
     delegates to openwakeword instead of STT.
"""

from __future__ import annotations

import asyncio
from typing import Callable, Coroutine

from core.config import settings
from core.logger import get_logger

logger = get_logger("WakeDetector")


class WakeDetector:
    """
    Compatibility stub. Actual detection lives in VoicePipeline.
    Kept so any external code that imports WakeDetector doesn't break.
    """

    def __init__(self, on_wake: Callable[[], Coroutine]) -> None:
        self.on_wake = on_wake
        self.is_active = False

    async def start(self) -> None:
        self.is_active = True
        logger.info(
            f"WakeDetector stub started (wake phrase: '{settings.wake_phrase}'). "
            "Real detection runs inside VoicePipeline."
        )
        while self.is_active:
            await asyncio.sleep(1)

    async def stop(self) -> None:
        self.is_active = False

    def pause(self) -> None:
        self.is_active = False

    def resume(self) -> None:
        self.is_active = True
