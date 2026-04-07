"""
RAX Execution Planner (DAG)
============================
Decomposes multi-step commands into execution graphs.
Handles "open Chrome and VS Code", "start work mode and play Spotify", etc.
"""

from __future__ import annotations

import re
import asyncio
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum

from router.intent_parser import parse_intent, ParsedIntent
from core.logger import get_logger

logger = get_logger("Planner")


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class ExecutionStep:
    """A single step in an execution plan."""
    step_id: int
    intent: ParsedIntent
    status: StepStatus = StepStatus.PENDING
    result: Optional[str] = None
    error: Optional[str] = None
    latency_ms: float = 0.0


@dataclass
class ExecutionPlan:
    """
    A directed acyclic graph of execution steps.
    For V1, we keep it simple: parallel groups executed in sequence.
    """
    steps: list[list[ExecutionStep]] = field(default_factory=list)
    plan_id: str = ""
    raw_text: str = ""

    @property
    def total_steps(self) -> int:
        return sum(len(group) for group in self.steps)

    def to_dict(self) -> dict:
        """Serialize for UI display."""
        return {
            "plan_id": self.plan_id,
            "raw_text": self.raw_text,
            "groups": [
                [
                    {
                        "step_id": s.step_id,
                        "action": s.intent.action,
                        "target": s.intent.target,
                        "status": s.status.value,
                        "error": s.error,
                    }
                    for s in group
                ]
                for group in self.steps
            ],
        }


# ── Splitters ────────────────────────────────────────────────────────────────
PARALLEL_SPLIT = re.compile(r"\s+and\s+", re.IGNORECASE)
SEQUENTIAL_SPLIT = re.compile(r"\s+then\s+", re.IGNORECASE)


class ExecutionPlanner:
    """
    Decomposes multi-command text into structured execution plans.

    Logic:
    - "X and Y" → parallel group
    - "X then Y" → sequential groups
    - "X and Y then Z" → [parallel(X,Y), sequential(Z)]
    """

    def plan(self, raw_text: str) -> ExecutionPlan:
        """
        Parse text into an ExecutionPlan.
        Returns a plan with 1+ step groups.
        """
        plan = ExecutionPlan(raw_text=raw_text)
        step_counter = 0

        # First split by "then" for sequential groups
        sequential_parts = SEQUENTIAL_SPLIT.split(raw_text)

        for seq_part in sequential_parts:
            # Within each sequential part, split by "and" for parallel tasks
            parallel_parts = PARALLEL_SPLIT.split(seq_part.strip())
            group: list[ExecutionStep] = []

            for part in parallel_parts:
                part = part.strip()
                if not part:
                    continue

                intent = parse_intent(part)
                if intent is None:
                    # Create a generic intent for LLM fallback
                    intent = ParsedIntent(
                        action="unknown",
                        target=part,
                        raw_text=part,
                        confidence=0.0,
                    )

                step_counter += 1
                group.append(
                    ExecutionStep(step_id=step_counter, intent=intent)
                )

            if group:
                plan.steps.append(group)

        logger.info(
            f"Planned: {plan.total_steps} step(s) in "
            f"{len(plan.steps)} group(s) from: '{raw_text}'"
        )
        return plan

    def is_multi_step(self, text: str) -> bool:
        """
        Check if text contains multi-step indicators.
        Only returns True if splitting actually produces multiple actionable intents.
        This prevents conversational/generative text with 'and'/'then' from being
        misclassified as multi-step commands.
        """
        if not (PARALLEL_SPLIT.search(text) or SEQUENTIAL_SPLIT.search(text)):
            return False

        # Verify at least 2 parts parse as actionable intents
        sequential_parts = SEQUENTIAL_SPLIT.split(text)
        actionable_count = 0
        for seq_part in sequential_parts:
            parallel_parts = PARALLEL_SPLIT.split(seq_part.strip())
            for part in parallel_parts:
                part = part.strip()
                if not part:
                    continue
                intent = parse_intent(part)
                if intent is not None and intent.action != "unknown":
                    actionable_count += 1

        return actionable_count >= 2


# Singleton
planner = ExecutionPlanner()
