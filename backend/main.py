"""
RAX — Local-First AI Operating Layer for macOS
================================================
Main entry point. Bootstraps all subsystems, wires up the event bus,
and runs the main orchestration loop.

Usage:
    python main.py              # Normal mode
    python main.py --debug      # Debug mode
    python main.py --text       # Text input mode (no audio)
"""

from __future__ import annotations

import asyncio
import signal
import sys
import time
from typing import Optional

# ── Core Bootstrap ───────────────────────────────────────────────────────────
from core.constants import APP_NAME, APP_VERSION
from core.config import settings
from core.logger import setup_logging, get_logger, new_trace_id
from core.events import EventBus, Event, EventType
from core.state import assistant_state, AssistantPhase

# ── Subsystems ───────────────────────────────────────────────────────────────
from memory.sqlite_manager import db
from memory.history import history
from resolver.fuzzy_indexer import indexer
from router.fast_path import FastPathRouter
from router.planner import planner
from router.intelligence import confirm_intel, ConfirmationAction
from execution.actuator import Actuator
from audio.tts import TTSEngine
from behavior.shell import behavior
from state.world_state import WorldStateEngine
from app.websocket_server import WebSocketServer
from proactive.engine import ProactiveEngine
from llm.ollama_client import ollama
from memory.conversation import conversation
from output.humanizer import humanize


logger = get_logger("Main")


