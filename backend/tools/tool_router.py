"""
RAX Tool Router
================
Classifies user queries that require live/real-time data and
routes them to the appropriate web tool. Non-live queries pass
through to the normal local reasoning path.

Design:
- Pattern-based classification (no LLM needed for routing)
- Returns tool results directly when available
- Falls through to LLM if no tool matches or tool returns no data
"""

from __future__ import annotations

import re
from typing import Optional
from core.logger import get_logger

logger = get_logger("ToolRouter")


# ── Live Query Patterns ─────────────────────────────────────────────────────

_WEATHER_PATTERN = re.compile(
    r"(?:what(?:'?s|\s+is)\s+the\s+)?weather\s+(?:like\s+)?(?:in|at|for|of)\s+(.+)"
    r"|(?:how(?:'?s|\s+is)\s+the\s+weather)\s+(?:like\s+)?(?:in|at)\s+(.+)"
    r"|(?:temperature|forecast)\s+(?:in|at|for)\s+(.+)"
    r"|weather\s+(.+)",
    re.I,
)

_PRICE_PATTERN = re.compile(
    r"(?:latest\s+|current\s+)?(?:stock|share|crypto)\s+(?:price|quote|value)\s+(?:of|for)\s+(.+)"
    r"|(?:price|quote|value)\s+of\s+(.+)"
    r"|(?:how\s+(?:much\s+)?is)\s+(.+?)(?:\s+(?:stock|share|crypto|coin|token|worth|trading|at))"
    r"|(?:what(?:'?s|\s+is))\s+(?:the\s+)?(?:(?:stock|crypto|coin)\s+)?(?:price|value|quote)\s+(?:of|for)\s+(.+)"
    r"|(\w[\w\s]{1,30}?)\s+(?:stock|crypto|coin)\s+price"
    r"|(\w[\w\s]{1,30}?)\s+price(?:\s|$|\?)",
    re.I,
)

_NEWS_PATTERN = re.compile(
    r"(?:what\s+(?:are|is)\s+the\s+)?(?:latest|top|recent|breaking|today(?:'?s)?|current)\s+(?:news|headlines)(?:\s+(?:about|on|for|in)\s+(.+))?"
    r"|news\s+(?:about|on|for|in)\s+(.+)"
    r"|what(?:'?s|\s+is)\s+(?:happening|going\s+on)(?:\s+(?:in|with|around)\s+(.+))?"
    r"|(?:what(?:'?s|\s+is)\s+)?(?:in\s+the\s+)?news\s+(?:today|right\s+now)"
    r"|(?:any|give\s+me|tell\s+me|show\s+me|get\s+me)\s+(?:the\s+)?(?:latest\s+)?(?:news|headlines|updates)(?:\s+(?:about|on|for)\s+(.+))?"
    r"|(?:what\s+(?:are|is)\s+the\s+)?(?:latest|recent|top)\s+(?:updates|stories|developments)(?:\s+(?:about|on|for|in)\s+(.+))?",
    re.I,
)

_SEARCH_PATTERN = re.compile(
    r"(?:who|what|when|where|why|how)\s+(?:is|are|was|were|did|does|do|many|much|old|tall|far)\s+.{5,}",
    re.I,
)

# ── Reasoning Guard ──────────────────────────────────────────────────────────
# Queries that look like questions but are really reasoning/coding/explanation
# requests. These should go to the LLM, NOT to web search.

_REASONING_KEYWORDS = re.compile(
    r"\b(?:explain|describe|compare|write|code|implement|create|build|design"
    r"|logic|algorithm|function|program|script|example|tutorial"
    r"|difference\s+between|pros?\s+and\s+cons?"
    r"|recursion|sorting|data\s+structure|machine\s+learning"
    r"|tensorflow|pytorch|python|javascript|java\b|c\+\+|rust|golang"
    r"|odd\s+and\s+even|fibonacci|factorial|prime\s+number"
    r"|how\s+does\s+.+\s+work"
    r"|tell\s+me\s+(?:the\s+)?logic)\b",
    re.I,
)


