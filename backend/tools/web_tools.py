"""
RAX Web Tools
==============
Lightweight internet-enabled tools for live information retrieval.
Used when the user's query requires current/real-time data that
the local LLM cannot provide (weather, stocks, news, etc.).

All tools use httpx (already a dependency) and return structured
results that can be presented directly or fed to the LLM as context.
"""

from __future__ import annotations

import re
from typing import Optional
from core.logger import get_logger

logger = get_logger("WebTools")


async def web_search(query: str, limit: int = 5) -> Optional[str]:
    """
    Perform a web search using DuckDuckGo Instant Answer API.
    Returns a summary string or None if no results.
    """
    try:
        import httpx
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
                timeout=10,
            )
            if resp.status_code != 200:
                logger.warning(f"DuckDuckGo returned {resp.status_code}")
                return None

            data = resp.json()

            # Try instant answer first
            abstract = data.get("AbstractText", "").strip()
            if abstract:
                source = data.get("AbstractSource", "")
                logger.info(f"Web search hit (instant): '{query}' -> {source}")
                return f"{abstract}\n(Source: {source})"

            # Try related topics
            topics = data.get("RelatedTopics", [])
            if topics:
                results = []
                for topic in topics[:limit]:
                    text = topic.get("Text", "")
                    if text:
                        results.append(f"• {text}")
                if results:
                    logger.info(f"Web search hit (topics): '{query}' -> {len(results)} results")
                    return "\n".join(results)

            # Try answer box
            answer = data.get("Answer", "").strip()
            if answer:
                logger.info(f"Web search hit (answer): '{query}'")
                return answer

            logger.info(f"Web search: no instant results for '{query}'")
            return None

    except Exception as e:
        logger.error(f"Web search failed: {e}")
        return None


async def get_weather(location: str) -> Optional[str]:
    """
    Get current weather. Tries wttr.in first, falls back to Open-Meteo
    (free, no API key) if wttr.in is unavailable.
    """
    result = await _weather_wttr(location)
    if result:
        return result
    logger.info(f"wttr.in failed for '{location}', trying Open-Meteo fallback")
    return await _weather_open_meteo(location)


async def _weather_wttr(location: str) -> Optional[str]:
    """Primary weather provider: wttr.in."""
    try:
        import httpx
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"https://wttr.in/{location}",
                params={"format": "j1"},
                headers={"User-Agent": "RAX/0.1"},
                timeout=10,
            )
            if resp.status_code != 200:
                logger.warning(f"wttr.in returned {resp.status_code}")
                return None

            data = resp.json()
            current = data.get("current_condition", [{}])[0]
            area = data.get("nearest_area", [{}])[0]

            city = area.get("areaName", [{}])[0].get("value", location)
            country = area.get("country", [{}])[0].get("value", "")
            temp_c = current.get("temp_C", "?")
            temp_f = current.get("temp_F", "?")
            desc = current.get("weatherDesc", [{}])[0].get("value", "Unknown")
            humidity = current.get("humidity", "?")
            wind_kmph = current.get("windspeedKmph", "?")
            feels_like_c = current.get("FeelsLikeC", "?")

            result = (
                f"Weather in {city}, {country}:\n"
                f"  {desc}, {temp_c}°C ({temp_f}°F)\n"
                f"  Feels like: {feels_like_c}°C\n"
                f"  Humidity: {humidity}%\n"
                f"  Wind: {wind_kmph} km/h"
            )
            logger.info(f"Weather tool (wttr): {city} -> {temp_c}°C {desc}")
            return result

    except Exception as e:
        logger.error(f"wttr.in failed: {e}")
        return None


