"""
RAX Assistant State
===================
Tracks the current operational state of the RAX assistant.
This is the internal state machine, not the World State Engine.
"""

from __future__ import annotations

from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from core.constants import DEFAULT_MODE


class AssistantPhase(str, Enum):
    """The current phase of the RAX assistant lifecycle."""
    BOOTING = "booting"
    IDLE = "idle"
    WAKE_DETECTED = "wake_detected"
    LISTENING = "listening"
    THINKING = "thinking"
    ACTING = "acting"
    SPEAKING = "speaking"
    CONFIRMING = "confirming"
    ERROR = "error"
    SLEEPING = "sleeping"
    SHUTDOWN = "shutdown"


@dataclass
class AssistantState:
    """
    Mutable singleton tracking RAX's current operational status.
    Thread-safe reads; mutations should happen through the event bus.
    """
    phase: AssistantPhase = AssistantPhase.BOOTING
    mode: str = DEFAULT_MODE
    mic_active: bool = False
    tts_active: bool = False
    ui_visible: bool = True
    muted: bool = False
    last_command_text: Optional[str] = None
    last_command_time: Optional[str] = None
    pending_confirmation: Optional[dict] = None
    active_timers: int = 0
    error_message: Optional[str] = None

    def set_phase(self, phase: AssistantPhase) -> None:
        """Update the current phase and timestamp."""
        self.phase = phase
        self.last_command_time = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict:
        """Serialize for UI WebSocket broadcast."""
        return {
            "phase": self.phase.value,
            "mode": self.mode,
            "mic_active": self.mic_active,
            "tts_active": self.tts_active,
            "ui_visible": self.ui_visible,
            "muted": self.muted,
            "last_command_text": self.last_command_text,
            "last_command_time": self.last_command_time,
            "active_timers": self.active_timers,
            "error_message": self.error_message,
        }


# Singleton
assistant_state = AssistantState()