def _clean_location(raw: str) -> str:
    """Strip noise from a captured location string."""
    cleaned = raw.strip()
    cleaned = re.sub(r"[?.!/,]+$", "", cleaned)
    cleaned = re.sub(
        r"\b(?:right\s+now|currently|today|at\s+the\s+moment|please|rn|like)\b",
        "", cleaned, flags=re.I,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _clean_news_topic(raw: str) -> str:
    """Strip noise words from a captured news topic."""
    cleaned = raw.strip()
    cleaned = re.sub(r"[?.!/,]+$", "", cleaned)
    cleaned = re.sub(
        r"\b(?:right\s+now|currently|today|at\s+the\s+moment|please|rn)\b",
        "", cleaned, flags=re.I,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _clean_price_entity(raw: str) -> str:
    """
    Strip noise from a captured price entity so only the asset name remains.
    "tesla stock right now?" -> "tesla"
    "XRP crypto right now"  -> "xrp"
    """
    cleaned = raw.strip().lower()
    # Strip trailing punctuation
    cleaned = re.sub(r"[?.!/,]+$", "", cleaned)
    # Strip known filler phrases
    _FILLER = re.compile(
        r"\b(?:right\s+now|right\s+no|currently|today|at\s+the\s+moment"
        r"|please|rn|righ?\s*now"
        r"|stock|stocks|share|shares|crypto|coin|token|currency"
        r"|latest|current|live|real\s*time"
        r"|price|value|quote|worth|cost"
        r"|of|the|for|is|what)\b",
        re.I,
    )
    cleaned = _FILLER.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _is_reasoning_query(text: str) -> bool:
    """Check if the text is a reasoning/coding/explanation query that should go to LLM."""
    return bool(_REASONING_KEYWORDS.search(text))


class ToolRouter:
    """Routes live-data queries to the appropriate web tool."""

    async def try_tool(self, text: str) -> Optional[str]:
        """
        Attempt to handle the query with a web tool.

        Returns:
            A response string if a tool handled it, or None to
            indicate the query should go to the normal LLM path.
        """
        text_stripped = text.strip()

        # ── Weather ───────────────────────────────────────────────────────
        match = _WEATHER_PATTERN.search(text_stripped)
        if match:
            location = next((g for g in match.groups() if g), None)
            if location:
                location = _clean_location(location)
                if location:
                    from tools.web_tools import get_weather
                    result = await get_weather(location)
                    if result:
                        logger.info(f"Tool hit: weather for '{location}'")
                        return result
                    return f"Could not fetch weather for '{location}'. The service may be temporarily unavailable."

        # ── Price lookup (stocks + crypto) ────────────────────────────────
        match = _PRICE_PATTERN.search(text_stripped)
        if match:
            raw_entity = next((g for g in match.groups() if g), None)
            if raw_entity:
                entity = _clean_price_entity(raw_entity)
                if entity:
                    from tools.web_tools import get_asset_price
                    result = await get_asset_price(entity)
                    if result:
                        logger.info(f"Tool hit: price for '{entity}'")
                        return result
                    else:
                        return f"Could not fetch live price for '{entity}'. The lookup service may be temporarily unavailable."

        # ── News ──────────────────────────────────────────────────────────
        match = _NEWS_PATTERN.search(text_stripped)
        if match:
            topic = next((g for g in match.groups() if g), None)
            if topic:
                topic = _clean_news_topic(topic)
            from tools.web_tools import get_news
            result = await get_news(topic if topic else None)
            if result:
                logger.info(f"Tool hit: news for '{topic or 'general'}'")
                return result
            return f"Could not fetch news{' for ' + repr(topic) if topic else ''}. The service may be temporarily unavailable."

        # ── Reasoning guard ───────────────────────────────────────────────
        # Coding, explanation, comparison, logic questions should go to LLM,
        # not to web search. Return None to let them fall through to Ollama.
        if _is_reasoning_query(text_stripped):
            logger.info(f"Reasoning query detected, skipping web search: '{text_stripped[:50]}'")
            return None

        # ── General knowledge / factual search ────────────────────────────
        if _SEARCH_PATTERN.match(text_stripped):
            from tools.web_tools import web_search
            result = await web_search(text_stripped)
            if result:
                logger.info(f"Tool hit: web search for '{text_stripped[:50]}'")
                return result

        return None


# Singleton
tool_router = ToolRouter()
