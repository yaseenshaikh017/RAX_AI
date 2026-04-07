"""
RAX SQLite Manager
==================
Manages the local-first SQLite database — the single source of truth
for history, memory, learning, undo, workflows, and telemetry.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from contextlib import contextmanager
from typing import Any, Optional

from core.constants import DB_PATH, DATA_DIR
from core.logger import get_logger

logger = get_logger("DB")

# ── Full Schema ──────────────────────────────────────────────────────────────

SCHEMA_SQL = """
-- Command & Execution History
CREATE TABLE IF NOT EXISTS command_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       DATETIME DEFAULT CURRENT_TIMESTAMP,
    trace_id        TEXT,
    raw_text        TEXT NOT NULL,
    routed_path     TEXT CHECK(routed_path IN ('fast','llm','workflow','tool')),
    intent          TEXT,
    resolved_target TEXT,
    success         BOOLEAN DEFAULT 1,
    latency_ms      REAL,
    error_message   TEXT
);

-- Resolved targets with usage tracking for adaptive learning
CREATE TABLE IF NOT EXISTS resolved_targets (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    friendly_name TEXT NOT NULL,
    actual_path   TEXT NOT NULL,
    target_type   TEXT CHECK(target_type IN ('app','file','folder','url')),
    open_count    INTEGER DEFAULT 1,
    last_opened   DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(friendly_name, actual_path)
);