class RAX:
    """
    The main RAX orchestrator.
    Wires all subsystems together via the event bus and runs the main loop.
    """

    def __init__(self, text_mode: bool = False) -> None:
        self.text_mode = text_mode

        # ── Core ─────────────────────────────────────────────────────────
        self.bus = EventBus()
        self._background_tasks: list[asyncio.Task] = []

        # ── Subsystems ───────────────────────────────────────────────────
        self.fast_path = FastPathRouter(self.bus)
        self.actuator = Actuator(self.bus)
        self.tts = TTSEngine(self.bus)
        self.world_state = WorldStateEngine(self.bus)
        self.ws_server = WebSocketServer(self.bus)
        self.proactive = ProactiveEngine(self.bus)

        # ── Wire event subscriptions ─────────────────────────────────────
        self.bus.subscribe(EventType.STT_RESULT, self._on_stt_result)
        self.bus.subscribe(EventType.SYSTEM_ERROR, self._on_system_error)

    async def _speak(self, text: str) -> None:
        """Humanize and speak (TTS) or print a response."""
        spoken = humanize(text, for_tts=True)
        if behavior.should_speak():
            await self.tts.speak(spoken)
        else:
            print(f"RAX: {text}")

    async def start(self) -> None:
        """Boot all RAX systems and enter the main loop."""
        debug = "--debug" in sys.argv or settings.debug
        setup_logging(debug=debug)

        logger.info(f"{'='*50}")
        logger.info(f"  {APP_NAME} v{APP_VERSION}")
        logger.info(f"  Local-First AI Operating Layer for macOS")
        logger.info(f"{'='*50}")

        # 1. Initialize database
        db.initialize()
        logger.info("Database initialized")

        # 2. Build search index
        indexer.build_index()

        # 3. Start WebSocket server
        await self.ws_server.start()

        # 4. Check LLM availability (awaited — must complete before ready)
        await ollama.check_availability()

        # 5. Start world state observer
        self._background_tasks.append(asyncio.create_task(self.world_state.start()))

        # 6. Start proactive engine
        self._background_tasks.append(asyncio.create_task(self.proactive.start()))

        # 7. Startup routine
        await self._startup_routine()

        # 8. Mark ready
        assistant_state.set_phase(AssistantPhase.IDLE)
        await self.bus.publish(Event(type=EventType.SYSTEM_READY, data={}))

        # 9. Enter main loop
        if self.text_mode:
            await self._text_input_loop()
        else:
            await self._audio_loop()

    async def _startup_routine(self) -> None:
        """Cinematic startup sequence."""
        greeting = behavior.get_greeting()
        if greeting and behavior.should_speak():
            await self.tts.speak(greeting)
        elif greeting:
            logger.info(f"Startup: {greeting}")

        # Try to play startup sound
        try:
            import subprocess
            # Use macOS system chime as fallback
            subprocess.run(
                ["afplay", "/System/Library/Sounds/Blow.aiff"],
                timeout=3,
                capture_output=True,
            )
        except Exception:
            pass  # No sound available, no problem

    async def _text_input_loop(self) -> None:
        """
        Interactive text input mode for development/testing.
        Bypasses audio pipeline entirely.
        """
        logger.info("Text input mode active. Type commands below.")
        print(f"\n{'─'*50}")
        print(f"  {APP_NAME} — Text Mode")
        print(f"  Type 'quit' or 'exit' to stop.")
        print(f"{'─'*50}\n")

        while True:
            try:
                user_input = await asyncio.get_event_loop().run_in_executor(
                    None, lambda: input("You: ").strip()
                )
            except (EOFError, KeyboardInterrupt):
                break

            if not user_input:
                continue
            if user_input.lower() in ("quit", "exit", "shutdown"):
                break

            # Strip wake word prefix if present
            processed = self._strip_wake_word(user_input)

            # Process through the pipeline
            await self._on_stt_result(Event(
                type=EventType.STT_RESULT,
                data={"text": processed, "source": "text"},
            ))

    async def _audio_loop(self) -> None:
        """
        Audio-based main loop.
        Runs the voice pipeline: wake word → record → STT → router.
        Falls back to idle loop if audio dependencies are missing.
        """
        from audio.pipeline import VoicePipeline

        pipeline = VoicePipeline(self.bus, tts=self.tts)
        self._voice_pipeline = pipeline

        # Start pipeline — returns immediately if deps missing
        task = asyncio.create_task(pipeline.start())
        self._background_tasks.append(task)

        # If pipeline didn't start (no deps), keep event loop alive
        # and wait for WebSocket-driven STT_RESULT events instead
        try:
            await task
        except asyncio.CancelledError:
            pass

        # Fallback: keep alive for WebSocket events
        while True:
            await asyncio.sleep(1)

    async def _on_stt_result(self, event: Event) -> None:
        """
        Main command processing pipeline.
        Called whenever speech is transcribed (or text is typed).
        """
        text = event.data.get("text", "").strip()
        if not text:
            return

        trace_id = new_trace_id()
        start = time.perf_counter()

        assistant_state.set_phase(AssistantPhase.THINKING)
        assistant_state.last_command_text = text

        logger.info(f"Processing: '{text}' [trace={trace_id}]")

        # ── Check for follow-up referencing previous turn ────────────────
        followup = conversation.resolve_followup(text)
        if followup:
            await self._handle_followup(followup, text, trace_id)
            return

        # ── Check if multi-step ──────────────────────────────────────────
        if planner.is_multi_step(text):
            await self._execute_plan(text, trace_id)
            return

        # ── Try fast-path ────────────────────────────────────────────────
        result = await self.fast_path.route(text)

        if result.success and result.intent:
            intent = result.intent

            # ── Check confirmation intelligence ──────────────────────────
            decision = confirm_intel.evaluate(
                intent.action,
                confidence=result.confidence,
            )

            if decision.action == ConfirmationAction.HARD_BLOCK:
                msg = f"Action blocked: {decision.reason}"
                logger.warning(msg)
                await self._speak(f"I can't do that automatically. {decision.reason}")
                assistant_state.set_phase(AssistantPhase.IDLE)
                return

            if decision.action == ConfirmationAction.UI_PREVIEW:
                # Show in UI and wait for confirmation
                await self.bus.publish(Event(
                    type=EventType.CONFIRMATION_REQUIRED,
                    data={
                        "action": intent.action,
                        "target": intent.target,
                        "confidence": result.confidence.score if result.confidence else 0,
                        "explanation": result.confidence.explanation if result.confidence else "",
                    },
                    trace_id=trace_id,
                ))
                assistant_state.set_phase(AssistantPhase.CONFIRMING)
                return

            # ── Execute ──────────────────────────────────────────────────
            path = result.resolved_entry.path if result.resolved_entry else None
            success, message = await self.actuator.execute(
                action=intent.action,
                target=intent.target,
                path=path,
                modifiers=intent.modifiers,
                trace_id=trace_id,
                raw_text=text,
            )

            # ── Respond ──────────────────────────────────────────────────
            _RICH_ACTIONS = {"play_media", "read_history", "switch_mode"}
            if success:
                if intent.action in _RICH_ACTIONS and message:
                    await self._speak(message)
                else:
                    confirm_text = behavior.format_confirmation(intent.action, intent.target)
                    if confirm_text:
                        await self._speak(confirm_text)
            else:
                error_text = behavior.format_error(message)
                if error_text:
                    await self._speak(error_text)

            # ── Record conversation turn ────────────────────────────────
            conversation.record_turn(
                user_query=text,
                assistant_answer=message or "",
                route="fast",
                intent_action=intent.action,
                intent_target=intent.target or "",
            )

            # ── Log trust explanation ────────────────────────────────────
            if result.confidence:
                history.log_trust_explanation(
                    command_text=text,
                    matched_target=path or intent.target or "",
                    confidence_score=result.confidence.score,
                    explanation=result.confidence.explanation,
                    permission_level=decision.policy.level.value,
                    action_taken="executed" if success else "failed",
                )

        elif result.needs_llm:
            # ── Fall back to local LLM ───────────────────────────────────
            await self._handle_llm_fallback(text, trace_id)

        elapsed = (time.perf_counter() - start) * 1000
        history.log_telemetry("full_pipeline", elapsed)
        assistant_state.set_phase(AssistantPhase.IDLE)

    async def _execute_plan(self, text: str, trace_id: str) -> None:
        """Execute a multi-step plan."""
        plan = planner.plan(text)

        await self.bus.publish(Event(
            type=EventType.PLAN_GENERATED,
            data=plan.to_dict(),
            trace_id=trace_id,
        ))

        for group_idx, group in enumerate(plan.steps):
            tasks = []
            for step in group:
                intent = step.intent
                if intent.action == "unknown":
                    continue

                # Resolve target through fast-path
                fast_result = await self.fast_path.route(step.intent.raw_text)
                path = fast_result.resolved_entry.path if fast_result.resolved_entry else None

                tasks.append(
                    self.actuator.execute(
                        action=intent.action,
                        target=intent.target,
                        path=path,
                        trace_id=trace_id,
                        raw_text=intent.raw_text,
                    )
                )

            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

        await self._speak(behavior.format_confirmation("workflow"))
        assistant_state.set_phase(AssistantPhase.IDLE)

    async def _handle_followup(self, followup: dict, text: str, trace_id: str) -> None:
        """Handle a follow-up question that references the previous turn."""
        ftype = followup["type"]
        last_answer = followup["last_answer"]
        last_query = followup["last_query"]

        # ── "repeat" — just re-speak the last answer ────────────────────
        if ftype == "repeat":
            if last_answer:
                response = last_answer
            else:
                response = "I don't have a previous response to repeat."

        # ── "act_on_last" — re-execute with the last target ─────────────
        elif ftype == "act_on_last":
            target = followup.get("last_target") or (
                followup["last_entities"][0] if followup.get("last_entities") else None
            )
            if target:
                # Route "open <target>" through the normal pipeline
                synthetic = f"open {target}"
                await self._on_stt_result(Event(
                    type=EventType.STT_RESULT,
                    data={"text": synthetic, "source": "followup"},
                ))
                return
            response = "I'm not sure what to open. Can you be more specific?"

        # ── "what_about" — same tool/route, different entity ────────────
        elif ftype == "what_about" and followup.get("entity"):
            entity = followup["entity"]
            last_tool = followup.get("last_tool", "")
            if last_tool == "weather":
                synthetic = f"weather in {entity}"
            elif last_tool == "price":
                synthetic = f"price of {entity}"
            elif last_tool == "news":
                synthetic = f"news about {entity}"
            else:
                synthetic = entity
            await self._on_stt_result(Event(
                type=EventType.STT_RESULT,
                data={"text": synthetic, "source": "followup"},
            ))
            return

        # ── "elaborate", "why", "summarize" — send to LLM with context ─
        else:
            if not last_answer:
                response = "I don't have a previous response to expand on."
            else:
                prompt_map = {
                    "elaborate": f"The user previously asked: \"{last_query}\"\nYou answered: \"{last_answer}\"\n\nThe user now asks for more detail. Elaborate on your previous answer.",
                    "why": f"The user previously asked: \"{last_query}\"\nYou answered: \"{last_answer}\"\n\nThe user asks \"why\". Explain the reasoning behind your previous answer.",
                    "summarize": f"The user previously asked: \"{last_query}\"\nYou answered: \"{last_answer}\"\n\nSummarize this in 1-2 short sentences.",
                    "what_about": f"The user previously asked: \"{last_query}\"\nYou answered: \"{last_answer}\"\n\nNow they ask: \"{text}\". Answer in the same style.",
                }
                prompt = prompt_map.get(ftype, prompt_map["elaborate"])
                response = await ollama.generate(prompt)
                if not response:
                    response = last_answer  # Fallback: just repeat

        await self._speak(response)

        conversation.record_turn(
            user_query=text,
            assistant_answer=response,
            route="llm" if ftype in ("elaborate", "why", "summarize") else "fast",
        )
        assistant_state.set_phase(AssistantPhase.IDLE)

    async def _handle_llm_fallback(self, text: str, trace_id: str) -> None:
        """Handle commands that need LLM reasoning, with graceful local fallback."""
        from router.fallback import try_local_fallback

        # ── 1. Try lightweight local fallback first ──────────────────────
        local_response = try_local_fallback(text)
        if local_response:
            await self._speak(local_response)

            conversation.record_turn(
                user_query=text, assistant_answer=local_response,
                route="local_fallback",
            )
            history.log_command(
                raw_text=text,
                routed_path="fast",
                trace_id=trace_id,
                intent="local_fallback",
                success=True,
            )
            return

        # ── 2. Try internet tools for live-data queries ──────────────────
        from tools.tool_router import tool_router
        tool_response = await tool_router.try_tool(text)
        if tool_response:
            # Detect which tool was used for follow-up resolution
            tool_name = self._detect_tool_name(text)

            await self._speak(tool_response)

            conversation.record_turn(
                user_query=text, assistant_answer=tool_response,
                route="tool", tool_used=tool_name,
            )
            history.log_command(
                raw_text=text,
                routed_path="tool",
                trace_id=trace_id,
                intent="live_data",
                success=True,
            )
            return

        # ── 3. Try Ollama for complex queries ────────────────────────────
        ws = self.world_state.get_state()
        context_parts = [f"Active app: {ws.active_app}", f"Mode: {ws.current_mode}"]

        # Inject conversation history for continuity
        conv_context = conversation.build_llm_context(limit=5)
        if conv_context:
            context_parts.append(f"Conversation history:\n{conv_context}")

        context = "\n".join(context_parts)

        response = await ollama.generate(text, context=context)
        if response:
            await self._speak(response)

            conversation.record_turn(
                user_query=text, assistant_answer=response,
                route="llm",
            )
            history.log_command(
                raw_text=text,
                routed_path="llm",
                trace_id=trace_id,
                intent="conversation",
                success=True,
            )
            return

        # ── 4. Graceful final fallback (no Ollama, no local match) ───────
        status_hint = ollama.get_status_summary()
        fallback = (
            f"I don't have a built-in answer for that. "
            f"{status_hint}. "
            f"Try a command like 'open Chrome' or say 'help' to see what I can do."
        )
        await self._speak(fallback)

        conversation.record_turn(
            user_query=text, assistant_answer=fallback,
            route="local_fallback",
        )

    async def _on_system_error(self, event: Event) -> None:
        """Handle system-level errors."""
        error = event.data.get("error", "Unknown error")
        logger.error(f"System error: {error}")
        assistant_state.error_message = error

    @staticmethod
    def _detect_tool_name(text: str) -> str:
        """Detect which web tool a query will hit, for conversation memory."""
        t = text.lower()
        if any(w in t for w in ("weather", "temperature", "forecast")):
            return "weather"
        if any(w in t for w in ("price", "stock", "crypto", "share", "trading")):
            return "price"
        if any(w in t for w in ("news", "headlines", "happening")):
            return "news"
        return "search"

    @staticmethod
    def _strip_wake_word(text: str) -> str:
        """Remove wake word prefix from text."""
        prefixes = ["rax,", "rax ", "hey rax,", "hey rax "]
        text_lower = text.lower()
        for prefix in prefixes:
            if text_lower.startswith(prefix):
                return text[len(prefix):].strip()
        return text

    async def shutdown(self) -> None:
        """Graceful shutdown of all systems."""
        logger.info("Shutting down RAX...")
        await self.bus.publish(Event(type=EventType.SYSTEM_SHUTDOWN, data={}))

        await self.world_state.stop()
        await self.proactive.stop()
        await self.ws_server.stop()
        if hasattr(self, '_voice_pipeline'):
            await self._voice_pipeline.stop()

        # Cancel all tracked background tasks
        for task in self._background_tasks:
            if not task.done():
                task.cancel()
        if self._background_tasks:
            await asyncio.gather(*self._background_tasks, return_exceptions=True)
        self._background_tasks.clear()

        self.bus.clear()

        logger.info("RAX shutdown complete")


# ── Entry Point ──────────────────────────────────────────────────────────────

def main() -> None:
    """Main entry point."""
    text_mode = "--text" in sys.argv
    rax = RAX(text_mode=text_mode)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    # Signal handling for graceful shutdown
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.ensure_future(rax.shutdown()))

    try:
        loop.run_until_complete(rax.start())
    except KeyboardInterrupt:
        loop.run_until_complete(rax.shutdown())
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        loop.run_until_complete(rax.shutdown())
    finally:
        # Cancel any remaining tasks on the loop
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        loop.close()


if __name__ == "__main__":
    main()