async def _weather_open_meteo(location: str) -> Optional[str]:
    """Fallback weather provider: Open-Meteo (geocode + forecast, free, no key)."""
    try:
        import httpx
        async with httpx.AsyncClient() as client:
            # Step 1: Geocode the location name
            geo_resp = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": location, "count": 1, "language": "en"},
                timeout=10,
            )
            if geo_resp.status_code != 200:
                return None
            geo_data = geo_resp.json()
            results = geo_data.get("results")
            if not results:
                return None

            place = results[0]
            lat = place["latitude"]
            lon = place["longitude"]
            city = place.get("name", location)
            country = place.get("country", "")

            # Step 2: Get current weather
            wx_resp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current_weather": "true",
                    "temperature_unit": "celsius",
                    "windspeed_unit": "kmh",
                },
                timeout=10,
            )
            if wx_resp.status_code != 200:
                return None
            wx = wx_resp.json().get("current_weather", {})
            temp_c = wx.get("temperature", "?")
            wind = wx.get("windspeed", "?")

            # Convert C to F
            temp_f = round(temp_c * 9 / 5 + 32, 1) if isinstance(temp_c, (int, float)) else "?"

            result = (
                f"Weather in {city}, {country}:\n"
                f"  {temp_c}°C ({temp_f}°F)\n"
                f"  Wind: {wind} km/h"
            )
            logger.info(f"Weather tool (open-meteo): {city} -> {temp_c}°C")
            return result

    except Exception as e:
        logger.error(f"Open-Meteo fallback failed: {e}")
        return None


_STOCK_MAP: dict[str, str] = {
    "tesla": "TSLA", "apple": "AAPL", "google": "GOOGL",
    "alphabet": "GOOGL", "amazon": "AMZN", "microsoft": "MSFT",
    "meta": "META", "facebook": "META", "nvidia": "NVDA",
    "netflix": "NFLX", "spotify": "SPOT", "uber": "UBER",
    "disney": "DIS", "boeing": "BA", "intel": "INTC",
    "amd": "AMD", "ibm": "IBM", "oracle": "ORCL",
    "paypal": "PYPL", "adobe": "ADBE", "salesforce": "CRM",
    "walmart": "WMT", "coca cola": "KO", "pepsi": "PEP",
    "jpmorgan": "JPM", "goldman sachs": "GS", "visa": "V",
    "mastercard": "MA", "berkshire": "BRK-B",
}

_CRYPTO_MAP: dict[str, str] = {
    "bitcoin": "BTC-USD", "btc": "BTC-USD",
    "ethereum": "ETH-USD", "eth": "ETH-USD",
    "xrp": "XRP-USD", "ripple": "XRP-USD",
    "solana": "SOL-USD", "sol": "SOL-USD",
    "dogecoin": "DOGE-USD", "doge": "DOGE-USD",
    "cardano": "ADA-USD", "ada": "ADA-USD",
    "polkadot": "DOT-USD", "dot": "DOT-USD",
    "litecoin": "LTC-USD", "ltc": "LTC-USD",
    "avalanche": "AVAX-USD", "avax": "AVAX-USD",
    "chainlink": "LINK-USD", "link": "LINK-USD",
    "matic": "MATIC-USD", "polygon": "MATIC-USD",
    "shiba": "SHIB-USD", "shib": "SHIB-USD",
    "bnb": "BNB-USD", "binance coin": "BNB-USD",
    "tron": "TRX-USD", "trx": "TRX-USD",
}


def _resolve_ticker(entity: str) -> tuple[str, bool]:
    """
    Resolve a cleaned entity name to a Yahoo Finance ticker.
    Returns (ticker, is_crypto).
    """
    key = entity.lower().strip()

    # Check crypto first (more specific names)
    if key in _CRYPTO_MAP:
        return _CRYPTO_MAP[key], True

    # Check stocks
    if key in _STOCK_MAP:
        return _STOCK_MAP[key], False

    # If it looks like a ticker already (1-5 uppercase letters), use directly
    upper = entity.upper().strip()
    if re.match(r"^[A-Z]{1,5}$", upper):
        # Could be stock or crypto — try stock first
        return upper, False

    # Try appending -USD for potential crypto tickers
    if len(key) <= 5:
        return f"{upper}-USD", True

    return upper, False


