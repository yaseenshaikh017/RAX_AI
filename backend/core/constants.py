"""
RAX Constants
=============
Central location for all magic numbers, paths, and static values.
Nothing here should depend on runtime configuration.
"""

from pathlib import Path

# ── Identity ──────────────────────────────────────────────────────────────────
APP_NAME = "RAX"
APP_VERSION = "0.1.0"
APP_DESCRIPTION = "Local-first AI operating layer for macOS"

# ── Paths ─────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent  # RAX/
BACKEND_ROOT = PROJECT_ROOT / "backend"
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "rax.db"
LOG_DIR = PROJECT_ROOT / "logs"
ASSETS_DIR = PROJECT_ROOT / "assets"
SOUNDS_DIR = ASSETS_DIR / "sounds"

# ── Audio ─────────────────────────────────────────────────────────────────────
SAMPLE_RATE = 16000
AUDIO_CHANNELS = 1
AUDIO_CHUNK_MS = 30          # Duration of each audio chunk in milliseconds
VAD_SILENCE_THRESHOLD_MS = 800  # Silence duration to end utterance

# ── Resolver ──────────────────────────────────────────────────────────────────
FUZZY_MATCH_THRESHOLD = 70   # Minimum score for fuzzy matching acceptance
HIGH_CONFIDENCE_THRESHOLD = 85  # Auto-exec without confirm
MEDIUM_CONFIDENCE_THRESHOLD = 70  # Execute with spoken confirmation
INDEX_SCAN_DIRS = [
    "/Applications",
    "/System/Applications",
    "~/Desktop",
    "~/Downloads",
    "~/Documents",
    "~/Projects",
]
MAX_INDEX_DEPTH = 4          # Max directory depth for file indexing

# ── Performance ───────────────────────────────────────────────────────────────
WORLD_STATE_POLL_INTERVAL_S = 1.0
PROACTIVE_ENGINE_INTERVAL_S = 60.0
EVENT_BUS_MAX_QUEUE_SIZE = 500

# ── Undo ──────────────────────────────────────────────────────────────────────
UNDO_EXPIRY_SECONDS = 300    # 5 minutes
MAX_UNDO_STACK_SIZE = 50

# ── WebSocket ─────────────────────────────────────────────────────────────────
WS_HOST = "127.0.0.1"
WS_PORT = 8765

# ── Default Modes ─────────────────────────────────────────────────────────────
AVAILABLE_MODES = ["default", "work", "study", "night", "privacy", "silent"]
DEFAULT_MODE = "default"
