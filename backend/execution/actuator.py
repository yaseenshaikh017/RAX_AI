"""
RAX Actuator
=============
The unified execution engine. Receives resolved intents and executes
them safely through OS adapters, with undo tracking, telemetry,
and history logging.
"""

from __future__ import annotations

import time
import re
from typing import Optional

from execution import os_adapters as mac
from execution.undo_manager import undo_manager
from memory.history import history
from memory.preferences import preferences
from resolver.corrections import corrections
from core.events import EventBus, Event, EventType
from core.permissions import get_policy, PermissionLevel
from core.state import assistant_state, AssistantPhase
from core.constants import AVAILABLE_MODES
from core.logger import get_logger, new_trace_id

logger = get_logger("Actuator")


# ── Well-Known URLs ──────────────────────────────────────────────────────────
URL_SHORTCUTS = {
    "gmail": "https://mail.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "linkedin": "https://www.linkedin.com",
    "twitter": "https://twitter.com",
    "spotify web": "https://open.spotify.com",
    "google drive": "https://drive.google.com",
    "google docs": "https://docs.google.com",
    "chatgpt": "https://chat.openai.com",
    "claude": "https://claude.ai",
    "reddit": "https://www.reddit.com",
    "notion": "https://www.notion.so",
    "figma": "https://www.figma.com",
    "calendar": "https://calendar.google.com",
}


