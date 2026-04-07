"""
RAX macOS AppleScript Bridge
=============================
Safe wrappers around macOS automation APIs using osascript.
Provides deep desktop control: window management, app control,
Finder operations, and system queries.
"""

from __future__ import annotations

import subprocess
import json
from typing import Optional

from core.logger import get_logger

logger = get_logger("AppleScript")


def _run_osascript(script: str, timeout: int = 10) -> tuple[bool, str]:
    """
    Execute an AppleScript snippet and return (success, output).
    Uses shell=False for safety.
    """
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode == 0:
            return True, result.stdout.strip()
        else:
            logger.warning(f"osascript error: {result.stderr.strip()}")
            return False, result.stderr.strip()
    except subprocess.TimeoutExpired:
        logger.error("osascript timed out")
        return False, "Execution timed out"
    except Exception as e:
        logger.error(f"osascript exception: {e}")
        return False, str(e)


def _run_jxa(script: str, timeout: int = 10) -> tuple[bool, str]:
    """Execute a JXA (JavaScript for Automation) script."""
    try:
        result = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if result.returncode == 0:
            return True, result.stdout.strip()
        return False, result.stderr.strip()
    except subprocess.TimeoutExpired:
        return False, "Execution timed out"
    except Exception as e:
        return False, str(e)


# ── Application Control ─────────────────────────────────────────────────────

def open_application(app_name: str) -> tuple[bool, str]:
    """Open a macOS application by name."""
    success, output = _run_osascript(f'tell application "{app_name}" to activate')
    if not success:
        # Fallback to `open -a`
        try:
            subprocess.run(["open", "-a", app_name], check=True, timeout=5)
            return True, f"Opened {app_name}"
        except Exception as e:
            return False, str(e)
    return True, f"Opened {app_name}"


def open_application_at_path(path: str) -> tuple[bool, str]:
    """Open an application by its full path."""
    try:
        subprocess.run(["open", path], check=True, timeout=5)
        return True, f"Opened {path}"
    except Exception as e:
        return False, str(e)


def close_application(app_name: str) -> tuple[bool, str]:
    """Gracefully quit an application."""
    return _run_osascript(f'tell application "{app_name}" to quit')


def focus_application(app_name: str) -> tuple[bool, str]:
    """Bring an application to the front."""
    return _run_osascript(f'tell application "{app_name}" to activate')


def get_running_apps() -> list[str]:
    """Get a list of currently running application names."""
    script = """
    tell application "System Events"
        set appNames to name of every application process whose visible is true
        return appNames
    end tell
    """
    success, output = _run_osascript(script)
    if success and output:
        # AppleScript returns comma-separated list
        return [a.strip() for a in output.split(",")]
    return []


def get_frontmost_app() -> Optional[str]:
    """Get the name of the frontmost application."""
    script = """
    tell application "System Events"
        set frontApp to name of first application process whose frontmost is true
        return frontApp
    end tell
    """
    success, output = _run_osascript(script)
    return output if success else None


def close_all_apps_except(keep_apps: list[str]) -> tuple[bool, str]:
    """Close all visible apps except the specified ones."""
    running = get_running_apps()
    keep_lower = [a.lower() for a in keep_apps] + ["finder", "rax"]
    closed = []
    for app in running:
        if app.lower() not in keep_lower:
            close_application(app)
            closed.append(app)
    return True, f"Closed: {', '.join(closed)}" if closed else "Nothing to close"


# ── File / Folder Operations ────────────────────────────────────────────────

def open_file(path: str) -> tuple[bool, str]:
    """Open a file with its default application."""
    try:
        subprocess.run(["open", path], check=True, timeout=5)
        return True, f"Opened {path}"
    except Exception as e:
        return False, str(e)


def open_folder(path: str) -> tuple[bool, str]:
    """Open a folder in Finder."""
    try:
        subprocess.run(["open", path], check=True, timeout=5)
        return True, f"Opened {path}"
    except Exception as e:
        return False, str(e)


def reveal_in_finder(path: str) -> tuple[bool, str]:
    """Reveal a file/folder in Finder."""
    try:
        subprocess.run(["open", "-R", path], check=True, timeout=5)
        return True, f"Revealed {path}"
    except Exception as e:
        return False, str(e)


# ── Browser / URL ────────────────────────────────────────────────────────────

def open_url(url: str) -> tuple[bool, str]:
    """Open a URL in the default browser."""
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    try:
        subprocess.run(["open", url], check=True, timeout=5)
        return True, f"Opened {url}"
    except Exception as e:
        return False, str(e)


