"""
RAX Music Player
=================
Handles music playback for hot-phrase triggers ("daddy's home").

Strategy:
  1. Spotify via URI — `open spotify:playlist:...` launches Spotify and
     starts the playlist immediately. Stop via AppleScript pause.
     Most reliable: no UI navigation, no keyboard simulation.
  2. afplay fallback — plays a local audio file if Spotify is unavailable.

To customize the playlist, change DADDYS_HOME_SPOTIFY_URI below.
To add a local fallback file, drop it at ~/Music/daddys_home.mp3 (or .wav/.aiff).
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional

from core.logger import get_logger

logger = get_logger("MusicPlayer")

# ── Configuration ─────────────────────────────────────────────────────────────

# Change this to your preferred Spotify URI (playlist, album, or track)
# Format: spotify:playlist:<id>  |  spotify:track:<id>  |  spotify:album:<id>
DADDYS_HOME_SPOTIFY_URI = "spotify:playlist:37i9dQZF1DXdPec7aLTmlC"  # Party Hits

_SPOTIFY_APP = Path("/Applications/Spotify.app")

# Local fallback: look for these filenames in these directories
_LOCAL_NAMES = ["daddys_home", "daddy_home", "welcome_home", "home"]
_LOCAL_EXTS = [".mp3", ".wav", ".aiff", ".m4a", ".flac", ".ogg"]
_LOCAL_DIRS = [
    Path.home() / "Music",
    Path.home() / "Downloads",
    Path(__file__).parent.parent.parent / "assets",
]

# How long to wait for Spotify to start playing after opening URI
_SPOTIFY_START_WAIT_S = 2.5


class MusicPlayer:
    """
    Manages music playback with Spotify-first, afplay fallback strategy.
    Call play() to start, stop() to stop. is_playing reflects current state.
    """

    def __init__(self) -> None:
        self._afplay_proc: Optional[subprocess.Popen] = None
        self._playing = False
        self._source = ""  # "spotify" | "afplay" | ""

    @property
    def is_playing(self) -> bool:
        # Also check if afplay process is still alive
        if self._source == "afplay" and self._afplay_proc:
            if self._afplay_proc.poll() is not None:
                # Process ended on its own
                self._playing = False
                self._afplay_proc = None
        return self._playing

    def play(self) -> tuple[bool, str]:
        """
        Start music. Returns (success, source_name).
        source_name: "spotify" | "afplay" | "none"
        """
        if self.is_playing:
            logger.debug("Music already playing")
            return True, self._source

        ok, msg = self._play_spotify()
        if ok:
            self._playing = True
            self._source = "spotify"
            logger.info("Music started via Spotify")
            return True, "spotify"

        logger.info(f"Spotify unavailable ({msg}) — trying local file")

        path = self._find_local_file()
        if path:
            ok = self._play_afplay(path)
            if ok:
                self._playing = True
                self._source = "afplay"
                logger.info(f"Music started via afplay: {path}")
                return True, "afplay"

        logger.warning("No music source available")
        return False, "none"

    def stop(self) -> None:
        """Stop all music playback."""
        if not self._playing and self._afplay_proc is None:
            return

        # Pause Spotify (non-fatal if it fails)
        if self._source == "spotify":
            try:
                subprocess.run(
                    ["osascript", "-e", 'tell application "Spotify" to pause'],
                    timeout=5, capture_output=True,
                )
                logger.info("Spotify paused")
            except Exception as e:
                logger.debug(f"Spotify pause error (ignored): {e}")

        # Terminate afplay
        if self._afplay_proc:
            try:
                self._afplay_proc.terminate()
                self._afplay_proc.wait(timeout=2)
            except Exception:
                pass
            self._afplay_proc = None

        self._playing = False
        self._source = ""
        logger.info("Music stopped")

    # ── Private helpers ───────────────────────────────────────────────────────

    def _play_spotify(self) -> tuple[bool, str]:
        """Launch Spotify with the configured URI and wait for playback to start."""
        if not _SPOTIFY_APP.exists():
            return False, "Spotify.app not installed"

        try:
            subprocess.run(
                ["open", DADDYS_HOME_SPOTIFY_URI],
                check=True, timeout=5, capture_output=True,
            )
            # Give Spotify time to launch and start playing
            time.sleep(_SPOTIFY_START_WAIT_S)
            return True, "ok"
        except subprocess.CalledProcessError as e:
            return False, f"open failed: {e}"
        except Exception as e:
            return False, str(e)

    def _find_local_file(self) -> Optional[str]:
        """Search known directories for a local audio file."""
        for search_dir in _LOCAL_DIRS:
            if not search_dir.exists():
                continue
            for name in _LOCAL_NAMES:
                for ext in _LOCAL_EXTS:
                    candidate = search_dir / f"{name}{ext}"
                    if candidate.exists():
                        return str(candidate)
            # Accept any audio file in the directory as last resort
            for ext in _LOCAL_EXTS:
                matches = list(search_dir.glob(f"*{ext}"))
                if matches:
                    return str(matches[0])
        return None

    def _play_afplay(self, path: str) -> bool:
        """Start afplay in background. Returns True on success."""
        if not shutil.which("afplay"):
            logger.warning("afplay not found (not on macOS?)")
            return False
        try:
            self._afplay_proc = subprocess.Popen(
                ["afplay", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as e:
            logger.error(f"afplay launch failed: {e}")
            return False


# Singleton
music_player = MusicPlayer()
