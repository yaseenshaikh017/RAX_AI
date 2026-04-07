"""
RAX Event Bus
=============
Central async pub/sub event bus for decoupled inter-module communication.
All subsystems publish and subscribe to typed events through this bus.
Zero external dependencies — pure asyncio.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine, Optional
from enum import Enum

from core.logger import get_logger

logger = get_logger("EventBus")


class EventType(str, Enum):
    """All event types flowing through the RAX system."""

    # ── Audio / Voice ─────────────────────────────────────────────────────────
    WAKE_DETECTED = "wake_detected"
    AUDIO_CAPTURED = "audio_captured"
    STT_RESULT = "stt_result"
    TTS_START = "tts_start"
    TTS_DONE = "tts_done"

    # ── Routing / Planning ────────────────────────────────────────────────────
    INTENT_RESOLVED = "intent_resolved"
    PLAN_GENERATED = "plan_generated"
    CONFIRMATION_REQUIRED = "confirmation_required"
    CONFIRMATION_RECEIVED = "confirmation_received"

    # ── Execution ─────────────────────────────────────────────────────────────
    ACTION_EXECUTING = "action_executing"
    ACTION_COMPLETED = "action_completed"
    ACTION_FAILED = "action_failed"
    UNDO_EXECUTED = "undo_executed"

    # ── State ─────────────────────────────────────────────────────────────────
    WORLD_STATE_CHANGED = "world_state_changed"
    MODE_CHANGED = "mode_changed"
    STATE_SNAPSHOT = "state_snapshot"

    # ── Intelligence ──────────────────────────────────────────────────────────
    SUGGESTION_GENERATED = "suggestion_generated"
    CORRECTION_RECEIVED = "correction_received"
    CONFIDENCE_EVALUATED = "confidence_evaluated"

    # ── Vision ────────────────────────────────────────────────────────────────
    VISION_CAPTURED = "vision_captured"
    VISION_OCR_RESULT = "vision_ocr_result"

    # ── System ────────────────────────────────────────────────────────────────
    SYSTEM_READY = "system_ready"
    SYSTEM_ERROR = "system_error"
    SYSTEM_SHUTDOWN = "system_shutdown"

    # ── UI ────────────────────────────────────────────────────────────────────
    UI_STATE_UPDATE = "ui_state_update"
    UI_LOG_ENTRY = "ui_log_entry"
    UI_SEMANTIC_CARD = "ui_semantic_card"


@dataclass
class Event:
    """A single event flowing through the bus."""
    type: EventType
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    trace_id: Optional[str] = None


# Type alias for subscriber callbacks
Subscriber = Callable[[Event], Coroutine[Any, Any, None]]


class EventBus:
    """
    Async publish/subscribe event bus.

    Usage:
        bus = EventBus()
        bus.subscribe(EventType.STT_RESULT, my_handler)
        await bus.publish(Event(type=EventType.STT_RESULT, data={"text": "open chrome"}))
    """

    def __init__(self) -> None:
        self._subscribers: dict[EventType, list[Subscriber]] = {}
        self._global_subscribers: list[Subscriber] = []

    def subscribe(self, event_type: EventType, callback: Subscriber) -> None:
        """Subscribe to a specific event type."""
        if event_type not in self._subscribers:
            self._subscribers[event_type] = []
        self._subscribers[event_type].append(callback)
        logger.debug(f"Subscribed {callback.__qualname__} to {event_type.value}")

    def subscribe_all(self, callback: Subscriber) -> None:
        """Subscribe to ALL events (useful for UI bridge / telemetry)."""
        self._global_subscribers.append(callback)

    async def publish(self, event: Event) -> None:
        """Publish an event to all matching subscribers concurrently."""
        handlers = list(self._global_subscribers)
        handlers.extend(self._subscribers.get(event.type, []))

        if not handlers:
            return

        logger.debug(
            f"Publishing {event.type.value} to {len(handlers)} handler(s)",
            extra={"event_type": event.type.value},
        )

        results = await asyncio.gather(
            *[h(event) for h in handlers],
            return_exceptions=True,
        )

        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(
                    f"Event handler error for {event.type.value}: {result}",
                    exc_info=result,
                )

    def clear(self) -> None:
        """Remove all subscribers. Used during shutdown."""
        self._subscribers.clear()
        self._global_subscribers.clear()
