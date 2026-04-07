"""
RAX Logger
==========
Structured JSON logging for production observability.
Console logging uses rich formatting for development.
Each log entry carries a trace UUID for end-to-end correlation.
"""

from __future__ import annotations

import logging
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from core.constants import LOG_DIR, APP_NAME


class JSONFormatter(logging.Formatter):
    """Formats log records as JSON lines for machine parsing."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }
        if hasattr(record, "trace_id"):
            entry["trace_id"] = record.trace_id
        if hasattr(record, "latency_ms"):
            entry["latency_ms"] = record.latency_ms
        if hasattr(record, "event_type"):
            entry["event_type"] = record.event_type
        if record.exc_info and record.exc_info[1]:
            entry["exception"] = str(record.exc_info[1])
        return json.dumps(entry)


class ConsoleFormatter(logging.Formatter):
    """Colored, human-readable console output."""

    COLORS = {
        "DEBUG": "\033[36m",     # Cyan
        "INFO": "\033[32m",      # Green
        "WARNING": "\033[33m",   # Yellow
        "ERROR": "\033[31m",     # Red
        "CRITICAL": "\033[35m",  # Magenta
    }
    RESET = "\033[0m"

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelname, self.RESET)
        prefix = f"{color}[{record.levelname:<8}]{self.RESET}"
        name = f"\033[90m{record.name}\033[0m"
        return f"{prefix} {name}: {record.getMessage()}"


def setup_logging(debug: bool = False) -> None:
    """
    Initialize the RAX logging system.

    - Console handler: colored, human-readable.
    - File handler: JSON structured, machine-parseable.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / f"rax_{datetime.now().strftime('%Y%m%d')}.jsonl"

    root = logging.getLogger(APP_NAME)
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    root.handlers.clear()

    # Console
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG if debug else logging.INFO)
    console.setFormatter(ConsoleFormatter())
    root.addHandler(console)

    # JSON File
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(JSONFormatter())
    root.addHandler(file_handler)

    root.info("Logging initialized", extra={"event_type": "system_boot"})


def get_logger(name: str) -> logging.Logger:
    """Get a child logger under the RAX namespace."""
    return logging.getLogger(f"{APP_NAME}.{name}")


def new_trace_id() -> str:
    """Generate a unique trace ID for correlating a single request lifecycle."""
    return uuid.uuid4().hex[:12]
