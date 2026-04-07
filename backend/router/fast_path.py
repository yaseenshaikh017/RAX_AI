"""
RAX Fast-Path Router
=====================
The core of RAX's low-latency design.
Takes a parsed intent and routes it to the correct resolver + executor
WITHOUT touching the LLM. This path handles 80%+ of all commands.
"""

from __future__ import annotations

import time
from typing import Optional

from router.intent_parser import parse_intent, ParsedIntent, APP_ALIASES
from resolver.context_engine import inject_context, has_anaphora
from resolver.corrections import corrections
from resolver.fuzzy_indexer import indexer, IndexEntry
from resolver.confidence import confidence_engine, ConfidenceResult
from core.events import EventBus, Event, EventType
from core.logger import get_logger, new_trace_id

logger = get_logger("FastPath")


class FastPathResult:
    """Result of fast-path resolution."""

    def __init__(
        self,
        success: bool,
        intent: Optional[ParsedIntent] = None,
        resolved_entry: Optional[IndexEntry] = None,
        confidence: Optional[ConfidenceResult] = None,
        trace_id: str = "",
        latency_ms: float = 0.0,
        needs_llm: bool = False,
        context_resolved: Optional[dict] = None,
    ):
        self.success = success
        self.intent = intent
        self.resolved_entry = resolved_entry
        self.confidence = confidence
        self.trace_id = trace_id
        self.latency_ms = latency_ms
        self.needs_llm = needs_llm
        self.context_resolved = context_resolved


