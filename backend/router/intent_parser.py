"""
RAX Intent Parser
=================
Lightweight local intent parser using regex patterns.
Extracts structured intents from natural language without an LLM.
This is the first stage of the routing pipeline — dead-fast.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from core.logger import get_logger

logger = get_logger("IntentParser")


@dataclass
class ParsedIntent:
    """Structured representation of a parsed user intent."""
    action: str                         # e.g., 'open', 'close', 'set_timer'
    target: Optional[str] = None        # e.g., 'chrome', 'my downloads'
    modifiers: dict = None              # e.g., {'duration': '45 minutes'}
    raw_text: str = ""                  # Original input
    confidence: float = 1.0             # Parser confidence
    target_type_hint: Optional[str] = None  # e.g., 'app', 'folder', 'file'

    def __post_init__(self):
        if self.modifiers is None:
            self.modifiers = {}


# ── Target-Type Hint Extraction ──────────────────────────────────────────────
# Words at the end of a target that indicate intended entity type.
# These are stripped from the target and stored as target_type_hint.

_TYPE_HINT_SUFFIXES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\s+(?:application|app)\s*$", re.I), "app"),
    (re.compile(r"\s+(?:browser)\s*$", re.I), "app"),
    (re.compile(r"\s+(?:folder|directory)\s*$", re.I), "folder"),
    (re.compile(r"\s+(?:file|document|pdf)\s*$", re.I), "file"),
    (re.compile(r"\s+(?:website|site|page)\s*$", re.I), "url"),
]


def _extract_type_hint(target: str) -> tuple[str, Optional[str]]:
    """
    Strip target-type hint suffixes from the target string.
    Returns (cleaned_target, type_hint_or_none).

    Example:
        "vs code application" -> ("vs code", "app")
        "my downloads folder" -> ("my downloads", "folder")
        "chrome"              -> ("chrome", None)
    """
    for pattern, hint in _TYPE_HINT_SUFFIXES:
        if pattern.search(target):
            cleaned = pattern.sub("", target).strip()
            if cleaned:  # Don't strip if it would leave nothing
                return cleaned, hint
    return target, None


# ── Well-Known App Aliases ───────────────────────────────────────────────────
# Maps common spoken names to canonical macOS app names.

APP_ALIASES: dict[str, str] = {
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "firefox": "Firefox",
    "safari": "Safari",
    "spotify": "Spotify",
    "slack": "Slack",
    "discord": "Discord",
    "telegram": "Telegram",
    "whatsapp": "WhatsApp",
    "finder": "Finder",
    "terminal": "Terminal",
    "iterm": "iTerm",
    "iterm2": "iTerm",
    "notes": "Notes",
    "messages": "Messages",
    "mail": "Mail",
    "calendar app": "Calendar",
    "music": "Music",
    "photos": "Photos",
    "preview": "Preview",
    "xcode": "Xcode",
    "activity monitor": "Activity Monitor",
    "system preferences": "System Preferences",
    "system settings": "System Settings",
    "app store": "App Store",
    "word": "Microsoft Word",
    "excel": "Microsoft Excel",
    "powerpoint": "Microsoft PowerPoint",
    "teams": "Microsoft Teams",
    "zoom": "zoom.us",
    "notion": "Notion",
    "figma": "Figma",
    "postman": "Postman",
    "docker": "Docker",
    "obs": "OBS",
    "vlc": "VLC",
}


# ── Intent Patterns ──────────────────────────────────────────────────────────
# IMPORTANT: Order matters. More specific patterns MUST come before generic ones.
# Each pattern maps a regex to (action_name, target_group_index, modifier_extractor)

INTENT_PATTERNS: list[tuple[re.Pattern, str, int, Optional[str]]] = [
    # ── Mode (MUST come before Open, because "start X mode" conflicts) ────
    (re.compile(
        r"^(?:start|switch\s+to|go\s+into|enter|activate|enable|turn\s+on)\s+(\w+)\s+mode$",
        re.I,
    ), "switch_mode", 1, None),

    # ── Play / Media ──────────────────────────────────────────────────────
    (re.compile(
        r"^(?:play)\s+(.+?)(?:\s+on\s+(\w+))?\s*$",
        re.I,
    ), "play_media", 1, "media_app"),

    # ── Close all except ──────────────────────────────────────────────────
    (re.compile(r"^close\s+(?:everything|all)(?:\s+except|\s+but)\s+(.+)$", re.I),
     "close_all_except", 1, None),

    # ── Open ──────────────────────────────────────────────────────────────
    (re.compile(r"^(?:open|launch)\s+(.+?)(?:\s+(?:and|then)\s+(.+))?$", re.I),
     "open", 1, None),

    # ── Close ─────────────────────────────────────────────────────────────
    (re.compile(r"^(?:close|quit|exit|kill)\s+(.+)$", re.I),
     "close_app", 1, None),

    # ── Focus ─────────────────────────────────────────────────────────────
    (re.compile(r"^(?:focus|switch\s+to|go\s+to|bring\s+up)\s+(.+)$", re.I),
     "focus_app", 1, None),

    # ── Timer ─────────────────────────────────────────────────────────────
    (re.compile(r"^(?:set\s+(?:a\s+)?timer|timer)\s+(?:for\s+)?(.+)$", re.I),
     "set_timer", 1, None),

    # ── Reminder ──────────────────────────────────────────────────────────
    (re.compile(r"^remind\s+(?:me\s+)?(?:to\s+|in\s+)?(.+?)(?:\s+in\s+(.+))?$", re.I),
     "set_reminder", 1, "duration"),

    # ── History ───────────────────────────────────────────────────────────
    (re.compile(r"^(?:show|what(?:'s|\s+is|\s+did))\s+(?:my\s+)?history$", re.I),
     "read_history", 0, None),
    (re.compile(r"^what\s+did\s+you\s+(?:do|just\s+do|open)\s*(?:last)?.*$", re.I),
     "read_history", 0, None),

    # ── Mute / Sleep / Wake ───────────────────────────────────────────────
    (re.compile(r"^(?:mute|mute\s+yourself|be\s+quiet|shut\s+up)$", re.I),
     "mute", 0, None),
    (re.compile(r"^(?:stop\s+listening|go\s+to\s+sleep|sleep)$", re.I),
     "sleep", 0, None),
    (re.compile(r"^(?:wake\s+up|unmute|start\s+listening|listen)$", re.I),
     "wake", 0, None),

    # ── Undo ──────────────────────────────────────────────────────────────
    (re.compile(r"^(?:undo|undo\s+that|reverse|rollback|take\s+that\s+back)$", re.I),
     "undo", 0, None),

    # ── Screen / Vision ───────────────────────────────────────────────────
    (re.compile(
        r"^(?:what(?:'s|\s+is)\s+on\s+(?:my\s+)?screen|read\s+(?:my\s+)?screen|what\s+am\s+I\s+looking\s+at)$",
        re.I,
    ), "read_screen", 0, None),
    (re.compile(r"^(?:summarize|read)\s+(?:this|the)\s+(?:page|window|screen|error|dialog)$", re.I),
     "read_screen", 0, None),

    # ── Search / Web ──────────────────────────────────────────────────────
    (re.compile(r"^(?:search|google|look\s+up)\s+(.+)$", re.I),
     "web_search", 1, None),
]


def parse_intent(text: str) -> Optional[ParsedIntent]:
    """
    Parse user text into a structured intent using deterministic regex.
    Returns None if no pattern matches (falls through to LLM reasoning).
    """
    cleaned = text.strip()
    if not cleaned:
        return None

    for pattern, action, target_group, modifier_key in INTENT_PATTERNS:
        match = pattern.match(cleaned)
        if match:
            target = (
                match.group(target_group).strip()
                if target_group and match.lastindex and target_group <= match.lastindex
                else None
            )
            modifiers = {}

            # Extract modifiers if pattern captures them
            if modifier_key and match.lastindex and match.lastindex >= 2:
                mod_value = match.group(2)
                if mod_value:
                    modifiers[modifier_key] = mod_value.strip()

            # Extract target-type hints (e.g., "vs code application" -> "vs code" + hint=app)
            type_hint = None
            if target and action == "open":
                target, type_hint = _extract_type_hint(target)

            intent = ParsedIntent(
                action=action,
                target=target,
                modifiers=modifiers,
                raw_text=cleaned,
                target_type_hint=type_hint,
            )
            logger.debug(f"Parsed: '{cleaned}' -> {action}({target}, hint={type_hint})")
            return intent

    logger.debug(f"No pattern matched: '{cleaned}'")
    return None
