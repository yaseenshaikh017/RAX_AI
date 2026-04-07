"""
RAX History Service
===================
Records and queries command history, session context, and execution logs.
"""

from __future__ import annotations

from typing import Optional
from datetime import datetime, timezone

from memory.sqlite_manager import db
from core.logger import get_logger

logger = get_logger("History")


class HistoryService:
    """Records command execution history and session context."""

    def log_command(
        self,
        raw_text: str,
        routed_path: str,
        trace_id: Optional[str] = None,
        intent: Optional[str] = None,
        resolved_target: Optional[str] = None,
        success: bool = True,
        latency_ms: Optional[float] = None,
        error_message: Optional[str] = None,
    ) -> int:
        """Log a completed command to history."""
        return db.execute_insert(
            """INSERT INTO command_history
               (trace_id, raw_text, routed_path, intent, resolved_target,
                success, latency_ms, error_message)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (trace_id, raw_text, routed_path, intent, resolved_target,
             success, latency_ms, error_message),
        )

    def push_context(
        self,
        entity_type: str,
        actual_path: str,
        friendly_name: Optional[str] = None,
    ) -> None:
        """Push an entity onto the session context stack for anaphora support."""
        db.execute_insert(
            """INSERT INTO session_context (entity_type, friendly_name, actual_path)
               VALUES (?, ?, ?)""",
            (entity_type, friendly_name, actual_path),
        )
        # Keep only last 20 context entries
        db.execute(
            """DELETE FROM session_context
               WHERE id NOT IN (
                   SELECT id FROM session_context ORDER BY id DESC LIMIT 20
               )""",
        )

    def get_recent_context(self, limit: int = 5) -> list[dict]:
        """Get the most recent session context entries."""
        rows = db.execute(
            """SELECT entity_type, friendly_name, actual_path, interaction_time
               FROM session_context ORDER BY id DESC LIMIT ?""",
            (limit,),
        )
        return [dict(r) for r in rows]

    def get_last_context_by_type(self, entity_type: str) -> Optional[dict]:
        """Get the last context entry for a given entity type."""
        rows = db.execute(
            """SELECT entity_type, friendly_name, actual_path
               FROM session_context
               WHERE entity_type = ?
               ORDER BY id DESC LIMIT 1""",
            (entity_type,),
        )
        return dict(rows[0]) if rows else None

    def get_recent_commands(self, limit: int = 10) -> list[dict]:
        """Get recent command history."""
        rows = db.execute(
            """SELECT timestamp, raw_text, routed_path, intent, resolved_target,
                      success, latency_ms
               FROM command_history ORDER BY id DESC LIMIT ?""",
            (limit,),
        )
        return [dict(r) for r in rows]

    def update_resolved_target(
        self, friendly_name: str, actual_path: str, target_type: str
    ) -> None:
        """Update or insert a resolved target for adaptive ranking."""
        existing = db.execute(
            "SELECT id, open_count FROM resolved_targets WHERE friendly_name=? AND actual_path=?",
            (friendly_name, actual_path),
        )
        if existing:
            db.execute(
                """UPDATE resolved_targets
                   SET open_count = open_count + 1, last_opened = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (existing[0]["id"],),
            )
        else:
            db.execute_insert(
                """INSERT INTO resolved_targets (friendly_name, actual_path, target_type)
                   VALUES (?, ?, ?)""",
                (friendly_name, actual_path, target_type),
            )

    def log_trust_explanation(
        self,
        command_text: str,
        matched_target: str,
        confidence_score: float,
        explanation: str,
        permission_level: int,
        action_taken: str,
    ) -> None:
        """Log a trust/explainability record."""
        db.execute_insert(
            """INSERT INTO trust_explanations
               (command_text, matched_target, confidence_score, explanation,
                permission_level, action_taken)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (command_text, matched_target, confidence_score, explanation,
             permission_level, action_taken),
        )

    def log_telemetry(self, stage: str, latency_ms: float, metadata: Optional[str] = None) -> None:
        """Log a performance telemetry entry."""
        db.execute_insert(
            "INSERT INTO telemetry (stage, latency_ms, metadata) VALUES (?, ?, ?)",
            (stage, latency_ms, metadata),
        )


# Singleton
history = HistoryService()