async def get_asset_price(entity: str) -> Optional[str]:
    """
    Get live price for a stock or crypto asset using Yahoo Finance.
    Handles both stock names ('tesla') and crypto names ('bitcoin', 'xrp').
    """
    try:
        import httpx

        ticker, is_crypto = _resolve_ticker(entity)
        logger.info(f"Price lookup: '{entity}' -> ticker={ticker} (crypto={is_crypto})")

        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
                params={"interval": "1d", "range": "1d"},
                headers={"User-Agent": "RAX/0.1"},
                timeout=10,
            )

            # If stock ticker fails and it might be crypto, try with -USD
            if resp.status_code != 200 and not is_crypto and not ticker.endswith("-USD"):
                crypto_ticker = f"{ticker}-USD"
                logger.info(f"Retrying as crypto: {crypto_ticker}")
                resp = await client.get(
                    f"https://query1.finance.yahoo.com/v8/finance/chart/{crypto_ticker}",
                    params={"interval": "1d", "range": "1d"},
                    headers={"User-Agent": "RAX/0.1"},
                    timeout=10,
                )
                if resp.status_code == 200:
                    ticker = crypto_ticker

            if resp.status_code != 200:
                logger.warning(f"Yahoo Finance returned {resp.status_code} for {ticker}")
                return None

            data = resp.json()
            result = data.get("chart", {}).get("result", [])
            if not result:
                return None

            meta = result[0].get("meta", {})
            price = meta.get("regularMarketPrice")
            prev_close = meta.get("previousClose")
            currency = meta.get("currency", "USD")
            name = meta.get("shortName", ticker)

            if price is None:
                return None

            change = ""
            if prev_close and prev_close > 0:
                diff = price - prev_close
                pct = (diff / prev_close) * 100
                arrow = "▲" if diff >= 0 else "▼"
                change = f"  {arrow} {diff:+.2f} ({pct:+.2f}%)"

            result_str = (
                f"{name} ({ticker}):\n"
                f"  Price: {price:.2f} {currency}{change}"
            )
            logger.info(f"Price tool: {ticker} -> {price:.2f} {currency}")
            return result_str

    except Exception as e:
        logger.error(f"Price lookup failed for '{entity}': {e}")
        return None


async def get_news(topic: Optional[str] = None) -> Optional[str]:
    """
    Get news headlines. Tries Google News RSS first (real news),
    falls back to DuckDuckGo instant answers.
    """
    result = await _news_google_rss(topic)
    if result:
        return result
    logger.info(f"Google News RSS failed for '{topic}', trying DuckDuckGo fallback")
    return await _news_ddg_fallback(topic)


async def _news_google_rss(topic: Optional[str] = None, limit: int = 5) -> Optional[str]:
    """Fetch news from Google News RSS feed (free, no API key, real headlines)."""
    try:
        import httpx
        import xml.etree.ElementTree as ET

        query = topic or "top stories"
        async with httpx.AsyncClient(follow_redirects=True) as client:
            resp = await client.get(
                "https://news.google.com/rss/search",
                params={"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"},
                headers={"User-Agent": "RAX/0.1"},
                timeout=10,
            )
            if resp.status_code != 200:
                logger.warning(f"Google News RSS returned {resp.status_code}")
                return None

            root = ET.fromstring(resp.text)
            items = root.findall(".//item")
            if not items:
                return None

            headlines = []
            for item in items[:limit]:
                title = item.findtext("title", "").strip()
                source = item.findtext("source", "").strip()
                if title:
                    entry = f"• {title}"
                    if source:
                        entry += f" ({source})"
                    headlines.append(entry)

            if headlines:
                label = f"News for '{topic}'" if topic else "Top headlines"
                logger.info(f"News tool (Google RSS): {len(headlines)} items for '{query}'")
                return f"{label}:\n" + "\n".join(headlines)

            return None

    except Exception as e:
        logger.error(f"Google News RSS failed: {e}")
        return None


async def _news_ddg_fallback(topic: Optional[str] = None) -> Optional[str]:
    """Fallback news via DuckDuckGo instant answers."""
    try:
        import httpx
        query = topic or "top news today"
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": f"{query} news", "format": "json", "no_html": 1},
                timeout=10,
            )
            if resp.status_code != 200:
                return None

            data = resp.json()
            abstract = data.get("AbstractText", "").strip()
            if abstract:
                return f"News summary: {abstract}"

            topics = data.get("RelatedTopics", [])
            if topics:
                items = []
                for t in topics[:5]:
                    text = t.get("Text", "")
                    if text:
                        items.append(f"• {text}")
                if items:
                    logger.info(f"News tool (DDG): {len(items)} items for '{query}'")
                    return f"News for '{query}':\n" + "\n".join(items)

            return None

    except Exception as e:
        logger.error(f"DuckDuckGo news fallback failed: {e}")
        return None
