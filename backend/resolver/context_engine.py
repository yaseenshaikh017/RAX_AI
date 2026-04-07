"""
RAX Context Engine
==================
Handles anaphora resolution ("open that", "do it again", "go back")
by maintaining awareness of the session context stack.
"""

from __future__ import annotations

import re
from typing import Optional

from memory.history import history
from core.logger import get_logger

logger = get_logger("ContextEngine")

# ── Anaphora Patterns ────────────────────────────────────────────────────────
# Words/phrases that indicate the user is referring to something recent
ANAPHORA_PATTERNS = [
    r"\b(it|that|this)\b",
    r"\bthat (file|folder|app|project|thing)\b",
    r"\bthe last (one|thing|file|folder|app)\b",
    r"\b(again|same)\b",
    r"\bgo back\b",
    r"\bresume\b",
    r"\bcontinue\b",
    r"\breopen\b",
    r"\bthe (file|folder|app|project)\b",
]

COMPILED_PATTERNS = [re.compile(p, re.IGNORECASE) for p in ANAPHORA_PATTERNS]


def has_anaphora(text: str) -> bool:
    """Check if user text contains anaphoric references."""
    return any(p.search(text) for p in COMPILED_PATTERNS)


def detect_desired_type(text: str) -> Optional[str]:
    """Try to detect what type of entity the user is referring to."""
    text_lower = text.lower()
    if "file" in text_lower or "pdf" in text_lower or "document" in text_lower:
        return "file"
    if "folder" in text_lower or "directory" in text_lower or "project" in text_lower:
        return "folder"
    if "app" in text_lower or "application" in text_lower:
        return "app"
    return None  # Unknown — use most recent anything


def resolve_anaphora(text: str) -> Optional[dict]:
    """
    Attempt to resolve anaphoric reference using session context.

    Returns:
        dict with {entity_type, friendly_name, actual_path} or None if unresolvable.
    """
    if not has_anaphora(text):
        return None

    desired_type = detect_desired_type(text)

    if desired_type:
        # Look for the most recent entity of the desired type
        result = history.get_last_context_by_type(desired_type)
        if result:
            logger.info(
                f"Anaphora resolved: '{text}' -> {result['actual_path']} (by type: {desired_type})"
            )
            return result

    # Fallback: use the most recent context entry regardless of type
    recent = history.get_recent_context(limit=1)
    if recent:
        result = recent[0]
        logger.info(f"Anaphora resolved: '{text}' -> {result['actual_path']} (most recent)")
        return result

    logger.warning(f"Anaphora unresolved for: '{text}'")
    return None


def inject_context(command: str) -> tuple[str, Optional[dict]]:
    """
    If the command contains anaphoric references, resolve them
    and return the enriched command + resolved context.

    Returns:
        (enriched_command, resolved_context_or_none)
    """
    resolved = resolve_anaphora(command)
    if resolved:
        return command, resolved
    return command, None
