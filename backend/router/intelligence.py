"""
RAX Confirmation Intelligence
===============================
Decides whether an action should execute silently, with spoken
confirmation, with a UI preview, or with hard blocking.
Uses confidence score + permission level + reversibility + mode.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from enum import Enum

from core.permissions import PermissionLevel, get_policy, ActionPolicy
from resolver.confidence import ConfidenceResult
from core.state import assistant_state
from core.logger import get_logger

logger = get_logger("ConfirmIntel")


class ConfirmationAction(str, Enum):
    """What the system should do before executing."""
    SILENT = "silent"               # Execute immediately, no feedback
    SPOKEN_CONFIRM = "spoken"       # TTS: "Opening Chrome." then execute
    UI_PREVIEW = "ui_preview"       # Show in UI, wait for click/voice "yes"
    HARD_BLOCK = "hard_block"       # Flash red, require explicit authorization


@dataclass
class ConfirmationDecision:
    """The result of the confirmation intelligence evaluation."""
    action: ConfirmationAction
    reason: str
    policy: ActionPolicy
    confidence: Optional[ConfidenceResult] = None


class ConfirmationIntelligence:
    """
    Decision matrix combining:
    - Permission level (1-3)
    - Confidence score
    - Action reversibility
    - Current mode
    - Whether action is routine or unusual
    """

    def evaluate(
        self,
        action_name: str,
        confidence: Optional[ConfidenceResult] = None,
    ) -> ConfirmationDecision:
        """
        Determine the confirmation level for an action.
        """
        policy = get_policy(action_name)

        # ── Level 3 (STRICT) always blocks ────────────────────────────────
        if policy.level == PermissionLevel.STRICT:
            return ConfirmationDecision(
                action=ConfirmationAction.HARD_BLOCK,
                reason=f"Strict permission required for '{action_name}'",
                policy=policy,
                confidence=confidence,
            )

        # ── Level 2 (CONFIRM) ────────────────────────────────────────────
        if policy.level == PermissionLevel.CONFIRM:
            if confidence and confidence.score >= 0.90:
                return ConfirmationDecision(
                    action=ConfirmationAction.SPOKEN_CONFIRM,
                    reason="Level 2 action with high confidence",
                    policy=policy,
                    confidence=confidence,
                )
            return ConfirmationDecision(
                action=ConfirmationAction.UI_PREVIEW,
                reason="Level 2 action requires confirmation",
                policy=policy,
                confidence=confidence,
            )

        # ── Level 1 (AUTO) with confidence ───────────────────────────────
        if confidence:
            if confidence.action == "execute":
                # High confidence: just speak the confirmation
                mode = assistant_state.mode
                if mode in ("silent", "privacy"):
                    return ConfirmationDecision(
                        action=ConfirmationAction.SILENT,
                        reason=f"Auto action, high confidence, {mode} mode",
                        policy=policy,
                        confidence=confidence,
                    )
                return ConfirmationDecision(
                    action=ConfirmationAction.SPOKEN_CONFIRM,
                    reason="Auto action with high confidence",
                    policy=policy,
                    confidence=confidence,
                )

            elif confidence.action == "confirm_and_execute":
                return ConfirmationDecision(
                    action=ConfirmationAction.SPOKEN_CONFIRM,
                    reason="Medium confidence — confirming before executing",
                    policy=policy,
                    confidence=confidence,
                )

            else:  # halt_and_ask
                return ConfirmationDecision(
                    action=ConfirmationAction.UI_PREVIEW,
                    reason="Low confidence — showing preview for user verification",
                    policy=policy,
                    confidence=confidence,
                )

        # ── Level 1 with no confidence data (direct command) ─────────────
        return ConfirmationDecision(
            action=ConfirmationAction.SILENT,
            reason="Auto action, no resolution needed",
            policy=policy,
        )


# Singleton
confirm_intel = ConfirmationIntelligence()
