"""
RAX Response Humanizer
=======================
Post-processes assistant responses for natural TTS delivery.

Rules:
- Convert structured multi-line data into spoken sentences
- Strip duplicate source/URL mentions
- Remove markdown artifacts
- Vary phrasing to avoid robotic repetition
- Optimize for macOS `say` command output
"""

from __future__ import annotations

import re
import random
from typing import Optional

from core.logger import get_logger

logger = get_logger("Humanizer")


# ── Weather Humanization ─────────────────────────────────────────────────────

_WEATHER_BLOCK = re.compile(
    r"Weather in (.+?):\s*\n"
    r"\s*(.+?),\s*(-?\d+(?:\.\d+)?)°C\s*\((-?\d+(?:\.\d+)?)°F\)\s*\n"
    r"(?:\s*Feels like:\s*(-?\d+(?:\.\d+)?)°C\s*\n)?"
    r"(?:\s*Humidity:\s*(\d+)%\s*\n)?"
    r"(?:\s*Wind:\s*(\d+(?:\.\d+)?)\s*km/h)?",
    re.I,
)

def _humanize_weather(text: str) -> str:
    """Convert structured weather block to natural speech."""
    m = _WEATHER_BLOCK.search(text)
    if not m:
        return text

    city = m.group(1).strip()
    desc = m.group(2).strip().lower()
    temp_c = m.group(3)
    temp_f = m.group(4)
    feels_like = m.group(5)
    humidity = m.group(6)
    wind = m.group(7)

    # Pick a natural opener
    openers = [
        f"It's {temp_c} degrees and {desc} in {city} right now.",
        f"Currently {desc} in {city}, {temp_c}°C.",
        f"Right now in {city} it's {desc}, {temp_c} degrees Celsius.",
    ]
    parts = [random.choice(openers)]

    if feels_like and feels_like != temp_c:
        parts.append(f"Feels like {feels_like} degrees.")

    if humidity:
        parts.append(f"Humidity is {humidity} percent.")

    if wind and wind != "0":
        parts.append(f"Wind at {wind} kilometers per hour.")

    return " ".join(parts)


# ── Price Humanization ───────────────────────────────────────────────────────

_PRICE_BLOCK = re.compile(
    r"(.+?)\s*\(([A-Z0-9.\-]+)\):\s*\n"
    r"\s*Price:\s*(-?\d+(?:\.\d+)?)\s*(\w+)"
    r"(?:\s*([▲▼])\s*([+-]?\d+(?:\.\d+)?)\s*\(([+-]?\d+(?:\.\d+)?)%\))?",
)

def _humanize_price(text: str) -> str:
    """Convert structured price block to natural speech."""
    m = _PRICE_BLOCK.search(text)
    if not m:
        return text

    name = m.group(1).strip()
    ticker = m.group(2)
    price = m.group(3)
    currency = m.group(4)
    arrow = m.group(5)
    change_abs = m.group(6)
    change_pct = m.group(7)

    # Format price naturally
    result = f"{name} is trading at {price} {currency}"

    if arrow and change_pct:
        pct = change_pct.lstrip("+")
        if arrow == "▲":
            result += f", up {pct} percent today."
        else:
            result += f", down {pct.lstrip('-')} percent today."
    else:
        result += "."

    return result


# ── News Humanization ────────────────────────────────────────────────────────

_NEWS_HEADER = re.compile(r"^(?:News for '.*?'|Top headlines):\s*\n", re.I)
_NEWS_BULLET = re.compile(r"^[•\-]\s*(.+?)(?:\s*\(([^)]+)\))?\s*$")

def _humanize_news(text: str) -> str:
    """Convert bulleted news to spoken list."""
    if not _NEWS_HEADER.match(text):
        return text

    lines = text.strip().split("\n")
    header = lines[0].rstrip(":")
    items = []
    for line in lines[1:]:
        m = _NEWS_BULLET.match(line.strip())
        if m:
            headline = m.group(1).strip()
            # Strip trailing " - Source Name" patterns already in headline
            headline = re.sub(r"\s*-\s*[A-Z][\w\s]+$", "", headline)
            items.append(headline)

    if not items:
        return text

    # For TTS: limit to 3 items and use natural transitions
    items = items[:3]
    parts = [f"{header}."]
    for i, item in enumerate(items):
        if i == 0:
            parts.append(item + ".")
        elif i == len(items) - 1:
            parts.append(f"And, {item}.")
        else:
            parts.append(f"Also, {item}.")

    return " ".join(parts)


# ── Search Result Humanization ───────────────────────────────────────────────

_SOURCE_TAG = re.compile(r"\s*\(Source:\s*[^)]+\)\s*$")
_BULLET_LINE = re.compile(r"^[•\-]\s*")

def _humanize_search(text: str) -> str:
    """Clean up search results for speech."""
    # Remove (Source: ...) tag — redundant in speech
    cleaned = _SOURCE_TAG.sub("", text)
    # If it's a bulleted list, take the first item as the answer
    lines = cleaned.strip().split("\n")
    if len(lines) > 1 and _BULLET_LINE.match(lines[0]):
        first = _BULLET_LINE.sub("", lines[0]).strip()
        return first
    return cleaned.strip()


# ── Generic Cleanup ──────────────────────────────────────────────────────────

def _strip_markdown(text: str) -> str:
    """Remove common markdown artifacts that sound bad in TTS."""
    # Bold / italic
    text = re.sub(r"\*{1,3}(.+?)\*{1,3}", r"\1", text)
    # Inline code
    text = re.sub(r"`(.+?)`", r"\1", text)
    # Headers
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    # Links [text](url) -> text
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # Horizontal rules
    text = re.sub(r"^[-*_]{3,}\s*$", "", text, flags=re.MULTILINE)
    return text


def _collapse_whitespace(text: str) -> str:
    """Normalize whitespace for clean TTS delivery."""
    text = re.sub(r"\n{2,}", ". ", text)
    text = re.sub(r"\n", " ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


# ── Main Entry Point ─────────────────────────────────────────────────────────

def humanize(text: str, for_tts: bool = True) -> str:
    """
    Post-process a response for natural delivery.

    Args:
        text: Raw response from any route (tool, LLM, fallback).
        for_tts: If True, optimize for speech. If False, keep structure for text display.

    Returns:
        Humanized response string.
    """
    if not text or not text.strip():
        return text

    result = text

    # Try domain-specific humanizers (only for TTS)
    if for_tts:
        if _WEATHER_BLOCK.search(result):
            result = _humanize_weather(result)
        elif _PRICE_BLOCK.search(result):
            result = _humanize_price(result)
        elif _NEWS_HEADER.match(result):
            result = _humanize_news(result)
        elif _SOURCE_TAG.search(result) or _BULLET_LINE.match(result):
            result = _humanize_search(result)

    # Generic cleanup
    result = _strip_markdown(result)
    if for_tts:
        result = _collapse_whitespace(result)

    logger.debug(f"Humanized: '{text[:40]}...' -> '{result[:40]}...'")
    return result
