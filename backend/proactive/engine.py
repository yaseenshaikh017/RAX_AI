"""
RAX Proactive Engine
=====================
Non-intrusive, local-only proactive suggestions.
Analyzes user patterns and world state to surface gentle recommendations.
Togglable and throttled to prevent annoyance.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

from core.events import EventBus, Event, EventType
from core.config import settings
from core.state import assistant_state
from core.constants import PROACTIVE_ENGINE_INTERVAL_S
from memory.sqlite_manager import db
from core.logger import get_logger

logger = get_logger("Proactive")


class ProactiveEngine:
    """
    Background engine that periodically checks for useful suggestions.
    Only active when proactive_enabled is True (togglable by user).
    Hard-capped at max suggestions per hour.
    """

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus
        self._running = False
        self._suggestions_this_hour = 0
        self._hour_marker = datetime.now(timezone.utc).hour

    async def start(self) -> None:
        """Start the proactive suggestion loop."""
        self._running = True
        logger.info("Proactive Engine started")
        await self._loop()

    async def stop(self) -> None:
        self._running = False

    async def _loop(self) -> None:
        """Main loop — checks for patterns every PROACTIVE_ENGINE_INTERVAL_S."""
        while self._running:
            if settings.proactive_enabled and assistant_state.mode not in ("work", "silent", "privacy"):
                await self._check_patterns()
            await asyncio.sleep(PROACTIVE_ENGINE_INTERVAL_S)

    async def _check_patterns(self) -> None:
        """Analyze history for actionable patterns."""
        # Reset hourly counter
        current_hour = datetime.now(timezone.utc).hour
        if current_hour != self._hour_marker:
            self._hour_marker = current_hour
            self._suggestions_this_hour = 0

        # Throttle
        if self._suggestions_this_hour >= settings.proactive_max_per_hour:
            return

        # ── Check: Pending reminders ─────────────────────────────────────
        reminders = db.execute(
            """SELECT id, message, trigger_at FROM reminders
               WHERE fired = 0 AND dismissed = 0
               AND trigger_at <= datetime('now', '+2 minutes')
               ORDER BY trigger_at LIMIT 1""",
        )
        if reminders:
            r = reminders[0]
            await self._emit_suggestion(
                f"Reminder: {r['message']}",
                "reminder_due",
            )
            db.execute("UPDATE reminders SET fired = 1 WHERE id = ?", (r["id"],))
            return

        # ── Check: Frequent app usage patterns ──────────────────────────
        # Example: If user always opens VS Code after Chrome
        patterns = db.execute(
            """SELECT resolved_path, execution_count
               FROM learn_graph
               WHERE execution_count >= 5
               ORDER BY last_executed DESC LIMIT 3""",
        )
        # Additional pattern logic would go here
        # (e.g., time-of-day patterns, workflow detection)

    async def _emit_suggestion(self, message: str, category: str) -> None:
        """Emit a suggestion event to the UI."""
        self._suggestions_this_hour += 1
        await self.bus.publish(Event(
            type=EventType.SUGGESTION_GENERATED,
            data={
                "message": message,
                "category": category,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        ))
        logger.info(f"Suggestion emitted: {message}")
