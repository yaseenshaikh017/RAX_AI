"""
RAX Undo Manager
================
Tracks reversible actions and provides rollback capability.
Every modifying action generates a forward/reverse command pair
stored in the undo stack.
"""

from __future__ import annotations

import os
import shutil
from typing import Optional
from datetime import datetime, timezone

from memory.sqlite_manager import db
from core.constants import UNDO_EXPIRY_SECONDS, MAX_UNDO_STACK_SIZE
from core.logger import get_logger

logger = get_logger("UndoManager")


# ── Reverse Operation Mapping ────────────────────────────────────────────────
# Maps action names to functions that generate the reverse operation

REVERSE_GENERATORS = {
    "open_app": lambda fwd: {
        "action": "close_app",
        "target": fwd.get("target", ""),
    },
    "close_app": lambda fwd: {
        "action": "open_app",
        "target": fwd.get("target", ""),
    },
    "create_folder": lambda fwd: {
        "action": "delete_folder",
        "target": fwd.get("target", ""),
    },
    "move_file": lambda fwd: {
        "action": "move_file",
        "source": fwd.get("destination", ""),
        "destination": fwd.get("source", ""),
    },
    "rename_file": lambda fwd: {
        "action": "rename_file",
        "source": fwd.get("destination", ""),
        "destination": fwd.get("source", ""),
    },
}


class UndoManager:
    """
    Manages the undo stack for reversible actions.
    Provides push, pop, and expiry management.
    """

    def push(
        self,
        action_name: str,
        forward_command: dict,
        execution_group_id: Optional[str] = None,
    ) -> bool:
        """
        Push a reversible action onto the undo stack.
        Returns True if the action was registered as undoable.
        """
        reverse_gen = REVERSE_GENERATORS.get(action_name)
        if not reverse_gen:
            logger.debug(f"No reverse mapping for '{action_name}' — not undoable")
            return False

        reverse_command = reverse_gen(forward_command)

        db.execute_insert(
            """INSERT INTO undo_stack
               (execution_group_id, action_name, forward_command, reverse_command, status)
               VALUES (?, ?, ?, ?, 'available')""",
            (
                execution_group_id,
                action_name,
                str(forward_command),
                str(reverse_command),
            ),
        )

        # Trim old entries beyond max size
        db.execute(
            """DELETE FROM undo_stack
               WHERE id NOT IN (
                   SELECT id FROM undo_stack ORDER BY id DESC LIMIT ?
               )""",
            (MAX_UNDO_STACK_SIZE,),
        )

        logger.info(f"Undo registered: {action_name}")
        return True

    def pop(self) -> Optional[dict]:
        """
        Pop the most recent undoable action from the stack.
        Returns the reverse command dict, or None if stack is empty.
        """
        rows = db.execute(
            """SELECT id, action_name, reverse_command
               FROM undo_stack
               WHERE status = 'available'
               ORDER BY id DESC LIMIT 1""",
        )
        if not rows:
            logger.info("Undo stack empty")
            return None

        row = rows[0]
        # Mark as rolled back
        db.execute(
            "UPDATE undo_stack SET status = 'rolled_back' WHERE id = ?",
            (row["id"],),
        )

        # Parse the stored reverse command
        import ast
        try:
            reverse_cmd = ast.literal_eval(row["reverse_command"])
        except (ValueError, SyntaxError):
            reverse_cmd = {"action": "unknown", "error": "Failed to parse reverse command"}

        logger.info(f"Undo popped: {row['action_name']} -> {reverse_cmd}")
        return reverse_cmd

    def get_recent_undoable(self, limit: int = 5) -> list[dict]:
        """Get recent undoable actions for UI display."""
        rows = db.execute(
            """SELECT id, action_name, forward_command, timestamp
               FROM undo_stack
               WHERE status = 'available'
               ORDER BY id DESC LIMIT ?""",
            (limit,),
        )
        return [dict(r) for r in rows]

    def expire_old_entries(self) -> int:
        """Mark entries older than UNDO_EXPIRY_SECONDS as expired."""
        result = db.execute(
            """UPDATE undo_stack
               SET status = 'expired'
               WHERE status = 'available'
               AND timestamp < datetime('now', ? || ' seconds')
               RETURNING id""",
            (f"-{UNDO_EXPIRY_SECONDS}",),
        )
        count = len(result)
        if count:
            logger.debug(f"Expired {count} undo entries")
        return count


# Singleton
undo_manager = UndoManager()