-- Session context stack for anaphora resolution ("open that again")
CREATE TABLE IF NOT EXISTS session_context (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type      TEXT CHECK(entity_type IN ('app','file','folder','url')),
    friendly_name    TEXT,
    actual_path      TEXT NOT NULL,
    interaction_time DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Adaptive learning graph: spoken phrase -> resolved path shortcuts
CREATE TABLE IF NOT EXISTS learn_graph (
    spoken_phrase  TEXT PRIMARY KEY,
    resolved_path  TEXT NOT NULL,
    target_type    TEXT,
    execution_count INTEGER DEFAULT 1,
    last_executed  DATETIME DEFAULT CURRENT_TIMESTAMP,
    decay_weight   REAL DEFAULT 1.0
);

-- Correction history for self-improvement
CREATE TABLE IF NOT EXISTS correction_history (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    original_input        TEXT NOT NULL,
    failed_target         TEXT,
    user_corrected_target TEXT NOT NULL,
    timestamp             DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- World state snapshots
CREATE TABLE IF NOT EXISTS world_state_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp     DATETIME DEFAULT CURRENT_TIMESTAMP,
    active_app    TEXT,
    workspace_mode TEXT,
    open_apps_json TEXT,
    snapshot_json  TEXT
);

-- Undo stack for reversible actions
CREATE TABLE IF NOT EXISTS undo_stack (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_group_id TEXT,
    action_name        TEXT NOT NULL,
    forward_command    TEXT NOT NULL,
    reverse_command    TEXT,
    timestamp          DATETIME DEFAULT CURRENT_TIMESTAMP,
    status             TEXT DEFAULT 'available'
                       CHECK(status IN ('available','rolled_back','expired'))
);

-- Workflow bundles (reusable named macros)
CREATE TABLE IF NOT EXISTS workflow_bundles (
    bundle_id       TEXT PRIMARY KEY,
    bundle_name     TEXT NOT NULL UNIQUE,
    description     TEXT,
    raw_dag_json    TEXT NOT NULL,
    context_trigger TEXT,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_used       DATETIME
);

-- Trust & explainability audit trail
CREATE TABLE IF NOT EXISTS trust_explanations (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    command_text     TEXT,
    matched_target   TEXT,
    confidence_score REAL,
    explanation      TEXT,
    permission_level INTEGER,
    action_taken     TEXT CHECK(action_taken IN ('executed','confirmed','halted','rejected')),
    timestamp        DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Proactive suggestion rules and history
CREATE TABLE IF NOT EXISTS proactive_rules (
    rule_hash          TEXT PRIMARY KEY,
    trigger_condition  TEXT NOT NULL,
    suggested_action   TEXT NOT NULL,
    confidence_score   REAL DEFAULT 0.5,
    times_accepted     INTEGER DEFAULT 0,
    times_dismissed    INTEGER DEFAULT 0,
    last_suggested     DATETIME,
    created_at         DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- User preferences
CREATE TABLE IF NOT EXISTS preferences (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- User-defined aliases
CREATE TABLE IF NOT EXISTS aliases (
    alias       TEXT PRIMARY KEY,
    target_path TEXT NOT NULL,
    target_type TEXT CHECK(target_type IN ('app','file','folder','url')),
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Reminders
CREATE TABLE IF NOT EXISTS reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    message     TEXT NOT NULL,
    trigger_at  DATETIME NOT NULL,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    fired       BOOLEAN DEFAULT 0,
    dismissed   BOOLEAN DEFAULT 0
);

-- System telemetry for performance tracking
CREATE TABLE IF NOT EXISTS telemetry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    stage       TEXT NOT NULL,
    latency_ms  REAL NOT NULL,
    metadata    TEXT,
    timestamp   DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Mode change history
CREATE TABLE IF NOT EXISTS mode_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    from_mode   TEXT,
    to_mode     TEXT NOT NULL,
    timestamp   DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Conversation turns for memory / follow-up resolution
CREATE TABLE IF NOT EXISTS conversation_turns (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id       TEXT NOT NULL,
    turn_index       INTEGER NOT NULL,
    user_query       TEXT NOT NULL,
    assistant_answer TEXT,
    route            TEXT,
    tool_used        TEXT,
    entities_json    TEXT,
    intent_action    TEXT,
    intent_target    TEXT,
    created_at       REAL NOT NULL
);

-- Index of indexed paths
CREATE INDEX IF NOT EXISTS idx_command_history_ts ON command_history(timestamp);
CREATE INDEX IF NOT EXISTS idx_session_context_ts ON session_context(interaction_time);
CREATE INDEX IF NOT EXISTS idx_undo_stack_status ON undo_stack(status, timestamp);
CREATE INDEX IF NOT EXISTS idx_telemetry_stage ON telemetry(stage, timestamp);
CREATE INDEX IF NOT EXISTS idx_reminders_trigger ON reminders(trigger_at, fired);
CREATE INDEX IF NOT EXISTS idx_conversation_turns_session ON conversation_turns(session_id, turn_index);
"""


class DatabaseManager:
    """
    Thread-safe SQLite database manager.

    Usage:
        db = DatabaseManager()
        db.initialize()
        with db.connection() as conn:
            conn.execute("SELECT ...")
    """

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path

    def initialize(self) -> None:
        """Create database and apply full schema."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(SCHEMA_SQL)
        self._migrate()
        logger.info(f"Database initialized at {self.db_path}")

    def _migrate(self) -> None:
        """Apply incremental migrations for schema changes."""
        with self.connection() as conn:
            # Migration 1: Widen routed_path CHECK to include 'tool'.
            # SQLite cannot ALTER CHECK constraints, so we rebuild the table
            # only if the old constraint is still in place.
            try:
                conn.execute(
                    "INSERT INTO command_history (raw_text, routed_path) VALUES ('__migration_test__', 'tool')"
                )
                # If it succeeds, the constraint already allows 'tool' — clean up
                conn.execute(
                    "DELETE FROM command_history WHERE raw_text = '__migration_test__'"
                )
            except sqlite3.IntegrityError:
                # Old constraint blocks 'tool' — rebuild the table
                logger.info("Migrating command_history: adding 'tool' to routed_path")
                conn.executescript("""
                    ALTER TABLE command_history RENAME TO _command_history_old;
                    CREATE TABLE command_history (
                        id              INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp       DATETIME DEFAULT CURRENT_TIMESTAMP,
                        trace_id        TEXT,
                        raw_text        TEXT NOT NULL,
                        routed_path     TEXT CHECK(routed_path IN ('fast','llm','workflow','tool')),
                        intent          TEXT,
                        resolved_target TEXT,
                        success         BOOLEAN DEFAULT 1,
                        latency_ms      REAL,
                        error_message   TEXT
                    );
                    INSERT INTO command_history
                        SELECT * FROM _command_history_old;
                    DROP TABLE _command_history_old;
                    CREATE INDEX IF NOT EXISTS idx_command_history_ts ON command_history(timestamp);
                """)

    @contextmanager
    def connection(self):
        """Yield a connection with WAL mode and foreign keys enabled."""
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def execute(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        """Execute a query and return all results."""
        with self.connection() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchall()

    def execute_insert(self, sql: str, params: tuple = ()) -> int:
        """Execute an insert and return the last row ID."""
        with self.connection() as conn:
            cursor = conn.execute(sql, params)
            return cursor.lastrowid

    def execute_many(self, sql: str, param_list: list[tuple]) -> None:
        """Execute a batch of statements."""
        with self.connection() as conn:
            conn.executemany(sql, param_list)


# Singleton
db = DatabaseManager()
