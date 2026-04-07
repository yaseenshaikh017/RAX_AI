"""
RAX Ollama Client
==================
Local LLM reasoning via Ollama. Used only when the fast-path
router cannot handle the command (ambiguous, conversational, complex).

Provides robust readiness detection with distinct states:
- NOT_INSTALLED: Ollama binary not found
- SERVER_DOWN:   Ollama installed but server not running
- MODEL_MISSING: Server running but configured model not available
- READY:         Server running, model validated, reasoning available
"""

from __future__ import annotations

import asyncio
import json
import shutil
import time
from enum import Enum
from typing import Optional, AsyncIterator

from core.config import settings
from core.logger import get_logger
from memory.history import history
from behavior.shell import behavior

logger = get_logger("Ollama")


class OllamaState(str, Enum):
    """Discrete readiness states for the Ollama integration."""
    UNCHECKED = "unchecked"
    NOT_INSTALLED = "not_installed"
    SERVER_DOWN = "server_down"
    MODEL_MISSING = "model_missing"
    READY = "ready"


class OllamaClient:
    """
    Async client for local Ollama LLM inference.
    Supports both streaming and non-streaming generation.

    Requires Ollama running: `ollama serve`
    And a model pulled: e.g., `ollama pull qwen2.5-coder:7b-instruct-q4_K_M`
    """

    def __init__(self) -> None:
        self._state: OllamaState = OllamaState.UNCHECKED
        self._active_model: Optional[str] = None
        self._available_models: list[str] = []
        self._last_check: float = 0
        self._check_interval: float = 60.0  # Re-check every 60s if unavailable

    @property
    def is_ready(self) -> bool:
        return self._state == OllamaState.READY

    @property
    def state(self) -> OllamaState:
        return self._state

    @property
    def active_model(self) -> Optional[str]:
        return self._active_model

    async def check_availability(self) -> bool:
        """
        Check Ollama readiness with precise state detection:
        1. Is the binary installed?
        2. Is the API server reachable?
        3. Is the configured model available locally?
        4. If not, can we auto-select a fallback model?
        """
        self._last_check = time.time()

        # ── Step 1: Check if Ollama binary exists ────────────────────────
        if not shutil.which("ollama"):
            self._state = OllamaState.NOT_INSTALLED
            logger.warning(
                "Ollama binary not found in PATH. "
                "Install from https://ollama.ai — LLM reasoning disabled."
            )
            return False

        # ── Step 2: Check API reachability ───────────────────────────────
        try:
            import httpx
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    f"{settings.ollama_base_url}/api/tags",
                    timeout=5,
                )
                if resp.status_code != 200:
                    self._state = OllamaState.SERVER_DOWN
                    logger.warning(
                        f"Ollama API returned status {resp.status_code}. "
                        f"Is 'ollama serve' running? LLM reasoning disabled."
                    )
                    return False

                # Parse available models
                data = resp.json()
                self._available_models = [
                    m["name"] for m in data.get("models", [])
                ]

        except httpx.ConnectError:
            self._state = OllamaState.SERVER_DOWN
            logger.warning(
                f"Connection refused at {settings.ollama_base_url}. "
                f"Start the server with 'ollama serve'. LLM reasoning disabled."
            )
            return False
        except httpx.TimeoutException:
            self._state = OllamaState.SERVER_DOWN
            logger.warning(
                f"Timeout connecting to Ollama at {settings.ollama_base_url}. "
                f"Server may be overloaded. LLM reasoning disabled."
            )
            return False
        except Exception as e:
            self._state = OllamaState.SERVER_DOWN
            err_type = type(e).__name__
            logger.warning(
                f"Cannot reach Ollama at {settings.ollama_base_url} "
                f"({err_type}: {e}). Is 'ollama serve' running? "
                f"LLM reasoning disabled."
            )
            return False

        # ── Step 3: Validate configured model ────────────────────────────
        configured = settings.ollama_model
        if configured in self._available_models:
            self._active_model = configured
            self._state = OllamaState.READY
            logger.info(
                f"Ollama ready — using model '{configured}' "
                f"({len(self._available_models)} model(s) available)"
            )
            return True

        # ── Step 4: Configured model missing — try auto-fallback ─────────
        logger.warning(
            f"Configured model '{configured}' not found locally. "
            f"Available models: {self._available_models}"
        )

        if self._available_models:
            # Prefer smaller / quantized models for lower latency
            def _model_sort_key(name: str) -> tuple:
                n = name.lower()
                # Prefer quantized (q4, q5, etc.) over full-precision
                has_quant = 1 if any(q in n for q in ("q4_", "q5_", "q8_", "q3_")) else 0
                # Prefer instruct-tuned models
                has_instruct = 1 if "instruct" in n else 0
                # Use name length as tiebreaker (shorter = more common default)
                return (-has_quant, -has_instruct, len(name))

            sorted_models = sorted(self._available_models, key=_model_sort_key)
            fallback = sorted_models[0]
            self._active_model = fallback
            self._state = OllamaState.READY
            logger.info(
                f"Auto-selected fallback model: '{fallback}'. "
                f"Set RAX_OLLAMA_MODEL={fallback} in .env to silence this warning."
            )
            return True

        # No models at all
        self._state = OllamaState.MODEL_MISSING
        logger.warning(
            f"Ollama server is running but no models are installed. "
            f"Pull a model: ollama pull qwen2.5-coder:7b-instruct-q4_K_M"
        )
        return False

    async def _ensure_ready(self) -> bool:
        """
        Ensure Ollama is ready, with lazy re-checking when previously unavailable.
        """
        if self._state == OllamaState.READY:
            return True

        # If unchecked, always check
        if self._state == OllamaState.UNCHECKED:
            return await self.check_availability()

        # If previously unavailable, re-check after interval (server may have started)
        elapsed = time.time() - self._last_check
        if elapsed >= self._check_interval:
            logger.debug("Re-checking Ollama availability...")
            return await self.check_availability()

        return False

    async def generate(
        self,
        user_message: str,
        context: Optional[str] = None,
    ) -> Optional[str]:
        """
        Generate a response from the local LLM.

        Args:
            user_message: The user's query or command.
            context: Optional context string (history, world state).

        Returns:
            Generated text, or None if unavailable.
        """
        if not await self._ensure_ready():
            return None

        model = self._active_model
        system_prompt = behavior.get_llm_system_prompt()
        if context:
            system_prompt += f"\n\nCurrent context:\n{context}"

        start = time.perf_counter()
        try:
            import httpx
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    f"{settings.ollama_base_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": user_message,
                        "system": system_prompt,
                        "stream": False,
                    },
                    timeout=settings.ollama_timeout,
                )

                if resp.status_code == 200:
                    data = resp.json()
                    text = data.get("response", "").strip()
                    elapsed = (time.perf_counter() - start) * 1000

                    logger.info(
                        f"LLM responded ({model}) in {elapsed:.0f}ms: "
                        f"'{text[:80]}'"
                    )
                    history.log_telemetry("llm", elapsed)
                    return text
                elif resp.status_code == 404:
                    body = resp.text[:200]
                    logger.error(
                        f"Model '{model}' not found by Ollama (404): {body}. "
                        f"It may have been removed. Will re-check on next request."
                    )
                    self._state = OllamaState.MODEL_MISSING
                    self._active_model = None
                    return None
                else:
                    body = resp.text[:200]
                    logger.error(
                        f"Ollama API error {resp.status_code} with model '{model}': "
                        f"{body}"
                    )
                    return None

        except httpx.ConnectError as e:
            elapsed = (time.perf_counter() - start) * 1000
            logger.error(
                f"Connection refused after {elapsed:.0f}ms — "
                f"Ollama server appears to have stopped. ({e})"
            )
            self._state = OllamaState.SERVER_DOWN
            return None
        except httpx.TimeoutException as e:
            elapsed = (time.perf_counter() - start) * 1000
            logger.error(
                f"Ollama request timed out after {elapsed:.0f}ms "
                f"(limit: {settings.ollama_timeout}s). "
                f"Model '{model}' may need more time or the server is overloaded."
            )
            # Don't mark server down for timeout — it's still running, just slow
            return None
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            err_type = type(e).__name__
            logger.error(
                f"Ollama request failed after {elapsed:.0f}ms "
                f"({err_type}: {e})"
            )
            self._state = OllamaState.SERVER_DOWN
            return None

    async def generate_stream(
        self,
        user_message: str,
        context: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Stream tokens from the local LLM."""
        if not await self._ensure_ready():
            return

        model = self._active_model
        system_prompt = behavior.get_llm_system_prompt()
        if context:
            system_prompt += f"\n\nCurrent context:\n{context}"

        try:
            import httpx
            async with httpx.AsyncClient() as client:
                async with client.stream(
                    "POST",
                    f"{settings.ollama_base_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": user_message,
                        "system": system_prompt,
                        "stream": True,
                    },
                    timeout=settings.ollama_timeout,
                ) as resp:
                    async for line in resp.aiter_lines():
                        if line:
                            data = json.loads(line)
                            token = data.get("response", "")
                            if token:
                                yield token
                            if data.get("done", False):
                                break
        except httpx.ConnectError:
            logger.error("Ollama streaming failed: connection refused (server down?)")
            self._state = OllamaState.SERVER_DOWN
        except httpx.TimeoutException:
            logger.error("Ollama streaming timed out")
        except Exception as e:
            err_type = type(e).__name__
            logger.error(f"Ollama streaming error ({err_type}): {e}")
            self._state = OllamaState.SERVER_DOWN

    def get_status_summary(self) -> str:
        """Return a human-readable status string for diagnostics."""
        if self._state == OllamaState.READY:
            return f"Ollama ready (model: {self._active_model})"
        elif self._state == OllamaState.SERVER_DOWN:
            return "Ollama server not running — start with 'ollama serve'"
        elif self._state == OllamaState.MODEL_MISSING:
            return (
                "Ollama running but no models installed — "
                "run 'ollama pull qwen2.5-coder:7b-instruct-q4_K_M'"
            )
        elif self._state == OllamaState.NOT_INSTALLED:
            return "Ollama not installed — visit https://ollama.ai"
        else:
            return "Ollama status unknown"


# Singleton
ollama = OllamaClient()