class FastPathRouter:
    """
    Deterministic intent routing pipeline:
    1. Parse intent via regex
    2. Check app aliases
    3. Check learned shortcuts
    4. Resolve anaphora if present
    5. Fuzzy match against index (type-aware)
    6. Score confidence
    7. Return result or escalate to LLM
    """

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus

    async def route(self, text: str) -> FastPathResult:
        """
        Attempt to route a command through the fast path.
        Returns FastPathResult indicating success or need for LLM escalation.
        """
        start = time.perf_counter()
        trace_id = new_trace_id()

        # 1. Parse intent
        intent = parse_intent(text)
        if intent is None:
            elapsed = (time.perf_counter() - start) * 1000
            logger.info(f"No fast-path match for: '{text}' ({elapsed:.1f}ms)")
            return FastPathResult(
                success=False, needs_llm=True,
                trace_id=trace_id, latency_ms=elapsed,
            )

        # ── Non-target actions (mute, undo, history, etc.) ───────────────
        if intent.action in ("mute", "sleep", "wake", "undo", "read_history", "read_screen"):
            elapsed = (time.perf_counter() - start) * 1000
            return FastPathResult(
                success=True, intent=intent,
                trace_id=trace_id, latency_ms=elapsed,
            )

        # ── Mode switch ──────────────────────────────────────────────────
        if intent.action == "switch_mode":
            elapsed = (time.perf_counter() - start) * 1000
            return FastPathResult(
                success=True, intent=intent,
                trace_id=trace_id, latency_ms=elapsed,
            )

        # ── Play / Media ─────────────────────────────────────────────────
        if intent.action == "play_media":
            elapsed = (time.perf_counter() - start) * 1000
            return FastPathResult(
                success=True, intent=intent,
                trace_id=trace_id, latency_ms=elapsed,
            )

        # ── Timer / Reminder (no resolution needed) ──────────────────────
        if intent.action in ("set_timer", "set_reminder"):
            elapsed = (time.perf_counter() - start) * 1000
            return FastPathResult(
                success=True, intent=intent,
                trace_id=trace_id, latency_ms=elapsed,
            )

        # ── For open/close/focus: resolve target ─────────────────────────
        target = intent.target
        if not target:
            elapsed = (time.perf_counter() - start) * 1000
            return FastPathResult(
                success=False, intent=intent, needs_llm=True,
                trace_id=trace_id, latency_ms=elapsed,
            )

        type_hint = intent.target_type_hint  # e.g., "app", "folder", etc.

        # 2. Check app aliases first (O(1), handles "vs code" -> "Visual Studio Code")
        alias_key = target.lower().strip()
        if alias_key in APP_ALIASES:
            canonical_name = APP_ALIASES[alias_key]
            # Look up the canonical name in the index
            entry = indexer.exact_lookup(canonical_name)
            if not entry:
                # Also try searching the index by fuzzy match filtered to apps
                app_results = indexer.search(canonical_name, limit=3, entry_type="app")
                for candidate, score in app_results:
                    if score >= 85:
                        entry = candidate
                        break
            if not entry:
                # Alias is authoritative — create a synthetic entry so the
                # actuator can open the app by canonical name even if it's
                # not in any indexed /Applications directory.
                entry = IndexEntry(
                    name=canonical_name,
                    path=canonical_name,  # actuator handles name-based open
                    entry_type="app",
                    priority=100,
                )
            elapsed = (time.perf_counter() - start) * 1000
            conf = ConfidenceResult(
                score=0.98, action="execute",
                explanation=f"App alias: '{target}' → '{canonical_name}'",
                boosted_by=["App alias match"], penalized_by=[],
            )
            logger.info(f"Alias resolved: '{target}' -> {canonical_name} ({elapsed:.1f}ms)")
            return FastPathResult(
                success=True, intent=intent, resolved_entry=entry,
                confidence=conf, trace_id=trace_id, latency_ms=elapsed,
            )

        # 3. Check learned shortcuts (O(1))
        shortcut = corrections.check_learned_shortcut(target)
        if shortcut:
            entry = IndexEntry(
                name=target,
                path=shortcut["resolved_path"],
                entry_type=shortcut.get("target_type", "app"),
                priority=100,
            )
            elapsed = (time.perf_counter() - start) * 1000
            conf = ConfidenceResult(
                score=0.95, action="execute",
                explanation="Learned shortcut (used 3+ times)",
                boosted_by=["Learned shortcut"], penalized_by=[],
            )
            return FastPathResult(
                success=True, intent=intent, resolved_entry=entry,
                confidence=conf, trace_id=trace_id, latency_ms=elapsed,
            )

        # 4. Check anaphora ("open that", "do it again")
        if has_anaphora(target):
            _, ctx = inject_context(target)
            if ctx:
                entry = IndexEntry(
                    name=ctx.get("friendly_name", target),
                    path=ctx["actual_path"],
                    entry_type=ctx["entity_type"],
                    priority=50,
                )
                elapsed = (time.perf_counter() - start) * 1000
                conf = ConfidenceResult(
                    score=0.90, action="execute",
                    explanation="Resolved from session context",
                    boosted_by=["Session context"], penalized_by=[],
                )
                return FastPathResult(
                    success=True, intent=intent, resolved_entry=entry,
                    confidence=conf, trace_id=trace_id, latency_ms=elapsed,
                    context_resolved=ctx,
                )

        # 5. Fuzzy match against the index (type-aware)
        # If the user said "vs code application", prefer apps over files/folders
        results = indexer.search(target, limit=5, entry_type=type_hint)
        if not results and type_hint:
            # Type-filtered search found nothing — fall back to unfiltered
            results = indexer.search(target, limit=5)

        if not results:
            elapsed = (time.perf_counter() - start) * 1000
            return FastPathResult(
                success=False, intent=intent, needs_llm=True,
                trace_id=trace_id, latency_ms=elapsed,
            )

        # If type_hint is "app" and we have mixed results, prefer apps
        best_entry, best_score = results[0]
        if type_hint == "app" and best_entry.entry_type != "app":
            for entry, score in results:
                if entry.entry_type == "app" and score >= best_score - 15:
                    best_entry, best_score = entry, score
                    break

        # 6. Score confidence
        conf = confidence_engine.evaluate(
            fuzz_score=best_score,
            target_name=best_entry.name,
            target_path=best_entry.path,
        )

        elapsed = (time.perf_counter() - start) * 1000
        logger.info(
            f"Fast-path resolved: '{target}' -> {best_entry.name} "
            f"(type={best_entry.entry_type}, hint={type_hint}, "
            f"conf={conf.score:.2f}, {elapsed:.1f}ms)"
        )

        return FastPathResult(
            success=True,
            intent=intent,
            resolved_entry=best_entry,
            confidence=conf,
            trace_id=trace_id,
            latency_ms=elapsed,
        )
