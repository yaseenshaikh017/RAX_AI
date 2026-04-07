"""
RAX Confidence Scoring Engine
==============================
Evaluates the confidence of a resolved match, considering fuzzy score,
context signals, usage frequency, and correction history.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from core.constants import HIGH_CONFIDENCE_THRESHOLD, MEDIUM_CONFIDENCE_THRESHOLD
from core.logger import get_logger
from memory.sqlite_manager import db

logger = get_logger("Confidence")


@dataclass
class ConfidenceResult:
    """Result of a confidence evaluation."""
    score: float                  # 0.0 to 1.0
    action: str                   # 'execute', 'confirm_and_execute', 'halt_and_ask'
    explanation: str              # Human-readable explanation of the scoring
    boosted_by: list[str]         # What factors boosted the score
    penalized_by: list[str]       # What factors penalized the score


class ConfidenceEngine:
    """
    Scores the confidence of resolved targets using:
    - Base fuzzy match score
    - World state context (is the target active/recent?)
    - Usage frequency (from learn_graph)
    - Correction penalty (was this recently corrected?)
    """

    def evaluate(
        self,
        fuzz_score: float,
        target_name: str,
        target_path: str,
        in_world_state: bool = False,
        in_session_context: bool = False,
    ) -> ConfidenceResult:
        """
        Evaluate the confidence of a match.

        Args:
            fuzz_score: Raw fuzzy match score (0-100).
            target_name: The matched target's friendly name.
            target_path: The matched target's actual path.
            in_world_state: Whether the target is currently in the world state.
            in_session_context: Whether the target is in recent session context.
        """
        base = fuzz_score / 100.0
        boosts: list[str] = []
        penalties: list[str] = []

        # ── Context Boost ────────────────────────────────────────────────────
        if in_world_state:
            base += 0.10
            boosts.append("Active in current workspace")
        if in_session_context:
            base += 0.08
            boosts.append("Recently interacted")

        # ── Usage Frequency Boost ────────────────────────────────────────────
        usage = db.execute(
            "SELECT execution_count FROM learn_graph WHERE resolved_path = ?",
            (target_path,),
        )
        if usage:
            count = usage[0]["execution_count"]
            freq_boost = min(count * 0.02, 0.10)  # Cap at +10%
            base += freq_boost
            boosts.append(f"Used {count} time(s) before")

        # ── Correction Penalty ───────────────────────────────────────────────
        corrections = db.execute(
            """SELECT COUNT(*) as cnt FROM correction_history
               WHERE failed_target = ?""",
            (target_path,),
        )
        if corrections and corrections[0]["cnt"] > 0:
            penalty = min(corrections[0]["cnt"] * 0.05, 0.15)  # Cap at -15%
            base -= penalty
            penalties.append(f"Corrected {corrections[0]['cnt']} time(s)")

        # ── Clamp ────────────────────────────────────────────────────────────
        final_score = max(0.0, min(base, 1.0))
        final_percent = final_score * 100

        # ── Decision ─────────────────────────────────────────────────────────
        if final_percent >= HIGH_CONFIDENCE_THRESHOLD:
            action = "execute"
        elif final_percent >= MEDIUM_CONFIDENCE_THRESHOLD:
            action = "confirm_and_execute"
        else:
            action = "halt_and_ask"

        # ── Build Explanation ────────────────────────────────────────────────
        parts = [f"Fuzzy match: {fuzz_score:.0f}%"]
        parts.extend(f"+{b}" for b in boosts)
        parts.extend(f"-{p}" for p in penalties)
        parts.append(f"Final: {final_percent:.1f}%")
        explanation = " → ".join(parts)

        result = ConfidenceResult(
            score=final_score,
            action=action,
            explanation=explanation,
            boosted_by=boosts,
            penalized_by=penalties,
        )
        logger.debug(f"Confidence: {target_name} -> {result.action} ({final_percent:.1f}%)")
        return result


# Singleton
confidence_engine = ConfidenceEngine()
