"""
RAX Preferences Service
=======================
Manages local user preferences and aliases stored in SQLite.
"""

from __future__ import annotations

from typing import Optional

from memory.sqlite_manager import db
from core.logger import get_logger

logger = get_logger("Preferences")


class PreferencesService:
    """Reads and writes user preferences and aliases."""

    # ── Preferences ──────────────────────────────────────────────────────────

    def get(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Get a preference value."""
        rows = db.execute("SELECT value FROM preferences WHERE key = ?", (key,))
        return rows[0]["value"] if rows else default

    def set(self, key: str, value: str) -> None:
        """Set a preference value (upsert)."""
        db.execute(
            "INSERT OR REPLACE INTO preferences (key, value) VALUES (?, ?)",
            (key, value),
        )
        logger.debug(f"Preference set: {key}={value}")

    def get_all(self) -> dict[str, str]:
        """Get all preferences as a dict."""
        rows = db.execute("SELECT key, value FROM preferences")
        return {r["key"]: r["value"] for r in rows}

    # ── Aliases ──────────────────────────────────────────────────────────────

    def set_alias(self, alias: str, target_path: str, target_type: str) -> None:
        """Create or update a user alias."""
        db.execute(
            """INSERT OR REPLACE INTO aliases (alias, target_path, target_type)
               VALUES (?, ?, ?)""",
            (alias.lower(), target_path, target_type),
        )
        logger.info(f"Alias set: '{alias}' -> {target_path}")

    def resolve_alias(self, alias: str) -> Optional[dict]:
        """Look up an alias."""
        rows = db.execute(
            "SELECT alias, target_path, target_type FROM aliases WHERE alias = ?",
            (alias.lower(),),
        )
        return dict(rows[0]) if rows else None

    def get_all_aliases(self) -> list[dict]:
        """Get all user aliases."""
        rows = db.execute("SELECT alias, target_path, target_type FROM aliases")
        return [dict(r) for r in rows]

    def remove_alias(self, alias: str) -> bool:
        """Remove an alias. Returns True if it existed."""
        rows = db.execute("SELECT 1 FROM aliases WHERE alias = ?", (alias.lower(),))
        if rows:
            db.execute("DELETE FROM aliases WHERE alias = ?", (alias.lower(),))
            return True
        return False


# Singleton
preferences = PreferencesService()
