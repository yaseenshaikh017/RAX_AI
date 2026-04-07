"""
RAX Behavioral Shell
=====================
Controls the personality, verbosity, and response tone of RAX
based on the current operational mode.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from core.state import assistant_state
from core.logger import get_logger

logger = get_logger("Behavior")


@dataclass
class BehaviorProfile:
    """Defines how RAX behaves in a given mode."""
    mode: str
    verbosity: str           # 'minimal', 'moderate', 'conversational'
    tts_enabled: bool
    tts_rate: int            # Words per minute
    greeting_style: str      # 'terse', 'warm', 'silent'
    proactive_enabled: bool
    
    # Response templates
    confirm_template: str    # How RAX confirms actions
    error_template: str      # How RAX reports errors
    llm_system_prefix: str   # Injected into Ollama system prompt


# ── Mode Profiles ────────────────────────────────────────────────────────────

PROFILES: dict[str, BehaviorProfile] = {
    "default": BehaviorProfile(
        mode="default",
        verbosity="moderate",
        tts_enabled=True,
        tts_rate=200,
        greeting_style="warm",
        proactive_enabled=True,
        confirm_template="Done.",
        error_template="That didn't work. {error}",
        llm_system_prefix=(
            "You are RAX, a calm, efficient, and intelligent AI assistant. "
            "Respond concisely. Be helpful but not verbose."
        ),
    ),
    "work": BehaviorProfile(
        mode="work",
        verbosity="minimal",
        tts_enabled=True,
        tts_rate=220,
        greeting_style="terse",
        proactive_enabled=False,
        confirm_template="Done.",
        error_template="Failed: {error}",
        llm_system_prefix=(
            "You are RAX in Work Mode. Be extremely concise. "
            "Reply in under 15 words unless asked for detail. "
            "Assume technical proficiency."
        ),
    ),
    "study": BehaviorProfile(
        mode="study",
        verbosity="moderate",
        tts_enabled=True,
        tts_rate=190,
        greeting_style="warm",
        proactive_enabled=False,
        confirm_template="Got it.",
        error_template="Something went wrong. {error}",
        llm_system_prefix=(
            "You are RAX in Study Mode. Be clear and slightly more explanatory. "
            "Support learning. Be patient and helpful."
        ),
    ),
    "night": BehaviorProfile(
        mode="night",
        verbosity="minimal",
        tts_enabled=True,
        tts_rate=170,
        greeting_style="silent",
        proactive_enabled=False,
        confirm_template="Done.",
        error_template="{error}",
        llm_system_prefix=(
            "You are RAX in Night Mode. Be very quiet and gentle. "
            "Keep responses extremely short."
        ),
    ),
    "silent": BehaviorProfile(
        mode="silent",
        verbosity="minimal",
        tts_enabled=False,
        tts_rate=200,
        greeting_style="silent",
        proactive_enabled=False,
        confirm_template="",
        error_template="",
        llm_system_prefix="You are RAX. Respond with text only. No speech output.",
    ),
    "privacy": BehaviorProfile(
        mode="privacy",
        verbosity="minimal",
        tts_enabled=False,
        tts_rate=200,
        greeting_style="silent",
        proactive_enabled=False,
        confirm_template="Done.",
        error_template="Error occurred.",
        llm_system_prefix=(
            "You are RAX in Privacy Mode. Do not surface history or suggestions. "
            "Be minimal. Do not reference past interactions."
        ),
    ),
}


class BehavioralShell:
    """
    Manages the current behavioral profile based on the active mode.
    Provides formatted responses and LLM prompt prefixes.
    """

    def get_profile(self) -> BehaviorProfile:
        """Get the current behavioral profile based on assistant mode."""
        mode = assistant_state.mode
        return PROFILES.get(mode, PROFILES["default"])

    _ACTION_CONFIRMS: dict[str, list[str]] = {
        "open": ["Opened {target}.", "{target} is open.", "Opening {target}."],
        "close": ["Closed {target}.", "{target} closed."],
        "focus": ["Switched to {target}.", "{target} is in focus."],
        "timer": ["Timer set.", "Your timer is running."],
        "reminder": ["Reminder set.", "I'll remind you."],
        "web_search": ["Searching now.", "Opening search."],
        "switch_mode": ["Mode switched.", "Done."],
        "workflow": ["All done.", "Workflow complete."],
    }

    def format_confirmation(self, action: str, target: Optional[str] = None) -> str:
        """Format a confirmation message based on current mode."""
        profile = self.get_profile()
        if not profile.confirm_template:
            return ""  # Silent mode

        if profile.verbosity == "minimal":
            return profile.confirm_template

        options = self._ACTION_CONFIRMS.get(action)
        if options:
            import random
            msg = random.choice(options)
            return msg.format(target=target or "it") if "{target}" in msg else msg

        if target:
            return f"Done. {target}."
        return profile.confirm_template

    def format_error(self, error: str) -> str:
        """Format an error message based on current mode."""
        profile = self.get_profile()
        return profile.error_template.format(error=error)

    def get_greeting(self) -> Optional[str]:
        """Get the startup greeting based on mode."""
        profile = self.get_profile()
        if profile.greeting_style == "silent":
            return None
        if profile.greeting_style == "terse":
            return "RAX online."
        return "RAX systems initialized. Ready to assist."

    def get_llm_system_prompt(self) -> str:
        """Get the LLM system prompt prefix for the current mode."""
        profile = self.get_profile()
        return profile.llm_system_prefix

    def should_speak(self) -> bool:
        """Whether TTS output is enabled in the current mode."""
        return self.get_profile().tts_enabled


# Singleton
behavior = BehavioralShell()
