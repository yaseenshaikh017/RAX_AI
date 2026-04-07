"""
RAX Voice Command Pipeline
============================
STT-based wake phrase detection + full command execution pipeline.

Flow:
  PASSIVE  → record 2s chunk → transcribe (fast)
           → "hey rax"     → ACKNOWLEDGED → speak ack → LISTENING
           → "daddy's home" → start music → MUSIC (back to PASSIVE scan)
           → "stop"         → stop music/TTS → PASSIVE

  LISTENING → record until silence (VAD) → transcribe → publish STT_RESULT
            → wait for full response (including TTS) → PASSIVE

  MUSIC     → same as PASSIVE scan, but music is running
            → "stop" stops music

Wake-phrase detection uses STT (no model file needed).
To swap in openwakeword later, replace _scan_chunk() with model inference.

TTS coordination:
  The pipeline holds a TTSEngine reference.
  Acknowledgement is spoken via tts.speak() which blocks until done,
  so the mic is never recording while we are speaking.

State after each command:
  Always returns to PASSIVE. The loop is continuous.

Dependencies: sounddevice, numpy (required). faster-whisper (for STT).
"""

from __future__ import annotations

import asyncio
import re
import time
from enum import Enum
from typing import Optional, TYPE_CHECKING

from core.config import settings
from core.events import EventBus, Event, EventType
from core.state import assistant_state, AssistantPhase
from core.logger import get_logger

if TYPE_CHECKING:
    from audio.tts import TTSEngine

logger = get_logger("VoicePipeline")


# ── Audio constants ───────────────────────────────────────────────────────────

SAMPLE_RATE = 16000

# Wake scan: 2s chunks (fits "hey rax" comfortably, ~80-120ms STT on Apple Silicon)
WAKE_CHUNK_S = 2.0
WAKE_SAMPLES = int(SAMPLE_RATE * WAKE_CHUNK_S)
WAKE_MIN_RMS = 0.008           # Skip STT call if chunk is near-silence

# Command recording: 80ms frames, VAD-based termination
CMD_FRAME_S = 0.08
CMD_FRAME_SAMPLES = int(SAMPLE_RATE * CMD_FRAME_S)
CMD_SILENCE_RMS = 0.012        # RMS below this counts as silence
CMD_SILENCE_S = 1.8            # Seconds of continuous silence → end of utterance
CMD_MAX_S = 15.0               # Hard cap on recording
CMD_MIN_S = 0.4                # Minimum useful utterance length

# Misc timings
POST_ACK_PAUSE_S = 0.35        # Settle after acknowledgement TTS before recording
WAKE_COOLDOWN_S = 3.0          # Min gap between successive wake triggers


# ── Hot phrase sets ───────────────────────────────────────────────────────────
# Include common STT mishearings of each phrase

_WAKE_PHRASES = frozenset({
    "hey rax", "hey rex", "a rax", "arax",
    "hey racks", "hey rocks", "hey rack",
})

_DADDY_HOME_PHRASES = frozenset({
    "daddy's home", "daddys home", "daddy is home",
    "daddy home", "daddy s home",
})

_STOP_PHRASES = frozenset({
    "stop", "stop it", "stop music", "pause music",
    "pause", "stop playing", "stop the music", "that's enough",
})

ACK_RESPONSE = "Yes, how may I help you sir?"
STOP_CONFIRM = "Stopped."
MUSIC_START_CONFIRM = "Welcome home. Music is on."
MUSIC_FAIL = "Couldn't start music. Check Spotify or add a local file."


# ── Pipeline state ────────────────────────────────────────────────────────────

class _State(str, Enum):
    PASSIVE = "passive"          # Scanning 2s chunks for wake / hot phrases
    ACKNOWLEDGED = "acknowledged" # Playing acknowledgement (no mic scan)
    LISTENING = "listening"       # Recording user command
    PROCESSING = "processing"     # Command dispatched, waiting for response
    MUSIC = "music"               # Music active (= PASSIVE + music flag)


def _normalize(text: str) -> str:
    """Strip punctuation and lowercase for phrase matching."""
    return re.sub(r"[^\w\s']", "", text.lower()).strip()


def _phrase_in(text: str, phrases: frozenset) -> bool:
    """Return True if any phrase from the set appears in the normalized text."""
    t = _normalize(text)
    return any(p in t for p in phrases)


