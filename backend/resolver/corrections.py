"""
RAX Corrections & Learning
===========================
Handles user corrections and updates the learning graph
so RAX improves over time and never repeats mistakes.
"""

from __future__ import annotations

from typing import Optional

from memory.sqlite_manager import db
from core.logger import get_logger

logger = get_logger("Corrections")


class CorrectionEngine:
    """
    Ingests user corrections and updates ranking/learning data.
    When a user says "no, open X instead", the correction is:
    - Logged to correction_history
    - The wrong target is penalized in learn_graph
    - The correct target is boosted in learn_graph
    """

    def ingest_correction(
        self,
        original_input: str,
        failed_target: str,
        corrected_target: str,
        corrected_type: Optional[str] = None,
    ) -> None:
        """
        Process a user correction.

        Args:
            original_input: The original spoken text.
            failed_target: The path that RAX incorrectly resolved to.
            corrected_target: The path the user actually wanted.
            corrected_type: The target type (app/file/folder).
        """
        # 1. Log the correction
        db.execute_insert(
            """INSERT INTO correction_history
               (original_input, failed_target, user_corrected_target)
               VALUES (?, ?, ?)""",
            (original_input, failed_target, corrected_target),
        )

        # 2. Penalize the failed target in learn_graph
        existing_bad = db.execute(
            "SELECT decay_weight FROM learn_graph WHERE resolved_path = ?",
            (failed_target,),
        )
        if existing_bad:
            new_weight = max(existing_bad[0]["decay_weight"] - 0.2, 0.0)
            db.execute(
                "UPDATE learn_graph SET decay_weight = ? WHERE resolved_path = ?",
                (new_weight, failed_target),
            )

        # 3. Boost the corrected target in learn_graph
        phrase_key = original_input.lower().strip()
        existing_good = db.execute(
            "SELECT execution_count FROM learn_graph WHERE spoken_phrase = ?",
            (phrase_key,),
        )
        if existing_good:
            db.execute(
                """UPDATE learn_graph
                   SET resolved_path = ?, execution_count = execution_count + 2,
                       decay_weight = 1.0, last_executed = CURRENT_TIMESTAMP
                   WHERE spoken_phrase = ?""",
                (corrected_target, phrase_key),
            )
        else:
            db.execute_insert(
                """INSERT INTO learn_graph
                   (spoken_phrase, resolved_path, target_type, execution_count, decay_weight)
                   VALUES (?, ?, ?, 3, 1.0)""",
                (phrase_key, corrected_target, corrected_type),
            )

        logger.info(
            f"Correction ingested: '{original_input}' "
            f"({failed_target} → {corrected_target})"
        )

    def check_learned_shortcut(self, spoken_text: str) -> Optional[dict]:
        """
        Check if this phrase has a learned shortcut with high confidence.
        Returns the learned target if execution_count >= 3 and weight is healthy.
        """
        phrase_key = spoken_text.lower().strip()
        rows = db.execute(
            """SELECT resolved_path, target_type, execution_count, decay_weight
               FROM learn_graph
               WHERE spoken_phrase = ? AND decay_weight >= 0.5 AND execution_count >= 3""",
            (phrase_key,),
        )
        if rows:
            result = dict(rows[0])
            logger.debug(f"Learned shortcut: '{spoken_text}' -> {result['resolved_path']}")
            return result
        return None

    def record_successful_resolution(
        self,
        spoken_text: str,
        resolved_path: str,
        target_type: Optional[str] = None,
    ) -> None:
        """
        Record a successful resolution to build the learning graph.
        Called after every successful execution.
        """
        phrase_key = spoken_text.lower().strip()
        existing = db.execute(
            "SELECT execution_count FROM learn_graph WHERE spoken_phrase = ?",
            (phrase_key,),
        )
        if existing:
            db.execute(
                """UPDATE learn_graph
                   SET execution_count = execution_count + 1,
                       last_executed = CURRENT_TIMESTAMP
                   WHERE spoken_phrase = ?""",
                (phrase_key,),
            )
        else:
            db.execute_insert(
                """INSERT INTO learn_graph
                   (spoken_phrase, resolved_path, target_type)
                   VALUES (?, ?, ?)""",
                (phrase_key, resolved_path, target_type),
            )


# Singleton
corrections = CorrectionEngine()
