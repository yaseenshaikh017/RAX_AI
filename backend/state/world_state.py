"""
RAX World State Engine
=======================
Maintains a real-time model of the user's macOS environment.
Tracks active apps, windows, workspace context, and modes.
Uses macOS native APIs (via subprocess/osascript) for zero dependency.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional

from execution.os_adapters import get_frontmost_app, get_running_apps, get_active_window_title
from core.events import EventBus, Event, EventType
from core.constants import WORLD_STATE_POLL_INTERVAL_S
from core.state import assistant_state
from memory.sqlite_manager import db
from core.logger import get_logger

logger = get_logger("WorldState")


@dataclass
class WorldState:
    """Snapshot of the user's current desktop environment."""
    active_app: Optional[str] = None
    active_window_title: Optional[str] = None
    running_apps: list[str] = field(default_factory=list)
    recent_apps: list[str] = field(default_factory=list)  # Last 10 focused apps
    current_mode: str = "default"
    pending_timers: int = 0
    last_updated: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "active_app": self.active_app,
            "active_window_title": self.active_window_title,
            "running_apps": self.running_apps,
            "recent_apps": self.recent_apps,
            "current_mode": self.current_mode,
            "pending_timers": self.pending_timers,
            "last_updated": self.last_updated,
        }


class WorldStateEngine:
    """
    Background observer that polls macOS for environment changes.
    Emits WORLD_STATE_CHANGED events when the context shifts.
    """

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus
        self.state = WorldState()
        self._running = False

    async def start(self) -> None:
        """Start the world state observation loop."""
        self._running = True
        logger.info("World State Engine started")
        await self._observe_loop()

    async def stop(self) -> None:
        """Stop observing."""
        self._running = False
        logger.info("World State Engine stopped")

    async def _observe_loop(self) -> None:
        """Main polling loop — checks for environment changes."""
        while self._running:
            try:
                await self._update()
            except Exception as e:
                logger.error(f"World state update error: {e}")
            await asyncio.sleep(WORLD_STATE_POLL_INTERVAL_S)

    async def _update(self) -> None:
        """Poll macOS and update the world state snapshot."""
        # Get current frontmost app
        new_active = get_frontmost_app()
        window_title = get_active_window_title()

        # Detect context shift
        if new_active and new_active != self.state.active_app:
            old_app = self.state.active_app
            self.state.active_app = new_active
            self.state.active_window_title = window_title

            # Update recent apps (dedup, max 10)
            if new_active not in self.state.recent_apps:
                self.state.recent_apps.insert(0, new_active)
                self.state.recent_apps = self.state.recent_apps[:10]

            logger.debug(f"Context shift: {old_app} → {new_active}")

            # Emit event
            await self.bus.publish(Event(
                type=EventType.WORLD_STATE_CHANGED,
                data=self.state.to_dict(),
            ))

        elif window_title != self.state.active_window_title:
            self.state.active_window_title = window_title

        # Periodically refresh running apps (every ~5 polls)
        self.state.current_mode = assistant_state.mode
        self.state.last_updated = datetime.now(timezone.utc).isoformat()

    async def refresh_running_apps(self) -> None:
        """Explicitly refresh the list of running apps."""
        apps = get_running_apps()
        self.state.running_apps = apps

    def snapshot_to_db(self) -> None:
        """Persist the current world state snapshot to SQLite."""
        db.execute_insert(
            """INSERT INTO world_state_log
               (active_app, workspace_mode, open_apps_json, snapshot_json)
               VALUES (?, ?, ?, ?)""",
            (
                self.state.active_app,
                self.state.current_mode,
                json.dumps(self.state.running_apps),
                json.dumps(self.state.to_dict()),
            ),
        )

    def get_state(self) -> WorldState:
        """Get the current world state."""
        return self.state