def web_search(query: str) -> tuple[bool, str]:
    """Open a web search in the default browser."""
    import urllib.parse
    encoded = urllib.parse.quote_plus(query)
    url = f"https://www.google.com/search?q={encoded}"
    return open_url(url)


# ── Window Management ────────────────────────────────────────────────────────

def minimize_frontmost_window() -> tuple[bool, str]:
    """Minimize the frontmost window."""
    script = """
    tell application "System Events"
        set frontApp to name of first application process whose frontmost is true
        tell process frontApp
            try
                click button 3 of window 1
            end try
        end tell
    end tell
    """
    return _run_osascript(script)


# ── System Queries ───────────────────────────────────────────────────────────

def get_active_window_title() -> Optional[str]:
    """Get the title of the currently focused window."""
    script = """
    tell application "System Events"
        set frontApp to first application process whose frontmost is true
        try
            return name of window 1 of frontApp
        on error
            return ""
        end try
    end tell
    """
    success, output = _run_osascript(script)
    return output if success and output else None


def show_notification(title: str, text: str) -> None:
    """Display a macOS notification."""
    _run_osascript(f'display notification "{text}" with title "{title}"')


# ── Spotify Control ─────────────────────────────────────────────────────────

def spotify_play_pause() -> tuple[bool, str]:
    """Resume or start Spotify playback via AppleScript."""
    open_application("Spotify")
    import time as _time
    _time.sleep(0.5)
    success, output = _run_osascript('tell application "Spotify" to play')
    if success:
        return True, "Playing on Spotify"
    return False, f"Could not control Spotify: {output}"


def _spotify_current_track() -> Optional[tuple[str, str]]:
    """Return (track_name, artist) of the current Spotify track, or None."""
    ok_t, track = _run_osascript('tell application "Spotify" to name of current track')
    ok_a, artist = _run_osascript('tell application "Spotify" to artist of current track')
    if ok_t and track and ok_a and artist:
        return (track, artist)
    return None


def spotify_search_and_play(query: str) -> tuple[bool, str]:
    """
    Search Spotify for a query and attempt to start playback of the top result.

    Strategy:
    1. Record the currently playing track (if any) for later comparison
    2. Open spotify:search: URI to navigate Spotify to search results
    3. Wait for search results to load
    4. Escape (defocus search bar) → Tab (first result) → Enter (play it)
    5. Compare pre/post track to give an honest response
    """
    import urllib.parse
    import time as _time

    encoded = urllib.parse.quote(query)
    uri = f"spotify:search:{encoded}"

    # Step 1: Capture track BEFORE search for comparison
    pre_track = _spotify_current_track()

    # Step 2: Open Spotify and navigate to search
    try:
        subprocess.run(["open", uri], check=True, timeout=5)
    except Exception:
        # Fallback to web search
        url = f"https://open.spotify.com/search/{encoded}"
        return open_url(url)

    # Step 3: Bring Spotify to front and wait for search results to load
    _run_osascript('tell application "Spotify" to activate')
    _time.sleep(2.5)

    # Step 4: Navigate to first result and play it.
    # After a URI search, focus is in the search bar. We need:
    #   Escape  (key 53) — defocus the search input
    #   Tab     (key 48) — move focus to the first search result
    #   Enter   (key 36) — play the focused result
    play_success, _ = _run_osascript('''
        tell application "System Events"
            tell process "Spotify"
                key code 53
                delay 0.3
                key code 48
                delay 0.3
                key code 36
            end tell
        end tell
    ''')

    if play_success:
        _time.sleep(1.0)
        # Verify something is playing
        is_playing, player_state = _run_osascript(
            'tell application "Spotify" to player state as string'
        )
        if is_playing and player_state == "playing":
            post_track = _spotify_current_track()
            # Compare pre and post to verify the track actually changed
            if post_track and (post_track != pre_track or pre_track is None):
                now_playing = f"{post_track[0]} by {post_track[1]}"
                return True, (
                    f"Searched Spotify for '{query}' — now playing: {now_playing}"
                )
            else:
                # Track didn't change — search opened but playback didn't switch
                return True, (
                    f"Opened Spotify search for '{query}'. "
                    f"Could not verify the requested song started — "
                    f"please select a result to play."
                )
        else:
            return True, (
                f"Opened Spotify search for '{query}'. "
                f"Playback did not start automatically — select a result to play."
            )
    else:
        return True, (
            f"Opened Spotify search for '{query}'. "
            f"Keyboard automation unavailable — select a result manually. "
            f"(Grant Accessibility access to enable automatic playback.)"
        )