class Actuator:
    """
    Executes resolved actions safely.
    Handles all intent actions: open, close, focus, timer, mode, undo, etc.
    """

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus

    async def execute(
        self,
        action: str,
        target: Optional[str] = None,
        path: Optional[str] = None,
        modifiers: Optional[dict] = None,
        trace_id: Optional[str] = None,
        raw_text: str = "",
    ) -> tuple[bool, str]:
        """
        Execute a single action.

        Returns:
            (success, message)
        """
        start = time.perf_counter()
        trace_id = trace_id or new_trace_id()
        modifiers = modifiers or {}

        assistant_state.set_phase(AssistantPhase.ACTING)
        await self.bus.publish(Event(
            type=EventType.ACTION_EXECUTING,
            data={"action": action, "target": target, "trace_id": trace_id},
            trace_id=trace_id,
        ))

        try:
            success, message = await self._dispatch(action, target, path, modifiers)
        except Exception as e:
            success, message = False, str(e)
            logger.error(f"Execution error: {e}", exc_info=True)

        elapsed = (time.perf_counter() - start) * 1000

        # ── Log to history ───────────────────────────────────────────────
        history.log_command(
            raw_text=raw_text,
            routed_path="fast",
            trace_id=trace_id,
            intent=action,
            resolved_target=path or target,
            success=success,
            latency_ms=elapsed,
            error_message=message if not success else None,
        )

        # ── Log telemetry ────────────────────────────────────────────────
        history.log_telemetry("execution", elapsed)

        # ── Push session context ─────────────────────────────────────────
        if success and path:
            entity_type = self._infer_entity_type(action)
            if entity_type:
                history.push_context(entity_type, path, target)
                corrections.record_successful_resolution(raw_text, path, entity_type)

        # ── Publish result event ─────────────────────────────────────────
        event_type = EventType.ACTION_COMPLETED if success else EventType.ACTION_FAILED
        await self.bus.publish(Event(
            type=event_type,
            data={
                "action": action,
                "target": target,
                "path": path,
                "success": success,
                "message": message,
                "latency_ms": elapsed,
            },
            trace_id=trace_id,
        ))

        logger.info(
            f"{'✓' if success else '✗'} {action}({target}) "
            f"→ {message} ({elapsed:.1f}ms)"
        )
        return success, message

    async def _dispatch(
        self,
        action: str,
        target: Optional[str],
        path: Optional[str],
        modifiers: dict,
    ) -> tuple[bool, str]:
        """Route to the correct OS adapter based on action type."""

        # ── Open ─────────────────────────────────────────────────────────
        if action == "open":
            return await self._handle_open(target, path)

        # ── Close ────────────────────────────────────────────────────────
        if action == "close_app":
            if target:
                undo_manager.push("close_app", {"target": target})
                return mac.close_application(target)
            return False, "No app specified to close"

        # ── Focus ────────────────────────────────────────────────────────
        if action == "focus_app":
            if target:
                return mac.focus_application(target)
            return False, "No app specified to focus"

        # ── Close all except ─────────────────────────────────────────────
        if action == "close_all_except":
            if target:
                keep = [a.strip() for a in target.split(",")]
                return mac.close_all_apps_except(keep)
            return False, "No apps specified to keep"

        # ── Mode switch ──────────────────────────────────────────────────
        if action == "switch_mode":
            return self._handle_mode_switch(target)

        # ── Timer ────────────────────────────────────────────────────────
        if action == "set_timer":
            return True, f"Timer set for {target}"  # Placeholder for scheduler

        # ── Reminder ─────────────────────────────────────────────────────
        if action == "set_reminder":
            return True, f"Reminder created: {target}"  # Placeholder for scheduler

        # ── Mute / Sleep / Wake ──────────────────────────────────────────
        if action == "mute":
            assistant_state.muted = True
            return True, "Muted"
        if action == "sleep":
            assistant_state.set_phase(AssistantPhase.SLEEPING)
            return True, "Going to sleep"
        if action == "wake":
            assistant_state.set_phase(AssistantPhase.IDLE)
            assistant_state.muted = False
            return True, "I'm awake"

        # ── Undo ─────────────────────────────────────────────────────────
        if action == "undo":
            return await self._handle_undo()

        # ── History ──────────────────────────────────────────────────────
        if action == "read_history":
            recent = history.get_recent_commands(limit=5)
            if recent:
                summary = "; ".join(
                    f"{r['intent']}: {r['resolved_target']}"
                    for r in recent if r['intent']
                )
                return True, f"Recent actions: {summary}"
            return True, "No recent history"

        # ── Web Search ───────────────────────────────────────────────────
        if action == "web_search":
            if target:
                return mac.web_search(target)
            return False, "No search query specified"

        # ── Vision / Screen Read ─────────────────────────────────────────
        if action == "read_screen":
            return True, "Screen reading requested"  # Handled by vision module

        # ── Play / Media ──────────────────────────────────────────────────
        if action == "play_media":
            return await self._handle_play_media(target, modifiers)

        return False, f"Unknown action: {action}"

    async def _handle_open(self, target: Optional[str], path: Optional[str]) -> tuple[bool, str]:
        """Handle the 'open' action with intelligent target resolution."""

        # 1. If we have a resolved path, use it directly
        if path:
            if path.endswith(".app"):
                undo_manager.push("open_app", {"target": target or path})
                return mac.open_application_at_path(path)
            elif "/" in path:
                # Real filesystem path (file or folder)
                undo_manager.push("open_file", {"target": target or path})
                return mac.open_file(path)
            else:
                # Canonical app name from alias (no path separator = name-based open)
                undo_manager.push("open_app", {"target": path})
                return mac.open_application(path)

        if not target:
            return False, "Nothing specified to open"

        target_lower = target.lower().strip()

        # 2. Check well-known URL shortcuts
        if target_lower in URL_SHORTCUTS:
            url = URL_SHORTCUTS[target_lower]
            undo_manager.push("open_app", {"target": target_lower})
            return mac.open_url(url)

        # 3. Check if it looks like a URL
        if re.match(r"^(https?://|www\.|\w+\.(com|org|net|io|dev|ai))", target_lower):
            undo_manager.push("open_app", {"target": target_lower})
            return mac.open_url(target)

        # 4. Check user aliases
        alias = preferences.resolve_alias(target_lower)
        if alias:
            undo_manager.push("open_app", {"target": alias["target_path"]})
            return mac.open_file(alias["target_path"])

        # 5. Try direct app open by name
        undo_manager.push("open_app", {"target": target})
        return mac.open_application(target)

    def _handle_mode_switch(self, target: Optional[str]) -> tuple[bool, str]:
        """Switch RAX operational mode."""
        if not target:
            return False, "No mode specified"

        mode = target.lower().strip()
        if mode not in AVAILABLE_MODES:
            return False, f"Unknown mode: {mode}. Available: {', '.join(AVAILABLE_MODES)}"

        old_mode = assistant_state.mode
        assistant_state.mode = mode

        # Log mode change
        from memory.sqlite_manager import db
        db.execute_insert(
            "INSERT INTO mode_history (from_mode, to_mode) VALUES (?, ?)",
            (old_mode, mode),
        )

        return True, f"Switched to {mode} mode"

    async def _handle_undo(self) -> tuple[bool, str]:
        """Execute an undo operation."""
        reverse = undo_manager.pop()
        if not reverse:
            return True, "Nothing to undo"

        action = reverse.get("action", "unknown")
        target = reverse.get("target", "")

        if action == "close_app":
            success, msg = mac.close_application(target)
        elif action == "open_app":
            success, msg = mac.open_application(target)
        else:
            return False, f"Cannot undo: {action}"

        if success:
            await self.bus.publish(Event(
                type=EventType.UNDO_EXECUTED,
                data={"action": action, "target": target},
            ))

        return success, f"Undone: {msg}"

    async def _handle_play_media(
        self, target: Optional[str], modifiers: dict
    ) -> tuple[bool, str]:
        """Handle play/media commands with actual Spotify control."""
        media_app = modifiers.get("media_app", "").lower().strip()
        target_lower = (target or "").lower().strip()

        # Determine which app to target
        use_spotify = (
            media_app in ("spotify",)
            or "spotify" in target_lower
            or (media_app == "" and "music" not in target_lower)
        )
        use_apple_music = (
            media_app in ("music", "apple music")
            or ("music" in target_lower and "spotify" not in target_lower)
        )

        if use_spotify:
            undo_manager.push("open_app", {"target": "Spotify"})
            # Check if there's a specific song/artist query
            search_query = self._extract_media_query(target_lower)
            if search_query:
                return mac.spotify_search_and_play(search_query)
            else:
                return mac.spotify_play_pause()
        elif use_apple_music:
            undo_manager.push("open_app", {"target": "Music"})
            success, msg = mac.open_application("Music")
            if success:
                return True, "Opened Apple Music"
            return success, msg
        else:
            # Default to Spotify
            undo_manager.push("open_app", {"target": "Spotify"})
            return mac.spotify_play_pause()

    @staticmethod
    def _extract_media_query(target_lower: str) -> Optional[str]:
        """Extract a song/artist search query from a play command target."""
        # Remove common filler words to get the actual search query
        # "spotify" / "music on spotify" / "music" -> no query (just play)
        # "last night by morgan wallen" -> "last night by morgan wallen"
        cleaned = target_lower
        for word in ("spotify", "music on", "music", "some", "play"):
            cleaned = cleaned.replace(word, "")
        cleaned = cleaned.strip()
        if cleaned and len(cleaned) > 1:
            return cleaned
        return None

    @staticmethod
    def _infer_entity_type(action: str) -> Optional[str]:
        """Infer entity type from action name."""
        if action in ("open", "open_app", "focus_app", "close_app", "play_media"):
            return "app"
        if action in ("open_file",):
            return "file"
        if action in ("open_folder",):
            return "folder"
        if action in ("open_url", "web_search"):
            return "url"
        return None