class VoicePipeline:
    """
    End-to-end voice command pipeline.
    Pass tts=self.tts from main.py so acknowledgements use the same voice/rate.
    """

    def __init__(self, event_bus: EventBus, tts: "Optional[TTSEngine]" = None) -> None:
        self.bus = event_bus
        self._tts = tts
        self._running = False
        self._state = _State.PASSIVE
        self._last_wake_time: float = 0.0

        # Lazy-loaded deps
        self._sd = None
        self._np = None
        self._stt = None
        self._music = None

    # ── Startup ───────────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Boot the pipeline. Returns without error if audio deps are missing."""
        if not self._load_audio_deps():
            logger.warning(
                "Voice pipeline disabled — sounddevice/numpy not installed. "
                "Run: pip install sounddevice numpy"
            )
            return

        self._load_stt()
        self._load_music()

        self._running = True
        logger.info(
            f"Voice pipeline active — say \"{settings.wake_phrase}\" to wake, "
            f"\"daddy's home\" for music, \"stop\" to stop."
        )
        await self._listen_loop()

    def _load_audio_deps(self) -> bool:
        try:
            import sounddevice as sd
            import numpy as np
            self._sd = sd
            self._np = np
            return True
        except ImportError:
            return False

    def _load_stt(self) -> None:
        try:
            from audio.stt import stt_engine
            stt_engine._ensure_model()
            self._stt = stt_engine
            logger.info("STT engine loaded for pipeline")
        except Exception as e:
            logger.error(f"STT engine unavailable: {e}")

    def _load_music(self) -> None:
        try:
            from audio.music_player import music_player
            self._music = music_player
        except Exception as e:
            logger.warning(f"Music player unavailable: {e}")

    # ── Main loop ─────────────────────────────────────────────────────────────

    async def _listen_loop(self) -> None:
        """
        Continuously scan audio for wake/hot phrases.
        PASSIVE and MUSIC states both scan; other states are entered
        synchronously within _handle_wake(), blocking this loop.
        """
        logger.info("[PASSIVE] Listening for wake phrase...")

        while self._running:
            try:
                if self._state in (_State.PASSIVE, _State.MUSIC):
                    await self._passive_scan()
                else:
                    await asyncio.sleep(0.05)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Pipeline error: {e}", exc_info=True)
                await asyncio.sleep(0.5)

    async def _passive_scan(self) -> None:
        """
        Record one 2s chunk and scan for wake / hot phrases.
        This is the only entry point for triggering any pipeline flow.
        """
        np = self._np
        sd = self._sd

        # Record 2s (blocking in executor — yields event loop)
        chunk = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: sd.rec(
                WAKE_SAMPLES, samplerate=SAMPLE_RATE,
                channels=1, dtype="float32", blocking=True,
            ).flatten(),
        )

        # Energy gate: skip STT on near-silence to avoid hallucinations
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms < WAKE_MIN_RMS:
            logger.debug(f"[SCAN] Skipped — quiet (RMS {rms:.4f})")
            return

        # Fast transcription of this chunk
        if not self._stt:
            return

        text = await asyncio.get_event_loop().run_in_executor(
            None, self._stt.transcribe_quick, chunk,
        )
        if not text:
            return

        logger.debug(f"[SCAN] '{text}'")

        # ── Route on hot phrases ──────────────────────────────────────────
        if _phrase_in(text, _STOP_PHRASES):
            logger.info(f"[SCAN] Stop phrase detected: '{text}'")
            await self._handle_stop()
            return

        if _phrase_in(text, _DADDY_HOME_PHRASES):
            logger.info(f"[SCAN] Daddy's home detected: '{text}'")
            await self._handle_daddys_home()
            return

        if _phrase_in(text, _WAKE_PHRASES):
            now = time.time()
            if now - self._last_wake_time < WAKE_COOLDOWN_S:
                logger.debug("[SCAN] Wake cooldown — ignoring")
                return
            self._last_wake_time = now
            logger.info(f"[SCAN] Wake phrase detected: '{text}'")
            await self._handle_wake()

    # ── Flow handlers ─────────────────────────────────────────────────────────

    async def _handle_wake(self) -> None:
        """
        Full wake → acknowledge → record → dispatch → return to passive.
        This method runs synchronously inside _listen_loop — the loop is
        paused for the entire duration of this call.
        """
        prev_state = self._state
        self._state = _State.ACKNOWLEDGED
        assistant_state.set_phase(AssistantPhase.WAKE_DETECTED)
        logger.info("[ACKNOWLEDGED] Speaking acknowledgement")

        # Speak acknowledgement — blocks until TTS is done
        # Mic is idle during this call (no sd.rec() running)
        await self._say(ACK_RESPONSE)

        # Brief pause to let room echo die down before opening mic
        await asyncio.sleep(POST_ACK_PAUSE_S)

        # Start recording the user's command
        self._state = _State.LISTENING
        assistant_state.set_phase(AssistantPhase.LISTENING)
        logger.info("[LISTENING] Recording command...")

        audio = await self._record_command()

        if audio is None or len(audio) < SAMPLE_RATE * CMD_MIN_S:
            logger.warning("[LISTENING] No command captured — returning to passive")
            self._state = prev_state
            assistant_state.set_phase(AssistantPhase.IDLE)
            return

        # Transcribe command
        self._state = _State.PROCESSING
        assistant_state.set_phase(AssistantPhase.THINKING)
        logger.info("[PROCESSING] Transcribing command...")

        text = await asyncio.get_event_loop().run_in_executor(
            None, self._stt.transcribe_buffer, audio,
        )

        if not text:
            logger.warning("[PROCESSING] Empty transcription — returning to passive")
            self._state = prev_state
            assistant_state.set_phase(AssistantPhase.IDLE)
            return

        logger.info(f"[COMMAND] '{text}'")

        # Handle stop/music commands that were spoken as the command
        if _phrase_in(text, _STOP_PHRASES):
            await self._handle_stop()
            self._state = _State.PASSIVE
            return

        if _phrase_in(text, _DADDY_HOME_PHRASES):
            await self._handle_daddys_home()
            self._state = _State.PASSIVE
            return

        # Dispatch through normal router pipeline
        # bus.publish() awaits all handlers (including _on_stt_result in main.py)
        # which runs the full pipeline: routing → execution → TTS response
        # After publish() returns, TTS is done and phase is IDLE
        await self.bus.publish(Event(
            type=EventType.STT_RESULT,
            data={"text": text, "source": "voice"},
        ))

        # Return to passive — preserve MUSIC state if music was playing
        self._state = _State.MUSIC if (self._music and self._music.is_playing) else _State.PASSIVE
        assistant_state.set_phase(AssistantPhase.IDLE)
        logger.info("[PASSIVE] Command handled — back to wake scan")

    async def _handle_daddys_home(self) -> None:
        """Start music. Transitions to MUSIC state."""
        if not self._music:
            logger.error("Music player not available")
            return

        success, source = self._music.play()
        if success:
            self._state = _State.MUSIC
            logger.info(f"[MUSIC] Playing via {source}")
            await self._say(MUSIC_START_CONFIRM)
        else:
            logger.warning("[MUSIC] No music source — Spotify not installed, no local file")
            await self._say(MUSIC_FAIL)
            self._state = _State.PASSIVE

    async def _handle_stop(self) -> None:
        """Stop music and/or active TTS."""
        stopped = False

        if self._music and self._music.is_playing:
            self._music.stop()
            self._state = _State.PASSIVE
            stopped = True
            logger.info("[STOP] Music stopped")

        if assistant_state.tts_active and self._tts:
            await self._tts.stop()
            stopped = True
            logger.info("[STOP] TTS stopped")

        if stopped:
            # Use subprocess `say` directly — TTSEngine state may be mid-reset
            try:
                proc = await asyncio.create_subprocess_exec(
                    "say", "-r", "220", STOP_CONFIRM,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
            except Exception:
                pass

        self._state = _State.PASSIVE

    # ── Command recording ─────────────────────────────────────────────────────

    async def _record_command(self):
        """
        Record audio frames until VAD silence timeout or max duration.
        Returns numpy array or None.
        """
        np = self._np
        sd = self._sd

        chunks = []
        silence_frames = 0
        max_frames = int(CMD_MAX_S / CMD_FRAME_S)
        silence_limit = int(CMD_SILENCE_S / CMD_FRAME_S)

        for _ in range(max_frames):
            if not self._running or self._state != _State.LISTENING:
                break

            frame = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: sd.rec(
                    CMD_FRAME_SAMPLES, samplerate=SAMPLE_RATE,
                    channels=1, dtype="float32", blocking=True,
                ).flatten(),
            )
            chunks.append(frame)

            rms = float(np.sqrt(np.mean(frame ** 2)))
            if rms < CMD_SILENCE_RMS:
                silence_frames += 1
                if silence_frames >= silence_limit:
                    logger.debug(f"[LISTENING] Silence — {len(chunks)} frames captured")
                    break
            else:
                silence_frames = 0

        if not chunks:
            return None

        audio = np.concatenate(chunks)
        duration = len(audio) / SAMPLE_RATE
        logger.info(f"[LISTENING] Captured {duration:.1f}s of audio")
        return audio

    # ── TTS helper ────────────────────────────────────────────────────────────

    async def _say(self, text: str) -> None:
        """
        Speak text and wait until done.
        Uses TTSEngine (respects mode/muted) if available,
        otherwise falls back to macOS `say` directly.
        """
        from behavior.shell import behavior
        if not behavior.should_speak():
            logger.debug(f"[SAY] Skipped (mode={assistant_state.mode}): '{text}'")
            return

        if self._tts:
            await self._tts.speak(text)
        else:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "say", "-r", str(settings.tts_rate), text,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
            except Exception as e:
                logger.error(f"[SAY] Fallback say failed: {e}")

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def stop(self) -> None:
        """Shutdown the pipeline."""
        self._running = False
        if self._music:
            self._music.stop()
        logger.info("Voice pipeline stopped")
