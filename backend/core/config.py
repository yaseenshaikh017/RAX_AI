"""
RAX Configuration
=================
Runtime configuration loaded from environment variables and .env file.
Uses pydantic-settings for validation and type safety.
"""

from __future__ import annotations
import os
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings
from pydantic import Field

from core.constants import (
    DATA_DIR, DB_PATH, LOG_DIR, WS_PORT, DEFAULT_MODE,
    SAMPLE_RATE, FUZZY_MATCH_THRESHOLD, HIGH_CONFIDENCE_THRESHOLD,
)


class RAXSettings(BaseSettings):
    """All runtime-configurable settings for RAX."""

    # ── General ───────────────────────────────────────────────────────────────
    debug: bool = Field(default=False, description="Enable debug logging")
    default_mode: str = Field(default=DEFAULT_MODE)

    # ── Audio ─────────────────────────────────────────────────────────────────
    sample_rate: int = Field(default=SAMPLE_RATE)
    wake_word_sensitivity: float = Field(default=0.5, ge=0.0, le=1.0)
    wake_phrase: str = Field(default="rax")

    # ── STT ───────────────────────────────────────────────────────────────────
    stt_model_size: str = Field(
        default="base",
        description="Whisper model size: tiny, base, small, medium, large-v3",
    )
    stt_device: str = Field(default="auto", description="cpu or auto")
    stt_compute_type: str = Field(default="int8")

    # ── TTS ───────────────────────────────────────────────────────────────────
    tts_engine: str = Field(default="macos", description="macos or piper")
    tts_voice: str = Field(default="Daniel", description="macOS voice name")
    tts_rate: int = Field(default=200, description="Words per minute for macOS say")

    # ── LLM (Ollama) ──────────────────────────────────────────────────────────
    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_model: str = Field(default="qwen2.5-coder:7b-instruct-q4_K_M")
    ollama_timeout: int = Field(default=120)

    # ── Resolver ──────────────────────────────────────────────────────────────
    fuzzy_threshold: int = Field(default=FUZZY_MATCH_THRESHOLD)
    high_confidence: int = Field(default=HIGH_CONFIDENCE_THRESHOLD)

    # ── Paths ─────────────────────────────────────────────────────────────────
    data_dir: Path = Field(default=DATA_DIR)
    db_path: Path = Field(default=DB_PATH)
    log_dir: Path = Field(default=LOG_DIR)

    # ── WebSocket ─────────────────────────────────────────────────────────────
    ws_port: int = Field(default=WS_PORT)

    # ── Proactive ─────────────────────────────────────────────────────────────
    proactive_enabled: bool = Field(default=False)
    proactive_max_per_hour: int = Field(default=2)

    # ── Privacy ───────────────────────────────────────────────────────────────
    history_enabled: bool = Field(default=True)
    vision_enabled: bool = Field(default=False)

    model_config = {
        "env_prefix": "RAX_",
        "env_file": str(Path(__file__).resolve().parent.parent.parent / ".env"),
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


# Singleton instance
settings = RAXSettings()
