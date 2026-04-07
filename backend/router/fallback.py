"""
RAX Local Fallback Handler
===========================
Lightweight deterministic response handler for basic conversational inputs
when Ollama is unavailable. Handles greetings, meta-questions, help,
and acknowledgements without any LLM dependency.

Normalization:
- strips punctuation noise
- normalizes casing
- tolerates doubled letters ("wwhhat")
- splits compound sentences ("Hi, what is your name?")
"""

from __future__ import annotations

import re
import random
from typing import Optional

from core.constants import APP_NAME, APP_VERSION
from core.logger import get_logger

logger = get_logger("Fallback")


# ── Input Normalization ──────────────────────────────────────────────────────

def _normalize(text: str) -> str:
    """
    Normalize input for more robust matching.
    - lowercase
    - collapse doubled letters ("wwhhat" -> "what")
    - strip leading/trailing punctuation noise
    - collapse whitespace
    """
    s = text.strip().lower()
    # Collapse doubled letters (e.g., "wwhhat" -> "what", "hiii" -> "hi")
    s = re.sub(r"(.)\1{2,}", r"\1", s)  # 3+ repeats -> 1
    s = re.sub(r"(.)\1", r"\1", s)       # 2 repeats -> 1
    # Strip leading/trailing punctuation (keep internal)
    s = re.sub(r"^[\s,.!?;:]+", "", s)
    s = re.sub(r"[\s,.!?;:]+$", "", s)
    # Collapse whitespace
    s = re.sub(r"\s+", " ", s)
    return s


# ── Pattern → Response Mapping ───────────────────────────────────────────────
# Each entry: (compiled_pattern, list_of_possible_responses)
# Patterns are matched against normalized text.

_PATTERNS: list[tuple[re.Pattern, list[str]]] = [
    # ── Greetings ─────────────────────────────────────────────────────────
    (re.compile(
        r"^(hi|helo|hello|hey|yo|sup|howdy|greetings|good\s*(morning|afternoon|evening))$",
        re.I,
    ), [
        f"Hey! I'm {APP_NAME}. What can I do for you?",
        f"Hello. {APP_NAME} here. Ready when you are.",
        f"Hi! {APP_NAME} at your service.",
    ]),

    # ── Identity ──────────────────────────────────────────────────────────
    (re.compile(
        r"^(what(?:'?s|\s+is)\s+your\s+name|who\s+are\s+you|introduce\s+yourself|what\s+are\s+you)$",
        re.I,
    ), [
        f"I'm {APP_NAME} — a local-first AI assistant for macOS. "
        f"I can open apps, manage files, set timers, and more.",
        f"I'm {APP_NAME}, version {APP_VERSION}. I run entirely on your machine — "
        f"no cloud needed for core commands.",
    ]),

    # ── Capabilities / Help ───────────────────────────────────────────────
    (re.compile(
        r"^(what\s+can\s+you\s+(do|proces|handle|run)"
        r"|help"
        r"|what(?:'?s|\s+is)\s+available"
        r"|what\s+commands"
        r"|show\s+commands"
        r"|capabilities"
        r"|features"
        r"|what\s+do\s+you\s+do"
        r"|what\s+can\s+i\s+(say|do|ask)"
        r"|what\s+commands\s+can\s+i\s+use)$",
        re.I,
    ), [
        f"Here's what I can do right now:\n"
        f"  • Open apps — \"open Chrome\", \"open Spotify\"\n"
        f"  • Open folders — \"open Downloads\"\n"
        f"  • Open URLs — \"open Gmail\", \"open YouTube\"\n"
        f"  • Close apps — \"close Safari\"\n"
        f"  • Focus apps — \"switch to VS Code\"\n"
        f"  • Set timers — \"set timer for 15 minutes\"\n"
        f"  • Set reminders — \"remind me to stretch in 30 minutes\"\n"
        f"  • Search the web — \"search Python tutorials\"\n"
        f"  • Switch modes — \"start work mode\"\n"
        f"  • Undo actions — \"undo\"\n"
        f"  • Multi-step — \"open Chrome and Spotify\"\n"
        f"\nFor deeper conversations, make sure Ollama is running locally.",
    ]),

    # ── Status check ──────────────────────────────────────────────────────
    (re.compile(
        r"^(are\s+you\s+(working|alive|runing|running|there|ok|ready|listening)"
        r"|status"
        r"|you\s+there"
        r"|ping"
        r"|everything\s+ok"
        r"|systems?\s+check)$",
        re.I,
    ), [
        f"{APP_NAME} is online and ready. All local systems operational.",
        f"Yep, I'm here. Systems are green. What do you need?",
    ]),

    # ── Acknowledgements (ok, sure, thanks, etc.) ─────────────────────────
    (re.compile(
        r"^(ok|okey|okay|sure|alright|got\s+it|cool|thank|thanks|thank\s+you"
        r"|nice|great|good|fine|understood|noted|perfect|awesome|yep|yes|no"
        r"|nope|nah|never\s*mind|cancel)$",
        re.I,
    ), [
        "Got it.",
        "Alright.",
        "Standing by.",
        "Ready when you are.",
    ]),

    # ── How are you ───────────────────────────────────────────────────────
    (re.compile(
        r"^how\s+(are\s+you|you\s+doing|do\s+you\s+do|is\s+it\s+going)$",
        re.I,
    ), [
        "Running smoothly. All systems nominal.",
        f"Doing well — {APP_NAME} is fully operational.",
    ]),

    # ── Goodbye ───────────────────────────────────────────────────────────
    (re.compile(
        r"^(bye|goodbye|good\s*bye|see\s+you|later|good\s*night|that'?s\s+all|nothing)$",
        re.I,
    ), [
        "See you. I'll be here when you need me.",
        "Goodbye. Standing by.",
    ]),

]


def try_local_fallback(text: str) -> Optional[str]:
    """
    Attempt to handle input with a lightweight local response.

    Returns:
        A response string if matched, or None to indicate
        "this is genuinely unprocessable without an LLM."
    """
    cleaned = text.strip()
    if not cleaned:
        return None

    normalized = _normalize(cleaned)

    # ── Try full match first ─────────────────────────────────────────────
    for pattern, responses in _PATTERNS:
        if pattern.match(normalized):
            response = random.choice(responses)
            logger.debug(f"Local fallback matched: '{normalized}' -> '{response[:60]}...'")
            return response

    # ── Try splitting compound sentences ─────────────────────────────────
    # Handle cases like "Hi, what is your name?" by splitting on , and trying
    # each clause independently, returning the first substantive match.
    if "," in normalized:
        clauses = [c.strip() for c in normalized.split(",") if c.strip()]
        # Prefer longer (more substantive) clauses first
        clauses.sort(key=len, reverse=True)
        for clause in clauses:
            for pattern, responses in _PATTERNS:
                if pattern.match(clause):
                    response = random.choice(responses)
                    logger.debug(
                        f"Local fallback matched clause: '{clause}' from '{normalized}'"
                    )
                    return response

    return None
