"""
RAX Conversation Memory
========================
Short-term ring buffer + long-term SQLite storage for conversation turns.
Supports follow-up resolution ("tell me the logic", "why", "open it",
"summarize that") by maintaining full conversational context.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import Optional

from memory.sqlite_manager import db
from core.logger import get_logger

logger = get_logger("ConversationMemory")

# Max turns kept in the in-memory ring buffer
_BUFFER_SIZE = 10


@dataclass
class ConversationTurn:
    """A single user ↔ assistant exchange."""
    user_query: str
    assistant_answer: str = ""
    route: str = ""                 # fast, tool, llm, local_fallback
    tool_used: str = ""             # weather, price, news, search, spotify, etc.
    entities: list[str] = field(default_factory=list)
    intent_action: str = ""
    intent_target: str = ""
    turn_index: int = 0
    created_at: float = 0.0


# ── Follow-up Detection ──────────────────────────────────────────────────────

_FOLLOWUP_PATTERNS = [
    # Explanation / elaboration
    (re.compile(r"^(?:tell\s+me\s+)?(?:the\s+)?(?:logic|reasoning|details?|more)\s*[\?\.]?$", re.I), "elaborate"),
    (re.compile(r"^(?:why|how\s+come|how\s+so)\s*[\?\.]?$", re.I), "why"),
    (re.compile(r"^(?:explain|elaborate|go\s+(?:on|deeper)|more\s+details?)\s*[\?\.]?$", re.I), "elaborate"),
    (re.compile(r"^(?:can\s+you\s+)?(?:explain|tell\s+me\s+more|say\s+more|expand)\s*(?:on\s+that)?\s*[\?\.]?$", re.I), "elaborate"),
    # Summarization
    (re.compile(r"^(?:summarize|summary|summarise|tldr|tl;?dr)\s*(?:that|it)?\s*[\?\.]?$", re.I), "summarize"),
    # Action on previous result
    (re.compile(r"^(?:open|launch|show|play)\s+(?:it|that|this)\s*$", re.I), "act_on_last"),
    # Repeat / clarify
    (re.compile(r"^(?:repeat|say\s+(?:that|it)\s+again|what\s+(?:did\s+you\s+say|was\s+that))\s*[\?\.]?$", re.I), "repeat"),
    # Contextual "what about X" style
    (re.compile(r"^(?:what\s+about|how\s+about|and)\s+(.+)$", re.I), "what_about"),
]


def detect_followup(text: str) -> Optional[tuple[str, Optional[str]]]:
    """
    Check if text is a follow-up to the previous turn.

    Returns:
        (followup_type, optional_entity) or None.
        followup_type: 'elaborate', 'why', 'summarize', 'act_on_last', 'repeat', 'what_about'
    """
    stripped = text.strip()
    for pattern, ftype in _FOLLOWUP_PATTERNS:
        m = pattern.match(stripped)
        if m:
            entity = m.group(1).strip() if m.lastindex and m.group(1) else None
            return (ftype, entity)
    return None


class ConversationMemory:
    """
    Manages conversation turns with a fast in-memory ring buffer
    and durable SQLite persistence.
    """

    def __init__(self) -> None:
        self._session_id: str = uuid.uuid4().hex[:12]
        self._buffer: deque[ConversationTurn] = deque(maxlen=_BUFFER_SIZE)
        self._turn_counter: int = 0

    @property
    def session_id(self) -> str:
        return self._session_id

    def record_turn(
        self,
        user_query: str,
        assistant_answer: str = "",
        route: str = "",
        tool_used: str = "",
        entities: Optional[list[str]] = None,
        intent_action: str = "",
        intent_target: str = "",
    ) -> ConversationTurn:
        """Record a conversation turn in buffer and SQLite."""
        self._turn_counter += 1
        turn = ConversationTurn(
            user_query=user_query,
            assistant_answer=assistant_answer,
            route=route,
            tool_used=tool_used,
            entities=entities or [],
            intent_action=intent_action,
            intent_target=intent_target,
            turn_index=self._turn_counter,
            created_at=time.time(),
        )
        self._buffer.append(turn)

        # Persist to SQLite
        try:
            db.execute_insert(
                """INSERT INTO conversation_turns
                   (session_id, turn_index, user_query, assistant_answer,
                    route, tool_used, entities_json, intent_action, intent_target, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self._session_id,
                    turn.turn_index,
                    turn.user_query,
                    turn.assistant_answer,
                    turn.route,
                    turn.tool_used,
                    json.dumps(turn.entities) if turn.entities else "[]",
                    turn.intent_action,
                    turn.intent_target,
                    turn.created_at,
                ),
            )
        except Exception as e:
            logger.error(f"Failed to persist conversation turn: {e}")

        logger.debug(f"Turn #{turn.turn_index}: '{user_query[:40]}' -> route={route}")
        return turn

    def update_last_answer(self, answer: str) -> None:
        """Update the assistant_answer of the most recent turn."""
        if not self._buffer:
            return
        self._buffer[-1].assistant_answer = answer
        try:
            db.execute(
                """UPDATE conversation_turns
                   SET assistant_answer = ?
                   WHERE session_id = ? AND turn_index = ?""",
                (answer, self._session_id, self._buffer[-1].turn_index),
            )
        except Exception as e:
            logger.error(f"Failed to update answer: {e}")

    def get_last_turn(self) -> Optional[ConversationTurn]:
        """Get the most recent turn."""
        return self._buffer[-1] if self._buffer else None

    def get_recent_turns(self, limit: int = 5) -> list[ConversationTurn]:
        """Get the N most recent turns (newest last)."""
        turns = list(self._buffer)
        return turns[-limit:]

    def build_llm_context(self, limit: int = 5) -> str:
        """
        Build a context string for the LLM from recent turns.
        Format optimized for injection into Ollama system prompt.
        """
        turns = self.get_recent_turns(limit)
        if not turns:
            return ""

        parts = []
        for t in turns:
            parts.append(f"User: {t.user_query}")
            if t.assistant_answer:
                # Truncate long answers to keep context window manageable
                answer = t.assistant_answer[:300]
                if len(t.assistant_answer) > 300:
                    answer += "..."
                parts.append(f"Assistant: {answer}")
        return "\n".join(parts)

    def resolve_followup(self, text: str) -> Optional[dict]:
        """
        If the user's text is a follow-up, return context needed to handle it.

        Returns:
            dict with {type, last_query, last_answer, last_entities, entity} or None.
        """
        result = detect_followup(text)
        if not result:
            return None

        ftype, entity = result
        last = self.get_last_turn()
        if not last:
            return None

        logger.info(f"Follow-up detected: type={ftype}, ref turn #{last.turn_index}")
        return {
            "type": ftype,
            "entity": entity,
            "last_query": last.user_query,
            "last_answer": last.assistant_answer,
            "last_route": last.route,
            "last_tool": last.tool_used,
            "last_entities": last.entities,
            "last_action": last.intent_action,
            "last_target": last.intent_target,
        }

    def get_entity_from_history(self, entity_type: str = "") -> Optional[str]:
        """
        Find the most recent entity of a given type from conversation history.
        Used for resolving 'open it', 'play that', etc.
        """
        for turn in reversed(list(self._buffer)):
            if turn.intent_target:
                return turn.intent_target
            if turn.entities:
                return turn.entities[0]
        return None


# Singleton
conversation = ConversationMemory()
