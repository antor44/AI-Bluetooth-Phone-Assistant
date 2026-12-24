#!/usr/bin/env python3
"""
AI Switchboard Assistant - Intelligent phone handler utilizing Gemini Live (Gemini 4 Live by default, Gemini 3.8 Live as an option) and Bluetooth HFP.
Detects incoming calls via D-Bus/oFono, manages audio routing through PipeWire, normalizes
caller numbers & wildcards, caches SPAM lookups, stores structured caller messages and AI
summaries, and interacts in real time.

Author: Antonio R.
Version: 4.4
License: GPL 3.0

Copyright (c) 2026 Antonio R.

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.

https://github.com/antor44/AI-Bluetooth-Phone-Assistant
"""

import os
import faulthandler
import sys
import json
import asyncio
import base64
import re
import fnmatch
import fcntl
import unicodedata
import difflib
import hashlib
import warnings
with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    try:
        import audioop  # C-speed PCM helpers. Removed in Python 3.13: the pure-Python fallbacks below are used then
    except ImportError:
        audioop = None
import sqlite3
import time
import wave
import struct
import array
import math
import subprocess
import shutil
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import aiohttp
import datetime
import warnings
import logging
import threading
import queue
import uuid
import contextlib
import io
import dbus
import dbus.mainloop.glib
from gi.repository import GLib
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

faulthandler.enable(all_threads=True)   # A crash of native code (SIGABRT, SIGSEGV) leaves the Python stack of every thread in the log instead of nothing
from zoneinfo import ZoneInfo
from collections import Counter
from google import genai
from google.genai import types

try:
    from curl_cffi import requests as curl_requests
except ImportError:
    curl_requests = None

try:
    import lameenc
except ImportError:
    lameenc = None

# Line-buffered output keeps the console and the systemd journal in real time when stdout is a pipe.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(line_buffering=True)
    except Exception:
        pass



class ThreadMutedStream:
    """Stands in for sys.stderr. Writes made by a thread that asked for silence (mute_stderr_in_this_thread) are dropped; writes of
    every other thread go through. contextlib.redirect_stderr used to do this job, but it replaces sys.stderr for the WHOLE process:
    while a text model request was waiting, the errors and warnings of every other thread were swallowed, and when two of them
    overlapped sys.stderr could stay replaced for good."""

    def __init__(self, real_stream: Any) -> None:
        self._real = real_stream
        self._local = threading.local()

    def _muted(self) -> bool:
        return getattr(self._local, "depth", 0) > 0

    def mute(self) -> None:
        self._local.depth = getattr(self._local, "depth", 0) + 1

    def unmute(self) -> None:
        self._local.depth = max(0, getattr(self._local, "depth", 0) - 1)

    def write(self, data: str) -> int:
        return len(data) if self._muted() else self._real.write(data)

    def flush(self) -> None:
        if not self._muted():
            self._real.flush()

    def __getattr__(self, name: str) -> Any:   # fileno, isatty, encoding... of the real stream
        return getattr(self._real, name)


sys.stderr = ThreadMutedStream(sys.stderr)


@contextlib.contextmanager
def mute_stderr_in_this_thread():
    """Drops what the CURRENT thread writes to stderr (noise of the Google library) without touching any other thread."""
    stream = sys.stderr
    if isinstance(stream, ThreadMutedStream):
        stream.mute()
    try:
        yield
    finally:
        if isinstance(stream, ThreadMutedStream):
            stream.unmute()


SUPPORTS_COLOR = sys.stdout.isatty()

lang_env = (os.environ.get("LANG") or "").lower()
lc_all_env = (os.environ.get("LC_ALL") or "").lower()
term_env = (os.environ.get("TERM") or "").lower()
has_utf8 = "utf-8" in lang_env or "utf-8" in lc_all_env or "utf8" in lang_env or "utf8" in lc_all_env
is_basic_term = term_env in ["xterm", "linux", "vt100"]
USE_EMOJI = has_utf8 and not is_basic_term

if SUPPORTS_COLOR:
    _R        = "\033[0m"
    _C_SERVER = "\033[96m"
    _C_CONN   = "\033[94m"
    _C_AUDIO  = "\033[92m"
    _C_WARN   = "\033[93m"
    _C_ERR    = "\033[91m"
    _C_MUTED  = "\033[90m"
else:
    _R = _C_SERVER = _C_CONN = _C_AUDIO = _C_WARN = _C_ERR = _C_MUTED = ""

ICON_SERVER   = "🚀 " if USE_EMOJI else "[SERVER] "
ICON_CONN     = "⏳ " if USE_EMOJI else "[SYSTEM] "
ICON_AUDIO    = "🎙  " if USE_EMOJI else "[AUDIO]  "
ICON_WARN     = "⚠  " if USE_EMOJI else "[ALERT]  "
ICON_ERR      = "✖  " if USE_EMOJI else "[ERROR]  "
ICON_OK       = "✔  " if USE_EMOJI else "[OK]     "
ICON_INFO     = "ℹ️  " if USE_EMOJI else "[SYSTEM] "
ICON_USER_STR = ""
ICON_ASST     = ""

warnings.filterwarnings("ignore")
logging.getLogger("google.genai").setLevel(logging.ERROR)

os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=/var/run/dbus/system_bus_socket"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "switchboard.db")
LANG_DIR = os.path.join(BASE_DIR, "languages")

# Volatile runtime state (heartbeats) lives in RAM, not in SQLite: it changes every few seconds and writing it to the
# database wore out SD cards and eMMC. The Web GUI (gui.py keeps a copy of these helpers: keep them in sync) reads it from here.
RAM_STATE_DIR = "/dev/shm"
_RAM_STATE_LOCK = threading.Lock()


def ram_state_path() -> str:
    """Path of the RAM-backed state file of this user, or an empty string when there is no writable RAM directory."""
    if os.path.isdir(RAM_STATE_DIR) and os.access(RAM_STATE_DIR, os.W_OK):
        return os.path.join(RAM_STATE_DIR, f"ai-switchboard-state-{os.getuid()}.json")
    return ""


def write_ram_state(key: str, value: Any) -> bool:
    """Stores a small volatile value in RAM. Returns False when it could not (the caller then falls back to the database)."""
    path = ram_state_path()
    if not path:
        return False
    try:
        with _RAM_STATE_LOCK:
            try:
                with open(path, "r", encoding="utf-8") as state_file:
                    data = json.load(state_file)
                if not isinstance(data, dict):
                    data = {}
            except (OSError, ValueError):
                data = {}
            data[key] = str(value)
            tmp_path = f"{path}.{os.getpid()}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as state_file:
                json.dump(data, state_file)
            os.replace(tmp_path, path)
        return True
    except Exception:
        return False


def open_db(durable: bool = True) -> sqlite3.Connection:
    """Opens the database. Durable connections keep SQLite's default of syncing every commit to disk (messages, final call
    data). Non-durable ones (live transcript updates) sync only when the WAL is checkpointed: far fewer disk writes, and
    after a power cut the database is never corrupted, at most the last live-transcript update is lost."""
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    if not durable:
        conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def find_whisper_bin() -> str:
    """Dynamically searches for the Whisper executable across common build paths."""
    paths_to_check = [
        shutil.which("whisper-cli"),
        shutil.which("main"),
        os.path.expanduser("~/whisper.cpp/build/bin/whisper-cli"),
        os.path.join(BASE_DIR, "build", "bin", "whisper-cli"),
        os.path.join(BASE_DIR, "build", "bin", "main"),
        os.path.join(BASE_DIR, "main"),
        os.path.join(BASE_DIR, "whisper-cli")
    ]
    for p in paths_to_check:
        if p and os.path.exists(p) and os.access(p, os.X_OK):
            return p
    return ""


WHISPER_BIN = find_whisper_bin()


def get_default_sink() -> str:
    """Retrieves the default PulseAudio/PipeWire sink name."""
    try:
        res = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True)
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


DEFAULTS_FILE = os.path.join(BASE_DIR, "defaults.json")   # Initial values of the settings and names of the Google models: shared with gui.py, so whichever starts first creates the same database


def load_defaults() -> Dict[str, Any]:
    """Reads defaults.json. gui.py keeps a copy of this helper: keep them in sync."""
    try:
        with open(DEFAULTS_FILE, "r", encoding="utf-8") as defaults_file:
            data = json.load(defaults_file)
        if isinstance(data, dict) and data.get("settings") and data.get("models"):
            return data
    except (OSError, ValueError):
        pass
    print(f"Error: {DEFAULTS_FILE} is missing or unreadable (it holds the initial settings and the names of the Google models).", file=sys.stderr)
    sys.exit(1)


DEFAULTS = load_defaults()
MODEL_CATALOG = DEFAULTS["models"]
LIVE_MODEL_SETTING = "live_model"                                                         # Settings key with the real-time voice model chosen in the Web GUI
LIVE_MODEL_MIGRATED_KEY = "live_model_migrated_from"                                      # Settings key that keeps the name of a saved voice model that is no longer offered
MODEL_TRANSCRIBE_LIVE = str(MODEL_CATALOG.get("online_transcription", {}).get("model", ""))   # Online real-time transcription of the caller (optional mode)
SPAM_SCORE_THRESHOLD = 65           # Risk score from which a call is tagged as SPAM
# Texts saved in the call log that the Web GUI also recognizes (gui.py keeps a copy of both constants: keep them in sync).
BLOCKED_SUMMARY_PREFIX = "Blocked by rule"                          # Summary of a call rejected by a Blacklist rule
UNANSWERED_CALL_MARKER = "Call ended by caller before answering."   # Transcript of a call the caller ended before it was answered
# Prebuilt Gemini Live voices (defaults.json): the Web GUI lists them and the voice picked there is used for every call.
VOICES_CATALOG = DEFAULTS.get("voices", {})
VOICE_FROM_GENDER = ""                                          # Value of the voice setting that means "use the voice of the assistant gender"
ASSISTANT_VOICE_BY_GENDER_PREFIX = "assistant_voice_"           # Voice saved in the Web GUI for each gender and language: prefix + gender key (female or male)
VOICE_SOURCE_CHOSEN = "chosen"                                  # The voice was picked in the Web GUI
VOICE_SOURCE_GENDER = "gender"                                  # The voice of the assistant gender (voice_names of the language file) is used
VOICE_SOURCE_GENDER_UNKNOWN_CHOICE = "gender_unknown_choice"    # The saved voice is not in the catalog: the voice of the gender is used
VOICE_SOURCE_GENDER_MISMATCH = "gender_mismatch"                # The saved voice belongs to the other gender: the voice of the gender is used
# Fallback prebuilt voices, used only when the language file does not define "voice_names".
DEFAULT_VOICE_FEMALE = str(VOICES_CATALOG.get("fallback", {}).get("female", ""))
DEFAULT_VOICE_MALE = str(VOICES_CATALOG.get("fallback", {}).get("male", ""))
API_KEY = os.environ.get("GEMINI_API_KEY")

DEFAULT_PW_INPUT  = "bluez_input.00_00_00_00_00_00.0"
DEFAULT_PW_OUTPUT = "bluez_output.00_00_00_00_00_00.1"

APP_VERSION = "4.4"
DEFAULT_LANGUAGE = DEFAULTS["settings"]["language"]  # Language of a fresh install, until another one is selected in the Web GUI

# Playback drain before hanging up (see PhoneAssistant.is_playback_drained).
PLAYBACK_BYTES_PER_SECOND = 24000 * 2   # Gemini Live output: 24 kHz, 16-bit, mono PCM
PLAYBACK_FRAME_BYTES = 2                # One 16-bit mono sample: silence must be written in whole samples
HANGUP_AUDIO_TAIL_SECONDS = 1.2         # Extra time after the estimated end of playback (PipeWire + Bluetooth SCO latency)
DEFAULT_CALLER_GAIN = float(DEFAULTS["settings"]["caller_gain"])                 # Default caller microphone gain (x)
DEFAULT_NOISE_GATE_BASE = int(DEFAULTS["settings"]["noise_gate_base"])             # Default base noise gate (RMS)
DEFAULT_VAD_START_SENSITIVITY = DEFAULTS["settings"]["vad_start_sensitivity"]  # Default VAD start sensitivity (how easily speech is detected)
MEMORY_DETAIL_FULL = "full"   # Value of the memory detail setting that sends the conversation of each remembered call instead of only its summary
DEFAULT_MEMORY_MAX_CALLS = int(DEFAULTS["settings"]["memory_max_calls"])   # Default number of earlier calls remembered (0 = no memory unless a number or category rule sets its own)
DEFAULT_MEMORY_DETAIL = DEFAULTS["settings"]["memory_detail"]   # Default detail of each remembered call
DEFAULT_MEMORY_CALL_CHARS = int(DEFAULTS["settings"]["memory_call_chars"])   # Default maximum characters of the conversation of one remembered call
DEFAULT_VAD_PREFIX_PADDING_MS = int(DEFAULTS["settings"]["vad_prefix_padding_ms"])      # Default VAD prefix padding (ms)
HYBRID_VAD_SILENCE_OFFSET_MS = int(DEFAULTS["settings"]["hybrid_vad_silence_offset_ms"])   # The hybrid VAD silence is the one of the server VAD plus this (ms), by default and every time the server one is changed
BOSS_NAME_KEY = "boss_name"   # Global setting (the same for every language and for both genders of the secretary); its first value is in defaults.json
DEFAULT_VAD_SILENCE_DURATION_MS = int(DEFAULTS["settings"]["vad_silence_duration_ms"])    # Default VAD silence (ms) before Gemini Live considers that the caller finished speaking
DEFAULT_HYBRID_VAD_ENABLED = DEFAULTS["settings"]["hybrid_vad_enabled"] == "true"          # Hybrid VAD: the switchboard tells Gemini Live when the caller stopped speaking, without waiting for the server silence
DEFAULT_HYBRID_VAD_SILENCE_MS = int(DEFAULTS["settings"]["hybrid_vad_silence_ms"])         # Silence (ms) the switchboard needs before it signals the end of the caller's speech
DEFAULT_HYBRID_VAD_LEVEL_RATIO = float(DEFAULTS["settings"]["hybrid_vad_level_ratio"])     # A chunk quieter than this fraction of the recent speech level counts as silence (so a steady TV level does not keep the turn open)
DEFAULT_HYBRID_VAD_MIN_SPEECH_MS = int(DEFAULTS["settings"]["hybrid_vad_min_speech_ms"])   # Speech shorter than this (clicks, noise bursts) never signals an end of speech
DEFAULT_HYBRID_VAD_ENVELOPE_HALF_LIFE_S = float(DEFAULTS["settings"]["hybrid_vad_envelope_half_life_s"])   # Time in which the remembered speech level halves
MIC_BYTES_PER_MS = 16000 * 2 // 1000        # Microphone audio sent to Gemini Live: 16 kHz, 16-bit, mono
DEFAULT_PLAYBACK_LEAD_SILENCE_MS = int(DEFAULTS["settings"]["playback_lead_silence_ms"])  # Default silence (ms) written before the first model audio so the Bluetooth link does not swallow the first word
DEFAULT_PLAYBACK_FIRST_LEAD_SILENCE_MS = int(DEFAULTS["settings"]["playback_first_lead_silence_ms"])   # Silence (ms) before the first audio of a call: the Bluetooth voice link that has just been opened needs longer than a restart of the player
DEFAULT_PLAYBACK_PREWARM = DEFAULTS["settings"]["playback_prewarm"] == "true"                          # Start the player (with that silence) as soon as the conversation connects, not when the first sentence arrives
ASSISTANT_TURN_GAP_SECONDS = 4.0         # Output chunks closer than this belong to the same assistant turn (farewell detection)
HOLD_ACCEPT_WINDOW_SECONDS = 25.0        # An assistant "I'll wait" phrase only starts a hold if the caller asked to wait this recently
HOLD_RESUME_EXCHANGES = 2                # Caller turns dismissed during a hold but answered by the assistant that end the hold
HOLD_RESUME_REPLY_SECONDS = 15.0         # Max delay between a dismissed caller turn and the assistant reply that counts as evidence
HOLD_RESUME_WINDOW_SECONDS = 60.0        # The HOLD_RESUME_EXCHANGES exchanges must happen within this time
HOLD_RESUME_MIN_WORDS = 5                # A reply shorter than this is not considered a real answer
# Languages written in the Latin script: a transcription made mostly of other scripts is a recognition error there
LATIN_SCRIPT_LANGS = {"es", "en", "fr", "it", "pt", "de", "ca", "gl", "eu", "nl", "sv", "da", "no", "nb", "fi", "pl", "cs", "ro"}
ALT_ATTACH_WINDOW_S = 10.0               # An alternative transcription and a Gemini line this close in time belong together
ALT_NEAR_S = 2.0                         # …and when they are this close they are paired even if the words differ a lot
ALT_MIN_RATIO = 0.30                     # Minimum text similarity to pair them when they are not that close
ALT_ORPHAN_AFTER_S = 4.0                 # An alternative text with no Gemini line after this long is written on its own line
ONLINE_LABEL = "Gemini 3.5 Transcribe Live"
FAREWELL_VETO_SECONDS = 20.0             # After the text model says the caller has not closed the call, new goodbyes / hangup requests are ignored this long
SELF_INTERRUPT_WINDOW_SECONDS = 1.5      # An interruption this soon after a text instruction we sent ourselves is not a caller barge-in
HOLD_RENEW_WINDOW_SECONDS = 60.0         # The assistant's waiting phrases only renew a hold within this time of a real wait request
SEMANTIC_VOTE_TIMEOUT = 8.0              # Seconds to wait for the text-model opinion; without an answer there is simply no vote
SEMANTIC_MIN_INTERVAL = 10.0             # Minimum seconds between two semantic checks of the same kind
SEMANTIC_MAX_PER_CALL = 12               # Safety limit of semantic checks per call (cost)
QUOTA_USAGE_KEY_PREFIX = "model_usage:"  # Settings key model_usage:<quota day>:<model> = requests made that day (gui.py reads it)
QUOTA_STATE_KEY_PREFIX = "model_quota:"  # Settings key model_quota:<model> = JSON with the last quota error of that model (gui.py reads it)
QUOTA_BLOCK_MIN_SECONDS = 5.0            # A quota error that asks for a shorter wait than this does not block the model
SPAM_FILTER_LOOKUP_TIMEOUT_SECONDS = 12.0   # SPAM filter mode, unknown numbers left to the AI: longest wait for the SPAM verdict before answering
SPAM_FILTER_UNKNOWN_CHOICES = ("phone", "ai")   # What the SPAM filter mode does with a number that is not in the contact list
GREETING_PHASE_TURNS = 1                 # Assistant turns that must be over before an expression that is both a greeting and a farewell ("buenas noches") can count as a farewell
SAFETY_CATEGORIES_OFF = ("HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")   # Phone calls can contain anything: the text model must analyze it anyway
DB_WRITE_MIN_INTERVAL = 2.0              # Live transcript writes to SQLite are merged: at most one write per interval (fewer writes = longer SD / eMMC life)
WHISPER_QUEUE_MAX = 8                    # Pending Whisper jobs per call; beyond this the oldest work is not worth waiting for
HANGUP_STREAM_QUIET_SECONDS = 1.0       # No new audio from the model for this long before cutting the call
HANGUP_MAX_WAIT_SECONDS = 20.0          # Safety limit: never wait longer than this for the audio to finish
FAREWELL_CONFIRMED_GRACE_SECONDS = 0.5  # Reduced grace wait once the text model already confirmed the caller closed the call
FAREWELL_CANCEL_DEFER_SECONDS = 1.0     # Wait briefly on 1-2 word utterances during a pending farewell in case online/Whisper confirms goodbye
FAREWELL_CALLER_SPEECH_WAIT_SECONDS = 8.0  # The server reported the caller speaking during a pending farewell: wait this long for the transcription before hanging up
AUTO_CLEANUP_CHECK_SECONDS = 900.0      # How often the daemon checks whether the automatic cleanup is enabled and due (also the retry time while a call is running)
AUTO_CLEANUP_INTERVAL_SECONDS = 86400.0  # Time between two automatic cleanups (the first one runs when the daemon starts)
MARKER_TAG_PAIRS = {"<": ">", "[": "]", "{": "}"}   # Opening and closing characters of the markers the model writes instead of speech (<no speech>, [No answer], {pause})
ROUTING_SETTLE_MAX_SECONDS = 2.0        # Longest wait before the greeting for the monitor players and the PipeWire links to settle
ROUTING_SETTLE_PAUSE_SECONDS = 0.3      # Pause after a routing change before checking again (the session manager needs a moment to react)
LEGACY_AAC_EXT = ".m4a"                 # Small compressed copy that older versions created next to a recording
HOLD_MAX_TOTAL_SECONDS = 900.0          # Accumulated hold time of one call after which the grace warning starts (15 minutes)
CALL_MAX_TOTAL_SECONDS = 1800.0         # Absolute maximum length of a call answered by the switchboard (30 minutes), whatever the hold or category settings
CALL_LIMIT_GRACE_SECONDS = 20.0         # After the assistant announces that limit the call is cut this long afterwards, even if the caller keeps talking
SILENCE_PROMPT_SECONDS = 12.0             # The caller is silent this long in their turn (and the call is not on hold): the assistant asks if they are still there
SILENCE_AFTER_PROMPT_SECONDS = 15.0      # Silence that goes on this long after that question starts the warning that the call will be hung up
SILENCE_GRACE_SECONDS = 20.0             # After that warning, the call is closed this long afterwards if nobody speaks

# Long calls with Gemini Live (see PhoneAssistant.live_session_supervisor). Google limits one WebSocket connection to about
# 10 minutes, and an audio session without context window compression to 15 minutes.
LIVE_CONNECT_ATTEMPTS = 3                # Tries to open the first Gemini Live connection of a call before leaving the call to the phone
LIVE_CONNECT_RETRY_SECONDS = 1.0         # Wait between those tries
LIVE_RECONNECT_MAX_ATTEMPTS = 6          # Consecutive failed reconnections before the call is ended
LIVE_RECONNECT_BACKOFF_SECONDS = 1.0     # First wait between two reconnection attempts (it doubles each time)
LIVE_RECONNECT_BACKOFF_MAX_SECONDS = 8.0
LIVE_RESTORE_DIALOGUE_CHARS = 2500       # Conversation text sent to a brand new session when there is no resumption handle
LIVE_RESTORE_DIALOGUE_LINES = 40         # ... and the maximum number of lines of it
LIVE_MIN_RESUME_RUN_SECONDS = 5.0        # A connection that lasted less than this does not reset the failed-attempts counter
LIVE_STALE_HANDLE_FAILURES = 2           # After this many failed attempts the resumption handle is dropped (the context is rebuilt from the text)

# Calls that stay on the phone (see PhoneAssistant.run_phone_passthrough).
PASSTHROUGH_POLL_SECONDS = 0.2           # How often the state of the call is read while it stays on the phone (short: the audio is released right after the call is answered)
PASSTHROUGH_RELEASE_DELAY_SECONDS = 1.0  # The call audio is released this long after the call is answered (releasing it while the call still rings leaves the call without sound on the phone)
PASSTHROUGH_END_CONFIRM_SECONDS = 4      # A call that is not listed any more for this long has ended
PASSTHROUGH_PROFILE_CHECK_SECONDS = 2    # After the audio is released, the audio profile of the phone is checked this often, in case something switches it on again
PASSTHROUGH_RELEASE_PROFILE = "off"      # Audio profile that closes the audio channel so the phone keeps the call audio (the hands-free control link stays up)
PASSTHROUGH_MAX_SECONDS = 4 * 3600       # Safety limit: a call that stays on the phone is not followed for longer than this
PASSTHROUGH_SILENCE_TAIL_SECONDS = 1.5   # The local speakers stay silenced this long after the call audio is released (the phone audio may still be flowing)
PACTL_TIMEOUT_SECONDS = 3.0              # Maximum wait for one pactl command
GREETING_MODES = ("exact", "adaptive")  # Values of the greeting style, in the general setting, in a whitelist rule and in a category
BT_CALL_PROFILES = ["headset-audio-gateway", "headset-head-unit", "hfp-ag", "hfp-hf"]   # Same order as enforce_bluetooth_call_profile
BT_CALL_PROFILE_PATTERN = r"headset|hfp|hsp|head-unit|audio-gateway"   # Names of the call (hands-free) audio profiles found on the card
ADAPTIVE_GREETING_PROTECT_SECONDS = 1.5  # Adaptive greeting: the caller is muted only this long after answering (pickup clicks and noise)

# Bluetooth reconnection watchdog (see BluetoothWatchdog).
DB_BUSY_TIMEOUT_SECONDS = 15.0          # How long a SQLite connection waits for the lock held by the other process (daemon / Web GUI)
BT_SLOW_CYCLE_SECONDS = 20.0             # A watchdog cycle slower than this is reported in the console (a blocked D-Bus call)
OFONO_HANDSFREE_INTERFACE = "org.ofono.Handsfree"
BATTERY_LEVEL_STEPS = 5                  # oFono / HFP report the phone battery as 0..5
BATTERY_UNKNOWN = -1                     # Published when the phone does not report its battery
BT_HFP_AG_UUID = "0000111f-0000-1000-8000-00805f9b34fb"  # Hands-Free Audio Gateway profile (the phone side)
BT_WATCHDOG_INTERVAL_SECONDS = 10.0
BT_RECONNECT_BACKOFF_MIN_SECONDS = 10.0
BT_RECONNECT_BACKOFF_MAX_SECONDS = 120.0
BT_PURPOSE = {"released": False}         # True while the phone was released on purpose (paused with calls left to the phone): not a lost connection
BT_RELEASE_TIMEOUT_SECONDS = 5           # Maximum wait for BlueZ when the phone is released at shutdown
BT_CONNECT_TIMEOUT_SECONDS = 30
BT_RESUME_VERIFY_SECONDS = 25.0        # After a start or a resume the phone must be connected with its call profile ready within this time
BT_RESUME_POLL_SECONDS = 2.0            # Pause between checks while waiting for the link after a start or a resume
BT_RECOVERY_SETTLE_SECONDS = 3.0        # Pause after the clean-start steps before the link is checked again
BT_REASON_START = "start"               # Reasons written in the log when the link is verified
BT_REASON_RESUME = "resume"
# --- Phone pairing / removal from the Web GUI (the GUI writes a command to the settings table, the daemon runs it) ---
BT_COMMAND_SETTING = "bt_command"                 # JSON written by the Web GUI: {"id", "action", "address", "password_key"}; cleared by the daemon when it starts running it
BT_RESULT_SETTING = "bt_command_result"           # JSON written by the daemon: {"id", "action", "address", "status", "detail", "passkey", "time"} (status: running / ok / error / busy)
BT_DEVICES_STATE_KEY = "bt_devices"               # JSON list of the Bluetooth devices BlueZ knows (RAM state, database fallback): read by the Web GUI
BT_SUDO_FILE_PREFIX = "ai-switchboard-bt-sudo-"   # RAM file <RAM_STATE_DIR>/<prefix><uid>-<command id> (mode 0600) that carries the sudo password of one command; deleted as soon as it is read
BT_COMMAND_ID_PATTERN = r"^[0-9a-f]{32}$"        # Format of a command id (hex uuid): it is part of a file name, so nothing else is accepted
BT_ACTIONS = ("scan", "pair", "remove", "reset")  # Commands the Web GUI can send
BT_STATUS_RUNNING = "running"
BT_STATUS_OK = "ok"
BT_STATUS_ERROR = "error"
BT_STATUS_BUSY = "busy"                           # The command was not run: a call is going on or another command is running
BT_COMMAND_POLL_SECONDS = 1.0                     # How often the daemon looks for a command from the Web GUI
BT_SCAN_SECONDS = 15.0                            # Duration of a device search started from the Web GUI
BT_SCAN_PUBLISH_SECONDS = 1.0                     # While searching, the list of devices is published this often
BT_PAIR_TIMEOUT_SECONDS = 90.0                    # Longest wait for the pairing (the user must accept it on the phone)
BT_CONNECT_AFTER_PAIR_TIMEOUT_SECONDS = 30.0      # Longest wait for the connection after pairing
BT_SERVICE_COMMAND_TIMEOUT_SECONDS = 60.0         # Longest time of one systemctl command of the reset
BT_SERVICE_SETTLE_SECONDS = 2.0                   # Pause after restarting Bluetooth and oFono, before the audio services are started again
BT_SYSTEM_SERVICES = ("bluetooth", "ofono")       # System services restarted by the reset (needs administrator rights)
BT_USER_AUDIO_SERVICES = ("wireplumber", "pipewire", "pipewire-pulse")   # User audio services stopped (in this order) and started again (reverse order) by the reset
BT_PHONE_MAJOR_DEVICE_CLASS = 2                   # Major device class of a phone in the Bluetooth class of device
BT_DEVICE_CLASS_MAJOR_SHIFT = 8
BT_DEVICE_CLASS_MAJOR_MASK = 0x1F
BT_AGENT_COMMANDS = ("power on", "pairable on", "agent on", "default-agent")   # bluetoothctl lines that prepare the pairing (the same sequence the README gives)
BT_CONNECT_SUCCESS_PATTERN = r"Connection successful"
BT_CONNECT_FAILURE_PATTERN = r"Failed to connect"
BT_PAIR_ANSWER = "yes"                            # Answer to the passkey question: the user compares the code with the one on the phone and accepts it there
BT_CTL_QUIT_WAIT_SECONDS = 5.0                    # Wait for bluetoothctl to exit after 'quit' before it is killed
BT_CTL_POLL_SECONDS = 0.2                         # Pause between two checks of the bluetoothctl output
BT_CTL_READ_BYTES = 4096
BT_CTL_SETUP_SETTLE_SECONDS = 1.5                 # Wait after the setup lines, so what bluetoothctl answered to them is not taken for the result of the pairing
BT_PAIR_PASSKEY_PATTERN = r"Confirm passkey (\d+)"
BT_PAIR_SUCCESS_PATTERN = r"Pairing successful"
BT_PAIR_FAILURE_PATTERN = r"Failed to pair|AuthenticationFailed|AuthenticationCanceled|AuthenticationRejected|AuthenticationTimeout|ConnectionAttemptFailed|org\.bluez\.Error\.\w+"
BT_ANSI_PATTERN = r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x01|\x02"   # Colour codes that bluetoothctl writes even when its output is not a terminal
BT_MAC_PATTERN = r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$"
BT_FAILURES_KEY = "bt_watchdog_failures"          # Runtime setting: watchdog cycles that failed in a row (the Web GUI warns when there are several)
BT_ERROR_REMINDER_CYCLES = 10                     # While the watchdog keeps failing with the same error, the log repeats it every this many cycles
DBUS_OBJECT_GONE_ERRORS = ("org.freedesktop.DBus.Error.UnknownObject", "org.ofono.Error.NotFound")
BT_OPERATION_LOCK = threading.Lock()              # Only one blocking Bluetooth operation at a time: a watchdog cycle, a link check or a command of the Web GUI
BT_MANAGER_BUSY = threading.Event()               # Set while a Web GUI command runs: the watchdog does not touch the link meanwhile
BT_WATCHDOG_REF: Dict[str, Any] = {"watchdog": None}   # The running BluetoothWatchdog, so a command can ask it to reconnect at once
WHISPER_AUTO_LANGUAGE = "auto"          # Whisper.cpp detects the spoken language by itself (bilingual mode)
BILINGUAL_MODE_SETTING = "bilingual_mode"
BILINGUAL_LANGUAGES_SETTING = "bilingual_languages"
BILINGUAL_DROPPED_WORD_LISTS = ("foreign_noise",)   # Lists that make no sense when several languages are allowed: foreign words are real speech then
BT_MODEM_MISSING_CYCLES = 3             # Connected phone without an oFono modem for this many cycles -> reconnect the profile

ACTIVE_ASSISTANT = None
ACTIVE_TASKS = set()
GLIB_LOOP = None

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "caller_type":            {"type": "string", "enum": ["friend_family", "work", "spam", "commercial", "unknown"]},
        "risk_score":             {"type": "integer", "minimum": 0, "maximum": 100},
        "insult_detected":        {"type": "boolean"},
        "private_data_requested": {"type": "boolean"},
        "caller_name":            {"type": "string"},
        "company":                {"type": "string"},
        "summary":                {"type": "string"},
        "caller_language":        {"type": "string"},
        "response_text":          {"type": "string"}
    },
    "required": ["caller_type", "risk_score", "insult_detected", "private_data_requested", "summary", "response_text"]
}


def get_home_numbering(lang_code: str = "") -> Dict[str, Any]:
    """Loads the home country numbering plan (home_country_code, home_national_length) from the active language's spam.json."""
    active_lang = lang_code
    if not active_lang:
        conn = None
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            row = conn.execute("SELECT value FROM settings WHERE key='language'").fetchone()
            active_lang = row[0] if row and row[0] else DEFAULT_LANGUAGE
        except Exception:
            active_lang = DEFAULT_LANGUAGE
        finally:
            if conn:
                conn.close()
    path = os.path.join(LANG_DIR, active_lang, "spam.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def build_e164(raw_number: str, numbering: Optional[Dict[str, Any]] = None) -> str:
    """Builds an E.164 number (with a leading "+") from a caller ID string.

    A "+" or "00" prefix is trusted as is. For numbers without an international marker, the home numbering plan
    of the active language (spam.json: "home_country_code" and "home_national_length") decides whether the
    country code must be added. Without that information the digits are assumed to be complete."""
    if numbering is None:
        numbering = get_home_numbering()
    raw = (raw_number or "").strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if raw.startswith("+"):
        return f"+{digits}"
    if digits.startswith("00"):
        return f"+{digits[2:]}"
    country_code = re.sub(r"\D", "", str(numbering.get("home_country_code", "")))
    try:
        national_length = int(numbering.get("home_national_length", 0))
    except (TypeError, ValueError):
        national_length = 0
    if not country_code or national_length <= 0:
        return f"+{digits}"
    significant = digits[1:] if (digits.startswith("0") and len(digits) - 1 == national_length) else digits
    if len(significant) == national_length:
        return f"+{country_code}{significant}"
    return f"+{digits}"


def normalize_phone_candidates(raw_number: str, numbering: Optional[Dict[str, Any]] = None) -> Tuple[str, str, List[str]]:
    """Normalizes an incoming phone number into (digits_only, national_or_full_digits, matching_candidates) using the active numbering plan."""
    if numbering is None:
        numbering = get_home_numbering()
    raw = (raw_number or "").strip()
    raw_digits = re.sub(r"\D", "", raw)
    has_intl_prefix = raw.startswith("+") or raw_digits.startswith("00")
    digits = raw_digits[2:] if raw_digits.startswith("00") else raw_digits

    country_code = re.sub(r"\D", "", str(numbering.get("home_country_code", "")))
    try:
        national_length = int(numbering.get("home_national_length", 0))
    except (TypeError, ValueError):
        national_length = 0

    if country_code and national_length > 0:
        if digits.startswith(country_code) and len(digits) == len(country_code) + national_length:
            national = digits[len(country_code):]
        elif digits.startswith(country_code + "0") and len(digits) == len(country_code) + 1 + national_length:
            national = digits[len(country_code) + 1:]
        elif not has_intl_prefix and digits.startswith("0") and len(digits) - 1 == national_length:
            national = digits[1:]
        else:
            national = digits
    else:
        national = digits

    e164 = build_e164(raw_number, numbering)
    e164_digits = e164.lstrip("+")

    candidates = []
    for item in [national, digits, e164_digits, e164, raw]:
        if item and item not in candidates:
            candidates.append(item)
    return digits, national, candidates


def normalize_contact_pattern(pattern: str, numbering: Optional[Dict[str, Any]] = None) -> str:
    """Normalizes a stored contact number or wildcard pattern while preserving * and ? characters."""
    if numbering is None:
        numbering = get_home_numbering()
    raw = (pattern or "").strip()
    cleaned = re.sub(r"[^\d\*\?\+]", "", raw)
    has_intl_prefix = cleaned.startswith("+") or cleaned.startswith("00")
    if cleaned.startswith("00"):
        cleaned = cleaned[2:]
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:]

    if not any(w in cleaned for w in ("*", "?")):
        country_code = re.sub(r"\D", "", str(numbering.get("home_country_code", "")))
        try:
            national_length = int(numbering.get("home_national_length", 0))
        except (TypeError, ValueError):
            national_length = 0
        if country_code and national_length > 0:
            if cleaned.startswith(country_code) and len(cleaned) == len(country_code) + national_length:
                cleaned = cleaned[len(country_code):]
            elif cleaned.startswith(country_code + "0") and len(cleaned) == len(country_code) + 1 + national_length:
                cleaned = cleaned[len(country_code) + 1:]
            elif not has_intl_prefix and cleaned.startswith("0") and len(cleaned) - 1 == national_length:
                cleaned = cleaned[1:]
    return cleaned


def monitor_volume_percent() -> int:
    """Monitoring volume (0-100) configured in the control panel."""
    try:
        return max(0, min(100, int(float(get_config("monitor_volume", "100")))))
    except ValueError:
        return 100


def find_sink_input_ids(pactl_listing: str, process_id: int) -> List[str]:
    """Returns the sink-input ids that belong to a process, parsed from `pactl list sink-inputs`."""
    ids = []
    for block in pactl_listing.split("Sink Input #")[1:]:
        lines = block.splitlines()
        if not lines:
            continue
        if re.search(rf'application\.process\.id\s*=\s*"{process_id}"', block):
            ids.append(lines[0].strip())
    return ids


class MonitorWriter:
    """Feeds a monitoring player (pacat) from a bounded queue and a worker thread.

    Writing to a pipe from the asyncio loop blocks the whole call loop whenever the player is slower than
    the incoming audio, which delays microphone reads and recording timestamps. Monitoring is best-effort,
    so chunks are dropped when the queue is full instead of waiting.
    """

    def __init__(self, proc, max_chunks: int = 400):
        self.proc = proc
        self.chunks = queue.Queue(maxsize=max_chunks)
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def write(self, data: bytes) -> None:
        try:
            self.chunks.put_nowait(data)
        except queue.Full:
            try:
                self.chunks.get_nowait()
                self.chunks.put_nowait(data)
            except (queue.Empty, queue.Full):
                pass

    def clear(self) -> None:
        """Drops every chunk that is still waiting to be written to the player."""
        try:
            while True:
                self.chunks.get_nowait()
        except queue.Empty:
            pass

    def _run(self) -> None:
        while True:
            try:
                chunk = self.chunks.get(timeout=1.0)
            except queue.Empty:
                if self.proc.poll() is not None:
                    return
                continue
            try:
                self.proc.stdin.write(chunk)
                self.proc.stdin.flush()
            except Exception:
                return


# Call recordings are stored as MP3 when the optional "lameenc" encoder is installed (WAV otherwise).
AUDIO_EXT = ".mp3" if lameenc is not None else ".wav"
MP3_BITRATE_MONO_KBPS = 32
MP3_BITRATE_STEREO_KBPS = 64
MP3_QUALITY = 5
MP3_CHUNK_BYTES = 1 << 20

MEMORY_MODES = ("priority", "disabled", "only_categories", "only_numbers", "only_global")
MEMORY_MODE_ALIASES = {"per_number": "only_numbers", "per_category": "only_categories", "global": "only_global"}


def normalize_memory_mode(value: str) -> str:
    """Maps legacy memory modes to the current ones and falls back to the priority system."""
    mode = MEMORY_MODE_ALIASES.get(value, value)
    return mode if mode in MEMORY_MODES else "priority"


def encode_pcm_to_mp3(pcm: bytes, sample_rate: int, channels: int) -> bytes:
    """Encodes 16-bit little-endian PCM into an MP3 byte string using LAME."""
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(MP3_BITRATE_STEREO_KBPS if channels == 2 else MP3_BITRATE_MONO_KBPS)
    encoder.set_in_sample_rate(sample_rate)
    encoder.set_out_sample_rate(sample_rate)
    encoder.set_channels(channels)
    encoder.set_quality(MP3_QUALITY)
    frame_bytes = 2 * channels
    pcm = pcm[:len(pcm) - (len(pcm) % frame_bytes)]
    chunk = MP3_CHUNK_BYTES - (MP3_CHUNK_BYTES % frame_bytes)
    out = bytearray()
    for start in range(0, len(pcm), chunk):
        out += encoder.encode(pcm[start:start + chunk])
    out += encoder.flush()
    return bytes(out)


def save_pcm_recording(path: str, pcm: bytes, sample_rate: int, channels: int) -> None:
    """Saves 16-bit PCM as MP3 when the path ends with .mp3 (and the encoder is available), otherwise as WAV."""
    if path.lower().endswith(".mp3") and lameenc is not None:
        tmp_path = path + ".part"
        with open(tmp_path, "wb") as f:
            f.write(encode_pcm_to_mp3(pcm, sample_rate, channels))
        os.replace(tmp_path, path)
        return
    with wave.open(path, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)


def interleave_to_stereo(left_pcm: bytes, right_pcm: bytes) -> bytes:
    """Interleaves two mono 16-bit PCM tracks into one stereo track (left, right)."""
    frames = min(len(left_pcm), len(right_pcm)) // 2
    left = array.array("h")
    left.frombytes(memoryview(left_pcm)[:frames * 2])
    stereo = array.array("h", [0]) * (frames * 2)
    stereo[0::2] = left
    del left
    right = array.array("h")
    right.frombytes(memoryview(right_pcm)[:frames * 2])
    stereo[1::2] = right
    del right
    if sys.byteorder == "big":
        stereo.byteswap()
    return stereo.tobytes()


def match_contact_rule(caller_number: str, numbering: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, str]]:
    """Matches caller_number against contacts (exact match first, most specific wildcard second).
    If an exact rule has an empty tag, it inherits the tag from the most specific matching wildcard
    of the same type (whitelist/blacklist) without altering any other field of the exact rule."""
    if numbering is None:
        numbering = get_home_numbering()
    _, _, caller_candidates = normalize_phone_candidates(caller_number, numbering)
    if not caller_candidates:
        return None

    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        try:
            rows = conn.execute("SELECT number, type, prompt_rules, tag, note, mem_mode, mem_calls, mem_days, greeting, phone_passthrough, greeting_mode FROM contacts").fetchall()
        except sqlite3.OperationalError:
            rows = [tuple(r) + ("", None, None, "", 0, "") for r in conn.execute("SELECT number, type, prompt_rules, tag, note FROM contacts").fetchall()]
    except Exception:
        rows = []
    finally:
        conn.close()

    exact_matches = []
    wildcard_matches = []

    for row in rows:
        pat_raw, c_type, prompt_rules, tag, note, mem_mode, mem_calls, mem_days, greeting, phone_passthrough, greeting_mode = row
        pat_norm = normalize_contact_pattern(pat_raw, numbering)
        if not pat_norm:
            continue

        entry = {
            "pattern": pat_raw,
            "normalized_pattern": pat_norm,
            "type": c_type or "whitelist",
            "prompt_rules": prompt_rules or "",
            "tag": tag or "",
            "note": note or "",
            "mem_mode": mem_mode or "",
            "mem_calls": mem_calls,
            "mem_days": mem_days,
            "greeting": greeting or "",
            "phone_passthrough": bool(phone_passthrough),
            "greeting_mode": greeting_mode or ""
        }

        if any(w in pat_norm for w in ("*", "?")):
            for cand in caller_candidates:
                if fnmatch.fnmatchcase(cand, pat_norm):
                    literal_len = len(re.sub(r"[\*\?]", "", pat_norm))
                    wildcard_matches.append((literal_len, len(pat_norm), entry))
                    break
        else:
            if pat_norm in caller_candidates or pat_raw.strip() in caller_candidates:
                exact_matches.append(entry)

    if wildcard_matches:
        wildcard_matches.sort(key=lambda x: (x[0], x[1]), reverse=True)

    if exact_matches:
        matched = exact_matches[0]
        if not matched["tag"].strip() and wildcard_matches:
            for _, _, wc_entry in wildcard_matches:
                if wc_entry["type"] == matched["type"] and wc_entry["tag"].strip():
                    matched = dict(matched)
                    matched["tag"] = wc_entry["tag"]
                    matched["tag_source"] = wc_entry["pattern"]
                    break
        return matched

    if wildcard_matches:
        return wildcard_matches[0][2]

    return None


def format_spam_url(url_template: str, raw_number: str, numbering: Optional[Dict[str, Any]] = None) -> str:
    """Formats a SPAM lookup URL supporting {number}, {national}, and {e164} (URL-encoded, "+" becomes %2B)."""
    if numbering is None:
        numbering = get_home_numbering()
    digits, national, _ = normalize_phone_candidates(raw_number, numbering)
    e164 = build_e164(raw_number, numbering)

    url = url_template
    # A template that already carries a country code before {number} (e.g. "/num/%2B34{number}") needs the national part only.
    embedded = re.search(r"(?:%2B|\+)(\d{1,3})\{number\}", url)
    number_value = digits
    if embedded and digits.startswith(embedded.group(1)):
        number_value = digits[len(embedded.group(1)):]
    url = url.replace("{number}", number_value)
    url = url.replace("{national}", national)
    url = url.replace("{e164}", urllib.parse.quote(e164, safe=""))
    return url


def clean_html_for_spam(raw_html: str) -> str:
    """Extracts page title and strips script, style, header, nav, select, footer, and HTML tags."""
    if not raw_html:
        return ""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.DOTALL | re.IGNORECASE)
    title_text = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else ""

    text = re.sub(r"<!--.*?-->", " ", raw_html, flags=re.DOTALL)
    text = re.sub(
        r"<(script|style|noscript|svg|head|header|nav|footer|select|datalist|aside|form|iframe)\b[^>]*>.*?</\1>",
        " ", text, flags=re.DOTALL | re.IGNORECASE
    )
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return f"{title_text} — {text}".strip(" —") if title_text else text


def build_accept_language(lang_code: str) -> str:
    """Builds the Accept-Language header from the active language (e.g. "es-ES" -> "es-ES,es;q=0.9,en;q=0.8")."""
    active = lang_code or DEFAULT_LANGUAGE
    primary = active.split("-")[0]
    fallback = DEFAULT_LANGUAGE.split("-")[0]
    header = f"{active},{primary};q=0.9"
    if primary != fallback:
        header += f",{fallback};q=0.8"
    return header


async def fetch_spam_page_async(url: str, http_session: aiohttp.ClientSession, lang_code: str = DEFAULT_LANGUAGE) -> Tuple[int, str]:
    """Fetches a SPAM lookup page using curl_cffi (Chrome TLS), aiohttp, or system curl with browser headers."""
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else "https://www.google.com/"
    accept_lang = build_accept_language(lang_code)

    if curl_requests is not None:
        try:
            # Do not override User-Agent when impersonating Chrome: curl_cffi sets matching Chrome headers and TLS fingerprint
            chrome_headers = {
                "Accept-Language": accept_lang,
                "Referer": origin
            }
            resp = await asyncio.to_thread(
                curl_requests.get, url, headers=chrome_headers, impersonate="chrome", timeout=5
            )
            if resp.status_code == 200 and resp.text:
                return resp.status_code, resp.text
        except Exception:
            pass

    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": accept_lang,
        "Referer": origin,
        "Upgrade-Insecure-Requests": "1"
    }

    if shutil.which("curl"):
        try:
            proc = await asyncio.create_subprocess_exec(
                "curl", "-sL", "--max-time", "5",
                "-w", "\n__HTTP_STATUS__:%{http_code}",
                "-A", headers["User-Agent"],
                "-H", f"Accept: {headers['Accept']}",
                "-H", f"Accept-Language: {headers['Accept-Language']}",
                "-H", f"Referer: {headers['Referer']}",
                url,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            stdout, _ = await proc.communicate()
            out_str = stdout.decode("utf-8", errors="ignore")
            if "__HTTP_STATUS__:" in out_str:
                body, status_part = out_str.rsplit("__HTTP_STATUS__:", 1)
                status_code = int(status_part.strip() or "0")
                if status_code == 200 and body:
                    return status_code, body
        except Exception:
            pass

    async with http_session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=4.5)) as resp:
        return resp.status, await resp.text()


def apply_language_defaults(lang_code: str) -> None:
    """Applies default localized settings to the database if missing."""
    path = os.path.join(LANG_DIR, lang_code, "gui.json")
    spam_path = os.path.join(LANG_DIR, lang_code, "spam.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                gui_data = json.load(f)
            spam_data = {}
            if os.path.exists(spam_path):
                with open(spam_path, "r", encoding="utf-8") as sf:
                    spam_data = json.load(sf)
            defaults = gui_data.get("defaults", {})
            if defaults:
                conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                for key, val in defaults.items():
                    if key == BOSS_NAME_KEY:
                        continue   # Global setting: a language never changes it
                    db_key = f"{lang_code}_{key}"
                    str_val = json.dumps(val, ensure_ascii=False) if isinstance(val, (list, dict)) else str(val)
                    conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (db_key, str_val))

                db_greeting_key = f"{lang_code}_initial_greeting"
                res = conn.execute("SELECT value FROM settings WHERE key=?", (db_greeting_key,)).fetchone()
                if res is None or not res[0].strip():
                    default_warning = gui_data.get("default_legal_warning", "")
                    if default_warning:
                        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (db_greeting_key, default_warning))

                default_providers = spam_data.get("providers", [])
                conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (f"{lang_code}_spam_providers", json.dumps(default_providers, ensure_ascii=False)))
                conn.execute("DELETE FROM settings WHERE key='spam_providers'")
                conn.commit()
                conn.close()
        except Exception:
            pass


def migrate_category_prompts() -> None:
    """One-time migration (per language). The courier and workshop rules used to be part of the general
    instructions; they are now editable instructions of their categories. Saved categories get them once:
    a missing default category is added, and a saved one that has no instructions yet receives them.
    Duplicated in gui.py on purpose, so the result is the same whichever of the two starts first."""
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        for lang_code in sorted(os.listdir(LANG_DIR)):
            gui_path = os.path.join(LANG_DIR, lang_code, "gui.json")
            if not os.path.isfile(gui_path):
                continue
            flag_key = f"category_prompts_migrated_{lang_code}"
            if conn.execute("SELECT 1 FROM settings WHERE key=?", (flag_key,)).fetchone():
                continue
            row = conn.execute("SELECT value FROM settings WHERE key=?", (f"{lang_code}_memory_rules",)).fetchone()
            if row is not None:
                try:
                    rules = json.loads(row[0])
                    with open(gui_path, "r", encoding="utf-8") as f:
                        default_rules = json.load(f).get("defaults", {}).get("memory_rules", [])
                except Exception:
                    continue   # Unreadable data: try again on the next start, nothing is changed
                if isinstance(rules, list):
                    for default_rule in default_rules:
                        if not isinstance(default_rule, dict) or not default_rule.get("prompt"):
                            continue
                        default_name = str(default_rule.get("category", "")).strip().lower()
                        saved_rule = next((r for r in rules if isinstance(r, dict) and str(r.get("category", "")).strip().lower() == default_name), None)
                        if saved_rule is None:
                            rules.append(dict(default_rule))
                        elif "prompt" not in saved_rule:
                            saved_rule["prompt"] = default_rule["prompt"]
                    conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (f"{lang_code}_memory_rules", json.dumps(rules, ensure_ascii=False)))
            # Without saved categories the language defaults (which already carry these instructions) are written on its first run
            conn.execute("INSERT OR REPLACE INTO settings VALUES (?, '1')", (flag_key,))
        conn.commit()
    except Exception:
        pass
    finally:
        if conn:
            conn.close()


def ensure_database_exists(reset_runtime_state: bool = False) -> None:
    """Ensures that the SQLite database, tables, and v2.0 schema migrations are applied.

    The runtime state (daemon state, heartbeat, Tor status) is reset only when the daemon itself starts
    (reset_runtime_state=True). Any other caller, such as the --test-spam command, must never overwrite the
    state of a daemon that is already running."""
    runtime_insert = "INSERT OR REPLACE" if reset_runtime_state else "INSERT OR IGNORE"
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    conn.execute("PRAGMA journal_mode=WAL")   # Readers (Web GUI) no longer block the daemon writers (heartbeat, traces)
    conn.execute("PRAGMA synchronous=NORMAL")
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS calls 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT, date TEXT, duration INT, 
                  spam_score INT, transcript TEXT, audio_path TEXT, client_audio_path TEXT, 
                  tag TEXT, client_name TEXT, company TEXT, summary TEXT DEFAULT '',
                  base_tag TEXT, base_client_name TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS contacts 
                 (number TEXT PRIMARY KEY, type TEXT, prompt_rules TEXT,
                  tag TEXT DEFAULT '', note TEXT DEFAULT '',
                  mem_mode TEXT DEFAULT '', mem_calls INTEGER, mem_days INTEGER)''')
    c.execute('''CREATE TABLE IF NOT EXISTS messages 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, call_id INTEGER, number TEXT,
                  date TEXT, time TEXT, caller_name TEXT, message_text TEXT,
                  is_read INTEGER DEFAULT 0)''')
    c.execute('''CREATE TABLE IF NOT EXISTS spam_cache 
                 (number TEXT PRIMARY KEY, is_spam INTEGER, risk_score INTEGER,
                  reason TEXT, updated_at TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS settings 
                 (key TEXT PRIMARY KEY, value TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS decision_log 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, call_id INTEGER, ts TEXT, kind TEXT,
                  gemini_signal TEXT, text_signal TEXT, result TEXT, detail TEXT)''')

    for alter_sql in [
        "ALTER TABLE calls ADD COLUMN summary TEXT DEFAULT ''",
        "ALTER TABLE calls ADD COLUMN base_tag TEXT",
        "ALTER TABLE calls ADD COLUMN base_client_name TEXT",
        "ALTER TABLE contacts ADD COLUMN tag TEXT DEFAULT ''",
        "ALTER TABLE contacts ADD COLUMN note TEXT DEFAULT ''",
        "ALTER TABLE contacts ADD COLUMN mem_mode TEXT DEFAULT ''",
        "ALTER TABLE contacts ADD COLUMN mem_calls INTEGER",
        "ALTER TABLE contacts ADD COLUMN mem_days INTEGER",
        "ALTER TABLE contacts ADD COLUMN greeting TEXT DEFAULT ''",
        "ALTER TABLE contacts ADD COLUMN phone_passthrough INTEGER DEFAULT 0",
        "ALTER TABLE contacts ADD COLUMN greeting_mode TEXT DEFAULT ''",
        "ALTER TABLE calls ADD COLUMN transcript_translated TEXT DEFAULT ''",
        "ALTER TABLE messages ADD COLUMN message_original TEXT DEFAULT ''"
    ]:
        try:
            c.execute(alter_sql)
        except sqlite3.OperationalError:
            pass

    for setting_key, setting_value in DEFAULTS["settings"].items():
        c.execute("INSERT OR IGNORE INTO settings VALUES (?, ?)", (setting_key, str(setting_value)))
    # One-time migration: the new default replaces the value stored by previous versions (INSERT OR IGNORE never overwrites it)
    c.execute("INSERT OR IGNORE INTO settings VALUES ('vad_silence_default_migrated', '1')")
    if c.rowcount == 1:
        c.execute("UPDATE settings SET value=? WHERE key='vad_silence_duration_ms'", (str(DEFAULT_VAD_SILENCE_DURATION_MS),))
    # Upgrade installs that still hold the old 600 ms default without touching custom values
    c.execute("INSERT OR IGNORE INTO settings VALUES ('vad_silence_v35_migrated', '1')")
    if c.rowcount == 1:
        c.execute("UPDATE settings SET value=? WHERE key='vad_silence_duration_ms' AND value='600'", (str(DEFAULT_VAD_SILENCE_DURATION_MS),))
    # Upgrade installs that still hold the VAD defaults of the previous version (900 ms silence, LOW start sensitivity) without touching custom values
    c.execute("INSERT OR IGNORE INTO settings VALUES ('vad_silence_v36_migrated', '1')")
    if c.rowcount == 1:
        c.execute("UPDATE settings SET value=? WHERE key='vad_silence_duration_ms' AND value='900'", (str(DEFAULT_VAD_SILENCE_DURATION_MS),))
        c.execute("UPDATE settings SET value=? WHERE key='vad_start_sensitivity' AND value='LOW'", (DEFAULT_VAD_START_SENSITIVITY,))
    # Upgrade installs that still hold the previous start sensitivity default (HIGH): the new default interrupts her less. Other values are not touched
    c.execute("INSERT OR IGNORE INTO settings VALUES ('vad_start_v39_migrated', '1')")
    if c.rowcount == 1:
        c.execute("UPDATE settings SET value=? WHERE key='vad_start_sensitivity' AND value='HIGH'", (DEFAULT_VAD_START_SENSITIVITY,))
    # The default start sensitivity is HIGH again (with LOW she often left sentences unanswered): installs that hold LOW move to HIGH once. Later changes are respected
    c.execute("INSERT OR IGNORE INTO settings VALUES ('vad_start_v41_migrated', '1')")
    if c.rowcount == 1:
        c.execute("UPDATE settings SET value=? WHERE key='vad_start_sensitivity' AND value='LOW'", (DEFAULT_VAD_START_SENSITIVITY,))
    # Hybrid VAD: on by default, with 800 ms of silence (the first default, 500 ms, was below the 750 ms of the server and cut sentences at pauses)
    c.execute("INSERT OR IGNORE INTO settings VALUES ('hybrid_vad_v40b_migrated', '1')")
    if c.rowcount == 1:
        c.execute("UPDATE settings SET value=? WHERE key='hybrid_vad_enabled'", (DEFAULTS["settings"]["hybrid_vad_enabled"],))
        c.execute("UPDATE settings SET value=? WHERE key='hybrid_vad_silence_ms' AND value='500'", (DEFAULTS["settings"]["hybrid_vad_silence_ms"],))
    # The silence of the hybrid VAD is the one of the server VAD plus HYBRID_VAD_SILENCE_OFFSET_MS: installs that still hold the previous fixed default (800) follow that rule from now on
    c.execute("INSERT OR IGNORE INTO settings VALUES ('hybrid_vad_offset_v40_migrated', '1')")
    if c.rowcount == 1:
        server_silence_row = c.execute("SELECT value FROM settings WHERE key='vad_silence_duration_ms'").fetchone()
        server_silence_ms = int(server_silence_row[0]) if server_silence_row and server_silence_row[0].isdigit() else DEFAULT_VAD_SILENCE_DURATION_MS
        c.execute("UPDATE settings SET value=? WHERE key='hybrid_vad_silence_ms' AND value='800'", (str(server_silence_ms + HYBRID_VAD_SILENCE_OFFSET_MS),))
    # The boss name is the same in every language and for both genders of the secretary: it used to be saved per language, so installs keep the one in effect now
    c.execute("INSERT OR IGNORE INTO settings VALUES ('boss_name_global_v40_migrated', '1')")
    if c.rowcount == 1:
        language_row = c.execute("SELECT value FROM settings WHERE key='language'").fetchone()
        old_name_row = c.execute("SELECT value FROM settings WHERE key=?", (f"{language_row[0] if language_row else DEFAULT_LANGUAGE}_{BOSS_NAME_KEY}",)).fetchone()
        if old_name_row and old_name_row[0].strip():
            c.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (BOSS_NAME_KEY, old_name_row[0].strip()))
    # Values every start of the daemon sets again (state of the daemon and of the Tor service)
    for setting_key, setting_value in DEFAULTS["runtime_settings"].items():
        c.execute(f"{runtime_insert} INTO settings VALUES (?, ?)", (setting_key, str(setting_value)))
    c.execute(f"{runtime_insert} INTO settings VALUES ('daemon_heartbeat', ?)", (str(time.time()),))

    migrate_text_model_choice(conn)
    migrate_live_model_choice(conn)

    conn.commit()
    conn.close()

    try:
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        res_lang = conn.execute("SELECT value FROM settings WHERE key='language'").fetchone()
        current_lang = res_lang[0] if res_lang else DEFAULT_LANGUAGE
        res_asst = conn.execute("SELECT value FROM settings WHERE key=?", (f"{current_lang}_assistant_name",)).fetchone()
        conn.close()
        if res_asst is None:
            apply_language_defaults(current_lang)
    except Exception:
        pass

    migrate_category_prompts()


def ensure_system_dependencies() -> None:
    """Checks and applies necessary WirePlumber and oFono configurations for Bluetooth routing."""
    print(f"{_C_SERVER}{ICON_INFO}Checking system configurations...{_R}")
    home_dir = os.path.expanduser("~")

    wp4_dir = os.path.join(home_dir, ".config", "wireplumber", "bluetooth.lua.d")
    wp4_file = os.path.join(wp4_dir, "50-bluez-config.lua")
    wp4_content = """bluez_monitor.properties = {
  ["with-logind"]             = false,
  ["bluez5.enable-sbc-xq"]    = true,
  ["bluez5.enable-msbc"]      = true,
  ["bluez5.enable-hw-volume"] = true,
  ["bluez5.headset-roles"]    = "[ hsp_hs hsp_ag hfp_hf hfp_ag ]",
  ["bluez5.hfphsp-backend"]   = "ofono"
}"""

    wp5_dir = os.path.join(home_dir, ".config", "wireplumber", "wireplumber.conf.d")
    wp5_file = os.path.join(wp5_dir, "50-bluez-config.conf")
    wp5_content = """wireplumber.profiles = {
  main = {
    monitor.bluez.seat-monitoring = disabled
  }
}

monitor.bluez.properties = {
  bluez5.enable-sbc-xq    = true
  bluez5.enable-msbc      = true
  bluez5.enable-hw-volume = true
  bluez5.roles            = [ a2dp_sink a2dp_source hsp_hs hsp_ag hfp_hf hfp_ag ]
  bluez5.hfphsp-backend   = "ofono"
}"""

    wp_alsa_dir = os.path.join(home_dir, ".config", "wireplumber", "main.lua.d")
    wp_alsa_file = os.path.join(wp_alsa_dir, "51-disable-onboard-alsa.lua")
    wp_alsa_content = """if alsa_monitor and alsa_monitor.rules then
  table.insert(alsa_monitor.rules, {
    matches = {
      {
        { "device.name", "matches", "alsa_card.platform-*" },
      },
    },
    apply_properties = {
      ["device.disabled"] = true,
    },
  })
end"""

    config_changed = False
    for wp_dir, wp_file, content in [
        (wp4_dir, wp4_file, wp4_content),
        (wp5_dir, wp5_file, wp5_content),
        (wp_alsa_dir, wp_alsa_file, wp_alsa_content)
    ]:
        os.makedirs(wp_dir, exist_ok=True)
        needs_write = True
        if os.path.exists(wp_file):
            with open(wp_file, "r") as f:
                needs_write = (f.read().strip() != content.strip())
        if needs_write:
            with open(wp_file, "w") as f:
                f.write(content)
            config_changed = True

    for extra_lua in ["51-no-autolink.lua", "52-headless-fix.lua"]:
        extra_path = os.path.join(wp4_dir, extra_lua)
        if os.path.exists(extra_path):
            os.remove(extra_path)
            config_changed = True

    if config_changed:
        print(f"{_C_SERVER}{ICON_OK}WirePlumber configurations applied.{_R}")

    systemd_dir = os.path.join(home_dir, ".config", "systemd", "user")
    null_sink_file = os.path.join(systemd_dir, "null-sink.service")
    null_sink_content = """[Unit]
Description=PipeWire Null Sink for AI Switchboard
After=pipewire-pulse.service
Requires=pipewire-pulse.service
PartOf=pipewire-pulse.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/pactl load-module module-null-sink sink_name=auto_null sink_properties=device.description=NullSink
ExecStop=/usr/bin/pactl unload-module module-null-sink

[Install]
WantedBy=default.target"""

    needs_write = True
    if os.path.exists(null_sink_file):
        with open(null_sink_file, "r") as f:
            needs_write = (f.read().strip() != null_sink_content.strip())

    if needs_write:
        os.makedirs(systemd_dir, exist_ok=True)
        with open(null_sink_file, "w") as f:
            f.write(null_sink_content)
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False, stderr=subprocess.DEVNULL)
        subprocess.run(["systemctl", "--user", "enable", "--now", "null-sink.service"], check=False, stderr=subprocess.DEVNULL)
        print(f"{_C_SERVER}{ICON_OK}Persistent Null Sink service configured.{_R}")

    try:
        ofono_check = subprocess.run(["systemctl", "is-active", "ofono"], capture_output=True, text=True)
        if ofono_check.stdout.strip() != "active":
            print(f"\n{_C_WARN}{ICON_WARN}oFono service is disabled. Administrator privileges required to enable it.{_R}")
            print(f"{_C_WARN}Please enter your sudo password if prompted:{_R}")
            subprocess.run(["sudo", "systemctl", "enable", "--now", "ofono"], check=True)
            print(f"{_C_SERVER}{ICON_INFO}Restarting Bluetooth to bind with oFono...{_R}")
            subprocess.run(["sudo", "systemctl", "restart", "bluetooth"], check=False)
            print(f"{_C_SERVER}{ICON_INFO}Waiting 5 seconds for hardware discovery...{_R}")
            time.sleep(5.0)
            print(f"{_C_SERVER}{ICON_OK}oFono service enabled successfully.{_R}\n")
    except Exception as e:
        print(f"{_C_ERR}{ICON_ERR}Failed to verify/start oFono: {e}{_R}")


def ensure_null_sink() -> None:
    """Creates a temporary null sink if it does not exist, used for audio monitoring isolation."""
    try:
        res = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True)
        if "auto_null" not in res.stdout:
            subprocess.run(
                ["pactl", "load-module", "module-null-sink", "sink_name=auto_null", "sink_properties=device.description=NullSink"],
                capture_output=True
            )
    except Exception:
        pass


def initialize_ofono_modems(retries: int = 3) -> None:
    """Connects to the oFono D-Bus interface and powers on all available modems (phones)."""
    for attempt in range(retries):
        try:
            bus = blocking_system_bus()
            manager = dbus.Interface(blocking_proxy(bus, "org.ofono", "/"), "org.ofono.Manager")
            modems = manager.GetModems()

            if not modems:
                if attempt < retries - 1:
                    time.sleep(3.0)
                    continue
                print(f"{_C_WARN}{ICON_WARN}oFono: no modems found. Ensure your phone is connected via Bluetooth.{_R}")
                return

            all_ready = True
            for path, props in modems:
                modem = dbus.Interface(blocking_proxy(bus, "org.ofono", path), "org.ofono.Modem")
                try:
                    if not props.get("Powered", False):
                        modem.SetProperty("Powered", dbus.Boolean(True, variant_level=1))
                    if not props.get("Online", False):
                        modem.SetProperty("Online", dbus.Boolean(True, variant_level=1))
                    print(f"{_C_SERVER}{ICON_OK}oFono modem ready: {path}{_R}")
                except Exception as e:
                    all_ready = False
                    if attempt == retries - 1:
                        print(f"{_C_ERR}{ICON_ERR}oFono error on {path}: {e}{_R}")

            if all_ready:
                return
            if attempt < retries - 1:
                time.sleep(3.0)
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(3.0)
            else:
                print(f"{_C_ERR}{ICON_ERR}oFono initialization error: {e}{_R}")


def restart_audio_services() -> None:
    """Audio part of a clean start: restarts PipeWire / WirePlumber and creates the null sink again."""
    if os.environ.get("SWITCHBOARD_SKIP_AUDIO_RESTART", "").strip().lower() in ("1", "true", "yes", "on"):
        print(f"{_C_WARN}{ICON_WARN}SWITCHBOARD_SKIP_AUDIO_RESTART: PipeWire / WirePlumber were not restarted.{_R}")
        return
    print(f"{_C_SERVER}{ICON_SERVER}Synchronizing audio subsystem with oFono...{_R}")
    try:
        subprocess.run(["systemctl", "--user", "restart", "wireplumber", "pipewire", "pipewire-pulse"], check=True, stderr=subprocess.DEVNULL)
        time.sleep(2.0)
        ensure_null_sink()
    except Exception as e:
        print(f"{_C_WARN}{ICON_WARN}Warning: Could not restart audio services: {e}{_R}")


def initialize_bluez_devices() -> None:
    """Automatically trusts connected BlueZ devices to allow seamless reconnection."""
    try:
        bus = blocking_system_bus()
        manager = dbus.Interface(blocking_proxy(bus, "org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        objects = manager.GetManagedObjects()
        for path, interfaces in objects.items():
            if "org.bluez.Device1" in interfaces:
                props = interfaces["org.bluez.Device1"]
                if props.get("Paired", False) and not props.get("Trusted", False):
                    dev_props = dbus.Interface(blocking_proxy(bus, "org.bluez", path), "org.freedesktop.DBus.Properties")
                    dev_props.Set("org.bluez.Device1", "Trusted", dbus.Boolean(True, variant_level=1))
                    print(f"{_C_SERVER}{ICON_OK}BlueZ device automatically trusted: {path}{_R}")
    except Exception as e:
        print(f"{_C_WARN}{ICON_WARN}BlueZ trust error: {e}{_R}")


_BLOCKING_BUS = threading.local()   # One private D-Bus connection per thread (see blocking_system_bus)


def blocking_system_bus() -> Any:
    """System bus connection for blocking calls (GetManagedObjects, ConnectProfile, Hangup...). Every thread gets its own private
    connection without main loop. The shared connection of dbus.SystemBus() belongs to the GLib main loop thread: using it from
    other threads at the same time corrupted the memory of the daemon (it aborted with "malloc_consolidate(): unaligned fastbin
    chunk detected" right after a reconnection call of the watchdog failed). Only run_dbus_loop uses the shared connection."""
    bus = getattr(_BLOCKING_BUS, "bus", None)
    if bus is None or not bus.get_is_connected():
        bus = dbus.SystemBus(private=True, mainloop=dbus.mainloop.NULL_MAIN_LOOP)
        _BLOCKING_BUS.bus = bus
    return bus


def reset_blocking_bus() -> None:
    """Closes the connection of this thread, so the next call opens a new one. Used after an operation fails: a connection that was left
    in the middle of a call that timed out must not be able to make the next ones fail."""
    bus = getattr(_BLOCKING_BUS, "bus", None)
    _BLOCKING_BUS.bus = None
    if bus is not None:
        try:
            bus.close()
        except Exception:
            pass


def blocking_proxy(bus: Any, bus_name: str, object_path: str) -> Any:
    """Proxy of a D-Bus object WITHOUT introspection. With introspection (dbus-python's default) every proxy sends an asynchronous Introspect
    call, and on a connection without main loop its reply is only read if a method of that proxy is called. The proxies of a watchdog
    cycle that were not needed (the modem that was already on, the device that was already connected) piled up their replies: the memory of
    the daemon grew about 4 MB per hour and every call got slower. Without introspection nothing of that is sent, so the arguments of type
    variant must be passed already typed: dbus.Boolean(value, variant_level=1)."""
    return bus.get_object(bus_name, object_path, introspect=False)


def get_timestamp() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def get_config(key: str, default_value: str) -> str:
    """Retrieves a configuration value from the SQLite settings table, handling localized keys."""
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        res_lang = conn.execute("SELECT value FROM settings WHERE key='language'").fetchone()
        current_lang = res_lang[0] if res_lang else DEFAULT_LANGUAGE

        localized_keys = [
            "assistant_name", "assistant_gender", "owner_type",
            "priority_keywords", "memory_rules", "business_description",
            "expected_calls", "initial_greeting", "extra_prompt", "text_model",
            "spam_providers",
            "assistant_voice_female", "assistant_voice_male"   # ASSISTANT_VOICE_BY_GENDER_PREFIX + gender key
        ]
        if key in localized_keys:
            res = conn.execute("SELECT value FROM settings WHERE key=?", (f"{current_lang}_{key}",)).fetchone()
            if res is not None:
                return res[0]
            if key == "spam_providers":
                return default_value

        res_global = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return res_global[0] if res_global is not None else default_value
    except Exception:
        return default_value
    finally:
        if conn:
            conn.close()


def set_runtime_setting(key: str, value: Any) -> None:
    """Writes a runtime value (status, counters) to the shared SQLite settings table."""
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))
        conn.commit()
    except Exception:
        pass
    finally:
        if conn:
            conn.close()


def increment_runtime_counter(key: str) -> int:
    """Increments an integer counter stored in the settings table and returns the new value."""
    try:
        current = int(float(get_config(key, "0")))
    except ValueError:
        current = 0
    set_runtime_setting(key, current + 1)
    return current + 1


# =============================================================================
# TEXT MODELS: CATALOG, REQUEST SETTINGS, DAILY COUNTERS AND QUOTA ERRORS
# =============================================================================
class ModelUnavailableError(Exception):
    """The model is blocked until its quota is renewed: no request is sent."""


def model_info(model_id: str) -> Dict[str, Any]:
    """Catalog entry of a text model ({} when the model is not in defaults.json)."""
    for option in MODEL_CATALOG.get("text", {}).get("options", []):
        if option.get("id") == model_id:
            return option
    return {}


def live_model_options() -> List[Dict[str, Any]]:
    """Voice models of the calls offered by defaults.json."""
    return list(MODEL_CATALOG.get("live", {}).get("options", []))


def default_live_model() -> str:
    return str(MODEL_CATALOG.get("live", {}).get("default", ""))


def live_model_info(model_id: str) -> Dict[str, Any]:
    """Catalog entry of a voice model ({} when the model is not in defaults.json)."""
    for option in live_model_options():
        if option.get("id") == model_id:
            return option
    return {}


def selected_live_model() -> str:
    """Voice model chosen in the Web GUI; the catalog default when nothing valid is saved."""
    chosen = get_config(LIVE_MODEL_SETTING, default_live_model())
    return chosen if live_model_info(chosen) else default_live_model()


def make_live_client(model_info_entry: Dict[str, Any]) -> Any:
    """Gemini client for a Live connection, on the API version that the catalog gives for that model."""
    api_version = str(model_info_entry.get("api_version", "") or "").strip()
    return genai.Client(api_key=API_KEY, http_options={"api_version": api_version}) if api_version else genai.Client(api_key=API_KEY)


def model_family(model_id: str) -> str:
    """'gemini' or 'gemma'. Gemma answers JSON only when asked in the prompt and has no audio input."""
    family = str(model_info(model_id).get("family", "")).lower()
    if family:
        return family
    return "gemma" if "gemma" in model_id.lower() else "gemini"


def default_text_model() -> str:
    return str(MODEL_CATALOG.get("text", {}).get("default", ""))


def build_text_config(model_id: str, json_schema: Optional[Dict[str, Any]] = None, permissive_safety: bool = False) -> Any:
    """Request settings of every text-model call. No sampling parameters (temperature, top_p, top_k): Google ignores them
    and the next models reject them. The thinking level comes from the catalog; models without one get no thinking settings."""
    options: Dict[str, Any] = {}
    gemini = model_family(model_id) != "gemma"
    if gemini and json_schema is not None:
        options["response_mime_type"] = "application/json"
        options["response_json_schema"] = json_schema
    if gemini and permissive_safety:
        options["safety_settings"] = [types.SafetySetting(category=category, threshold="BLOCK_NONE") for category in SAFETY_CATEGORIES_OFF]
    thinking_level = model_info(model_id).get("thinking_level")
    if gemini and thinking_level:
        options["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
    return types.GenerateContentConfig(**options)


def quota_timezone() -> datetime.tzinfo:
    """Time zone in which Google renews the daily quotas (defaults.json); UTC when the zone data is missing."""
    try:
        return ZoneInfo(str(MODEL_CATALOG.get("quota_reset_timezone", "UTC")))
    except Exception:
        return datetime.timezone.utc


def quota_day_stamp(moment: Optional[float] = None) -> str:
    return datetime.datetime.fromtimestamp(time.time() if moment is None else moment, quota_timezone()).strftime("%Y%m%d")


def next_quota_reset_epoch(moment: Optional[float] = None) -> float:
    now_local = datetime.datetime.fromtimestamp(time.time() if moment is None else moment, quota_timezone())
    return (now_local + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


_USAGE_PRUNED_DAY = ""


def count_model_request(model_id: str) -> None:
    """Counts one request of the current quota day for the model (for the Live models: one session). The Web GUI shows the counters."""
    global _USAGE_PRUNED_DAY
    if not model_id:
        return
    day = quota_day_stamp()
    increment_runtime_counter(f"{QUOTA_USAGE_KEY_PREFIX}{day}:{model_id}")
    if _USAGE_PRUNED_DAY != day:
        _USAGE_PRUNED_DAY = day
        conn = None
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute("DELETE FROM settings WHERE key LIKE ? AND key NOT LIKE ?", (QUOTA_USAGE_KEY_PREFIX + "%", f"{QUOTA_USAGE_KEY_PREFIX}{day}:%"))
            conn.commit()
        except Exception:
            pass
        finally:
            if conn:
                conn.close()


def parse_quota_error(error: BaseException) -> Optional[Dict[str, Any]]:
    """Facts of a 'quota exceeded' (429) error, or None when the error is something else. Google puts the limit itself in the error."""
    status = str(getattr(error, "status", "") or "")
    if getattr(error, "code", None) != 429 and "RESOURCE_EXHAUSTED" not in status:
        return None
    payload = getattr(error, "details", None)
    body = payload.get("error", payload) if isinstance(payload, dict) else {}
    items = body.get("details", []) if isinstance(body, dict) else []
    quota_id, limit, retry_seconds = "", "", 0.0
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        for violation in item.get("violations", []) or []:
            if isinstance(violation, dict):
                quota_id = quota_id or str(violation.get("quotaId", ""))
                limit = limit or str(violation.get("quotaValue", ""))
        delay = re.match(r"^\s*([0-9.]+)\s*s\s*$", str(item.get("retryDelay", "")))
        if delay:
            retry_seconds = float(delay.group(1))
    return {"quota_id": quota_id, "limit": limit, "retry_seconds": retry_seconds, "daily": "PerDay" in quota_id}


def record_quota_error(model_id: str, error: BaseException) -> Optional[Dict[str, Any]]:
    """Saves the quota error of a model (until when it is blocked, which limit it hit) for the next requests and for the Web GUI."""
    facts = parse_quota_error(error)
    if facts is None:
        return None
    now = time.time()
    wait = facts["retry_seconds"]
    if facts["daily"] and wait <= 0:
        wait = next_quota_reset_epoch(now) - now
    facts.update({"model": model_id, "at": now, "until": now + wait if wait >= QUOTA_BLOCK_MIN_SECONDS else 0.0})
    set_runtime_setting(QUOTA_STATE_KEY_PREFIX + model_id, json.dumps(facts))
    return facts


def describe_model_error(error: BaseException) -> str:
    """Short text of a model error for the console (the quota errors of Google are very long)."""
    facts = parse_quota_error(error)
    if facts is None:
        return f"{type(error).__name__}: {error}"
    limit = f" (limit {facts['limit']})" if facts["limit"] else ""
    renewed = ""
    if facts["retry_seconds"] > 0 or facts["daily"]:
        wait = facts["retry_seconds"] if facts["retry_seconds"] > 0 else next_quota_reset_epoch() - time.time()
        renewed = f", available again at {datetime.datetime.fromtimestamp(time.time() + wait).strftime('%H:%M')}"
    return f"{'daily' if facts['daily'] else 'per-minute'} quota exceeded{limit}{renewed}"


def model_blocked_until(model_id: str) -> float:
    raw = get_config(QUOTA_STATE_KEY_PREFIX + model_id, "")
    try:
        return float(json.loads(raw).get("until", 0.0)) if raw else 0.0
    except (ValueError, AttributeError, TypeError):
        return 0.0


def model_is_blocked(model_id: str) -> bool:
    return model_blocked_until(model_id) > time.time()


def generate_text_sync(client: Any, model_id: str, contents: Any, config: Any) -> Any:
    """The only way the program sends a request to a text model: it is not sent while the model is blocked by a quota error,
    it is counted for the daily counters, and a quota error is recorded."""
    if model_is_blocked(model_id):
        raise ModelUnavailableError(model_id)
    count_model_request(model_id)
    try:
        with mute_stderr_in_this_thread():   # Only this worker thread is silenced; it always runs in a worker thread
            return client.models.generate_content(model=model_id, contents=contents, config=config)
    except Exception as error:
        record_quota_error(model_id, error)
        raise


# Seconds to wait before each new attempt of the call analysis when the model answers 503 (overloaded)
ANALYSIS_RETRY_DELAYS = (5.0, 20.0)


def generate_text_retrying_503(client: Any, model_id: str, contents: Any, config: Any) -> Any:
    """generate_text_sync that tries again after a temporary 503. Blocks while it waits: only for worker threads."""
    for delay in ANALYSIS_RETRY_DELAYS:
        try:
            return generate_text_sync(client, model_id, contents, config)
        except Exception as error:
            if getattr(error, "code", None) != 503:
                raise
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Post-Processing] {model_id} is overloaded (503). Trying again in {delay:.0f}s...{_R}")
            time.sleep(delay)
    return generate_text_sync(client, model_id, contents, config)


def migrate_text_model_choice(conn: sqlite3.Connection) -> None:
    """A saved text model that is no longer in defaults.json is replaced by the entry that lists it in 'replaces'
    (or by the default text model otherwise). The old name is kept (key text_model_migrated_from) so the Web GUI
    can tell the user once. gui.py keeps a copy: keep them in sync."""
    entries = MODEL_CATALOG.get("text", {}).get("options", [])
    options = [str(option.get("id", "")) for option in entries]
    new_default = default_text_model()
    if not options or not new_default:
        return
    replacements: Dict[str, str] = {}
    for option in entries:
        option_id = str(option.get("id", ""))
        for old_id in option.get("replaces", []) or []:
            if old_id and option_id:
                replacements[str(old_id)] = option_id
    for key, value in conn.execute("SELECT key, value FROM settings WHERE key = 'text_model' OR key LIKE '%\\_text\\_model' ESCAPE '\\'").fetchall():
        if value not in options:
            target = replacements.get(value, new_default)
            conn.execute("UPDATE settings SET value=? WHERE key=?", (target, key))
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('text_model_migrated_from', ?)", (value,))


def migrate_live_model_choice(conn: sqlite3.Connection) -> None:
    """A saved voice model that is no longer in defaults.json is replaced by the default. The old name is kept
    (key live_model_migrated_from) so the Web GUI can tell the user once."""
    options = [str(option.get("id", "")) for option in live_model_options()]
    new_default = default_live_model()
    if not options or not new_default:
        return
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (LIVE_MODEL_SETTING,)).fetchone()
    if row and row[0] not in options:
        conn.execute("UPDATE settings SET value=? WHERE key=?", (new_default, LIVE_MODEL_SETTING))
        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (LIVE_MODEL_MIGRATED_KEY, row[0]))


# =============================================================================
# RUNTIME OPTIONS AND DEBUG TRACE
# =============================================================================
DEBUG_DIR = os.path.join(BASE_DIR, "debug")


def knob(name: str, default: str) -> str:
    """Runtime option: environment variable SWITCHBOARD_<NAME> first, then the settings table, then the default.
    Handy to A/B test behaviours from the shell without touching the Web GUI."""
    env = os.environ.get("SWITCHBOARD_" + name.upper())
    if env is not None and env.strip() != "":
        return env.strip()
    return get_config(name, default)


def knob_bool(name: str, default: bool) -> bool:
    return knob(name, "true" if default else "false").strip().lower() in ("1", "true", "yes", "on")


def knob_int(name: str, default: int) -> int:
    try:
        return int(float(knob(name, str(default))))
    except ValueError:
        return default


class CallDebugLog:
    """Per-call trace in JSON lines (one event per line) saved in <BASE_DIR>/debug/.

    OFF by default (for advanced users and support). Turn it on with SWITCHBOARD_DEBUG=1, the --debug option or the 'debug_mode' setting = true.
    It writes one .jsonl file per call and, when the playback process reports errors, a *_pw-play.log file next to it.
    It holds what Gemini really sent (raw transcriptions before any cleaning), why each caller turn was kept or
    dropped, every change of a state flag (with the code line that made it) and the Whisper results.
    It contains call content and phone numbers: keep the folder out of version control and out of bug reports.
    Read it with:  python phone_assistant.py --show-debug debug/call_xxx.jsonl"""

    def __init__(self, call_tag: str):
        self.enabled = False
        self.path = ""
        self._fh = None
        self._lock = threading.Lock()
        self._t0 = time.time()
        env_debug = os.environ.get("SWITCHBOARD_DEBUG", "").strip().lower()
        wanted = (env_debug in ("1", "true", "yes", "on")) if env_debug else knob_bool("debug_mode", False)
        if not wanted:
            return
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            safe_tag = re.sub(r"[^0-9A-Za-z+_-]", "_", str(call_tag))[:24] or "unknown"
            self.path = os.path.join(DEBUG_DIR, f"call_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_tag}.jsonl")
            self._fh = open(self.path, "a", encoding="utf-8", buffering=1)
            self.enabled = True
            print(f"{_C_MUTED}[{get_timestamp()}] [Debug] Trace: {self.path}{_R}")
        except Exception as e:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Debug] Could not open the trace file: {e}{_R}")

    def log(self, event: str, **data: Any) -> None:
        if not self.enabled or self._fh is None:
            return
        rec: Dict[str, Any] = {"t": round(time.time() - self._t0, 3), "clock": get_timestamp(), "ev": event}
        rec.update(data)
        try:
            line = json.dumps(rec, ensure_ascii=False, default=str)
            with self._lock:
                self._fh.write(line + "\n")
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                try:
                    self._fh.close()
                except Exception:
                    pass
                self._fh = None
        self.enabled = False


class _TracedFlag:
    """Data descriptor for a boolean state flag: every change is written to the debug trace together with the
    function and line that made it. Costs nothing when debugging is off (the trace object is then inert)."""

    def __set_name__(self, owner: Any, name: str) -> None:
        self.name = name
        self.attr = "_tf_" + name

    def __get__(self, obj: Any, objtype: Any = None) -> Any:
        if obj is None:
            return self
        return obj.__dict__.get(self.attr, False)

    def __set__(self, obj: Any, value: Any) -> None:
        old = obj.__dict__.get(self.attr, None)
        obj.__dict__[self.attr] = value
        if old != value:
            obj.__dict__[self.attr + "_since"] = time.time()
        if old is not None and old != value:
            dbg = obj.__dict__.get("dbg")
            if dbg is not None and dbg.enabled:
                frame = sys._getframe(1)
                dbg.log("state", flag=self.name, old=old, new=value, at=f"{frame.f_code.co_name}:{frame.f_lineno}", snap=obj._state_snapshot())


def _dbg_short(value: Any, limit: int = 120) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def print_debug_timeline(path: str, only: Optional[str] = None) -> None:
    """Prints a debug trace as a readable timeline plus a count of events (--show-debug)."""
    counts: Counter = Counter()
    try:
        fh = open(path, encoding="utf-8")
    except OSError as e:
        print(f"Cannot open {path}: {e}")
        return
    with fh:
        for raw in fh:
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            t = rec.pop("t", 0.0)
            clock = rec.pop("clock", "")
            ev = rec.pop("ev", "?")
            counts[ev] += 1
            if only and only not in ev:
                continue
            detail = " ".join(f"{k}={_dbg_short(v)}" for k, v in rec.items())
            print(f"{t:8.2f}s {clock} {ev:<18} {detail}")
    print("\n--- Events in this trace ---")
    for ev, n in counts.most_common():
        print(f"{n:6d}  {ev}")


def merge_json_documents(text: str) -> List[Any]:
    """Reads every JSON document in a text and merges them into one list. pw-dump prints a second array when a node
    disappears while it is dumping (e.g. [{"id": 58, "info": null}] next to the full dump), which json.loads rejects."""
    decoder = json.JSONDecoder()
    merged: List[Any] = []
    pos, size = 0, len(text)
    while pos < size:
        while pos < size and text[pos].isspace():
            pos += 1
        if pos >= size:
            break
        try:
            document, pos = decoder.raw_decode(text, pos)
        except ValueError:
            break
        if isinstance(document, list):
            merged.extend(document)
        elif isinstance(document, dict):
            merged.append(document)
    if text.strip() and not merged:
        raise ValueError("no JSON document found in the output")
    return merged


def summarize_bt_audio(objects: Any) -> Dict[str, Any]:
    """Picks the Bluetooth facts out of a pw-dump (codec, profile, sample rate) to learn whether the call runs in
    wide-band (mSBC) or narrow-band (CVSD) audio. Narrow-band audio degrades every transcription."""
    found: Dict[str, Any] = {}
    chunks: List[str] = []
    for obj in objects if isinstance(objects, list) else []:
        if not isinstance(obj, dict):
            continue
        info = obj.get("info") or {}
        props = info.get("props") or {}
        blob = " ".join(str(v) for v in props.values()).lower()
        if "bluez" not in blob and "bluetooth" not in blob and "ofono" not in blob:
            continue
        facts = {k: v for k, v in props.items() if any(w in k.lower() for w in ("codec", "profile", "sco", "hfp", "audio.rate", "audio.format", "audio.channels"))}
        for item in (info.get("params") or {}).get("Profile", []) or []:
            if isinstance(item, dict) and item.get("name"):
                facts["param.Profile"] = item.get("name")
        if facts:
            found[str(props.get("node.name") or props.get("device.name") or obj.get("id"))] = facts
            chunks.append(json.dumps(facts, default=str).lower())
    joined = " ".join(chunks)
    codec = "unknown"
    if "msbc" in joined:
        codec = "mSBC (wide band, 16 kHz)"
    elif "cvsd" in joined:
        codec = "CVSD (narrow band, 8 kHz)"
    elif "lc3" in joined:
        codec = "LC3"
    return {"codec_guess": codec, "objects": found}


_WHISPER_PROMPT_SUPPORT: Optional[bool] = None


def whisper_supports_prompt() -> bool:
    """True when this whisper-cli build accepts --prompt (checked once, from its own help text)."""
    global _WHISPER_PROMPT_SUPPORT
    if _WHISPER_PROMPT_SUPPORT is None:
        try:
            out = subprocess.run([WHISPER_BIN, "-h"], capture_output=True, text=True, timeout=5)
            _WHISPER_PROMPT_SUPPORT = "--prompt" in (out.stdout + out.stderr)
        except Exception:
            _WHISPER_PROMPT_SUPPORT = False
    return _WHISPER_PROMPT_SUPPORT


class OnlineTranscriber:
    """Online real-time transcription of the CALLER with gemini-3.5-transcribe-live, over a Live session of its own.

    It is a second, independent reading of the same voice (a third opinion next to Gemini's own transcription and
    Whisper): it gets a language hint and a custom vocabulary (the assistant's and the owner's names), which the main
    conversation model does not. Only the speech is streamed (the noise gate decides), and the end of each utterance
    is signalled with audio_stream_end so the final text comes back quickly. The service allows 10 minutes per
    session, so the session is renewed before that. Failures never affect the call: the transcriber just stops."""

    BLOCK_BYTES = 3200      # 100 ms of 16 kHz 16-bit mono, the chunk size recommended by the documentation
    MAX_FAILURES = 4

    def __init__(self, owner: Any):
        self.owner = owner
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=400)
        self.task: Optional[asyncio.Task] = None
        self._rx: Optional[asyncio.Task] = None
        self.stopped = False
        self.audio_sent_s = 0.0
        self.finals = 0
        self.dropped = 0
        self.sessions = 0
        self.last_voice_time = 0.0
        self._buf = bytearray()
        self.backoff_s = 2.0
        self.rotate_s = float(knob_int("online_rotate_seconds", 540))
        self.end_silence_s = knob_int("online_end_silence_ms", 700) / 1000.0
        self.language_codes = self._language_codes()
        self.vocabulary = self._vocabulary()

    def _language_codes(self) -> List[str]:
        configured = knob("online_languages", "").strip()
        if configured.lower() == "auto":
            return []
        if configured:
            return [c.strip() for c in configured.split(",") if c.strip()]
        if getattr(self.owner, "bilingual", False):
            extra_codes = [c.strip() for c in get_config(BILINGUAL_LANGUAGES_SETTING, "").split(",") if c.strip()]
            if not extra_codes:
                return []   # No other language named: Google detects it
            return [self.owner.current_lang] + [c for c in extra_codes if c != self.owner.current_lang]
        return [self.owner.current_lang] if self.owner.current_lang else []

    def _vocabulary(self) -> List[str]:
        """Distinct names and terms that help recognition (not everyday words). Up to 100 are used."""
        terms: List[str] = [self.owner.assistant_name, self.owner.boss_name]
        terms += [t.strip() for t in re.split(r"[,\n]", knob("online_vocabulary", "")) if t.strip()]
        seen: set = set()
        out: List[str] = []
        for t in terms:
            if t and t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
        return out[:100]

    def start(self) -> None:
        self.task = asyncio.create_task(self.run())

    def stop(self) -> None:
        self.stopped = True
        if self.task is not None and not self.task.done():
            self.task.cancel()

    def feed(self, pcm: bytes, voice: bool) -> None:
        """Called for every microphone chunk. Silence is passed as a gap marker: it is not streamed, it only closes utterances."""
        try:
            self.queue.put_nowait((pcm if voice else None, len(pcm) / 32000.0))
        except asyncio.QueueFull:
            self.dropped += 1

    def usage(self) -> Dict[str, Any]:
        return {"audio_sent_s": round(self.audio_sent_s, 1), "finals": self.finals, "sessions": self.sessions, "dropped_chunks": self.dropped}

    def _build_config(self, codes: List[str]) -> Any:
        try:
            tx = types.AudioTranscriptionConfig(language_codes=codes, custom_vocabulary=self.vocabulary or None)
        except Exception:
            tx = types.AudioTranscriptionConfig()      # SDK too old for language hints / vocabulary
        return types.LiveConnectConfig(response_modalities=["TEXT"], input_audio_transcription=tx)

    async def run(self) -> None:
        owner = self.owner
        codes = list(self.language_codes)
        failures = 0
        while not self.stopped and owner.running:
            started = time.time()
            try:
                async with owner.client_transcribe.aio.live.connect(model=MODEL_TRANSCRIBE_LIVE, config=self._build_config(codes)) as session:
                    self.sessions += 1
                    count_model_request(MODEL_TRANSCRIBE_LIVE)
                    owner.dbg.log("online_connect", model=MODEL_TRANSCRIBE_LIVE, language_codes=codes, vocabulary=self.vocabulary, session=self.sessions)
                    print(f"{_C_MUTED}[{get_timestamp()}] [Online] Transcription session {self.sessions} open (language: {codes or 'auto'}){_R}", flush=True)
                    self._rx = asyncio.create_task(self._receive(session))
                    try:
                        await self._pump(session, started + self.rotate_s)
                    finally:
                        self._rx.cancel()
                        try:
                            await self._rx
                        except BaseException:
                            pass
                if time.time() - started > 5.0:
                    failures = 0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                failures += 1
                record_quota_error(MODEL_TRANSCRIBE_LIVE, e)
                owner.dbg.log("online_error", error=repr(e), failures=failures, language_codes=codes)
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Online] Transcription session failed ({failures}/{self.MAX_FAILURES}): {e}{_R}", flush=True)
                if codes and failures == 1:
                    codes = []                             # the language hint may be the problem: retry with automatic detection
                    owner.dbg.log("online_language_fallback", to="auto")
                if failures >= self.MAX_FAILURES:
                    owner.dbg.log("online_unavailable")
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Online] Giving up on online transcription for this call. The call itself is not affected.{_R}", flush=True)
                    return
                await asyncio.sleep(min(8.0, self.backoff_s ** failures))

    async def _pump(self, session: Any, deadline: float) -> None:
        gap_s = 0.0
        voice_open = False
        while not self.stopped and self.owner.running and time.time() < deadline:
            if self._rx is not None and self._rx.done():
                self._rx.result()                          # raises the receiver's error, which makes run() reconnect
                raise RuntimeError("transcription receiver ended")
            try:
                pcm, chunk_s = await asyncio.wait_for(self.queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            if pcm is not None:
                self._buf.extend(pcm)
                voice_open = True
                gap_s = 0.0
                self.last_voice_time = time.time()
                while len(self._buf) >= self.BLOCK_BYTES:
                    block = bytes(self._buf[: self.BLOCK_BYTES])
                    del self._buf[: self.BLOCK_BYTES]
                    await session.send_realtime_input(audio=types.Blob(data=block, mime_type="audio/pcm;rate=16000"))
                    self.audio_sent_s += self.BLOCK_BYTES / 32000.0
            else:
                gap_s += chunk_s
                if voice_open and gap_s >= self.end_silence_s:
                    if self._buf:
                        tail = bytes(self._buf)
                        self._buf.clear()
                        await session.send_realtime_input(audio=types.Blob(data=tail, mime_type="audio/pcm;rate=16000"))
                        self.audio_sent_s += len(tail) / 32000.0
                    await session.send_realtime_input(audio_stream_end=True)
                    voice_open = False

    async def _receive(self, session: Any) -> None:
        while not self.stopped:
            got = False
            async for response in session.receive():
                got = True
                sc = getattr(response, "server_content", None)
                if not sc:
                    continue
                final = getattr(sc, "input_transcription", None)
                if final is not None and getattr(final, "text", None):
                    self.owner._on_online_final(final.text, self.last_voice_time)
            if not got:
                await asyncio.sleep(0.2)


END_OF_CALL_MATCH_MIN_RATIO = 0.6     # Minimum similarity between a live caller line and the line returned by the model
_ALT_TEXT_SPLIT_RE = re.compile(r"\s\|\s\[[^\]\n]{1,80}\]:\s")
_CALLER_LINE_HEADER_RE = re.compile(r"^\s*(\[[^\]\n]*\]\s*)*:?\s*(\[Live\]:\s*)?")


def _plain_text(text: str) -> str:
    """Lower case text without punctuation, to compare a live line with its corrected version."""
    return re.sub(r"\W+", " ", text.casefold()).strip()


def merge_end_of_call_text(live_transcript: str, model_output: str, label: str) -> str:
    """Adds the end-of-call correction to the live transcript. The live transcript is always kept whole (assistant lines, system
    lines, filtered lines, times and order); every caller line gets ' | [label]: corrected text' when the model heard something
    different. The model is asked for '🗣 [HH:MM:SS]: [Live]: text | [Final ASR]: corrected', but it does not always keep the line
    breaks, may leave out lines or copy the < > of the example, so the lines are matched by similarity and not by position."""
    entries: List[Tuple[str, str]] = []
    for chunk in model_output.split("🗣")[1:]:
        match = re.search(r"\|\s*\[Final ASR\]:\s*(.*)$", chunk, re.S)
        if not match:
            continue
        fixed = match.group(1).strip()
        if fixed.startswith("<") and fixed.endswith(">"):
            fixed = fixed[1:-1].strip()
        heard = _CALLER_LINE_HEADER_RE.sub("", chunk[:match.start()]).strip()
        if heard.startswith("<") and heard.endswith(">"):
            heard = heard[1:-1].strip()
        if fixed:
            entries.append((heard, fixed))
    if not entries:
        return live_transcript

    blocks = live_transcript.split("\n\n")
    pointer = 0
    for index, block in enumerate(blocks):
        if not block.startswith("🗣"):
            continue
        live_text = _ALT_TEXT_SPLIT_RE.split(_CALLER_LINE_HEADER_RE.sub("", block[1:], count=1))[0].strip()
        best_position, best_ratio = -1, 0.0
        for position in range(pointer, len(entries)):
            heard, fixed = entries[position]
            ratio = difflib.SequenceMatcher(None, _plain_text(live_text), _plain_text(heard or fixed)).ratio()
            if ratio > best_ratio:
                best_position, best_ratio = position, ratio
        if best_position < 0 or best_ratio < END_OF_CALL_MATCH_MIN_RATIO:
            continue
        pointer = best_position + 1
        fixed = entries[best_position][1]
        if _plain_text(fixed) != _plain_text(live_text):
            blocks[index] = f"{block} | [{label}]: {fixed}"
    return "\n\n".join(blocks)


def write_bluetooth_heartbeat() -> None:
    """Tells the Web GUI that the Bluetooth watchdog is alive."""
    if not write_ram_state("bt_heartbeat", time.time()):
        set_runtime_setting("bt_heartbeat", str(time.time()))   # No RAM directory available: fall back to the database


class BluetoothWatchdog:
    """Keeps the Bluetooth link with the paired phone alive without restarting the switchboard.

    Every cycle it looks at the paired phones that offer the Hands-Free Audio Gateway profile:
      * a phone that is not connected is reconnected with BlueZ (exponential back-off while it is out of range);
      * a phone that is connected but has no oFono modem gets its HFP profile reconnected;
      * oFono modems are powered on and put online again after a reconnection;
      * the Bluetooth adapter is powered on if it was switched off.
    Status and error counters are written to the settings table so the Web GUI can show them."""

    def __init__(self) -> None:
        self.link_state: Dict[str, bool] = {}
        self.backoff_seconds: Dict[str, float] = {}
        self.next_attempt_time: Dict[str, float] = {}
        self.modem_missing_cycles: Dict[str, int] = {}
        self.published_state: Tuple[str, str] = ("", "")
        self.handsfree_keys_logged = False
        self.published_battery = ""

    def reset_reconnect_state(self) -> None:
        """Forgets the back-off and the missing-modem counters so the next check reconnects at once."""
        self.backoff_seconds.clear()
        self.next_attempt_time.clear()
        self.modem_missing_cycles.clear()

    def _wait_until_ready(self, seconds: float) -> bool:
        """Checks the link every few seconds until the phone is connected with its call profile ready or the time is up."""
        deadline = time.time() + seconds
        while True:
            self.check_once()
            write_bluetooth_heartbeat()
            if self.published_state[0] == "connected":
                return True
            if time.time() >= deadline:
                return False
            time.sleep(BT_RESUME_POLL_SECONDS)

    def verify_link(self, reason: str, call_active: Callable[[], bool]) -> bool:
        """After a start or a resume: reconnects at once (no waiting for the back-off) and checks that the phone ends up connected
        with its call profile ready. If it does not, the steps of a clean start are repeated (oFono modems, trusted devices and
        audio services) and the link is checked once more. Blocking: the caller runs it in a worker thread."""
        self.reset_reconnect_state()
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_CONN}[Bluetooth] Checking the phone link ({reason})...{_R}")
        if self._wait_until_ready(BT_RESUME_VERIFY_SECONDS):
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] Phone link ready ({reason}).{_R}")
            return True
        self._record_event("recovery_started", reason)
        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] The phone link is not ready ({reason}). Repeating the steps of a clean start...{_R}")
        initialize_ofono_modems(retries=1)
        initialize_bluez_devices()
        if not call_active():
            restart_audio_services()
        time.sleep(BT_RECOVERY_SETTLE_SECONDS)
        self.reset_reconnect_state()
        if self._wait_until_ready(BT_RESUME_VERIFY_SECONDS):
            self._record_event("recovery_ok", reason)
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] Phone link recovered ({reason}).{_R}")
            return True
        self._record_event("recovery_failed", reason)
        print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Bluetooth] The phone link could not be recovered ({reason}). The watchdog keeps trying.{_R}")
        return False

    @staticmethod
    def _mac_token(object_path: str) -> str:
        """Returns the 'AA_BB_CC_DD_EE_FF' part of a BlueZ device path or an oFono modem path."""
        match = re.search(r"dev_([0-9A-Fa-f_]+)", object_path)
        return match.group(1).upper() if match else ""

    @staticmethod
    def _is_paired_phone(props: Any) -> bool:
        if not props.get("Paired", False):
            return False
        return any(str(uuid).lower() == BT_HFP_AG_UUID for uuid in props.get("UUIDs", []))

    @staticmethod
    def _record_event(code: str, detail: str = "") -> None:
        """Stores the last event as 'code|HH:MM:SS|detail'; the Web GUI translates the code."""
        set_runtime_setting("bt_last_event", f"{code}|{get_timestamp()}|{detail}")

    @staticmethod
    def battery_level_to_percent(level: Any) -> int:
        """Converts the HFP battery level (0..5) to a percentage in steps of 20; anything else is 'unknown'."""
        try:
            value = int(level)
        except (TypeError, ValueError):
            return BATTERY_UNKNOWN
        if 0 <= value <= BATTERY_LEVEL_STEPS:
            return value * (100 // BATTERY_LEVEL_STEPS)
        return BATTERY_UNKNOWN

    def _read_battery_percent(self, bus: Any, modem_path: str, bluez_interfaces: Any) -> int:
        """Phone battery: exact percentage from BlueZ (Battery1) when the phone gives it, otherwise the HFP level from oFono."""
        battery1 = (bluez_interfaces or {}).get("org.bluez.Battery1")
        if battery1 is not None and "Percentage" in battery1:
            try:
                return max(0, min(100, int(battery1["Percentage"])))
            except (TypeError, ValueError):
                pass
        if not modem_path:
            return BATTERY_UNKNOWN
        try:
            handsfree = dbus.Interface(blocking_proxy(bus, "org.ofono", modem_path), OFONO_HANDSFREE_INTERFACE)
            properties = handsfree.GetProperties()
        except Exception:
            return BATTERY_UNKNOWN
        if not self.handsfree_keys_logged:
            self.handsfree_keys_logged = True
            print(f"{_C_MUTED}[{get_timestamp()}] [Bluetooth] oFono Handsfree properties: {', '.join(str(k) for k in properties.keys())}{_R}")
        for key, value in properties.items():
            if "battery" in str(key).lower():
                return self.battery_level_to_percent(value)
        return BATTERY_UNKNOWN

    def _publish_state(self, state: str, device_name: str) -> None:
        if (state, device_name) != self.published_state:
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_CONN}[Bluetooth] State: {self.published_state[0] or 'none'} -> {state} ({device_name}){_R}")
            self.published_state = (state, device_name)
            set_runtime_setting("bt_state", state)
            set_runtime_setting("bt_device_name", device_name)

    def _ensure_adapters_powered(self, bus: Any, objects: Any) -> None:
        for path, interfaces in objects.items():
            adapter = interfaces.get("org.bluez.Adapter1")
            if adapter is not None and not adapter.get("Powered", False):
                try:
                    props_iface = dbus.Interface(blocking_proxy(bus, "org.bluez", path), "org.freedesktop.DBus.Properties")
                    props_iface.Set("org.bluez.Adapter1", "Powered", dbus.Boolean(True, variant_level=1))
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Adapter {path} was powered off. Powered on again.{_R}")
                except Exception as e:
                    print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Bluetooth] Could not power on adapter {path}: {e}{_R}")

    def _ofono_modem_tokens(self, bus: Any) -> Dict[str, str]:
        """Returns {device token: oFono modem path} of the oFono modems, powering on and putting online any that are not.
        Errors from GetModems() propagate so the watchdog counts the failure, resets the D-Bus connection, and avoids
        treating a hung oFono service as a missing modem."""
        tokens: Dict[str, str] = {}
        manager = dbus.Interface(blocking_proxy(bus, "org.ofono", "/"), "org.ofono.Manager")
        modems = manager.GetModems()
        for modem_path, modem_props in modems:
            tokens[self._mac_token(str(modem_path))] = str(modem_path)
            try:
                modem = dbus.Interface(blocking_proxy(bus, "org.ofono", modem_path), "org.ofono.Modem")
                if not modem_props.get("Powered", False):
                    modem.SetProperty("Powered", dbus.Boolean(True, variant_level=1))
                    print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] oFono modem powered on: {modem_path}{_R}")
                if not modem_props.get("Online", False):
                    modem.SetProperty("Online", dbus.Boolean(True, variant_level=1))
                    print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] oFono modem set online: {modem_path}{_R}")
            except Exception:
                pass
        return tokens

    def _connect_phone(self, bus: Any, device_path: str, device_name: str) -> None:
        """Asks BlueZ to connect the HFP profile of the phone and updates the back-off and the counters."""
        now = time.time()
        print(f"{_C_WARN}[{get_timestamp()}] {ICON_CONN}[Bluetooth] Trying to reconnect {device_name}...{_R}")
        try:
            device = dbus.Interface(blocking_proxy(bus, "org.bluez", device_path), "org.bluez.Device1")
            try:
                device.ConnectProfile(BT_HFP_AG_UUID, timeout=BT_CONNECT_TIMEOUT_SECONDS)
            except dbus.exceptions.DBusException as e:
                if e.get_dbus_name() in ("org.bluez.Error.NotAvailable", "org.bluez.Error.NotSupported"):
                    device.Connect(timeout=BT_CONNECT_TIMEOUT_SECONDS)
                else:
                    raise
            self.backoff_seconds.pop(device_path, None)
            self.next_attempt_time[device_path] = now + BT_WATCHDOG_INTERVAL_SECONDS
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] Reconnection request accepted for {device_name}.{_R}")
        except Exception as e:
            error_name = e.get_dbus_name() if hasattr(e, "get_dbus_name") else ""
            error_text = e.get_dbus_message() if hasattr(e, "get_dbus_message") else str(e)
            if error_name == "org.bluez.Error.AlreadyConnected":
                return
            backoff = min(
                BT_RECONNECT_BACKOFF_MAX_SECONDS,
                max(BT_RECONNECT_BACKOFF_MIN_SECONDS, self.backoff_seconds.get(device_path, BT_RECONNECT_BACKOFF_MIN_SECONDS / 2) * 2)
            )
            self.backoff_seconds[device_path] = backoff
            self.next_attempt_time[device_path] = now + backoff
            if error_name != "org.bluez.Error.InProgress":
                total = increment_runtime_counter("bt_failed_attempts_count")
                self._record_event("failed", error_text)
                print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Bluetooth] Reconnection of {device_name} failed ({error_text}). "
                      f"Failed attempts: {total}. Next attempt in {int(backoff)}s.{_R}")

    def _check_phone(self, bus: Any, device_path: str, props: Any, modem_tokens: set) -> bool:
        """Checks one paired phone and returns True if it is connected."""
        device_name = str(props.get("Alias") or props.get("Name") or device_path)
        connected = bool(props.get("Connected", False))
        previous = self.link_state.get(device_path)
        self.link_state[device_path] = connected
        now = time.time()

        if not props.get("Trusted", False):
            try:
                props_iface = dbus.Interface(blocking_proxy(bus, "org.bluez", device_path), "org.freedesktop.DBus.Properties")
                props_iface.Set("org.bluez.Device1", "Trusted", dbus.Boolean(True, variant_level=1))
            except Exception:
                pass

        if connected:
            if previous is False:
                total = increment_runtime_counter("bt_restored_count")
                self._record_event("restored", device_name)
                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] {device_name} is connected again. Restored connections: {total}.{_R}")
            self.backoff_seconds.pop(device_path, None)

            if self._mac_token(device_path) in modem_tokens:
                self.modem_missing_cycles[device_path] = 0
            else:
                cycles = self.modem_missing_cycles.get(device_path, 0) + 1
                self.modem_missing_cycles[device_path] = cycles
                if cycles >= BT_MODEM_MISSING_CYCLES and now >= self.next_attempt_time.get(device_path, 0.0):
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] {device_name} is connected but has no oFono modem. Reconnecting its HFP profile.{_R}")
                    self._connect_phone(bus, device_path, device_name)
            return True

        if previous is True and not BT_PURPOSE["released"]:
            total = increment_runtime_counter("bt_lost_count")
            self._record_event("lost", device_name)
            self.next_attempt_time[device_path] = 0.0
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Connection with {device_name} lost. Lost connections: {total}.{_R}")

        BT_PURPOSE["released"] = False
        self.modem_missing_cycles[device_path] = 0
        if now >= self.next_attempt_time.get(device_path, 0.0):
            self._connect_phone(bus, device_path, device_name)
        return False

    def check_once(self) -> None:
        """Runs one watchdog cycle. It is blocking (D-Bus), so the caller runs it in a worker thread."""
        bus = blocking_system_bus()
        manager = dbus.Interface(blocking_proxy(bus, "org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        objects = manager.GetManagedObjects()
        self._ensure_adapters_powered(bus, objects)

        phones = [
            (str(path), interfaces["org.bluez.Device1"])
            for path, interfaces in objects.items()
            if "org.bluez.Device1" in interfaces and self._is_paired_phone(interfaces["org.bluez.Device1"])
        ]
        if not phones:
            self._publish_state("no_device", "")
            return

        modem_tokens = self._ofono_modem_tokens(bus)
        connected_name = ""
        ready_name = ""
        first_name = ""
        battery = BATTERY_UNKNOWN
        for device_path, props in phones:
            name = str(props.get("Alias") or props.get("Name") or device_path)
            first_name = first_name or name
            if self._check_phone(bus, device_path, props, modem_tokens):
                connected_name = connected_name or name
                modem_path = modem_tokens.get(self._mac_token(device_path), "")
                if modem_path and not ready_name:
                    ready_name = name
                    battery = self._read_battery_percent(bus, modem_path, objects.get(dbus.ObjectPath(device_path)) or objects.get(device_path))

        # The call profile (oFono modem) is what carries the calls: BlueZ saying "connected" is not enough.
        if ready_name:
            self._publish_state("connected", ready_name)
        elif connected_name:
            self._publish_state("profile_not_ready", connected_name)
        else:
            self._publish_state("disconnected", first_name)
        battery_value = str(battery if ready_name else BATTERY_UNKNOWN)
        if battery_value != self.published_battery:   # Written only when it changes: it hardly ever does
            self.published_battery = battery_value
            set_runtime_setting("bt_battery", battery_value)


def release_bluetooth_phones() -> None:
    """Disconnects the hands-free link of the paired phones. Called when the switchboard is stopped from the Web GUI, so the
    phone goes back to using its own speaker and microphone. The watchdog connects it again when the daemon starts."""
    try:
        bus = blocking_system_bus()
        manager = dbus.Interface(blocking_proxy(bus, "org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        for device_path, interfaces in manager.GetManagedObjects().items():
            props = interfaces.get("org.bluez.Device1")
            if props is None or not BluetoothWatchdog._is_paired_phone(props) or not props.get("Connected", False):
                continue
            device_name = str(props.get("Alias") or props.get("Name") or device_path)
            device = dbus.Interface(blocking_proxy(bus, "org.bluez", str(device_path)), "org.bluez.Device1")
            try:
                device.DisconnectProfile(BT_HFP_AG_UUID, timeout=BT_RELEASE_TIMEOUT_SECONDS)
            except dbus.exceptions.DBusException:
                device.Disconnect(timeout=BT_RELEASE_TIMEOUT_SECONDS)
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] {device_name} released: its audio goes back to the phone.{_R}")
    except Exception as release_error:
        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Could not release the phone at shutdown: {release_error}{_R}")


BT_BLOCKED_SETTING = "bt_blocked_phones"   # Device paths blocked on purpose while a call stays on the phone (so they can be unblocked after a crash)


def set_bluetooth_phones_blocked(blocked: bool) -> None:
    """Blocks (or unblocks) the paired phones in BlueZ. A blocked phone is disconnected and every connection it tries is rejected,
    so while a call stays on the phone it cannot reconnect its hands-free link and move the call audio to the switchboard.
    The blocked devices are written to the settings, so start-up can always give them back."""
    try:
        bus = blocking_system_bus()
        manager = dbus.Interface(blocking_proxy(bus, "org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
        marked = [path for path in get_config(BT_BLOCKED_SETTING, "").split(",") if path]
        for device_path, interfaces in manager.GetManagedObjects().items():
            props = interfaces.get("org.bluez.Device1")
            if props is None or not BluetoothWatchdog._is_paired_phone(props):
                continue
            device_path = str(device_path)
            if blocked and device_path not in marked:
                marked.append(device_path)
                set_runtime_setting(BT_BLOCKED_SETTING, ",".join(marked))   # Written BEFORE blocking: never block without a record
            elif not blocked and device_path not in marked:
                continue
            props_iface = dbus.Interface(blocking_proxy(bus, "org.bluez", device_path), "org.freedesktop.DBus.Properties")
            props_iface.Set("org.bluez.Device1", "Blocked", dbus.Boolean(blocked, variant_level=1))
            if not blocked:
                marked.remove(device_path)
                set_runtime_setting(BT_BLOCKED_SETTING, ",".join(marked))
    except Exception as block_error:
        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Could not {'block' if blocked else 'unblock'} the phone: {block_error}{_R}")


def unblock_phones_left_blocked() -> None:
    """At start-up: gives back the phones that a previous run left blocked (crash or stop during a call left to the phone)."""
    if get_config(BT_BLOCKED_SETTING, ""):
        set_bluetooth_phones_blocked(False)


def _speaker_mute_marker_path() -> str:
    """RAM file that lists the speakers silenced by the switchboard, so they can be restored if the daemon dies meanwhile."""
    if os.path.isdir(RAM_STATE_DIR) and os.access(RAM_STATE_DIR, os.W_OK):
        return os.path.join(RAM_STATE_DIR, f"ai-switchboard-muted-speakers-{os.getuid()}.txt")
    return ""


def _run_pactl(*args: str) -> Optional[subprocess.CompletedProcess]:
    """Runs one pactl command with a time limit. Returns None when it could not run."""
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=PACTL_TIMEOUT_SECONDS)
    except Exception:
        return None


def list_speaker_sinks() -> List[str]:
    """Local speaker outputs: the default sink and the ALSA outputs. The null sink is left alone."""
    result = _run_pactl("list", "short", "sinks")
    if result is None or result.returncode != 0:
        return []
    default_sink = get_default_sink()
    sinks = []
    for line in result.stdout.splitlines():
        fields = line.split("\t")
        name = fields[1] if len(fields) > 1 else ""
        if name and "auto_null" not in name and (name == default_sink or name.startswith("alsa_output")):
            sinks.append(name)
    return sinks


def set_sink_mute(sink: str, muted: bool) -> bool:
    result = _run_pactl("set-sink-mute", sink, "1" if muted else "0")
    return bool(result is not None and result.returncode == 0)


class SpeakerSilencer:
    """Silences the local speakers for a short moment. While a call is left to the phone, the hands-free link comes back for a
    moment (call ringing, check of the call) and the audio system sends the phone audio straight to the speakers. Silencing the
    speakers during those moments keeps it from being heard. Only the speakers that were not already silenced are touched, and
    restore() gives them back."""

    def __init__(self) -> None:
        self._muted: List[str] = []

    def engage(self) -> None:
        for sink in list_speaker_sinks():
            if sink in self._muted:
                continue
            state = _run_pactl("get-sink-mute", sink)
            if state is None or "yes" in state.stdout.lower():
                continue   # Unknown state, or the speakers were already silenced by the user
            if set_sink_mute(sink, True):
                self._muted.append(sink)
        marker = _speaker_mute_marker_path()
        if marker and self._muted:
            try:
                with open(marker, "w", encoding="utf-8") as marker_file:
                    marker_file.write("\n".join(self._muted))
            except OSError:
                pass

    def restore(self) -> None:
        for sink in self._muted:
            set_sink_mute(sink, False)
        self._muted = []
        marker = _speaker_mute_marker_path()
        if marker:
            try:
                os.remove(marker)
            except OSError:
                pass


def restore_speakers_left_silenced() -> None:
    """At start-up: gives back the speakers if a previous run of the daemon stopped while they were silenced."""
    marker = _speaker_mute_marker_path()
    if not marker or not os.path.exists(marker):
        return
    try:
        with open(marker, "r", encoding="utf-8") as marker_file:
            sinks = [line.strip() for line in marker_file.read().splitlines() if line.strip()]
        for sink in sinks:
            set_sink_mute(sink, False)
        os.remove(marker)
    except OSError:
        pass


# =============================================================================
# PHONE PAIRING AND REMOVAL FROM THE WEB GUI
# =============================================================================
def run_bluetooth_operation(function: Callable[..., Any], *args: Any) -> Any:
    """Runs a blocking Bluetooth operation (in a worker thread) after the one that is running has finished. Without this, a command
    of the Web GUI (remove a phone, reset the services...) could overlap a watchdog cycle that is reconnecting that same phone."""
    with BT_OPERATION_LOCK:
        try:
            return function(*args)
        except Exception:
            reset_blocking_bus()
            raise


def bluetooth_call_is_active() -> bool:
    assistant = ACTIVE_ASSISTANT   # One read: another thread may replace it meanwhile
    return assistant is not None and (getattr(assistant, "running", False) or getattr(assistant, "passthrough_active", False))


def bt_manager_objects() -> Tuple[Any, Dict[Any, Any]]:
    """System bus and every object BlueZ exports."""
    bus = blocking_system_bus()
    manager = dbus.Interface(blocking_proxy(bus, "org.bluez", "/"), "org.freedesktop.DBus.ObjectManager")
    return bus, manager.GetManagedObjects()


def bt_find_adapter(objects: Dict[Any, Any]) -> str:
    """Object path of the first Bluetooth adapter ('' when there is none)."""
    for path, interfaces in objects.items():
        if "org.bluez.Adapter1" in interfaces:
            return str(path)
    return ""


def bt_find_device_path(objects: Dict[Any, Any], address: str) -> str:
    """Object path of the device with this address ('' when BlueZ does not know it)."""
    for path, interfaces in objects.items():
        props = interfaces.get("org.bluez.Device1")
        if props is not None and str(props.get("Address", "")).upper() == address.upper():
            return str(path)
    return ""


def bt_device_summary(props: Any) -> Dict[str, Any]:
    """One Bluetooth device as the Web GUI shows it."""
    address = str(props.get("Address", "")).upper()
    name = str(props.get("Name", "") or "")
    try:
        device_class = int(props.get("Class", 0))
    except (TypeError, ValueError):
        device_class = 0
    major_class = (device_class >> BT_DEVICE_CLASS_MAJOR_SHIFT) & BT_DEVICE_CLASS_MAJOR_MASK
    offers_handsfree = any(str(uuid).lower() == BT_HFP_AG_UUID for uuid in props.get("UUIDs", []))
    rssi = props.get("RSSI", None)
    return {
        "address": address,
        "name": str(props.get("Alias", "") or name or address),
        "named": bool(name),
        "is_phone": major_class == BT_PHONE_MAJOR_DEVICE_CLASS or str(props.get("Icon", "")) == "phone" or offers_handsfree,
        "paired": bool(props.get("Paired", False)),
        "trusted": bool(props.get("Trusted", False)),
        "connected": bool(props.get("Connected", False)),
        "rssi": int(rssi) if rssi is not None else None,
    }


def bt_list_devices() -> List[Dict[str, Any]]:
    """Every device BlueZ knows: paired ones first, then by signal strength."""
    _bus, objects = bt_manager_objects()
    devices = [bt_device_summary(interfaces["org.bluez.Device1"]) for interfaces in objects.values() if "org.bluez.Device1" in interfaces]
    devices.sort(key=lambda device: (not device["paired"], not device["is_phone"], -(device["rssi"] if device["rssi"] is not None else -999), device["name"].lower()))
    return devices


def bt_publish_devices() -> None:
    """Publishes the device list for the Web GUI (RAM, or the database when there is no RAM directory)."""
    try:
        payload = json.dumps(bt_list_devices())
    except Exception as list_error:
        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Could not list the devices: {list_error}{_R}")
        return
    if not write_ram_state(BT_DEVICES_STATE_KEY, payload):
        set_runtime_setting(BT_DEVICES_STATE_KEY, payload)


def bt_publish_result(command: Dict[str, Any], status: str, code: str = "", detail: str = "", passkey: str = "") -> None:
    """Tells the Web GUI how a command goes. 'code' is a short word the GUI translates; 'detail' is the raw text of an error."""
    set_runtime_setting(BT_RESULT_SETTING, json.dumps({
        "id": command.get("id", ""), "action": command.get("action", ""), "address": command.get("address", ""),
        "status": status, "code": code, "detail": detail[:300], "passkey": passkey, "time": time.time(),
    }))


def bt_scan() -> None:
    """Searches for devices for BT_SCAN_SECONDS, publishing the list every BT_SCAN_PUBLISH_SECONDS."""
    bus, objects = bt_manager_objects()
    adapter_path = bt_find_adapter(objects)
    if not adapter_path:
        raise RuntimeError("no_adapter")
    adapter_object = blocking_proxy(bus, "org.bluez", adapter_path)
    dbus.Interface(adapter_object, "org.freedesktop.DBus.Properties").Set("org.bluez.Adapter1", "Powered", dbus.Boolean(True, variant_level=1))
    adapter = dbus.Interface(adapter_object, "org.bluez.Adapter1")
    try:
        adapter.StartDiscovery()
    except dbus.exceptions.DBusException as discovery_error:
        if "InProgress" not in discovery_error.get_dbus_name():
            raise
    try:
        deadline = time.time() + BT_SCAN_SECONDS
        while time.time() < deadline:
            bt_publish_devices()
            time.sleep(BT_SCAN_PUBLISH_SECONDS)
    finally:
        try:
            adapter.StopDiscovery()
        except dbus.exceptions.DBusException:
            pass
    bt_publish_devices()


class BluetoothctlSession:
    """Runs bluetoothctl with its input and output connected to this program, to follow the same steps the README gives.
    The passkey question has no end of line, so the output is read in chunks and searched with regular expressions."""

    def __init__(self) -> None:
        environment = dict(os.environ, LC_ALL="C", TERM="dumb")
        self.process = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment)
        self.buffer = ""
        self.lock = threading.Lock()
        self.reader = threading.Thread(target=self._read_loop, daemon=True)
        self.reader.start()

    def _read_loop(self) -> None:
        fd = self.process.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, BT_CTL_READ_BYTES)
            except OSError:
                return
            if not chunk:
                return
            text = re.sub(BT_ANSI_PATTERN, "", chunk.decode("utf-8", errors="ignore")).replace("\r", "")
            with self.lock:
                self.buffer += text

    def clear(self) -> None:
        with self.lock:
            self.buffer = ""

    def send(self, line: str) -> None:
        self.process.stdin.write((line + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def wait_for(self, patterns: List[str], timeout: float) -> Tuple[int, str]:
        """Waits for the first of the patterns. Returns (index of the pattern, matched text) and drops the output up to it; (-1, '') on timeout."""
        compiled = [re.compile(pattern) for pattern in patterns]
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.lock:
                best: Optional[Tuple[int, int, int, str]] = None
                for index, regex in enumerate(compiled):
                    match = regex.search(self.buffer)
                    if match and (best is None or match.start() < best[1]):
                        best = (index, match.start(), match.end(), match.group(0) if not match.groups() else match.group(1))
                if best is not None:
                    self.buffer = self.buffer[best[2]:]
                    return best[0], best[3]
            if self.process.poll() is not None:
                break
            time.sleep(BT_CTL_POLL_SECONDS)
        return -1, ""

    def close(self) -> None:
        try:
            self.send("quit")
            self.process.wait(timeout=BT_CTL_QUIT_WAIT_SECONDS)
        except Exception:
            self.process.kill()


def bt_pair(command: Dict[str, Any]) -> Tuple[bool, str, str]:
    """Pairs, trusts and connects a phone that a search already found. Returns (ok, code, detail)."""
    address = str(command["address"]).upper()
    _bus, objects = bt_manager_objects()
    device_path = bt_find_device_path(objects, address)
    if not device_path:
        return False, "pair_unknown_device", ""
    already_paired = bool(objects[dbus.ObjectPath(device_path)]["org.bluez.Device1"].get("Paired", False))
    session = BluetoothctlSession()
    try:
        for line in BT_AGENT_COMMANDS:
            session.send(line)
        time.sleep(BT_CTL_SETUP_SETTLE_SECONDS)
        session.clear()
        if not already_paired:
            session.send(f"pair {address}")
            deadline = time.time() + BT_PAIR_TIMEOUT_SECONDS
            while True:
                index, text = session.wait_for([BT_PAIR_PASSKEY_PATTERN, BT_PAIR_SUCCESS_PATTERN, BT_PAIR_FAILURE_PATTERN], max(0.0, deadline - time.time()))
                if index == 0:
                    bt_publish_result(command, BT_STATUS_RUNNING, "pair_confirm", passkey=text)   # The GUI shows the code to compare with the phone
                    session.send(BT_PAIR_ANSWER)
                elif index == 1:
                    break
                elif index == 2:
                    return False, "pair_failed", text
                else:
                    return False, "pair_timeout", ""
        session.send(f"trust {address}")
        session.send(f"connect {address}")
        index, text = session.wait_for([BT_CONNECT_SUCCESS_PATTERN, BT_CONNECT_FAILURE_PATTERN], BT_CONNECT_AFTER_PAIR_TIMEOUT_SECONDS)
        if index == 0:
            return True, "pair_ok", ""
        return True, "pair_ok_not_connected", ""   # Paired and trusted: the watchdog keeps trying to connect it
    finally:
        session.close()


def bt_remove(address: str) -> Tuple[bool, str, str]:
    """Disconnects and removes a device from BlueZ. Returns (ok, code, detail)."""
    bus, objects = bt_manager_objects()
    device_path = bt_find_device_path(objects, address)
    adapter_path = bt_find_adapter(objects)
    if not device_path or not adapter_path:
        return False, "remove_unknown_device", ""
    try:
        dbus.Interface(blocking_proxy(bus, "org.bluez", device_path), "org.bluez.Device1").Disconnect(timeout=BT_RELEASE_TIMEOUT_SECONDS)
    except dbus.exceptions.DBusException:
        pass   # It was not connected
    try:
        dbus.Interface(blocking_proxy(bus, "org.bluez", adapter_path), "org.bluez.Adapter1").RemoveDevice(dbus.ObjectPath(device_path))
    except dbus.exceptions.DBusException as remove_error:
        return False, "remove_failed", str(remove_error)
    return True, "remove_ok", ""


def bt_read_sudo_password(command: Dict[str, Any]) -> str:
    """Takes the sudo password the Web GUI left for this command in RAM and deletes it at once ('' when there is none)."""
    command_id = str(command.get("id", ""))
    if not command.get("has_password") or not re.match(BT_COMMAND_ID_PATTERN, command_id) or not os.path.isdir(RAM_STATE_DIR):
        return ""
    path = os.path.join(RAM_STATE_DIR, f"{BT_SUDO_FILE_PREFIX}{os.getuid()}-{command_id}")
    try:
        with open(path, "r", encoding="utf-8") as password_file:
            return password_file.read().rstrip("\n")
    except OSError:
        return ""
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def bt_restart_system_services(sudo_password: str) -> Tuple[bool, str]:
    """Restarts Bluetooth and oFono. Needs administrator rights: the password of the Web GUI, or sudo without password."""
    restart = ["systemctl", "restart", *BT_SYSTEM_SERVICES]
    if os.geteuid() == 0:
        command, stdin_text = restart, None
    elif sudo_password:
        command, stdin_text = ["sudo", "-S", "-p", ""] + restart, sudo_password + "\n"
    else:
        command, stdin_text = ["sudo", "-n"] + restart, None
    try:
        result = subprocess.run(command, input=stdin_text, capture_output=True, text=True, timeout=BT_SERVICE_COMMAND_TIMEOUT_SECONDS)
    except Exception as run_error:
        return False, str(run_error)
    return result.returncode == 0, (result.stderr or result.stdout).strip()


def bt_reset_services(sudo_password: str) -> Tuple[bool, str, str]:
    """Same steps as the README: stop the audio services, restart Bluetooth and oFono, start the audio services again.
    The audio services are always started again, even when the restart of Bluetooth and oFono fails."""
    subprocess.run(["systemctl", "--user", "stop", *BT_USER_AUDIO_SERVICES], capture_output=True, timeout=BT_SERVICE_COMMAND_TIMEOUT_SECONDS)
    try:
        restarted, restart_detail = bt_restart_system_services(sudo_password)
        time.sleep(BT_SERVICE_SETTLE_SECONDS)
    finally:
        subprocess.run(["systemctl", "--user", "start", *reversed(BT_USER_AUDIO_SERVICES)], capture_output=True, timeout=BT_SERVICE_COMMAND_TIMEOUT_SECONDS)
    time.sleep(BT_SERVICE_SETTLE_SECONDS)
    ensure_null_sink()
    if not restarted:
        return False, "reset_sudo_failed", restart_detail
    initialize_ofono_modems(retries=1)
    initialize_bluez_devices()
    return True, "reset_ok", ""


def bt_execute_command(command: Dict[str, Any]) -> Tuple[bool, str, str]:
    """Runs one validated command of the Web GUI (blocking: the caller runs it in a worker thread). Returns (ok, code, detail)."""
    action = command["action"]
    try:
        if action == "scan":
            bt_scan()
            return True, "scan_done", ""
        if action == "pair":
            return bt_pair(command)
        sudo_password = bt_read_sudo_password(command)
        if command.get("reset_services") or action == "reset":
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Bluetooth] Sudo password from the Web GUI: {'received' if sudo_password else 'not received (sudo without password will be tried)'}{_R}")
        if action == "remove":
            ok, code, detail = bt_remove(str(command["address"]).upper())
            if not ok or not command.get("reset_services"):
                return ok, code, detail
            return bt_reset_services(sudo_password)
        return bt_reset_services(sudo_password)   # action == "reset"
    except RuntimeError as runtime_error:
        return False, str(runtime_error), ""
    except Exception as command_error:
        return False, "error", str(command_error)


def bt_validate_command(command: Any) -> str:
    """'' when the command is acceptable, otherwise the code of the refusal."""
    if not isinstance(command, dict) or command.get("action") not in BT_ACTIONS or not re.match(BT_COMMAND_ID_PATTERN, str(command.get("id", ""))):
        return "bad_request"
    if command["action"] in ("pair", "remove") and not re.match(BT_MAC_PATTERN, str(command.get("address", ""))):
        return "bad_request"
    return ""


async def bluetooth_command_loop() -> None:
    """Runs the pairing, search, removal and reset commands that the Web GUI writes to the settings table. Never during a call, and
    the watchdog stays quiet while a command runs."""
    loop = asyncio.get_running_loop()
    while True:
        try:
            raw_command = get_config(BT_COMMAND_SETTING, "")
            if raw_command:
                set_runtime_setting(BT_COMMAND_SETTING, "")   # Taken: the Web GUI sees that the command was received
                try:
                    command = json.loads(raw_command)
                except ValueError:
                    command = None
                refusal = bt_validate_command(command)
                if refusal:
                    bt_publish_result(command if isinstance(command, dict) else {}, BT_STATUS_ERROR, refusal)
                elif bluetooth_call_is_active():
                    bt_publish_result(command, BT_STATUS_BUSY, "call_active")
                elif BT_MANAGER_BUSY.is_set():
                    bt_publish_result(command, BT_STATUS_BUSY, "busy")
                else:
                    BT_MANAGER_BUSY.set()
                    try:
                        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_CONN}[Bluetooth] Web GUI command: {command['action']} {command.get('address', '')}{_R}")
                        bt_publish_result(command, BT_STATUS_RUNNING, command["action"])
                        ok, code, detail = await loop.run_in_executor(None, run_bluetooth_operation, bt_execute_command, command)
                        await loop.run_in_executor(None, bt_publish_devices)
                        bt_publish_result(command, BT_STATUS_OK if ok else BT_STATUS_ERROR, code, detail)
                        print(f"{_C_SERVER if ok else _C_WARN}[{get_timestamp()}] {ICON_OK if ok else ICON_WARN}[Bluetooth] Command {command['action']}: {code} {detail}{_R}")
                    finally:
                        try:
                            watchdog = BT_WATCHDOG_REF.get("watchdog")
                            if watchdog is not None:   # The next cycle reconnects at once; done between operations, before the watchdog may start another
                                await loop.run_in_executor(None, run_bluetooth_operation, watchdog.reset_reconnect_state)
                        finally:
                            BT_MANAGER_BUSY.clear()
        except Exception as loop_error:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Command loop error: {loop_error}{_R}")
        await asyncio.sleep(BT_COMMAND_POLL_SECONDS)


async def bluetooth_watchdog_loop() -> None:
    """Runs the Bluetooth watchdog while the daemon is alive (also when the switchboard is paused).
    It stays idle during a call so it never interferes with the audio link. When the daemon starts, or the switchboard is
    resumed, it first checks that the phone link really is up and repeats the steps of a clean start if it is not."""
    watchdog = BluetoothWatchdog()
    BT_WATCHDOG_REF["watchdog"] = watchdog
    loop = asyncio.get_running_loop()
    last_error = ""
    last_state: Optional[str] = None
    failed_cycles = 0

    call_is_active = bluetooth_call_is_active

    while True:
        try:
            state = get_config("daemon_state", "running")
            call_active = call_is_active() or BT_MANAGER_BUSY.is_set()   # A pairing / removal started from the Web GUI also keeps the watchdog quiet
            phone_left_alone = state == "paused" and get_config("paused_calls_to_phone", "false") == "true"
            if state == "running" and last_state != "running" and not call_active:
                reason = BT_REASON_START if last_state is None else BT_REASON_RESUME
                await loop.run_in_executor(None, run_bluetooth_operation, watchdog.verify_link, reason, call_is_active)
                last_state = state
                last_error = ""
            elif state != "stopped" and not call_active and not phone_left_alone:
                cycle_started = time.time()
                await loop.run_in_executor(None, run_bluetooth_operation, watchdog.check_once)
                last_error = ""
                cycle_seconds = time.time() - cycle_started
                if cycle_seconds > BT_SLOW_CYCLE_SECONDS:
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Watchdog cycle took {cycle_seconds:.0f}s (a D-Bus call was slow).{_R}")
            if state != "running":
                last_state = state
            # The heartbeat stops by itself if a D-Bus call blocks the cycle above; the Web GUI then shows the state as unknown.
            write_bluetooth_heartbeat()
            if failed_cycles:
                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] The watchdog works again after {failed_cycles} failed checks.{_R}")
                failed_cycles = 0
                set_runtime_setting(BT_FAILURES_KEY, "0")
        except Exception as e:
            failed_cycles += 1
            set_runtime_setting(BT_FAILURES_KEY, str(failed_cycles))
            if str(e) != last_error or failed_cycles % BT_ERROR_REMINDER_CYCLES == 0:
                last_error = str(e)
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Watchdog error ({failed_cycles} checks failed in a row): {e}{_R}")
        await asyncio.sleep(BT_WATCHDOG_INTERVAL_SECONDS)


def load_language_data(lang_code: str, file_name: str = "assistant.json") -> dict:
    path = os.path.join(LANG_DIR, lang_code, file_name)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def build_bilingual_assistant_data(assistant_data: dict) -> Tuple[dict, int]:
    """Copy of the language file for the multilanguage mode: the sentences that force the main language are replaced by the
    ones listed in "bilingual_overrides" (the language file itself is not touched). "inline_prompts" is applied to every inline
    prompt; any other key is the name of a text of the language file. Returns the new data and how many sentences of those
    texts were not found (a language file with custom text)."""
    overrides = assistant_data.get("bilingual_overrides", {})
    data = dict(assistant_data)
    missed = 0
    for key, rules in overrides.items():
        if key == "inline_prompts":
            continue
        text = str(data.get(key, ""))
        for rule in rules:
            find = rule.get("find", "")
            if not find:
                continue
            if find in text:
                text = text.replace(find, rule.get("replace", ""))
            else:
                missed += 1
        data[key] = text
    prompts = dict(data.get("inline_prompts", {}))
    for name, text in prompts.items():
        for rule in overrides.get("inline_prompts", []):
            if rule.get("find") and isinstance(text, str):
                text = text.replace(rule["find"], rule.get("replace", ""))
        prompts[name] = text
    data["inline_prompts"] = prompts
    return data, missed


def merge_multilanguage_words(main_words: dict, main_lang: str, allowed_languages: List[str]) -> Tuple[dict, List[str]]:
    """Word lists for the multilanguage mode: the lists of the main language plus the lists of the other languages (their own
    assistant.json, nothing is copied into the main file). With allowed languages, only the folders named by their exact code
    ('en-US' and 'en-GB' are different languages for this purpose); with none named, every installed language. Only lists are merged: the
    texts of the system stay in the main language. Returns the words and the language codes that were merged."""
    merged = {key: (list(value) if isinstance(value, list) else value) for key, value in main_words.items()}
    wanted = {code.lower() for code in allowed_languages}
    merged_codes: List[str] = []
    try:
        installed = sorted(d for d in os.listdir(LANG_DIR) if os.path.isdir(os.path.join(LANG_DIR, d)))
    except OSError:
        installed = []
    for code in installed:
        if code == main_lang or (wanted and code.lower() not in wanted):
            continue
        other_words = load_language_data(code, "assistant.json").get("words", {})
        found = False
        for key, value in other_words.items():
            if isinstance(value, list) and key not in BILINGUAL_DROPPED_WORD_LISTS:
                merged[key] = list(dict.fromkeys(list(merged.get(key, [])) + value))
                found = True
        if found:
            merged_codes.append(code)
    for key in BILINGUAL_DROPPED_WORD_LISTS:
        merged[key] = []
    return merged, merged_codes


def is_female_gender(gender_value: str, gui_data: dict) -> bool:
    """Language-neutral gender check: the first entry of "gender_types" in gui.json is the female option."""
    gender_types = gui_data.get("gender_types", []) if gui_data else []
    if gender_value in gender_types:
        return gender_types.index(gender_value) == 0
    return str(gender_value).lower().startswith(("fem", "fém"))


def resolve_voice_name(chosen_voice: str, voice_names: dict, is_female: bool) -> Tuple[str, str]:
    """Voice sent to Gemini Live and where it comes from. The voice picked in the Web GUI is used when it is in the catalog of
    defaults.json and belongs to the assistant gender (a voice without gender fits both); otherwise (nothing picked, a voice that is
    no longer listed, or a voice of the other gender) the voice of the assistant gender."""
    gender_key = "female" if is_female else "male"
    gender_voice = voice_names.get(gender_key) or (DEFAULT_VOICE_FEMALE if is_female else DEFAULT_VOICE_MALE)
    chosen_voice = str(chosen_voice or "").strip()
    if chosen_voice == VOICE_FROM_GENDER:
        return gender_voice, VOICE_SOURCE_GENDER
    for option in VOICES_CATALOG.get("options", []):
        if isinstance(option, dict) and str(option.get("id", "")) == chosen_voice:
            if str(option.get("gender", "")) in ("", gender_key):
                return chosen_voice, VOICE_SOURCE_CHOSEN
            return gender_voice, VOICE_SOURCE_GENDER_MISMATCH
    return gender_voice, VOICE_SOURCE_GENDER_UNKNOWN_CHOICE


def pick_role_text(role_map: dict, is_female: bool, default: str) -> str:
    """Language-neutral lookup of the role text: tolerates localized keys (e.g. 'femenino'/'masculino')."""
    if not role_map:
        return default
    canonical = "female" if is_female else "male"
    if canonical in role_map:
        return role_map[canonical]
    keys = list(role_map.keys())
    fem_key = next((k for k in keys if k.lower().startswith(("fem", "fém"))), None)
    if is_female:
        return role_map.get(fem_key, default) if fem_key else default
    male_key = next((k for k in keys if k != fem_key), None)
    return role_map.get(male_key, default) if male_key else default


def pick_owner_text(owner_map: dict, owner_type: str, default: str) -> str:
    """Language-neutral lookup of the owner description: exact key first, then by canonical position."""
    if not owner_map:
        return default
    if owner_type in owner_map:
        return owner_map[owner_type]
    canonical_order = ["private", "professional", "business"]
    values = list(owner_map.values())
    if owner_type in canonical_order:
        idx = canonical_order.index(owner_type)
        if idx < len(values):
            return values[idx]
    return default


def calculate_rms(data_pcm: bytes) -> float:
    count = len(data_pcm) // 2
    if count == 0:
        return 0.0
    data_pcm = data_pcm[: count * 2]
    if audioop is not None:
        try:
            return float(audioop.rms(data_pcm, 2))
        except Exception:
            pass
    shorts = struct.unpack(f"<{count}h", data_pcm)
    return math.sqrt(sum(s * s for s in shorts) / count)


def monitor_volume_gain(volume_pct: int) -> float:
    """Amplitude factor for a monitor volume in percent. The assistant's player is set with pactl, whose percentage follows the
    perceptual (cubic) scale of PulseAudio / PipeWire; the caller's software volume uses the same curve so both sound alike."""
    return max(0.0, min(1.0, volume_pct / 100.0)) ** 3


def apply_gain(data_pcm: bytes, gain: float) -> bytes:
    """Multiplies 16-bit little-endian PCM by gain, clipping instead of wrapping around."""
    count = len(data_pcm) // 2
    if count == 0 or gain == 1.0:
        return data_pcm
    data_pcm = data_pcm[: count * 2]
    if audioop is not None:
        try:
            return audioop.mul(data_pcm, 2, gain)
        except Exception:
            pass
    samples = struct.unpack(f"<{count}h", data_pcm)
    return struct.pack(f"<{count}h", *[max(min(int(v * gain), 32767), -32768) for v in samples])


def upsample_16k_to_24k(data_16k: bytes) -> bytes:
    """Upsamples 16 kHz mono 16-bit PCM to 24 kHz using constant memory (audioop in C, array fallback for Python 3.13+)."""
    num_samples = len(data_16k) // 2
    if num_samples < 2:
        return b""
    data_16k = data_16k[: num_samples * 2]
    if audioop is not None:
        try:
            return audioop.ratecv(data_16k, 2, 1, 16000, 24000, None)[0]
        except Exception:
            pass
    src = array.array("h")
    src.frombytes(data_16k)
    if sys.byteorder == "big":
        src.byteswap()
    out = array.array("h")
    for j in range(int(num_samples * 1.5)):
        k, r = divmod(j, 3)  # 3 output samples for every 2 input samples
        i = 2 * k
        if r == 0:
            val = src[i]
        elif r == 1:
            val = (src[i] + 2 * src[min(i + 1, num_samples - 1)]) / 3
        else:
            val = (2 * src[min(i + 1, num_samples - 1)] + src[min(i + 2, num_samples - 1)]) / 3
        out.append(int(val))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def clean_whisper_output(stdout_str: str) -> str:
    lines = stdout_str.replace("\r", "\n").split("\n")
    cleaned = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^\[\d{2}:\d{2}:\d{2}\.\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}\.\d{3}\]\s*", "", line)
        line = re.sub(r"\[[^\]]*\]", "", line)
        line = re.sub(r"[<>^*_]", "", line).strip()
        if line:
            cleaned.append(line)
    return " ".join(cleaned)


FUZZY_MIN_LEN = 6      # Only words of this length or more may match a close (not identical) spelling
FUZZY_RATIO = 0.86     # Minimum similarity of that close spelling


def fold_text(text: str) -> str:
    """What keyword matching compares: lower case, no accents, no punctuation, single spaces."""
    t = text.replace("\u2019", "'").replace("\u2018", "'").lower()
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    t = re.sub(r"[^\w\s']", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _fuzzy_token_eq(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) < FUZZY_MIN_LEN or len(b) < FUZZY_MIN_LEN or a[0] != b[0] or abs(len(a) - len(b)) > 2:
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= FUZZY_RATIO


def matches_any_phrase(text: str, phrases: list, fuzzy: bool = False) -> bool:
    """True if any phrase appears in text: multi-word phrases as substrings, single words on word boundaries.

    Case, accents and punctuation are ignored (a recognition error such as 'adios' for 'adiós' must not matter).
    With fuzzy=True a word of FUZZY_MIN_LEN or more letters also matches a close spelling. That is meant for what the
    CALLER says (recognition errors are common there); never use it on the assistant's own text."""
    t = fold_text(text)
    if not t:
        return False
    tokens = None
    for phrase in phrases:
        p = fold_text(phrase)
        if not p:
            continue
        if " " in p:
            if p in t:
                return True
        elif re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", t):
            return True
        if fuzzy:
            ptoks = p.split()
            if not any(len(w) >= FUZZY_MIN_LEN for w in ptoks):
                continue
            if tokens is None:
                tokens = t.split()
            n = len(ptoks)
            for i in range(len(tokens) - n + 1):
                if all(_fuzzy_token_eq(tokens[i + j], ptoks[j]) for j in range(n)):
                    return True
    return False


def non_latin_letter_ratio(text: str) -> float:
    """Share (0..1) of the letters in text that are not Latin-script letters (0.0 when there are no letters)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    non_latin = sum(1 for c in letters if "LATIN" not in unicodedata.name(c, ""))
    return non_latin / len(letters)


def strip_quoted_text(text: str) -> str:
    """Removes quoted fragments: a word between quotes is being mentioned (listed, cited), not said."""
    t = re.sub(r'"[^"]*"|\u201c[^\u201d]*\u201d|\u00ab[^\u00bb]*\u00bb', " ", text)
    return re.sub(r"(?<!\w)['\u2018][^'\u2019]{1,60}?['\u2019](?!\w)", " ", t)


def find_farewell(text: str, farewell_words: list, veto_words: list, meta_words: list = (), fuzzy: bool = False) -> bool:
    """True when the text holds a real farewell: a farewell word that is neither quoted, nor in a sentence that
    talks about words/commands/examples (meta words, whole sentence), nor in a clause with a negation or
    conditional (veto words, same clause only). Without veto and meta words it is a plain farewell match.

    Examples of what is NOT a farewell: 'I will not hang up', 'if you say goodbye as part of a test',
    'examples include phrases like goodbye, or have a good day', 'words like "bye" or "see you"'.
    """
    if not farewell_words:
        return False
    text = strip_quoted_text(text)
    if not veto_words and not meta_words:
        return matches_any_phrase(text, farewell_words, fuzzy)
    for sentence in re.split(r"[.!?¿¡…\n]+", text):
        if not sentence.strip() or (meta_words and matches_any_phrase(sentence, meta_words)):
            continue
        for clause in re.split(r"[,;:]+", sentence):
            clause = clause.strip()
            if clause and matches_any_phrase(clause, farewell_words, fuzzy) and not matches_any_phrase(clause, veto_words):
                return True
    return False


def clean_ai_text(text: str) -> str:
    """Removes command artifacts leaked into the model transcription (tool-call tokens and <no speech> markers).

    Ordinary words such as "call" or "start" are kept; they are only removed when part of a command token.
    """
    t = re.sub(r"start\s*\{.*?\}\s*endcall", "", text, flags=re.IGNORECASE)
    t = re.sub(r"start\s*\{.*?\}", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\{.*?\}", "", t)
    t = re.sub(r"<[^<>\n]{1,40}>", "", t)
    t = re.sub(r"<?\s*\b(?:no\s+speech(?:\s+detected)?|noise\s+detected|speech\s+detected)\b\s*>?", "", t, flags=re.IGNORECASE)
    t = re.sub(r"[<>]", "", t)
    t = re.sub(r"\bcall\s*:\s*\w+", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:call|start)\s*(?=[{(])", "", t, flags=re.IGNORECASE)
    return re.sub(r"\b(hangup|endcall)\b", "", t, flags=re.IGNORECASE)


def clean_transcript_for_memory(raw_transcript: str) -> str:
    if not raw_transcript:
        return ""
    blocks = [b.strip() for b in raw_transcript.split("\n\n") if b.strip()]
    dialogue_lines = []
    for block in blocks:
        if any(marker in block for marker in ["[SYSTEM]", "[Active Hold]", "❌", "⏳", "⏸", "[Noise Filtered]", "🔇", "🌐"]):
            if not block.startswith("📝"):
                continue
        dialogue_lines.append(block)
    return "\n".join(dialogue_lines).strip()


def clean_json_text(raw_text: str) -> str:
    if not raw_text or not str(raw_text).strip():
        return "{}"
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw_text, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m = re.search(r"\{.*\}", raw_text, re.DOTALL)
    return m.group(0).strip() if m else "{}"


ANALYSIS_REPLY_LOG_CHARS = 300   # How much of an unusable analysis reply is written in the console

# Translation of a call into the main language (end of the call, only when the caller spoke another language)
TRANSLATION_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["id", "text"]
            }
        }
    },
    "required": ["items"]
}
TRANSLATION_LINE_PREFIX = "L"            # Id prefix of a transcript line sent to the translation request
TRANSLATION_MESSAGE_PREFIX = "M"         # Id prefix of a caller message sent to the translation request
TRANSLATION_NO_LANGUAGE_CODES = ("unknown", "und", "none", "null", "n/a", "mixed")   # Values of caller_language that do not name a language
_ALT_SPLIT_RE = re.compile(r"\s\|\s\[([^\]\n]{1,80})\]:\s")   # Same pattern as the Web GUI: separates a line from its alternative transcriptions


def translation_key(text: str) -> str:
    """Key under which the translation of one transcript line is stored in calls.transcript_translated: a short hash of its
    normalized text. The Web GUI computes the same key (a line edited by hand gets another key, so its old translation is not shown)."""
    normalized = " ".join(str(text or "").split()).lower()
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]


def main_line_text(text: str) -> str:
    """The text of a transcript line without its alternative transcriptions (' | [engine]: text')."""
    cleaned = re.sub(r"^\[Live\]:\s*", "", text)
    return _ALT_SPLIT_RE.split(cleaned)[0].strip()


# Noise / echo warning and spoken markers (the numbers that can be tuned are settings in defaults.json)
NOISE_LIST_MAX = 50                      # Most interruptions and speech times kept by the noise warning counters
GREETING_POINTS_MIN_RATIO = 0.55         # Share of the greeting words that must be heard again to count the greeting as repeated


def empty_call_analysis() -> Dict[str, Any]:
    """Neutral result of the call analysis: used before the analysis and when the text model gives nothing usable."""
    return {"caller_type": "unknown", "risk_score": 0, "insult_detected": False, "private_data_requested": False,
            "caller_name": "", "company": "", "summary": "", "caller_language": "", "response_text": ""}


def normalize_call_analysis(parsed: Any) -> Optional[Dict[str, Any]]:
    """Call analysis from the JSON of the text model. A field the model left out keeps its neutral value (models that follow the
    format loosely, such as Gemma, may drop one) and the ones that are there are kept. None when the reply has none of the fields."""
    if not isinstance(parsed, dict):
        return None
    analysis = empty_call_analysis()
    found = False
    for key in analysis:
        if parsed.get(key) is not None:
            analysis[key] = parsed[key]
            found = True
    if not found:
        return None
    try:
        analysis["risk_score"] = max(0, min(100, int(float(analysis["risk_score"]))))
    except (TypeError, ValueError):
        analysis["risk_score"] = 0
    if analysis["caller_type"] not in OUTPUT_SCHEMA["properties"]["caller_type"]["enum"]:
        analysis["caller_type"] = "unknown"
    for key in ("insult_detected", "private_data_requested"):
        value = analysis[key]
        analysis[key] = value.strip().lower() == "true" if isinstance(value, str) else bool(value)
    for key in ("caller_name", "company", "summary", "caller_language", "response_text"):
        analysis[key] = str(analysis[key] or "").strip()
    return analysis


def extract_response_text(response, default: str = "{}") -> str:
    try:
        for p in response.candidates[0].content.parts:
            if getattr(p, "thought", False):
                continue   # The reasoning of the model is not the answer
            if getattr(p, "text", None) and p.text.strip():
                return p.text.strip()
    except Exception:
        pass
    try:
        if hasattr(response, "text") and response.text:
            return response.text.strip()
    except Exception:
        pass
    return default


@dataclass
class PolicyDecision:
    status: str
    reason: str


class CallPolicyEngine:
    """Evaluates security rules before allowing the AI to execute tools like hangup or save."""
    def __init__(self, owner_name: str, parent=None):
        self.owner_name = owner_name
        self.parent = parent

    def evaluate(self, tool_call: Dict[str, Any], call_json: Dict[str, Any], cut_words: List[str]) -> PolicyDecision:
        name = tool_call.get("name")

        if name == "hangup":
            if self.parent and (getattr(self.parent, "hanging_up", False) or getattr(self.parent, "forced_goodbye_active", False)):
                return PolicyDecision("allow", "Forced closure sequence active")
            if self.parent and getattr(self.parent, "on_hold", False):
                full_history = getattr(self.parent, "accumulated_transcript", "").lower()
                response_text = call_json.get("response_text", "").lower()
                if any(p in full_history[-300:] or p in response_text for p in cut_words):
                    return PolicyDecision("allow", "Legitimate hold interruption with goodbye")
                return PolicyDecision("deny", "Cannot hang up while on hold without prior notice.")
            return PolicyDecision("allow", "Call closure requested")

        if name == "save_message":
            if call_json.get("private_data_requested"):
                return PolicyDecision("deny", "Attempting to retrieve private data")
            return PolicyDecision("allow", "Message saved safely")

        return PolicyDecision("confirm", "Requires user confirmation")


def format_passthrough_tag(passthrough_label: str, secondary_tag: str = "") -> str:
    """Keeps the passthrough badge together with any custom contact or manual tag."""
    clean_secondary = (secondary_tag or "").strip()
    if not clean_secondary or clean_secondary == passthrough_label:
        return passthrough_label
    if clean_secondary.startswith(passthrough_label):
        return clean_secondary
    return f"{passthrough_label} · {clean_secondary}"


class HybridVadTracker:
    """Client side of the hybrid VAD of Gemini Live: the server keeps detecting where the caller starts to speak, and the
    switchboard tells it (audio_stream_end) when the caller stopped, so the model answers without waiting for the server to
    find a silence. A chunk counts as silence when it is below the noise gate or below a fraction of the recent speech level,
    so a noise that stays at the same level (a TV) does not keep the turn open once the voice is over."""

    def __init__(self, silence_ms: int, level_ratio: float, min_speech_ms: int, envelope_half_life_s: float) -> None:
        self.silence_ms = silence_ms
        self.level_ratio = level_ratio
        self.min_speech_ms = min_speech_ms
        self.envelope_half_life_s = max(0.1, envelope_half_life_s)
        self.reset()

    def reset(self) -> None:
        self.last_voiced_ms = getattr(self, "last_voiced_ms", 0.0)
        self.speaking = False
        self.envelope = 0.0
        self.voiced_ms = 0.0
        self.silent_ms = 0.0

    def update(self, rms: float, forwarded: bool, chunk_ms: float, noise_gate: float) -> bool:
        """Feeds one chunk. forwarded is False when the chunk was replaced by silence (gate, echo, protected greeting).
        Returns True when the end of the caller's speech must be signalled now."""
        if not forwarded:
            if self.speaking:
                self.silent_ms += chunk_ms
        else:
            if not self.speaking:
                self.speaking = True
                self.envelope = rms
                self.voiced_ms = 0.0
                self.silent_ms = 0.0
            self.envelope *= 0.5 ** ((chunk_ms / 1000.0) / self.envelope_half_life_s)
            if rms >= max(noise_gate, self.level_ratio * self.envelope):
                self.voiced_ms += chunk_ms
                self.silent_ms = 0.0
                self.envelope = max(self.envelope, rms)
            else:
                self.silent_ms += chunk_ms
        if self.speaking and self.silent_ms >= self.silence_ms:
            ended = self.voiced_ms >= self.min_speech_ms
            self.last_voiced_ms = self.voiced_ms   # For the log: how much speech this turn had
            self.reset()
            return ended
        return False


class PhoneAssistant:
    """Main class that handles a single active Bluetooth phone call via Gemini Live (the model chosen in the Web GUI)."""

    # State flags whose every change is recorded in the debug trace (see _TracedFlag)
    on_hold = _TracedFlag()
    hanging_up = _TracedFlag()
    hangup_triggered = _TracedFlag()
    farewell_pending = _TracedFlag()
    priority_call = _TracedFlag()
    waiting_definitive_cut = _TracedFlag()

    def __init__(self, dbus_path: str, caller_number: str):
        self.dbus_path = dbus_path
        self.caller_number = caller_number
        self.running = False
        self._post_processed = False
        self.dbg = CallDebugLog(caller_number)

        self.boss_name = get_config(BOSS_NAME_KEY, DEFAULTS["settings"][BOSS_NAME_KEY])
        self.owner_type = get_config("owner_type", "private")
        self.business_description = get_config("business_description", "")
        self.expected_calls = get_config("expected_calls", "")
        self.assistant_name = get_config("assistant_name", "Assistant")
        self.assistant_gender = get_config("assistant_gender", "female")
        self.current_lang = get_config("language", DEFAULT_LANGUAGE)
        self.bilingual = get_config(BILINGUAL_MODE_SETTING, "false") == "true"   # The assistant answers in the language of the caller

        self.assistant_data = load_language_data(self.current_lang, "assistant.json")
        self.bilingual_languages = [c.strip() for c in get_config(BILINGUAL_LANGUAGES_SETTING, "").split(",") if c.strip()] if self.bilingual else []
        if self.bilingual:
            self.assistant_data, missed_rules = build_bilingual_assistant_data(self.assistant_data)
            if missed_rules:
                print(f"{_C_WARN}{ICON_WARN}[Multilanguage] {missed_rules} language rule(s) of the prompt were not found in {self.current_lang}/assistant.json (custom text?): she may keep answering in the system language.{_R}")
        self.gui_data = load_language_data(self.current_lang, "gui.json")
        self.spam_data = load_language_data(self.current_lang, "spam.json")
        self.words_data = self.assistant_data.get("words", {})
        self.bilingual_word_languages: List[str] = []
        if self.bilingual:
            self.words_data, self.bilingual_word_languages = merge_multilanguage_words(self.words_data, self.current_lang, self.bilingual_languages)
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Multilanguage] Word lists of: {', '.join([self.current_lang] + self.bilingual_word_languages)}{_R}")
        self.prompts_data = self.assistant_data.get("inline_prompts", {})
        self.labels_data = self.assistant_data.get("labels", {})

        self.digits_number, self.national_number, self.caller_candidates = normalize_phone_candidates(caller_number, self.spam_data)

        mac_match = re.search(r"dev_([0-9A-Z_]+)", dbus_path)
        if mac_match:
            mac_str = mac_match.group(1)
            self.pw_record_target = f"bluez_input.{mac_str}.0"
            self.pw_playback_target = f"bluez_output.{mac_str}.1"
        else:
            self.pw_record_target = DEFAULT_PW_INPUT
            self.pw_playback_target = DEFAULT_PW_OUTPUT

        self.policy_engine = CallPolicyEngine(owner_name=self.boss_name, parent=self)

        self.accumulated_transcript = ""
        self.call_id = None
        self.last_speaker = None
        self.hanging_up = False
        self.forced_goodbye_active = False
        self.hangup_source = ""

        self._asst_chunk_buffer = ""
        self._asst_chunk_last_time = 0.0
        self._in_angle_tag = False
        self._angle_tag_close = ">"            # Character that closes the marker that is open across streamed chunks

        self.hello_question_sent = False
        self.assistant_turns_done = 0                            # Finished assistant turns (the first one is the greeting)
        self.hangup_triggered = False
        self.hangup_triggered_time = 0.0
        self.hangup_reason = "completed"
        self.hangup_message_appended = False

        # Pending farewell: a farewell word was detected in the assistant's current turn. The call is only cut once
        # the audio has finished, the farewell still stands in the full turn text and the caller had a grace time.
        self.farewell_pending = False
        self.farewell_drained_since = 0.0
        self._pending_cancel_check: Optional[Tuple[float, str]] = None
        self._asst_turn_text = ""
        self._asst_turn_last_time = 0.0

        # Hold safeguards (see _hold_acceptance_allowed and _register_hold_exchange)
        self._last_wait_request_time = 0.0
        self._hold_pending_caller_time = 0.0
        self._hold_resume_count = 0
        self._hold_resume_first_time = 0.0
        self._hold_gate_last_note = 0.0

        # Runtime options (environment variable SWITCHBOARD_<NAME> overrides the settings table; see knob())
        self.fuzzy_keywords = knob_bool("fuzzy_keywords", True)                          # Caller-side keyword matching tolerates recognition errors
        self.whisper_signals = knob_bool("whisper_signals", True)                        # Whisper text also feeds hold / farewell / priority detection
        self.flush_on_interrupt = knob_bool("flush_on_interrupt", True)                  # Drop queued model audio when the Live API reports an interruption
        self.send_speech_language_code = knob_bool("send_speech_language_code", True)    # Send speech_language_code from the language file
        self.mic_gate_hangover_chunks = knob_int("mic_gate_hangover_chunks", 12)         # ~16 ms each: keeps the noise gate open after speech
        self.whisper_threads = max(1, knob_int("whisper_threads", min(8, os.cpu_count() or 4)))

        # Agreement between the two "brains" for irreversible / costly decisions
        self.semantic_votes = knob_bool("semantic_votes", True)
        self.whisper_prompt = knob("whisper_prompt", "")
        self._hangup_tool_seen = False          # the model asked to hang up (tool): an intent, not a decision
        self._closing_vote: Optional[bool] = None
        self._pending_hangup_calls: List[Tuple[str, str]] = []   # (id, name) of hangup tool calls the model is still waiting an answer for
        self._live_session: Any = None                           # Live API session of this call, used to answer a cancelled hangup
        self._live_config: Any = None                            # LiveConnectConfig of this call (reused to reconnect)
        self._live_resume_handle = ""                            # Last session resumption handle sent by Gemini Live
        self._live_end_reason = ""                               # Why the last Live connection ended
        self._live_reconnects = 0                                # Reconnections of this call
        self._playback_thread_started = False
        self._greeting_sent = False
        self.live_long_calls = get_config("live_long_calls", "true") == "true"
        self.greeting_phrase = ""                                # Greeting text chosen for this call (number > category > general)
        self.greeting_phrase_source = "global"
        self.passthrough_active = False                          # True while a call is being left to the phone
        self.spam_filter_active = False                          # True when the SPAM filter mode decides this call (a late SPAM verdict still hangs it up)
        self.greeting_points_pending = False                     # Adaptive greeting: its essential points were not confirmed as said yet
        self.greeting_interrupted_time = 0.0                     # When the caller cut the adaptive greeting (0 = not cut)
        self._greeting_turn_text = ""                            # Text spoken by the assistant during the initial greeting turn
        self._greeting_audio_bytes = 0                           # Audio bytes generated during the initial greeting turn
        self._greeting_after_text = ""                           # Text the assistant spoke after the caller cut the greeting (she may say the greeting again by herself)
        self._turn_started = False                               # True once the current model turn produced audio or text
        self._turn_idle_at_start = False                         # Nothing was playing or queued when the current model turn started
        self._turn_raw_chars = 0                                 # Characters of the output transcription of the current model turn, as received
        self._turn_real_chars = 0                                # Characters of it that are real words (not markers such as <no speech> or {pause})
        self._turn_raw_text = ""                                 # End of that raw text, for the debug trace
        self._noise_pending: List[float] = []                    # Caller interruptions that still wait for caller speech
        self._noise_events: List[float] = []                     # Caller interruptions that no caller speech confirmed
        self._noise_speech_times: List[float] = []               # Moments when a caller line with enough words arrived
        self._noise_warning_sent = False                         # The caller was warned about the sound already (once per call)
        try:
            self.noise_warning_enabled = get_config("noise_warning_enabled", DEFAULTS["settings"]["noise_warning_enabled"]) == "true"
            self.noise_events_needed = max(1, int(float(get_config("noise_warning_events", DEFAULTS["settings"]["noise_warning_events"]))))
            self.noise_window_seconds = max(1.0, float(get_config("noise_warning_window_seconds", DEFAULTS["settings"]["noise_warning_window_seconds"])))
            self.noise_confirm_seconds = max(1.0, float(get_config("noise_warning_confirm_seconds", DEFAULTS["settings"]["noise_warning_confirm_seconds"])))
            self.noise_min_words = max(1, int(float(get_config("noise_warning_min_words", DEFAULTS["settings"]["noise_warning_min_words"]))))
        except ValueError:
            self.noise_warning_enabled = False
            self.noise_events_needed = int(DEFAULTS["settings"]["noise_warning_events"])
            self.noise_window_seconds = float(DEFAULTS["settings"]["noise_warning_window_seconds"])
            self.noise_confirm_seconds = float(DEFAULTS["settings"]["noise_warning_confirm_seconds"])
            self.noise_min_words = int(DEFAULTS["settings"]["noise_warning_min_words"])
        self._caller_spoke_since_intent = False   # a caller turn arrived after the goodbye / hangup request
        self._intent_text = ""                    # what the assistant had said when the goodbye / hangup was requested
        self._intent_time = 0.0                   # when the goodbye / hangup was requested
        self._asst_turn_start_time = 0.0
        self._farewell_veto_time = 0.0
        self._farewell_caller_speech_until = 0.0   # Until when a pending farewell waits for the transcription of a caller who was heard speaking
        self._self_interrupt_until = 0.0
        self._last_interrupted_time = 0.0
        self._semantic_last: Dict[str, float] = {}
        self._semantic_count = 0
        self._bg_tasks: set = set()
        self.online: Optional[OnlineTranscriber] = None
        self._alt_lines: List[Dict[str, Any]] = []     # recent Gemini caller lines that alternative texts can be attached to
        self._alt_pending: List[Dict[str, Any]] = []   # alternative texts still waiting for their Gemini line
        self._alt_agree = 0                             # alternative texts identical to Gemini's
        self._alt_total = 0
        self.spam_block_threshold = knob_int("spam_block_threshold", 70)

        # Microphone path
        self._mic_carry = b""
        self._gate_hangover_left = 0
        self._mic_stats = self._new_mic_stats(time.time())
        self._playback_proc = None
        self._pb_in_bytes = 0          # model audio received
        self._pb_written_bytes = 0     # model audio written to the player
        self._pb_write_fail = 0
        self._pb_spawns = 0
        self._pb_last_error = ""
        self._pb_last_stats = 0.0
        self._pb_stderr = None

        # Debounced transcript persistence
        self._db_last_write = 0.0
        self._db_dirty = False

        # Whisper (one worker per call, created lazily inside the event loop)
        self._whisper_queue = None
        self._whisper_worker_task = None
        self._whisper_missing_logged = False

        # Priority rules are parsed once per call instead of once per caller turn
        try:
            _rules = json.loads(get_config("memory_rules", "[]"))
            self._memory_rules = _rules if isinstance(_rules, list) else []
        except Exception:
            self._memory_rules = []
        try:
            self.farewell_grace_seconds = float(get_config("farewell_grace_seconds", "2.0"))
        except ValueError:
            self.farewell_grace_seconds = 2.0
        try:
            self.farewell_cancel_min_words = int(get_config("farewell_cancel_min_words", "3"))
        except ValueError:
            self.farewell_cancel_min_words = 3

        self.mic_node_active = False

        self.on_hold = False
        self.priority_call = False
        self.category_wait_seconds = 25.0

        self.waiting_definitive_cut = False
        self.cut_warning_time = 0.0
        self.call_limit_notice_time = 0.0   # When the assistant announced the maximum call length (0 = not announced)
        self.accumulated_wait_time = 0.0
        self.current_wait_start = 0.0

        self.last_user_spoke_time = time.time()
        self.last_chunk_audio_time = time.time()
        self.last_asst_text_time = time.time()
        self.last_renewal_printed_time = 0.0
        self.recent_asst_phrases: List[Tuple[str, float, str]] = []

        self.audio_out_queue = queue.Queue()
        self.user_turn_audio = []
        self.recording_buffer_wav = bytearray()
        self.caller_recording_buffer = []
        self.currently_playing = False
        self.playback_end_time = 0.0  # Estimated moment when everything written to the speaker path has been played
        self._routing_diag_logged = False
        self._removed_loop_links = set()
        self._monitor_volume_applied = {}
        self._monitor_gain = monitor_volume_gain(monitor_volume_percent())   # Monitor volume applied in software to the caller's samples (the caller's player stays at 100%)
        self._direct_links_removed: set = set()
        self.call_start_time = time.time()

        self.first_mic_time = 0.0
        self.last_mic_data_time = 0.0
        self._total_mic_silence_injected = 0.0

        self.network_spam_score = 0

        self.caller_pacat = None
        self.asst_pacat = None
        self._routing_started_player = False   # True when the last routing pass started a monitoring player

        self.software_echo_suppression = get_config("software_echo_suppression", "false") == "true"
        self.adaptive_greeting = get_config("greeting_mode", "exact") == "adaptive"
        self.protect_initial_greeting = get_config("protect_initial_greeting", "true") == "true"
        self.greeting_in_progress = False
        self.greeting_started_time = 0.0
        self.greeting_audio_received = False

        try:
            self.caller_gain = float(get_config("caller_gain", str(DEFAULT_CALLER_GAIN)))
        except ValueError:
            self.caller_gain = DEFAULT_CALLER_GAIN
        try:
            self.noise_gate_base = int(get_config("noise_gate_base", str(DEFAULT_NOISE_GATE_BASE)))
        except ValueError:
            self.noise_gate_base = DEFAULT_NOISE_GATE_BASE

        self.vad_start_sens = get_config("vad_start_sensitivity", DEFAULT_VAD_START_SENSITIVITY)
        self.vad_end_sens = get_config("vad_end_sensitivity", "HIGH")
        try:
            self.vad_prefix_padding_ms = int(get_config("vad_prefix_padding_ms", str(DEFAULT_VAD_PREFIX_PADDING_MS)))
        except ValueError:
            self.vad_prefix_padding_ms = DEFAULT_VAD_PREFIX_PADDING_MS
        try:
            self.vad_silence_duration_ms = int(get_config("vad_silence_duration_ms", str(DEFAULT_VAD_SILENCE_DURATION_MS)))
        except ValueError:
            self.vad_silence_duration_ms = DEFAULT_VAD_SILENCE_DURATION_MS
        self.hybrid_vad_enabled = get_config("hybrid_vad_enabled", "true" if DEFAULT_HYBRID_VAD_ENABLED else "false") == "true"
        self.hybrid_vad = HybridVadTracker(
            max(knob_int("hybrid_vad_silence_ms", DEFAULT_HYBRID_VAD_SILENCE_MS), knob_int("vad_silence_duration_ms", DEFAULT_VAD_SILENCE_DURATION_MS)),   # Never below the silence of the server: the hybrid VAD must not cut a sentence earlier than the server would
            float(get_config("hybrid_vad_level_ratio", str(DEFAULT_HYBRID_VAD_LEVEL_RATIO)) or DEFAULT_HYBRID_VAD_LEVEL_RATIO),
            knob_int("hybrid_vad_min_speech_ms", DEFAULT_HYBRID_VAD_MIN_SPEECH_MS),
            float(get_config("hybrid_vad_envelope_half_life_s", str(DEFAULT_HYBRID_VAD_ENVELOPE_HALF_LIFE_S)) or DEFAULT_HYBRID_VAD_ENVELOPE_HALF_LIFE_S))
        try:
            self.playback_lead_silence_ms = max(0, int(get_config("playback_lead_silence_ms", str(DEFAULT_PLAYBACK_LEAD_SILENCE_MS))))
        except ValueError:
            self.playback_lead_silence_ms = DEFAULT_PLAYBACK_LEAD_SILENCE_MS
        try:
            self.playback_first_lead_silence_ms = max(0, int(get_config("playback_first_lead_silence_ms", str(DEFAULT_PLAYBACK_FIRST_LEAD_SILENCE_MS))))
        except ValueError:
            self.playback_first_lead_silence_ms = DEFAULT_PLAYBACK_FIRST_LEAD_SILENCE_MS
        self.playback_prewarm = get_config("playback_prewarm", "true" if DEFAULT_PLAYBACK_PREWARM else "false") == "true"

        self.final_transcription_mode = get_config("final_transcription_mode", "disabled")

        w_model = get_config("whisper_model", "medium")
        w_quant = get_config("whisper_quant", "")
        self.whisper_full_model = f"{w_model}{w_quant}"

        self.model_text = get_config("text_model", default_text_model())
        self.analysis_format_error = False                       # True when the text model answered, but not in the expected format
        self.analysis_failed = False                             # True when the text model could not analyze the call (quota, network)

        recordings_dir = os.path.join(BASE_DIR, "recordings")
        os.makedirs(recordings_dir, exist_ok=True)
        ts_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.recording_path = os.path.join(recordings_dir, f"call_{self.national_number or caller_number}_{ts_str}{AUDIO_EXT}")
        self.client_recording_path = os.path.join(recordings_dir, f"call_{self.national_number or caller_number}_{ts_str}_client{AUDIO_EXT}")

        self.client_text = genai.Client(api_key=API_KEY)
        self.live_model_id = selected_live_model()                      # Voice model of this call (chosen in the Web GUI); it does not change while the call lasts
        self.live_model = live_model_info(self.live_model_id)
        self.client_live = make_live_client(self.live_model)
        self.client_transcribe = make_live_client(MODEL_CATALOG.get("online_transcription", {}))   # Online transcription of the caller (its own Live session)

        self.last_call_json = empty_call_analysis()

    @staticmethod
    def _find_memory_category(target_tag: str) -> Optional[Dict[str, Any]]:
        """Returns the first category rule whose name or keywords match the given tag."""
        if not target_tag:
            return None
        try:
            mem_rules = json.loads(get_config("memory_rules", "[]"))
        except Exception:
            return None
        tag_low = target_tag.lower()
        for rule in mem_rules:
            cat_name = rule.get("category", "").lower()
            if cat_name and (cat_name in tag_low or any(kw in tag_low for kw in rule.get("keywords", []))):
                return rule
        return None

    def build_memory_context(self, contact_match: Optional[Dict[str, str]]) -> str:
        """Builds historical call context. Priority system: number rule > category rule > default (this number)."""
        memory_mode = normalize_memory_mode(get_config("memory_mode", "priority"))
        if memory_mode == "disabled":
            return ""

        try:
            max_calls = max(0, int(get_config("memory_max_calls", str(DEFAULT_MEMORY_MAX_CALLS))))
        except ValueError:
            max_calls = DEFAULT_MEMORY_MAX_CALLS
        try:
            max_days = max(1, int(get_config("memory_max_days", "30")))
        except ValueError:
            max_days = 30
        try:
            max_chars = max(300, int(get_config("memory_max_chars", "2500")))
        except ValueError:
            max_chars = 2500

        # Level 1: rule attached to the number (exact contact or wildcard)
        number_rule_custom = False
        if memory_mode in ("priority", "only_numbers") and contact_match:
            number_rule_mode = (contact_match.get("mem_mode") or "").strip()
            if number_rule_mode == "none":
                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Memory] Disabled by the rule of this number.{_R}")
                return ""
            if number_rule_mode == "custom":
                number_rule_custom = True
                try:
                    if contact_match.get("mem_calls"):
                        max_calls = max(1, int(contact_match["mem_calls"]))
                    if contact_match.get("mem_days"):
                        max_days = max(1, int(contact_match["mem_days"]))
                except (TypeError, ValueError):
                    pass

        if memory_mode == "only_global":
            scope = "global"
        elif memory_mode == "only_categories":
            scope = "category"
        elif memory_mode == "priority" and not number_rule_custom:
            scope = "auto"
        else:
            scope = "number"

        in_progress_lbl = self.gui_data.get("ui_in_progress", "IN PROGRESS")
        spam_lbl = self.labels_data.get("spam", "SPAM")

        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        rows = []
        try:
            placeholders = ",".join(["?"] * len(self.caller_candidates)) if self.caller_candidates else "'__none__'"
            valid_filter = "AND COALESCE(transcript, '') != '' AND COALESCE(tag, '') != ? AND COALESCE(tag, '') != 'IN PROGRESS' AND COALESCE(summary, '') NOT LIKE 'Blocked by rule%'"

            # Level 2: category rule (tag of the contact rule or tag of the previous call of this number)
            target_tag = ""
            if scope in ("auto", "category"):
                target_tag = (contact_match or {}).get("tag", "").strip()
                if not target_tag and self.caller_candidates:
                    prev_tag_row = conn.execute(
                        f"SELECT tag FROM calls WHERE id != ? AND number IN ({placeholders}) {valid_filter} ORDER BY id DESC LIMIT 1",
                        [self.call_id or -1] + self.caller_candidates + [in_progress_lbl]
                    ).fetchone()
                    if prev_tag_row and prev_tag_row[0]:
                        target_tag = prev_tag_row[0]

                category_rule = self._find_memory_category(target_tag)
                if category_rule:
                    try:
                        max_days = max(1, int(category_rule.get("days", max_days)))
                        if category_rule.get("calls"):
                            max_calls = max(1, int(category_rule["calls"]))
                        if category_rule.get("chars"):
                            max_chars = max(300, int(category_rule["chars"]))
                    except (TypeError, ValueError):
                        pass
                if scope == "auto":
                    scope = "category" if category_rule else "number"

            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Memory] Mode={memory_mode} Scope={scope} Calls={max_calls} Days={max_days} Chars={max_chars}{_R}")

            if max_calls <= 0:
                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Memory] No memory for this call: calls to remember is 0 and no rule of the number or category sets its own.{_R}")
                self.dbg.log("memory_context", scope=scope, calls_found=0, calls_used=0, chars=0, max_calls=0, max_days=max_days, max_chars=max_chars)
                return ""

            cutoff_str = (datetime.datetime.now() - datetime.timedelta(days=max_days)).strftime("%Y-%m-%d %H:%M:%S")

            # Level 3 (default) and number scope: history of this phone number
            if scope == "number" and self.caller_candidates:
                query = (
                    f"SELECT date, number, client_name, company, tag, summary, transcript FROM calls "
                    f"WHERE id != ? AND number IN ({placeholders}) AND date >= ? {valid_filter} "
                    f"ORDER BY id DESC LIMIT ?"
                )
                params = [self.call_id or -1] + self.caller_candidates + [cutoff_str, in_progress_lbl, max_calls]
                rows = conn.execute(query, params).fetchall()

            elif scope == "category":
                if target_tag:
                    rows = conn.execute(
                        f"SELECT date, number, client_name, company, tag, summary, transcript FROM calls "
                        f"WHERE id != ? AND tag = ? AND date >= ? {valid_filter} ORDER BY id DESC LIMIT ?",
                        (self.call_id or -1, target_tag, cutoff_str, in_progress_lbl, max_calls)
                    ).fetchall()
                elif self.caller_candidates:
                    query = (
                        f"SELECT date, number, client_name, company, tag, summary, transcript FROM calls "
                        f"WHERE id != ? AND number IN ({placeholders}) AND date >= ? {valid_filter} "
                        f"ORDER BY id DESC LIMIT ?"
                    )
                    rows = conn.execute(query, [self.call_id or -1] + self.caller_candidates + [cutoff_str, in_progress_lbl, max_calls]).fetchall()

            elif scope == "global":
                rows = conn.execute(
                    f"SELECT date, number, client_name, company, tag, summary, transcript FROM calls "
                    f"WHERE id != ? AND date >= ? AND spam_score < 65 AND tag != ? AND tag NOT LIKE '%SPAM%' {valid_filter} "
                    f"ORDER BY id DESC LIMIT ?",
                    (self.call_id or -1, cutoff_str, spam_lbl, in_progress_lbl, max_calls)
                ).fetchall()
        except Exception as e:
            print(f"{_C_WARN}[Memory] Query warning: {e}{_R}")
        finally:
            conn.close()

        # The full conversation is only sent for the history of the caller's own number: category and general memory hold calls of other people
        full_detail = scope == "number" and get_config("memory_detail", DEFAULT_MEMORY_DETAIL) == MEMORY_DETAIL_FULL
        try:
            call_chars = max(300, int(get_config("memory_call_chars", str(DEFAULT_MEMORY_CALL_CHARS))))
        except ValueError:
            call_chars = DEFAULT_MEMORY_CALL_CHARS
        call_chars = min(call_chars, max_chars)

        if not rows:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_INFO}[Memory] No previous calls found (scope={scope}, last {max_days} days, up to {max_calls} calls): nothing was added to the instructions.{_R}")
            self.dbg.log("memory_context", scope=scope, calls_found=0, calls_used=0, chars=0, max_calls=max_calls, max_days=max_days, max_chars=max_chars)
            return ""

        entries = []
        total_chars = 0
        for idx, r in enumerate(rows):
            c_date, c_num, c_name, c_comp, c_tag, c_sum, c_trans = r
            if not c_trans or in_progress_lbl in c_trans or "IN PROGRESS" in c_trans:
                continue

            cleaned_dialogue = clean_transcript_for_memory(c_trans)
            if full_detail and cleaned_dialogue:
                if len(cleaned_dialogue) <= call_chars:
                    content_body = cleaned_dialogue
                else:
                    cut_dialogue = cleaned_dialogue[:call_chars].rstrip() + "..."
                    content_body = f"{c_sum.strip()}\n{cut_dialogue}" if c_sum and c_sum.strip() else cut_dialogue
            elif idx == 0 and len(cleaned_dialogue) <= 350 and cleaned_dialogue:
                content_body = cleaned_dialogue
            elif c_sum and c_sum.strip():
                content_body = c_sum.strip()
            else:
                content_body = cleaned_dialogue[:450] + ("..." if len(cleaned_dialogue) > 450 else "")

            if not content_body:
                continue

            who_parts = [p for p in [c_name, c_comp, c_num] if p]
            who_str = " / ".join(who_parts) if who_parts else c_num
            entry_text = f"- [{c_date}] ({who_str} | {c_tag}): {content_body}"

            if total_chars + len(entry_text) > max_chars:
                break
            entries.append(entry_text)
            total_chars += len(entry_text)

        if not entries:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_INFO}[Memory] {len(rows)} previous call(s) found but none could be used (no readable text or too long for the character limit): nothing was added to the instructions.{_R}")
            self.dbg.log("memory_context", scope=scope, calls_found=len(rows), calls_used=0, chars=0, max_calls=max_calls, max_days=max_days, max_chars=max_chars)
            return ""

        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Memory] {len(entries)} of {len(rows)} previous call(s) added to the instructions ({total_chars} of {max_chars} characters{', full conversations' if full_detail else ''}).{_R}")
        self.dbg.log("memory_context", scope=scope, calls_found=len(rows), calls_used=len(entries), chars=total_chars, max_calls=max_calls, max_days=max_days, max_chars=max_chars, full_detail=full_detail, call_chars=call_chars)

        joined_entries = "\n".join(entries)
        template_key = "history_injection_number" if scope == "number" else "history_injection"
        template = self.assistant_data.get(template_key) or self.assistant_data.get(
            "history_injection",
            "\n[PAST HISTORY — READ ONLY IF CALLER EXPLICITLY REFERS TO IT]:\n{last_transcript}"
        )
        try:
            return template.format(date_str=rows[0][0], last_transcript=joined_entries)
        except Exception:
            return f"\n[PAST CALL MEMORY]:\n{joined_entries}\n"

    async def check_network_spam(self, is_whitelisted: bool = False) -> bool:
        """Asynchronously queries external spam databases with SQLite caching and curl_cffi/curl support."""
        if is_whitelisted:
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[SpamCheck] Caller is whitelisted. Skipping SPAM verification.{_R}")
            return False

        if not self.digits_number:
            return False

        cache_key = self.national_number or self.digits_number
        try:
            cache_days = int(get_config("spam_cache_days", "7"))
        except ValueError:
            cache_days = 7

        if cache_days > 0:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            cached = conn.execute(
                "SELECT is_spam, risk_score, reason, updated_at FROM spam_cache WHERE number=?",
                (cache_key,)
            ).fetchone()
            conn.close()
            if cached:
                is_sp, r_score, reason, upd_at = cached
                try:
                    dt_upd = datetime.datetime.strptime(upd_at, "%Y-%m-%d %H:%M:%S")
                    if (datetime.datetime.now() - dt_upd).days < cache_days:
                        self.network_spam_score = int(r_score or 0)
                        verdict = self.spam_verdict(bool(is_sp), int(r_score) if r_score else None, self.spam_block_threshold)
                        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[SpamCheck] Cache hit for {cache_key}: SPAM={verdict} (Score: {self.network_spam_score}, cut-off: {self.spam_block_threshold}) — {reason}{_R}")
                        return verdict
                except Exception:
                    pass

        if model_is_blocked(self.model_text):
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamCheck] The text model reached its quota: {self.caller_number} is not checked.{_R}")
            return False
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[SpamCheck] AI evaluating {self.caller_number} (Normalized: {self.national_number}) across databases...{_R}")

        providers_json = get_config("spam_providers", "")
        providers = []
        if providers_json:
            try:
                providers = json.loads(providers_json)
            except Exception:
                providers = []
        if not providers:
            providers = self.spam_data.get("providers", [])

        schema = {
            "type": "object",
            "properties": {"is_spam": {"type": "boolean"}, "risk_score": {"type": "integer"}, "reason": {"type": "string"}},
            "required": ["is_spam", "risk_score"]
        }

        highest_score = 0
        best_reason = "No negative reports found"
        analyzed_any = False   # True once the text model has really analyzed one provider page: only then the result is remembered

        async with aiohttp.ClientSession() as http_session:
            for url_template in providers:
                url = format_spam_url(url_template, self.caller_number, self.spam_data)
                try:
                    status_code, html = await fetch_spam_page_async(url, http_session, self.current_lang)
                    if status_code != 200:
                        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamCheck] HTTP {status_code} from {url}{_R}")
                        continue

                    clean_text = clean_html_for_spam(html)[:15000]
                    if len(clean_text) < 50:
                        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamCheck] Empty/JS-blocked response ({len(clean_text)} chars) from {url}{_R}")
                        continue

                    is_gemma = model_family(self.model_text) == "gemma"
                    if is_gemma:
                        prompt = (
                            f"Analyze user comments from a spam-lookup website for number {self.national_number} and output a JSON object.\n\n"
                            f"SCHEMA:\n{{\"is_spam\": boolean, \"risk_score\": integer, \"reason\": string}}\n\n"
                            f"TEXT:\n{clean_text}\n\nJSON:\n"
                        )
                        config = build_text_config(self.model_text)
                    else:
                        prompt = (
                            f"Analyze this raw text extracted from a phone number lookup website for the number {self.national_number}.\n\n"
                            f"EVALUATION RULES:\n"
                            f"1. IGNORE BOILERPLATE: Do not flag based on website navigation text, ads, or generic UI.\n"
                            f"2. NO USER REPORTS = CLEAN: If there are zero complaints or reports about this number, output is_spam=false and risk_score=0.\n"
                            f"3. CONTRADICTORY REPORTS: Require an overwhelming majority (>75%) of negative reports to flag as spam.\n"
                            f"4. LOW VOLUME: If there are only 1 to 3 reports, evaluate their individual severity carefully.\n"
                            f"5. THRESHOLD: Only set is_spam=true if the genuine user-generated risk is clearly high.\n\n"
                            f"RAW TEXT TO ANALYZE:\n{clean_text}\n\n"
                            f"Based strictly on actual user reports for THIS number, return the JSON."
                        )
                        config = build_text_config(self.model_text, schema, permissive_safety=True)

                    response = await asyncio.to_thread(generate_text_sync, self.client_text, self.model_text, prompt, config)

                    text_part = extract_response_text(response, default="{}")
                    cleaned_text = clean_json_text(text_part)
                    try:
                        data = json.loads(cleaned_text)
                        analyzed_any = True
                    except (json.JSONDecodeError, TypeError):
                        data = {"is_spam": False, "risk_score": 0}

                    raw_score = data.get("risk_score")
                    score = int(raw_score or 0)
                    reason = str(data.get("reason", ""))
                    if score > highest_score:
                        highest_score = score
                        best_reason = reason

                    flagged = self.spam_verdict(bool(data.get("is_spam")), score if raw_score is not None else None, self.spam_block_threshold)
                    if bool(data.get("is_spam")) != flagged and raw_score is not None:
                        self.log_decision("spam", gemini=f"AI says is_spam={bool(data.get('is_spam'))}", text=f"score {score} vs cut-off {self.spam_block_threshold}",
                                          result="blocked" if flagged else "not blocked", detail=reason[:120])
                    if flagged:
                        self.network_spam_score = score
                        print(f"{_C_WARN}[{get_timestamp()}] [SpamCheck] LLM Flagged as SPAM (Score: {score}): {reason}{_R}")
                        self._save_spam_cache(cache_key, True, score, reason)
                        return True
                    else:
                        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[SpamCheck] Clean on {url} (Score: {score}){_R}")
                except ModelUnavailableError:
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamCheck] The text model reached its quota: the number could not be analyzed.{_R}")
                    break
                except Exception as e:
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamCheck] Provider error ({url}): {describe_model_error(e)}{_R}")
                    if parse_quota_error(e) is not None:
                        break   # The next provider would hit the same limit

        self.network_spam_score = highest_score
        if analyzed_any:
            self._save_spam_cache(cache_key, False, highest_score, best_reason)
        else:
            # Nothing was analyzed (quota, network, blocked page): "clean" must not be remembered for days
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamCheck] No page could be analyzed: the number is not remembered as clean.{_R}")
        return False

    @staticmethod
    def spam_verdict(ai_says_spam: bool, score: Optional[int], threshold: int) -> bool:
        """Whether a call counts as SPAM for hanging up: the AI's risk score against the configured cut-off.
        Only when the AI gave no score does its plain yes/no decide."""
        if score is None:
            return bool(ai_says_spam)
        return score >= threshold

    def _save_spam_cache(self, number_key: str, is_spam: bool, risk_score: int, reason: str) -> None:
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute(
                "INSERT OR REPLACE INTO spam_cache (number, is_spam, risk_score, reason, updated_at) VALUES (?, ?, ?, ?, ?)",
                (number_key, 1 if is_spam else 0, risk_score, reason, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )
            conn.commit()
            conn.close()
        except Exception:
            pass

    async def enforce_bluetooth_call_profile(self) -> None:
        mac_match = re.search(r"dev_([0-9A-Z_]+)", self.dbus_path)
        if not mac_match:
            return
        mac_str = mac_match.group(1).upper()

        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_CONN}[Bluetooth] Scanning for Bluetooth audio card...{_R}")

        card_name = f"bluez_card.{mac_str}"
        try:
            proc = await asyncio.create_subprocess_exec(
                "pactl", "list", "cards", "short",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            stdout, _ = await proc.communicate()
            for line in stdout.decode("utf-8", errors="ignore").splitlines():
                if "bluez_card" in line and mac_str in line:
                    card_name = line.split()[1]
                    break
        except Exception:
            pass

        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_CONN}[Bluetooth] Forcing HFP profile on {card_name}...{_R}")

        for profile in await self._call_profile_candidates():
            try:
                proc = await asyncio.create_subprocess_exec(
                    "pactl", "set-card-profile", card_name, profile,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
                )
                await proc.wait()
                if proc.returncode == 0:
                    print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Bluetooth] Audio profile successfully changed to: {profile}{_R}")
                    return
            except Exception:
                pass

        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Bluetooth] Warning: Could not force profile. Relying on auto-switching.{_R}")

    async def _has_active_call_profile(self) -> bool:
        """True when the Bluetooth audio card of the phone is already on an HFP/HSP call profile."""
        _, active_profile, _ = await self._read_card_profiles()
        return bool(active_profile and active_profile != PASSTHROUGH_RELEASE_PROFILE and re.search(BT_CALL_PROFILE_PATTERN, active_profile))

    async def wait_for_pw_node(self, node_name: str, timeout: float = 12.0, poll_interval: float = 0.15) -> Tuple[bool, str]:
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_CONN}[PipeWire] Waiting for node: {node_name}...{_R}")
        base_name = re.sub(r"\.\d+$", "", node_name)
        deadline = time.time() + timeout

        while time.time() < deadline and self.running:
            proc_out = await asyncio.create_subprocess_exec("pw-link", "-o", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            stdout_out, _ = await proc_out.communicate()
            proc_in = await asyncio.create_subprocess_exec("pw-link", "-i", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            stdout_in, _ = await proc_in.communicate()
            combined = stdout_out.decode("utf-8", errors="ignore") + "\n" + stdout_in.decode("utf-8", errors="ignore")
            for line in combined.splitlines():
                node_part = line.strip().split(":")[0]
                if base_name in node_part:
                    return True, node_part
            await asyncio.sleep(poll_interval)
        return False, node_name

    async def _routing_pass(self) -> bool:
        """One pass of the monitor routing: starts or stops the monitoring players, applies their volume and removes the PipeWire links
        that must not exist. Returns True when it removed a link."""
        self._routing_started_player = False
        mode = get_config("monitor_mode", "none")
        allow_pc_mic = get_config("allow_pc_mic", "false") == "true"

        if mode in ["both", "assistant"]:
            if self.asst_pacat is None or self.asst_pacat.poll() is not None:
                self.asst_pacat = self._start_assistant_monitor_player()
                self._routing_started_player = True
        else:
            if self.asst_pacat and self.asst_pacat.poll() is None:
                self.asst_pacat.terminate()
                self.asst_pacat = None

        if mode in ["both", "caller"]:
            if self.caller_pacat is None or self.caller_pacat.poll() is not None:
                sink = get_default_sink()
                cmd = ["pacat", "--format=s16le", "--rate=16000", "--channels=1", "--raw", "--volume=65536"]
                cmd.append(f"--device={sink}" if sink else "--device=auto_null")
                self.caller_pacat = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
                self._routing_started_player = True
        else:
            if self.caller_pacat and self.caller_pacat.poll() is None:
                self.caller_pacat.terminate()
                self.caller_pacat = None

        volume_pct = monitor_volume_percent()
        self._monitor_gain = monitor_volume_gain(volume_pct)
        for player in (self.asst_pacat,):
            if player and player.poll() is None and self._monitor_volume_applied.get(player.pid) != volume_pct:
                if await self._apply_player_volume(player.pid, volume_pct):
                    self._monitor_volume_applied[player.pid] = volume_pct

        removed_link = False
        phone_output_base = re.sub(r"\.\d+$", "", self.pw_playback_target)
        try:
            proc = await asyncio.create_subprocess_exec("pw-link", "-l", "--id", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _ = await proc.communicate()
            text = out.decode("utf-8", errors="ignore")
            if not self._routing_diag_logged:
                bluez_lines = [ln.rstrip() for ln in text.splitlines() if "bluez" in ln]
                if bluez_lines:
                    self._routing_diag_logged = True
                    print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Routing] Bluetooth links at call start:{_R}")
                    for ln in bluez_lines:
                        print(f"{_C_MUTED}    {ln}{_R}")
            src_name = ""
            for line in text.splitlines():
                m_src = re.match(r"^\s{1,4}\d+\s+([\w.\-]+):[\w_]+\s*$", line)
                if m_src:
                    src_name = m_src.group(1)
                    continue
                m_dst = re.match(r"^\s+(\d+)\s+\|->\s+\d+\s+([\w.\-]+):[\w_]+\s*$", line)
                if m_dst and src_name:
                    link_id, dst_name = m_dst.group(1), m_dst.group(2)
                    if not allow_pc_mic and "bluez_output" in dst_name and ("alsa_input" in src_name or "pci" in src_name or "usb" in src_name):
                        await asyncio.create_subprocess_exec("pw-link", "-d", link_id, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                    if dst_name.startswith(phone_output_base) and (src_name.startswith("auto_null") or "bluez_input" in src_name):
                        # The caller's audio must never return to the phone's output node, either directly or through the
                        # monitor of the null sink (bluez_input -> auto_null -> auto_null:monitor -> phone output).
                        # Other Bluetooth outputs (for example monitoring speakers) are left untouched.
                        removed_link = True
                        await asyncio.create_subprocess_exec("pw-link", "-d", link_id, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                        if link_id not in self._removed_loop_links:
                            self._removed_loop_links.add(link_id)
                            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Routing] Removed echo loop link {src_name} -> {dst_name}{_R}")
                        continue
                    caller_player_alive = bool(self.caller_pacat and self.caller_pacat.poll() is None)
                    if "bluez_input" in src_name and (mode not in ["both", "caller"] or caller_player_alive):
                        sink = get_default_sink()
                        # Never touch links to the persistent auto_null sink (clock source on SBCs with disabled onboard audio).
                        # A direct link from the phone to the speakers ignores the monitor volume and doubles the caller's voice (echo):
                        # when the caller is monitored, the monitoring player is the only path to the speakers.
                        if "auto_null" not in dst_name and (("alsa_output" in dst_name) or (sink and sink in dst_name)):
                            await asyncio.create_subprocess_exec("pw-link", "-d", link_id, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                            if mode in ["both", "caller"] and (src_name, dst_name) not in self._direct_links_removed:
                                self._direct_links_removed.add((src_name, dst_name))
                                self.dbg.log("direct_caller_link_removed", source=src_name, destination=dst_name)
                                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Routing] Removed direct link {src_name} -> {dst_name} (it bypassed the monitor volume).{_R}")
        except Exception:
            pass
        return removed_link

    async def _settle_routing(self) -> None:
        """Runs the routing passes before the greeting until a pass changes nothing (no player started and no link removed).
        A change in the audio graph in the middle of the greeting (a monitoring player starting, a link removed) made a word of it fall out."""
        started = time.time()
        passes = 0
        while self.running and time.time() - started < ROUTING_SETTLE_MAX_SECONDS:
            passes += 1
            try:
                removed_link = await self._routing_pass()
            except Exception:
                break
            if not (removed_link or self._routing_started_player):
                break
            await asyncio.sleep(ROUTING_SETTLE_PAUSE_SECONDS)
        self.dbg.log("routing_settled", passes=passes, waited_s=round(time.time() - started, 3))

    async def monitor_routing_manager(self) -> None:
        while self.running:
            removed_link = await self._routing_pass()
            # Re-check quickly after removing a link in case the session manager recreates it; relaxed polling otherwise.
            await asyncio.sleep(0.5 if removed_link else 2.0)

        for pacat in [self.caller_pacat, self.asst_pacat]:
            if pacat:
                try:
                    if pacat.stdin:
                        pacat.stdin.close()
                    pacat.kill()
                    pacat.wait()
                except Exception:
                    pass

    @staticmethod
    def _start_assistant_monitor_player() -> subprocess.Popen:
        """Starts the player that sends the assistant's voice to the monitoring speakers."""
        return subprocess.Popen(
            ["pacat", "--format=s16le", "--rate=24000", "--channels=1", "--raw", f"--volume={monitor_volume_percent() * 65536 // 100}"],
            stdin=subprocess.PIPE, stderr=subprocess.DEVNULL
        )

    def _flush_assistant_monitor(self) -> None:
        """Drops the assistant speech that was already sent to the monitoring speakers. The model streams faster than
        real time, so most of a discarded answer is already buffered there when the caller interrupts. The phone
        side is emptied in the same way (queue dropped and player killed), and the monitor must match it."""
        player = self.asst_pacat
        if player is None:
            return
        writer = getattr(player, "monitor_writer", None)
        if writer is not None:
            writer.clear()
        if player.poll() is not None:
            return
        try:
            player.kill()
            player.wait(timeout=1.0)
        except Exception:
            pass
        # A new player is started at once so the beginning of the next answer is not lost while the routing manager notices
        if get_config("monitor_mode", "none") in ("both", "assistant"):
            try:
                self.asst_pacat = self._start_assistant_monitor_player()
            except Exception:
                self.asst_pacat = None

    @staticmethod
    async def _apply_player_volume(process_id: int, volume_pct: int) -> bool:
        """Sets the volume of the monitoring stream that belongs to a pacat process (other audio is untouched)."""
        try:
            proc = await asyncio.create_subprocess_exec("pactl", "list", "sink-inputs", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _ = await proc.communicate()
            stream_ids = find_sink_input_ids(out.decode("utf-8", errors="ignore"), process_id)
            for stream_id in stream_ids:
                setter = await asyncio.create_subprocess_exec("pactl", "set-sink-input-volume", stream_id, f"{volume_pct}%", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await setter.wait()
            return bool(stream_ids)
        except Exception:
            return False

    @staticmethod
    def _monitor_write(player, data: bytes) -> None:
        """Queues audio for a monitoring player without ever blocking the call loop."""
        if not player or player.poll() is not None:
            return
        writer = getattr(player, "monitor_writer", None)
        if writer is None:
            writer = MonitorWriter(player)
            player.monitor_writer = writer
        writer.write(data)

    def log_decision(self, kind: str, gemini: str = "", text: str = "", result: str = "", detail: str = "") -> None:
        """Decision log: what each signal said and what was decided. It goes to the console, the debug trace and the
        decision_log table, so the disagreements between Gemini and the text rules can be counted afterwards."""
        ts = get_timestamp()
        self.dbg.log("decision", kind=kind, gemini=gemini, text=text, result=result, detail=detail,
                     state=self._state_snapshot() if self.dbg.enabled else None)
        print(f"\n{_C_WARN}[{ts}] [DECISION] {kind}: Gemini={gemini or '-'} | text={text or '-'} -> {result}{(' (' + detail + ')') if detail else ''}{_R}", flush=True)
        conn = None
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute("INSERT INTO decision_log (call_id, ts, kind, gemini_signal, text_signal, result, detail) VALUES (?,?,?,?,?,?,?)",
                         (getattr(self, "call_id", None), ts, kind, gemini, text, result, detail))
            conn.commit()
        except Exception as e:
            self.dbg.log("db_error", where="decision_log", error=repr(e))
        finally:
            if conn:
                conn.close()

    def _show_filtered_turn(self, raw_text: str, reason: str) -> None:
        """What was heard but not used (noise, TV, echo, words removed by the cleaning) is always shown on the console
        and, when 'show_filtered_in_transcript' is on (default), written to the transcript with a distinct marker."""
        ts = get_timestamp()
        print(f"\n{_C_MUTED}[{ts}] 🔇 FILTERED ({reason}): {raw_text}{_R}", flush=True)
        if knob_bool("show_filtered_in_transcript", True):
            self.accumulated_transcript += f"\n\n🔇 [{ts}]: [FILTERED: {reason}]: {raw_text}"
            self.last_speaker = None
            self.update_transcription_db()

    @staticmethod
    def _new_mic_stats(now: float) -> Dict[str, Any]:
        return {"t": now, "n": 0, "gated": 0, "echo": 0, "greeting": 0, "hangover": 0, "odd": 0, "rms_sum": 0.0, "rms_max": 0.0}

    def _state_snapshot(self) -> Dict[str, Any]:
        """Compact picture of the call state, attached to the decisions written in the debug trace."""
        try:
            return {
                "hold": self.on_hold, "hanging_up": self.hanging_up, "farewell_pending": self.farewell_pending,
                "priority": self.priority_call, "hangup_source": getattr(self, "hangup_source", ""),
                "wait_limit": getattr(self, "category_wait_seconds", None),
                "since_user_s": round(time.time() - self.last_user_spoke_time, 1),
                "playing": self.currently_playing, "audio_q": self.audio_out_queue.qsize(),
            }
        except Exception:
            return {}

    def _check_priority_keywords(self, text: str, source: str = "gemini") -> None:
        """Extended attention mode when a caller sentence contains a keyword of a memory rule."""
        low = text.lower()
        for rule in self._memory_rules:
            if not isinstance(rule, dict):
                continue
            keywords = [str(k).lower() for k in rule.get("keywords", []) if str(k).strip()]
            if any(kw in low for kw in keywords):
                if not self.priority_call:
                    self.category_wait_seconds = float(rule.get("wait_seconds", 120))
                    self.dbg.log("priority", source=source, category=rule.get("category"), text=text)
                    self.log_system_message(f"Priority keyword detected. Activating extended attention mode ({int(self.category_wait_seconds)}s).", "⚠")
                    self.priority_call = True
                break

    def log_system_message(self, message_text: str, emoji_prefix: str = "⚠") -> None:
        ts = get_timestamp()
        clean_msg = (
            message_text.replace("⏳", "").replace("⚠", "").replace("❌", "")
            .replace("⏸", "").replace("▶️", "").replace("[SYSTEM]", "").replace(":", "").strip()
        )
        prefix = "> " if getattr(self, "on_hold", False) else ""
        console_tag = f"{prefix}{emoji_prefix} [SYSTEM]" if USE_EMOJI else f"{prefix}[SYSTEM]"

        print(f"\n{_C_WARN}[{ts}] {console_tag}: {clean_msg}{_R}")
        self.accumulated_transcript += f"\n\n{emoji_prefix} [{ts}]: [SYSTEM]: {clean_msg}"
        # The next assistant chunk must open its own line instead of being glued to this system line
        self.last_speaker = None
        self.dbg.log("sys", text=clean_msg)
        self.update_transcription_db()

    def create_call_record_db(self, initial_tag: Optional[str] = None, initial_transcript: Optional[str] = None, audio_path_val: Optional[str] = None,
                              base_tag: Optional[str] = None, base_client_name: Optional[str] = None) -> None:
        """Creates the call row. base_tag / base_client_name are the label and name the call keeps when no contact rule
        overrides them; they stay NULL while the call is in progress and are filled when it ends."""
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        c = conn.cursor()
        initial = initial_transcript if initial_transcript is not None else f"⚠ [{get_timestamp()}]: [SYSTEM]: Call Connected."
        self.accumulated_transcript = initial
        tag_to_use = initial_tag if initial_tag is not None else self.gui_data.get("ui_in_progress", "IN PROGRESS")
        rec_path = self.recording_path if audio_path_val is None else audio_path_val

        c.execute(
            "INSERT INTO calls (number, date, duration, spam_score, transcript, audio_path, client_audio_path, tag, summary, base_tag, base_client_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)",
            (self.caller_number, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 0, 0, initial, rec_path, "", tag_to_use, base_tag, base_client_name)
        )
        self.call_id = c.lastrowid
        conn.commit()
        conn.close()

    def update_transcription_db(self, force: bool = False) -> None:
        """Persists the live transcript. Writes are merged (at most one per DB_WRITE_MIN_INTERVAL): the transcript
        used to be written to SQLite once per streamed chunk. The receive loop flushes the pending write."""
        if not self.call_id:
            return
        if not force and time.monotonic() - self._db_last_write < DB_WRITE_MIN_INTERVAL:
            self._db_dirty = True
            return
        self._write_transcript_now(durable=force)

    def _write_transcript_now(self, durable: bool = False) -> None:
        conn = None
        try:
            conn = open_db(durable=durable)
            conn.execute("UPDATE calls SET transcript=? WHERE id=?", (self.accumulated_transcript, self.call_id))
            conn.commit()
            self._db_last_write = time.monotonic()
            self._db_dirty = False
        except Exception as e:
            self.dbg.log("db_error", error=repr(e))
        finally:
            if conn:
                conn.close()

    def flush_transcription_db(self, force: bool = False) -> None:
        """Writes the pending live transcript. Without force it still respects DB_WRITE_MIN_INTERVAL (the receive loop calls
        this twice a second); with force (end of the call) it writes at once and syncs to disk."""
        if not (self._db_dirty and self.call_id):
            return
        if force or time.monotonic() - self._db_last_write >= DB_WRITE_MIN_INTERVAL:
            self._write_transcript_now(durable=force)

    def save_to_db(self, name: str, message: str) -> None:
        if self.call_id:
            now_dt = datetime.datetime.now()
            exact_date = now_dt.strftime("%Y-%m-%d")
            exact_time = now_dt.strftime("%H:%M:%S")

            msg_fmt = self.assistant_data.get("ui_saved_message", "Message from {name}: {message}")
            final_msg = msg_fmt.format(name=name, message=message)

            visual_message = f"\n\n📝 [{exact_time}]: [SYSTEM]: *** {final_msg} ***"
            self.accumulated_transcript += visual_message
            self.update_transcription_db(force=True)

            try:
                conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                conn.execute(
                    "INSERT INTO messages (call_id, number, date, time, caller_name, message_text, is_read) VALUES (?, ?, ?, ?, ?, ?, 0)",
                    (self.call_id, self.caller_number, exact_date, exact_time, str(name or "").strip(), str(message or "").strip())
                )
                conn.commit()
                conn.close()
            except Exception as e:
                print(f"{_C_WARN}[DB] Warning saving to messages table: {e}{_R}")

            print(f"\n{_C_AUDIO}[{exact_time}] {ICON_OK}[DB] {final_msg}{_R}")

    def answer_call(self) -> None:
        try:
            iface = dbus.Interface(blocking_proxy(blocking_system_bus(), "org.ofono", self.dbus_path), "org.ofono.VoiceCall")
            iface.Answer()
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[D-Bus] Call answered: {self.caller_number}{_R}")
        except Exception as e:
            reset_blocking_bus()
            print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[D-Bus] Answer failed: {e}{_R}")

    def hangup_call(self) -> None:
        try:
            iface = dbus.Interface(blocking_proxy(blocking_system_bus(), "org.ofono", self.dbus_path), "org.ofono.VoiceCall")
            iface.Hangup()
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[D-Bus] Call terminated.{_R}")
        except dbus.exceptions.DBusException as dbus_error:
            if dbus_error.get_dbus_name() not in DBUS_OBJECT_GONE_ERRORS:
                reset_blocking_bus()
        except Exception:
            reset_blocking_bus()

    def _notify_mic_loss(self, reason: str) -> None:
        """The caller's audio stream stopped. This is not necessarily the user taking the call on the handset: the Bluetooth
        audio link may also have dropped. Say so, and record what PipeWire and the call know at this moment."""
        self.log_system_message("Caller audio stream lost (the call was routed to the handset or the Bluetooth audio link dropped). AI paused...", "⏸")
        self.dbg.log("mic_lost", reason=reason, mic_node_active=self.mic_node_active, target=self.pw_record_target, state=self._state_snapshot() if self.dbg.enabled else None)
        self._spawn(self._probe_bluetooth_audio())

    async def send_mic_audio(self, session) -> None:
        print(f"{_C_AUDIO}[{get_timestamp()}] {ICON_AUDIO}[Mic] Active on node: {self.pw_record_target} (Gain: {self.caller_gain}x, Base Gate: {self.noise_gate_base}){_R}")
        cmd = ["pw-record", f"--target={self.pw_record_target}", "-P", '{"node.dont-reconnect": true}', "--format=s16", "--rate=16000", "--channels=1", "-"]
        env = os.environ.copy()
        env["PW_DEBUG"] = "0"

        takeover_notified = False
        base_target = re.sub(r"\.\d+$", "", self.pw_record_target)

        while self.running:
            if self.hanging_up:
                await asyncio.sleep(0.1)
                continue

            check_proc = await asyncio.create_subprocess_exec("pw-link", "-o", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _ = await check_proc.communicate()
            if base_target not in out.decode("utf-8", errors="ignore"):
                if not takeover_notified:
                    self._notify_mic_loss("node_missing")
                    takeover_notified = True
                await asyncio.sleep(1.0)
                continue

            try:
                proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env)
            except Exception:
                if not takeover_notified:
                    self._notify_mic_loss("spawn_failed")
                    takeover_notified = True
                await asyncio.sleep(1.0)
                continue

            background_energy = 25.0
            consecutive_empty = 0
            valid_chunks = 0
            self._mic_carry = b""
            self._gate_hangover_left = 0

            try:
                while self.running:
                    if self.hanging_up:
                        await asyncio.sleep(0.1)
                        continue

                    try:
                        data = await asyncio.wait_for(proc.stdout.read(512), timeout=2.0)
                    except asyncio.TimeoutError:
                        break

                    if not data:
                        consecutive_empty += 1
                        if consecutive_empty > 2:
                            break
                        continue

                    consecutive_empty = 0
                    if self._mic_carry:
                        data = self._mic_carry + data
                        self._mic_carry = b""
                    if len(data) & 1:
                        # The read ended in the middle of a 16-bit sample: keep the odd byte for the next read. Without
                        # this every following sample is misaligned and the audio turns into noise.
                        self._mic_carry = data[-1:]
                        data = data[:-1]
                        self._mic_stats["odd"] += 1
                        if not data:
                            continue
                    valid_chunks += 1
                    self.mic_node_active = True
                    now = time.time()

                    if takeover_notified and valid_chunks > 15:
                        self.log_system_message("Audio restored to Bluetooth. AI resumed...", "▶️")
                        takeover_notified = False
                        self.last_user_spoke_time = now
                        if self.current_wait_start > 0:
                            self.current_wait_start = now

                        return_prompt = self.prompts_data.get(
                            "hold_return_prompt",
                            "[SYSTEM: Bluetooth audio has been restored to the switchboard. Remain silent and attentive until the caller speaks to you.]"
                        )
                        self._note_self_interrupt()
                        if self._live_session is not None:
                            await self._live_session.send_realtime_input(text=return_prompt)

                    raw_rms = calculate_rms(data)
                    if raw_rms < 250:
                        background_energy = 0.98 * background_energy + 0.02 * raw_rms

                    adaptive_gate = max(self.noise_gate_base, min(65, int(self.noise_gate_base + (background_energy * 0.35))))
                    noise_gate = min(80, adaptive_gate + 15) if self.on_hold else adaptive_gate

                    amplified_data = apply_gain(data, self.caller_gain)

                    if not self.caller_recording_buffer:
                        self.first_mic_time = now
                        self.last_mic_data_time = now
                    else:
                        time_gap = now - self.last_mic_data_time
                        if time_gap > 0.5:
                            silence_bytes = int(time_gap * 16000) * 2
                            if silence_bytes > 0:
                                self.caller_recording_buffer.append(b"\x00" * silence_bytes)
                                self._total_mic_silence_injected += time_gap

                    self.last_mic_data_time = now
                    self.caller_recording_buffer.append(amplified_data)

                    self._monitor_write(self.caller_pacat, apply_gain(amplified_data, self._monitor_gain))

                    if self.greeting_in_progress:
                        if self.adaptive_greeting:
                            # Adaptive: only the first moments after answering are protected, so the caller is heard right after
                            if now - self.greeting_started_time > ADAPTIVE_GREETING_PROTECT_SECONDS:
                                self.greeting_in_progress = False
                        elif (now - self.greeting_started_time > 8.0) or (self.greeting_audio_received and not self.currently_playing and self.audio_out_queue.empty()):
                            self.greeting_in_progress = False

                    is_silence = (raw_rms < noise_gate)
                    used_hangover = False
                    if is_silence:
                        # Hangover: the gate stays open for a few chunks after speech so the soft ends of words are not chopped
                        if self._gate_hangover_left > 0:
                            self._gate_hangover_left -= 1
                            is_silence = False
                            used_hangover = True
                    else:
                        self._gate_hangover_left = self.mic_gate_hangover_chunks
                    is_echo = (self.software_echo_suppression and self.currently_playing)
                    is_protected_greeting = ((self.protect_initial_greeting or self.adaptive_greeting) and self.greeting_in_progress)

                    if self.dbg.enabled:
                        st = self._mic_stats
                        st["n"] += 1
                        st["rms_sum"] += raw_rms
                        st["rms_max"] = max(st["rms_max"], raw_rms)
                        st["gated"] += 1 if is_silence else 0
                        st["hangover"] += 1 if used_hangover else 0
                        st["echo"] += 1 if is_echo else 0
                        st["greeting"] += 1 if is_protected_greeting else 0
                        if now - st["t"] >= 5.0:
                            self.dbg.log("mic_stats", chunks=st["n"], gated=st["gated"], hangover=st["hangover"], echo_muted=st["echo"],
                                         greeting_muted=st["greeting"], odd_reads=st["odd"], rms_avg=round(st["rms_sum"] / max(1, st["n"]), 1),
                                         rms_max=round(st["rms_max"], 1), gate=noise_gate, gain=self.caller_gain, hold=self.on_hold)
                            self._mic_stats = self._new_mic_stats(now)

                    if is_silence or is_echo or is_protected_greeting:
                        out_pcm = b"\x00" * len(amplified_data)
                    else:
                        out_pcm = amplified_data
                        self.user_turn_audio.append(amplified_data)

                    if self.online is not None:
                        self.online.feed(amplified_data, not (is_silence or is_echo or is_protected_greeting))

                    live_session = self._live_session
                    if live_session is None:
                        self.hybrid_vad.reset()
                        continue   # The connection with Gemini Live is being re-established: this fraction of audio is dropped
                    await live_session.send_realtime_input(audio=types.Blob(data=out_pcm, mime_type="audio/pcm;rate=16000"))
                    if self.hybrid_vad_enabled and not self.on_hold:
                        forwarded = not (is_silence or is_echo or is_protected_greeting)
                        if self.hybrid_vad.update(raw_rms, forwarded, len(data) / MIC_BYTES_PER_MS, noise_gate):
                            await live_session.send_realtime_input(audio_stream_end=True)   # The caller stopped speaking: the model can answer now
                            self.dbg.log("hybrid_vad_end", rms=round(raw_rms, 1), gate=noise_gate, silence_ms=self.hybrid_vad.silence_ms, voiced_ms=round(self.hybrid_vad.last_voiced_ms), assistant_playing=self.currently_playing, since_model_audio_s=round(time.time() - self.last_chunk_audio_time, 1))

            except Exception:
                pass
            finally:
                self.mic_node_active = False
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass

            if self.running and not takeover_notified and not self.mic_node_active:
                self._notify_mic_loss("stream_ended")
                takeover_notified = True

            await asyncio.sleep(1.0)

    def _spawn(self, coro: Any) -> None:
        """Runs a coroutine in the background, keeping a reference so it is not garbage-collected half-way."""
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _release_hangup_calls(self, reason: str, ignored: bool = False) -> None:
        """The hangup was cancelled or ignored: the model is still waiting for the answer to its tool call, and without it
        the model stays silent. Answer the call(s) with 'not hung up' and tell it, as text, to keep attending the caller.
        When ignored is True (a request repeated during the veto after the text model said the caller has not closed the
        call) only the tool response is sent: the veto was opened by a cancellation that already sent the text, and a new
        text would restart the model turn, cut its sentence and make it say goodbye and call hangup again, in a loop."""
        calls, self._pending_hangup_calls = self._pending_hangup_calls, []
        if not calls or self._live_session is None:
            return
        self._spawn(self._answer_cancelled_hangup(self._live_session, calls, reason, ignored))

    async def _answer_cancelled_hangup(self, session: Any, calls: List[Tuple[str, str]], reason: str, ignored: bool = False) -> None:
        message = self.prompts_data.get("hangup_ignored_note" if ignored else "hangup_cancelled", "")
        try:
            await session.send_tool_response(function_responses=[
                types.FunctionResponse(id=call_id, name=name, response={"ok": False, "hung_up": False, "note": message}) for call_id, name in calls])
            self.dbg.log("hangup_answer", action="tool_response", reason=reason, calls=len(calls))
        except Exception as e:
            self.dbg.log("hangup_answer", action="tool_response_failed", reason=reason, error=str(e))
        if ignored:
            self.dbg.log("hangup_answer", action="text_skipped", reason=reason)
            return
        if message:
            try:
                self._note_self_interrupt()
                await session.send_realtime_input(text=message)
                self.dbg.log("hangup_answer", action="text_sent", reason=reason)
            except Exception as e:
                self.dbg.log("hangup_answer", action="text_failed", reason=reason, error=str(e))

    def _request_hangup_from_tool(self) -> None:
        """The model asked to hang up. That is its INTENT, and the goodbye in its own words comes from the same decision,
        so neither is a second opinion. What decides is the caller's side: a real goodbye, or silence once the farewell
        has been played, with no caller turn in between and no 'not finished' verdict of the text model. Everything
        goes through the same waiting logic as a goodbye heard in the assistant's text."""
        self._hangup_tool_seen = True
        if time.time() - self._farewell_veto_time < FAREWELL_VETO_SECONDS:
            self.log_decision("hangup", gemini="tool", text="the text model said the caller has not closed the call", result="ignored")
            self._release_hangup_calls("ignored", ignored=True)
            return
        if self.farewell_pending:
            self.log_decision("hangup", gemini="tool", text="goodbye already pending", result="pending", detail="waiting for the caller's reaction")
            return
        self.farewell_pending = True
        self.farewell_drained_since = 0.0
        self._farewell_caller_speech_until = 0.0
        self._pending_cancel_check = None
        self._closing_vote = None
        self._caller_spoke_since_intent = False
        self._intent_text = self._asst_turn_text
        self._intent_time = time.time()
        self.log_decision("hangup", gemini="tool", text="no caller reaction yet", result="pending", detail="waiting for the farewell audio and the caller's reaction")
        print(f"\n\n{_C_WARN}[{get_timestamp()}] {ICON_INFO}[HANGUP] {self.assistant_name} asked to hang up (tool). Waiting for the audio to finish and the caller's reaction...{_R}")
        self._spawn(self._semantic_resolve_closing())

    def _note_self_interrupt(self) -> None:
        """Call right before sending an instruction as text to the model: it makes the model stop what it was saying,
        which the server reports as an interruption that did not come from the caller."""
        self._self_interrupt_until = time.time() + SELF_INTERRUPT_WINDOW_SECONDS

    def _itx_is_suspect_echo(self, text: str) -> bool:
        """True when a caller transcription most likely is the assistant's own voice coming back through the line.
        The caller really talking over the assistant makes the Live API report an interruption first; long text
        heard while the assistant speaks without one, or text that repeats what she just said, is suspect. Suspect
        text is still shown, but it never starts or ends a hold, nor confirms a farewell."""
        now = time.time()
        if not (self.currently_playing or now < self.playback_end_time + 0.7):
            return False
        if now - self._last_interrupted_time < 4.0:
            return False
        tokens = fold_text(text).split()
        if len(tokens) >= 8:
            return True
        if len(tokens) >= 3:
            heard = set(fold_text(" ".join([self._asst_turn_text] + [p[2] for p in self.recent_asst_phrases])).split())
            unique = set(tokens)
            return sum(1 for w in unique if w in heard) / len(unique) >= 0.7
        return False

    def _recent_dialogue(self, max_chars: int = 900, max_lines: int = 10) -> str:
        """The last lines of the call as CALLER / ASSISTANT text, for the semantic checks."""
        names = {"🗣": "CALLER", "📞": "ASSISTANT", "🔇": "CALLER (filtered as noise)"}
        lines = []
        for block in self.accumulated_transcript.split("\n\n"):
            m = re.match(r"^(🗣|📞|🔇)\s*\[[^\]]*\]:\s*(.*)$", block.strip(), re.S)
            if m:
                lines.append(f"{names[m.group(1)]}: {m.group(2).strip()}")
        return "\n".join(lines[-max_lines:])[-max_chars:]

    def _semantic_budget(self, kind: str) -> bool:
        now = time.time()
        if self._semantic_count >= SEMANTIC_MAX_PER_CALL or now - self._semantic_last.get(kind, 0.0) < SEMANTIC_MIN_INTERVAL:
            return False
        self._semantic_last[kind] = now
        self._semantic_count += 1
        return True

    async def _semantic_vote(self, kind: str) -> Optional[bool]:
        """Second opinion from the text model on what the last lines of the call mean. True / False, or None when it
        is unsure or unavailable: a missing answer is never a vote."""
        if not self.semantic_votes:
            return None
        context = self._recent_dialogue()
        if not context:
            return None
        schema = {"type": "object", "properties": {"answer": {"type": "string", "enum": ["yes", "no", "unsure"]}, "reason": {"type": "string"}}, "required": ["answer"]}
        header = self.prompts_data.get("semantic_header", "")
        question = self.prompts_data.get("semantic_questions", {}).get(kind, "")
        if not header or not question:
            return None
        prompt = header.format(context=context) + question
        started = time.time()
        try:
            config = build_text_config(self.model_text, schema)
            response = None
            for attempt in (1, 2):
                remaining = SEMANTIC_VOTE_TIMEOUT - (time.time() - started)
                if remaining <= 0.5:
                    raise asyncio.TimeoutError()
                try:
                    response = await asyncio.wait_for(
                        asyncio.to_thread(generate_text_sync, self.client_text, self.model_text, prompt, config),
                        timeout=remaining)
                    break
                except asyncio.TimeoutError:
                    raise
                except Exception as transient:
                    # A quota error is not a passing failure: asking again only wastes requests
                    if attempt == 2 or isinstance(transient, ModelUnavailableError) or parse_quota_error(transient) is not None:
                        raise
                    self.dbg.log("semantic_vote_retry", kind=kind, error=repr(transient))
                    await asyncio.sleep(0.6)
            data = json.loads(clean_json_text(extract_response_text(response, default="{}")))
            answer = str(data.get("answer", "")).lower()
            elapsed_ms = int((time.time() - started) * 1000)
            self.dbg.log("semantic_vote", kind=kind, model=self.model_text, answer=answer, reason=data.get("reason"), ms=elapsed_ms, context=context)
            print(f"{_C_MUTED}[{get_timestamp()}] [Semantic] {kind}: {answer} ({self.model_text}, {elapsed_ms} ms, {data.get('reason', '')}){_R}", flush=True)
            return True if answer == "yes" else (False if answer == "no" else None)
        except ModelUnavailableError:
            self.dbg.log("semantic_vote_skipped", kind=kind, model=self.model_text, reason="the text model is blocked by its quota")
            print(f"{_C_MUTED}[{get_timestamp()}] [Semantic] {kind}: skipped ({self.model_text}, quota blocked){_R}", flush=True)
            return None
        except Exception as e:
            elapsed_ms = int((time.time() - started) * 1000)
            self.dbg.log("semantic_vote_error", kind=kind, model=self.model_text, error=repr(e), ms=elapsed_ms)
            print(f"{_C_MUTED}[{get_timestamp()}] [Semantic] {kind}: no answer ({self.model_text}, {elapsed_ms} ms, {describe_model_error(e)}){_R}", flush=True)
            return None

    async def _semantic_resolve_blocked_hold(self) -> None:
        """The assistant said a waiting phrase but no wait-request keyword was heard from the caller: ask the text model."""
        if not self._semantic_budget("hold_request"):
            return
        if await self._semantic_vote("hold_request") and not self.on_hold and not self.hanging_up:
            self.on_hold = True
            self.current_wait_start = self.last_user_spoke_time = time.time()
            self._last_wait_request_time = time.time()
            self.last_speaker = None
            self.log_decision("hold", gemini="assistant said a waiting phrase", text="no keyword, text model: the caller asked to wait", result="activated", detail="semantic vote")
            self.log_system_message(f"Hold activated (semantic check). Silencing inactivity (Limit {int(self.category_wait_seconds)}s).", "⏳")

    async def _semantic_resolve_closing(self) -> None:
        """Runs while the farewell is being played: asks the text model whether the caller really closed the call."""
        vote = await self._semantic_vote("caller_closing")
        if self.farewell_pending:
            self._closing_vote = vote

    async def _semantic_resolve_resume(self) -> None:
        """A caller turn was dismissed during a hold: ask the text model whether it was addressed to the assistant."""
        if not self.on_hold or not self._semantic_budget("addressed_to_assistant"):
            return
        if await self._semantic_vote("addressed_to_assistant") and self.on_hold and not self.hanging_up:
            self.on_hold = False
            if self.current_wait_start > 0:
                self.accumulated_wait_time += (time.time() - self.current_wait_start)
            self.current_wait_start = 0.0
            self.log_decision("hold", gemini="-", text="dismissed turns, text model: addressed to the assistant", result="ended", detail="semantic vote")
            self.log_system_message("Return from hold detected (semantic check). Resuming conversation...", "⏳")

    async def _probe_bluetooth_audio(self) -> None:
        """Logs, once per call, what PipeWire reports about the Bluetooth audio link (codec / profile)."""
        summary: Dict[str, Any]
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec("pw-dump", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=4.0)
            summary = summarize_bt_audio(merge_json_documents(out.decode("utf-8", errors="ignore")))
        except FileNotFoundError:
            summary = {"codec_guess": "unknown", "error": "pw-dump not found"}
        except Exception as e:
            summary = {"codec_guess": "unknown", "error": repr(e)}
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                except Exception:
                    pass
        self.dbg.log("bt_audio", **summary)
        print(f"{_C_MUTED}[{get_timestamp()}] [Audio] Bluetooth link: {summary['codec_guess']}{(' | ' + summary['error']) if summary.get('error') else ''}{_R}", flush=True)

    @staticmethod
    def _texts_agree(a: str, b: str) -> bool:
        fa, fb = fold_text(a), fold_text(b)
        return bool(fa) and (fa == fb or difflib.SequenceMatcher(None, fa, fb).ratio() >= 0.97)

    def _register_caller_line(self, ts: str, text: str) -> None:
        """Remembers a caller line just written to the transcript, so an alternative transcription can be attached to it."""
        self._alt_lines.append({"t": time.time(), "marker": f"🗣 [{ts}]: {text}", "text": text, "labels": set()})
        del self._alt_lines[:-12]
        self._attach_pending_alternatives()

    @staticmethod
    def _alt_pairing(line_text: str, alt_text: str, dt: float) -> Tuple[float, bool]:
        ratio = difflib.SequenceMatcher(None, fold_text(line_text), fold_text(alt_text)).ratio()
        return ratio, (ratio >= ALT_MIN_RATIO or dt <= ALT_NEAR_S)

    def _attach_alternative(self, line: Dict[str, Any], label: str, text: str) -> bool:
        """Writes ' | [label]: text' right after the Gemini line in the transcript (nothing is added when both agree)."""
        if label in line["labels"]:
            return False
        idx = self.accumulated_transcript.rfind(line["marker"])
        if idx < 0:
            return False
        line["labels"].add(label)
        self._alt_total += 1
        if self._texts_agree(line["text"], text):
            self._alt_agree += 1
            self.dbg.log("alt_agrees", label=label, text=text)
            return True
        addition = f" | [{label}]: {text}"
        end = idx + len(line["marker"])
        self.accumulated_transcript = self.accumulated_transcript[:end] + addition + self.accumulated_transcript[end:]
        line["marker"] += addition
        self.dbg.log("alt_attached", label=label, gemini=line["text"], alternative=text)
        self.update_transcription_db()
        return True

    def add_alternative(self, label: str, text: str, ts: str = "", vocab_only: bool = False) -> None:
        """An alternative transcription (online, Whisper) of what the caller said: it goes right next to Gemini's line,
        or waits a few seconds for that line if it has not been written yet."""
        now = time.time()
        best: Optional[Tuple[float, Dict[str, Any]]] = None
        for line in self._alt_lines:
            dt = now - line["t"]
            if dt > ALT_ATTACH_WINDOW_S or label in line["labels"]:
                continue
            ratio, ok = self._alt_pairing(line["text"], text, dt)
            if ok and (best is None or (ratio, line["t"]) > (best[0], best[1]["t"])):
                best = (ratio, line)
        if best is not None and self._attach_alternative(best[1], label, text):
            return
        self._alt_pending.append({"t": now, "label": label, "text": text, "ts": ts or get_timestamp(), "vocab_only": vocab_only})

    def _attach_pending_alternatives(self) -> None:
        if not self._alt_pending or not self._alt_lines:
            return
        now = time.time()
        line = self._alt_lines[-1]
        remaining = []
        for p in self._alt_pending:
            attached = False
            if now - p["t"] <= ALT_ATTACH_WINDOW_S and p["label"] not in line["labels"]:
                _, ok = self._alt_pairing(line["text"], p["text"], now - p["t"])
                attached = ok and self._attach_alternative(line, p["label"], p["text"])
            if not attached:
                remaining.append(p)
        self._alt_pending = remaining

    def _flush_pending_alternatives(self, force: bool = False) -> None:
        """Alternative texts that found no Gemini line: written on their own line (or filtered when they look invented)."""
        if not self._alt_pending:
            return
        now = time.time()
        keep = []
        for p in self._alt_pending:
            if not force and now - p["t"] < ALT_ORPHAN_AFTER_S:
                keep.append(p)
            elif p["vocab_only"]:
                self._show_filtered_turn(p["text"], f"{p['label']}: only a name from the vocabulary, Gemini heard nothing (possible invention)")
            else:
                self.accumulated_transcript += f"\n\n🌐 [{p['ts']}]: [{p['label']}]: {p['text']}"
                self.last_speaker = None
                self.update_transcription_db()
        self._alt_pending = keep

    def _on_online_final(self, text: str, heard_at: float) -> None:
        """A final text from the online transcriber: shown next to Gemini's line, stored, and used as one more opinion."""
        text = re.sub(r"\s+", " ", text).strip()
        if not text or self._post_processed:
            return
        ts = get_timestamp()
        valid = (self.is_valid_text(text) and not self._has_foreign_language_noise(text)
                 and not self._has_excessive_repetition(text) and not self._is_transcription_noise(text))
        suspect = self._itx_is_suspect_echo(text)
        if suspect and heard_at and self._asst_turn_start_time and heard_at < self._asst_turn_start_time - 0.2:
            suspect = False   # the caller finished speaking before the assistant started this answer: it is a late text, not an echo
        tokens = fold_text(text).split()
        vocab_tokens = {w for term in (self.online.vocabulary if self.online else []) for w in fold_text(term).split()}
        # A vocabulary bias can make the model "hear" a name in noise: a text that is only a name, with no Gemini line near it, is not trusted
        vocab_only = bool(tokens) and len(tokens) <= 2 and all(t in vocab_tokens for t in tokens)
        if self.online is not None:
            self.online.finals += 1
        self.dbg.log("online_final", ts=ts, text=text, valid=valid, suspect=suspect, vocab_only=vocab_only,
                     delay_s=round(time.time() - heard_at, 2) if heard_at else None)
        if not valid:
            self._show_filtered_turn(text, "online transcription filtered")
            return
        color = "\033[36m" if SUPPORTS_COLOR else ""
        print(f"\n{color}· [{ONLINE_LABEL}/{ts}]: {text}{_R}", flush=True)
        self.add_alternative(ONLINE_LABEL, text, ts, vocab_only)
        if not vocab_only:
            self._apply_whisper_signals(text, "", heard_at, suspect, ONLINE_LABEL)

    def _log_playback_stats(self) -> None:
        """Every 5 s: how much model audio arrived and how much reached the player (only with the debug trace on)."""
        now = time.time()
        if not self.dbg.enabled or now - self._pb_last_stats < 5.0:
            return
        self._pb_last_stats = now
        proc = self._playback_proc
        self.dbg.log("playback_stats", received_bytes=self._pb_in_bytes, written_bytes=self._pb_written_bytes, write_failures=self._pb_write_fail,
                     last_error=self._pb_last_error, spawns=self._pb_spawns, player_alive=(proc is not None and proc.poll() is None),
                     player_returncode=(None if proc is None else proc.poll()), queue=self.audio_out_queue.qsize(), playing=self.currently_playing,
                     mic_node_active=getattr(self, "mic_node_active", None), target=self.pw_playback_target)

    def _playback_summary(self) -> None:
        """Console line at the end of the call: did the model audio reach the player?"""
        seconds = self._pb_written_bytes / PLAYBACK_BYTES_PER_SECOND
        line = (f"[Playback] model audio received {self._pb_in_bytes} B, written to the player {self._pb_written_bytes} B (~{seconds:.1f} s), "
                f"write failures {self._pb_write_fail}, player starts {self._pb_spawns}")
        if self._pb_in_bytes > 0 and self._pb_written_bytes == 0:
            print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}{line}. NOTHING reached the player ({self._pb_last_error or 'no error recorded'}){_R}", flush=True)
        elif self._pb_in_bytes == 0:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}{line}. The model sent no audio{_R}", flush=True)
        else:
            print(f"{_C_MUTED}[{get_timestamp()}] {line}{_R}", flush=True)
        self.dbg.log("playback_summary", received_bytes=self._pb_in_bytes, written_bytes=self._pb_written_bytes, write_failures=self._pb_write_fail,
                     last_error=self._pb_last_error, spawns=self._pb_spawns)

    def _on_model_interrupted(self) -> None:
        """The Live API discarded the generation because the caller started speaking. The audio it had already sent
        is still queued here (the model streams faster than real time): it must be dropped and the player stopped,
        otherwise the assistant keeps talking over the caller and that voice comes back through the microphone,
        where it is transcribed as if the caller had said it."""
        dropped = 0
        self_inflicted = time.time() < self._self_interrupt_until
        self._reset_turn_tracking()
        if not self_inflicted:
            self._noise_register_interruption()
            self._last_interrupted_time = time.time()
            if self.greeting_points_pending:
                self.greeting_interrupted_time = time.time()   # The caller cut the adaptive greeting: its points are still owed
            if self.farewell_pending and not self.hanging_up:
                # The caller is speaking over the farewell, but the transcription arrives only when the sentence ends: hold the hangup until then
                self._farewell_caller_speech_until = time.time() + FAREWELL_CALLER_SPEECH_WAIT_SECONDS
                self.farewell_drained_since = 0.0
                self.dbg.log("farewell", action="wait_caller_speech", wait_s=FAREWELL_CALLER_SPEECH_WAIT_SECONDS)
        if self.flush_on_interrupt and not self_inflicted:
            try:
                while True:
                    self.audio_out_queue.get_nowait()
                    self.audio_out_queue.task_done()
                    dropped += 1
            except queue.Empty:
                pass
            proc = self._playback_proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()  # The playback thread notices the dead player and starts a new one with the next audio
                except Exception:
                    pass
            self._flush_assistant_monitor()
            self.playback_end_time = time.time()
            self._asst_chunk_buffer = ""
            self._asst_turn_text = ""
            self._asst_turn_last_time = 0.0
        self.dbg.log("interrupted", flushed=self.flush_on_interrupt and not self_inflicted, self_inflicted=self_inflicted, dropped_chunks=dropped, state=self._state_snapshot())
        who = "by an instruction sent to the model (audio kept)" if self_inflicted else f"by the caller (queued audio dropped: {dropped})"
        print(f"\n{_C_MUTED}[{get_timestamp()}] [Live] Generation interrupted {who}{_R}", flush=True)

    def is_playback_drained(self) -> bool:
        """True when the model's audio has really finished playing. The audio queue is empty long before that:
        the model streams faster than real time and PipeWire / the Bluetooth link buffer the rest, so the
        end of playback is estimated from the amount of audio written, plus a tail for the Bluetooth latency."""
        now = time.time()
        return (
            self.audio_out_queue.empty()
            and now - self.last_chunk_audio_time > HANGUP_STREAM_QUIET_SECONDS
            and now >= self.playback_end_time + HANGUP_AUDIO_TAIL_SECONDS
        )

    async def wait_for_playback_drain(self, max_wait: float = HANGUP_MAX_WAIT_SECONDS) -> None:
        """Waits (bounded) until the audio that is still being played has finished."""
        deadline = time.time() + max_wait
        while time.time() < deadline and not self.is_playback_drained():
            await asyncio.sleep(0.1)

    def _start_playback_process(self, cmd: List[str], env: Dict[str, str], old_proc: Any) -> Any:
        """Replaces the playback player (pw-play) by a new one. Every start begins with a short silence, so the Bluetooth link
        settles on silence and not on the first word of the sentence."""
        if old_proc:
            self.dbg.log("playback_proc_died", returncode=old_proc.poll(), spawns=self._pb_spawns)
            try:
                old_proc.kill()
                old_proc.wait()
            except Exception:
                pass
        if self._pb_stderr is None and self.dbg.enabled:
            try:
                self._pb_stderr = open(self.dbg.path.replace(".jsonl", "_pw-play.log"), "ab")
            except Exception:
                self._pb_stderr = None
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self._pb_stderr or subprocess.DEVNULL, env=env)
        self._playback_proc = proc
        self._pb_spawns += 1
        self.dbg.log("playback_proc_started", pid=proc.pid, target=self.pw_playback_target, spawns=self._pb_spawns)
        # The first player of the call opens the Bluetooth voice link (it may have been closed since the last call, or the audio of the
        # previous call stayed on the phone): that start swallows more audio than the restart of a player on a link that is already open
        lead_silence_ms = max(self.playback_lead_silence_ms, self.playback_first_lead_silence_ms) if self._pb_spawns == 1 else self.playback_lead_silence_ms
        if lead_silence_ms > 0:
            lead_bytes = int(PLAYBACK_BYTES_PER_SECOND * lead_silence_ms / 1000)
            lead_bytes -= lead_bytes % PLAYBACK_FRAME_BYTES
            try:
                proc.stdin.write(b"\x00" * lead_bytes)
                proc.stdin.flush()
                self.playback_end_time = time.time() + lead_bytes / PLAYBACK_BYTES_PER_SECOND
                self.dbg.log("playback_lead_silence", ms=lead_silence_ms, bytes=lead_bytes, spawns=self._pb_spawns)
            except Exception as e:
                self._pb_last_error = repr(e)
        return proc

    def _write_playback_chunk(self, proc: Any, chunk: bytes) -> None:
        """Writes one chunk of model audio to the player and updates the playback counters. Raises when the player is gone."""
        proc.stdin.write(chunk)
        proc.stdin.flush()
        self._pb_written_bytes += len(chunk)
        self.last_chunk_audio_time = time.time()
        self.playback_end_time = max(self.playback_end_time, self.last_chunk_audio_time) + len(chunk) / PLAYBACK_BYTES_PER_SECOND

    def sync_playback_loop(self) -> None:
        cmd = ["pw-play", f"--target={self.pw_playback_target}", "-P", '{"node.dont-reconnect": true}', "--format=s16", "--rate=24000", "--channels=1", "-"]
        env = os.environ.copy()
        env["PW_DEBUG"] = "0"
        proc = None

        try:
            if self.playback_prewarm:
                # The player is started now, with its silence, while the first sentence is still being generated: the voice link
                # opens during that time and the first words are not lost
                try:
                    proc = self._start_playback_process(cmd, env, None)
                    self.dbg.log("playback_prewarm", spawns=self._pb_spawns)
                except Exception as prewarm_error:
                    self._pb_last_error = repr(prewarm_error)
                    proc = None
            while self.running or not self.audio_out_queue.empty():
                if not getattr(self, "mic_node_active", True):
                    try:
                        while True:
                            self.audio_out_queue.get_nowait()
                            self.audio_out_queue.task_done()
                    except queue.Empty:
                        pass
                    time.sleep(0.2)
                    continue

                try:
                    chunk = self.audio_out_queue.get(timeout=0.1)
                    self.currently_playing = True

                    if proc is None or proc.poll() is not None:
                        proc = self._start_playback_process(cmd, env, proc)

                    try:
                        self._write_playback_chunk(proc, chunk)
                    except Exception as e:
                        # The player died between the check and the write (it is killed to drop queued audio): start a new one and play the same chunk, so the start of the sentence is not lost
                        self._pb_write_fail += 1
                        self._pb_last_error = repr(e)
                        self.dbg.log("playback_write_retry", error=repr(e), spawns=self._pb_spawns)
                        proc = self._start_playback_process(cmd, env, proc)
                        try:
                            self._write_playback_chunk(proc, chunk)
                        except Exception as e2:
                            self._pb_write_fail += 1
                            self._pb_last_error = repr(e2)

                    self.audio_out_queue.task_done()
                except queue.Empty:
                    self.currently_playing = False
                except Exception:
                    self.currently_playing = False
        finally:
            if proc:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                    proc.kill()
                    proc.wait()
                except Exception:
                    pass

    def _strip_assistant_echo_from_input(self, caller_text: str) -> str:
        if not caller_text or not self.recent_asst_phrases:
            return caller_text

        cleaned = caller_text
        now = time.time()
        for _norm_p, ts_p, raw_p in list(self.recent_asst_phrases):
            if now - ts_p > 18.0:
                continue
            raw_candidate = raw_p.strip()
            if len(raw_candidate) >= 6:
                pattern = re.compile(re.escape(raw_candidate), re.IGNORECASE)
                cleaned = pattern.sub(" ", cleaned)

        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        words_left = [w.strip(".,;:!?¿¡").lower() for w in cleaned.split() if w.strip(".,;:!?¿¡")]
        foreign = set(self.words_data.get("foreign_noise", []))
        if len(words_left) == 1 and words_left[0] in foreign:
            return ""
        return cleaned

    def _strip_foreign_words(self, text: str) -> str:
        """Removes words listed as foreign noise for the current language; returns "" if nothing is left."""
        foreign = set(self.words_data.get("foreign_noise", []))
        if not foreign:
            return text
        kept = [w for w in text.split() if w.strip(".,;:!?¿¡\"'()[]").lower() not in foreign]
        return " ".join(kept).strip()

    def _has_foreign_language_noise(self, text: str) -> bool:
        words = text.lower().split()
        if not words:
            return False
        foreign = set(self.words_data.get("foreign_noise", []))
        return (sum(1 for w in words if w in foreign) / len(words)) > 0.30

    def _has_excessive_repetition(self, text: str) -> bool:
        words = text.lower().split()
        if len(words) < 5:
            return False
        _, freq = Counter(words).most_common(1)[0]
        return freq > 4 and (freq / len(words)) > 0.40

    def _is_transcription_noise(self, text: str) -> bool:
        t = re.sub(r"[\(\[\{].*?[\)\}\]]", "", text).strip().lower()
        if not t or re.match(r"^[¿¡\s\-,.;.:!?]+$", t):
            return True
        return t in set(self.words_data.get("transcription_noise", []))

    async def heal_transcription_whisper(self, audio_bytes_list: list, gemini_txt: str, turn_ts: str = "", suspect: bool = False) -> None:
        """Queues the caller audio of one transcription segment for Whisper. One worker runs the jobs one after
        another: launching a whisper-cli per segment in parallel saturates the CPU and delays the whole call."""
        if self._whisper_queue is None:
            self._whisper_queue = asyncio.Queue(maxsize=WHISPER_QUEUE_MAX)
        if self._whisper_worker_task is None or self._whisper_worker_task.done():
            self._whisper_worker_task = asyncio.create_task(self._whisper_worker())
        try:
            self._whisper_queue.put_nowait((audio_bytes_list, gemini_txt, turn_ts, time.time(), suspect))
            self.dbg.log("whisper_queued", ts=turn_ts, gemini=gemini_txt, qsize=self._whisper_queue.qsize(),
                         audio_s=round(sum(len(c) for c in audio_bytes_list) / 32000.0, 2))
        except asyncio.QueueFull:
            self.dbg.log("whisper_dropped", ts=turn_ts, reason="queue_full")

    async def _whisper_worker(self) -> None:
        while True:
            job = await self._whisper_queue.get()
            try:
                await self._whisper_process(*job)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.dbg.log("whisper_error", error=repr(e))
            finally:
                self._whisper_queue.task_done()

    async def _whisper_process(self, audio_bytes_list: list, gemini_txt: str, turn_ts: str, queued_at: float, suspect: bool = False) -> None:
        if self._post_processed:
            return
        model_path = os.path.join(BASE_DIR, "models", f"ggml-{self.whisper_full_model}.bin")
        if not WHISPER_BIN or not os.path.exists(WHISPER_BIN) or not os.path.exists(model_path):
            if not self._whisper_missing_logged:
                self._whisper_missing_logged = True
                print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Whisper] Real-time mode is on but cannot run. "
                      f"whisper-cli: {WHISPER_BIN or 'NOT FOUND'} | model: {model_path} ({'found' if os.path.exists(model_path) else 'NOT FOUND'}){_R}")
                self.dbg.log("whisper_unavailable", bin=WHISPER_BIN or None, model=model_path, model_exists=os.path.exists(model_path))
            return
        tmp_wav = f"/tmp/whisper_turn_{str(uuid.uuid4())[:8]}.wav"
        started = time.time()
        try:
            with wave.open(tmp_wav, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                for chunk in audio_bytes_list:
                    wf.writeframes(chunk)
            lang_arg = WHISPER_AUTO_LANGUAGE if self.bilingual else self.current_lang.split("-")[0]
            cmd = [WHISPER_BIN, "-l", lang_arg, "-t", str(self.whisper_threads), "-m", model_path, "-f", tmp_wav]
            if self.whisper_prompt and await asyncio.to_thread(whisper_supports_prompt):
                cmd += ["--prompt", self.whisper_prompt]
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            stdout, _ = await proc.communicate()
            run_ms = int((time.time() - started) * 1000)
            if self._post_processed:
                return
            if not stdout:
                self.dbg.log("whisper_empty", ts=turn_ts, run_ms=run_ms, returncode=proc.returncode)
                return
            whisper_txt = clean_whisper_output(stdout.decode("utf-8", errors="ignore"))
            wv = not (not whisper_txt.strip() or self._has_foreign_language_noise(whisper_txt) or self._has_excessive_repetition(whisper_txt) or self._is_transcription_noise(whisper_txt))
            gv = not (not gemini_txt.strip() or self._has_foreign_language_noise(gemini_txt) or self._has_excessive_repetition(gemini_txt) or self._is_transcription_noise(gemini_txt))

            w_label = f"Whisper.cpp {self.whisper_full_model}"
            self._alt_total += 1
            if gv and wv and self._texts_agree(gemini_txt, whisper_txt):
                self._alt_agree += 1
                combined = gemini_txt
            else:
                combined = (
                    f"{gemini_txt} | [{w_label}]: {whisper_txt}" if gv and wv
                    else ("[Noise Filtered]" if not gv and not wv else f"[Noise Filtered] | [{w_label}]: {whisper_txt}" if wv else f"{gemini_txt} | [{w_label}]: [Noise Filtered]")
                )
            pat = f"🗣 [{turn_ts}]: {gemini_txt}"
            if pat in self.accumulated_transcript:
                self.accumulated_transcript = self.accumulated_transcript.replace(pat, f"🗣 [{turn_ts}]: {combined}")

            _C_WHISPER = "\033[33m" if SUPPORTS_COLOR else ""
            whisper_display = whisper_txt if wv else "[Noise Filtered]"
            print(f"\n{_C_WHISPER}· [{w_label}/{turn_ts}]: {whisper_display}{_R}", flush=True)
            self.update_transcription_db()

            if self.dbg.enabled:
                norm = lambda t: re.sub(r"[^\w\s]", "", t.lower()).strip()
                self.dbg.log("whisper_result", ts=turn_ts, whisper=whisper_txt, gemini=gemini_txt, whisper_ok=wv, gemini_ok=gv,
                             similarity=round(difflib.SequenceMatcher(None, norm(gemini_txt), norm(whisper_txt)).ratio(), 2),
                             run_ms=run_ms, wait_ms=int((started - queued_at) * 1000),
                             audio_s=round(sum(len(c) for c in audio_bytes_list) / 32000.0, 2))
            if wv:
                self._apply_whisper_signals(whisper_txt, gemini_txt, queued_at, suspect)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.dbg.log("whisper_error", error=repr(e))
        finally:
            if os.path.exists(tmp_wav):
                os.remove(tmp_wav)

    def _apply_whisper_signals(self, whisper_txt: str, gemini_txt: str, queued_at: float, suspect: bool = False, source: str = "Whisper") -> None:
        """Whisper is an independent second reading of the same caller audio. Its text feeds the same detectors as
        Gemini's transcription, so a word misheard by one of them can still be caught by the other. Results of
        segments heard before the last change of a state are ignored (they describe the past)."""
        if not self.whisper_signals or self.hanging_up or self._post_processed:
            return
        if suspect:
            self.dbg.log("whisper_signal_skipped", reason="possible echo of the assistant", source=source, whisper=whisper_txt)
            return
        now = time.time()
        hold_since = self.__dict__.get("_tf_on_hold_since", 0.0)
        hold_phrase = self._matches_any_phrase(self._without_ignore_hold_words(whisper_txt), self._caller_hold_phrases(), fuzzy=True)

        if self._is_wait_request(whisper_txt):
            self._last_wait_request_time = max(self._last_wait_request_time, queued_at)

        if queued_at > hold_since:
            if not self.on_hold and hold_phrase:
                self.log_decision("hold", gemini=f"heard: {gemini_txt}" if gemini_txt else "-", text=f"{source}: {whisper_txt}", result="activated", detail=f"{source} keyword")
                self.on_hold = True
                self.current_wait_start = self.last_user_spoke_time = now
                self.last_speaker = None
                self.log_system_message(f"Hold activated by caller (heard by {source}). Silencing inactivity (Limit {int(self.category_wait_seconds)}s).", "⏳")
            elif self.on_hold and not hold_phrase and self._check_wait_return(whisper_txt):
                self.log_decision("hold", gemini=f"heard: {gemini_txt}" if gemini_txt else "-", text=f"{source}: {whisper_txt}", result="ended", detail=f"{source} return keyword")
                self.log_system_message(f"Return from hold detected (heard by {source}). Resuming conversation...", "⏳")
                self.on_hold = False
                if self.current_wait_start > 0:
                    self.accumulated_wait_time += (now - self.current_wait_start)
                self.current_wait_start = 0.0

        self._check_priority_keywords(whisper_txt, source.lower())

        if self.farewell_pending and queued_at > self.__dict__.get("_tf_farewell_pending_since", 0.0):
            if self._is_farewell(whisper_txt, fuzzy=True):
                self._pending_cancel_check = None
                self.log_decision("hangup", gemini=f"heard: {gemini_txt}" if gemini_txt else "-", text=f"{source}: {whisper_txt}", result="caller goodbye", detail=source)
                self._commit_farewell_hangup(f"the caller also said goodbye (heard by {source})")
            elif self._pending_cancel_check is not None and self._is_farewell_ack(whisper_txt):
                self._pending_cancel_check = None

    def _strip_streamed_angle_tags(self, text: str) -> str:
        """Strips the markers <...>, [...] and {...} from streamed output chunks even when a marker is split across two or more chunks.
        The model writes them instead of speech and they are never part of what a person says."""
        out = []
        i = 0
        n = len(text)
        while i < n:
            if self._in_angle_tag:
                close_idx = text.find(self._angle_tag_close, i)
                if close_idx == -1:
                    return "".join(out)
                self._in_angle_tag = False
                i = close_idx + 1
            else:
                openers = [(text.find(opener, i), opener) for opener in MARKER_TAG_PAIRS if text.find(opener, i) != -1]
                if not openers:
                    out.append(text[i:])
                    break
                open_idx, opener = min(openers)
                if open_idx > i:
                    out.append(text[i:open_idx])
                close_idx = text.find(MARKER_TAG_PAIRS[opener], open_idx + 1)
                if close_idx == -1:
                    self._in_angle_tag = True
                    self._angle_tag_close = MARKER_TAG_PAIRS[opener]
                    break
                i = close_idx + 1
        return "".join(out)

    def _is_assistant_placeholder(self, text: str) -> bool:
        """True when assistant output has no real words (dots, ellipsis, <no speech detected>) or is only a configured placeholder phrase."""
        normalized = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE).strip().lower()
        if not normalized or normalized in ("no speech", "no speech detected", "detected", "noise detected", "speech detected"):
            return True
        return normalized in set(self.words_data.get("assistant_placeholder_phrases", []))

    def is_valid_text(self, text: str) -> bool:
        if not self.bilingual:   # With several languages allowed, text in another script is real speech, not noise
            if re.search(r"[\u4e00-\u9fff\uac00-\ud7a3\u3040-\u30ff\u1100-\u11ff]", text):
                return False
            if self.current_lang.split("-")[0].lower() in LATIN_SCRIPT_LANGS and non_latin_letter_ratio(text) > 0.5:
                return False
        cleaned = text.strip().lower()
        if len(cleaned) <= 1 and cleaned not in ("y", "o", "a", "s", "i", "sí", "si", "no"):
            return False
        return True

    def execute_blocking_generate_content(self, complete_transcript: str) -> None:
        raw_instruction = self.assistant_data.get("output_schema_instruction", "Analyze the transcript and generate a concise summary.")
        try:
            instruction = raw_instruction.format(boss_name=self.boss_name, assistant_name=self.assistant_name)
        except (KeyError, ValueError):
            instruction = raw_instruction

        is_gemma = model_family(self.model_text) == "gemma"

        if is_gemma:
            prompt = (
                f"{instruction}\n\n"
                f"OUTPUT MUST BE STRICTLY A JSON OBJECT CONFORMING TO THIS SCHEMA:\n{json.dumps(OUTPUT_SCHEMA, indent=2)}\n\n"
                f"TRANSCRIPT:\n{complete_transcript}\n\nJSON:\n"
            )
            config = build_text_config(self.model_text)
        else:
            prompt = f"{instruction}\nTRANSCRIPT:\n{complete_transcript}"
            config = build_text_config(self.model_text, OUTPUT_SCHEMA, permissive_safety=True)

        started = time.monotonic()
        try:
            response = generate_text_retrying_503(self.client_text, self.model_text, prompt, config)

            text_part = extract_response_text(response, default="{}")
            try:
                parsed = json.loads(clean_json_text(text_part))
            except json.JSONDecodeError as decode_error:
                raise ValueError(f"the reply is not valid JSON ({decode_error.msg}). Start of the reply: {text_part[:ANALYSIS_REPLY_LOG_CHARS]!r}") from decode_error
            analysis = normalize_call_analysis(parsed)
            if analysis is None:
                raise ValueError(f"the reply has none of the fields of the analysis. Start of the reply: {text_part[:ANALYSIS_REPLY_LOG_CHARS]!r}")
            self.last_call_json = analysis
            elapsed_s = time.monotonic() - started
            print(f"{_C_MUTED}[{get_timestamp()}] [Post-Processing] Call analysis done ({self.model_text}, {elapsed_s:.1f}s){_R}")
            if not analysis["summary"]:
                self.analysis_failed = True
                self.analysis_format_error = True
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Post-Processing] The call analysis of {self.model_text} came without a summary. Start of the reply: {text_part[:ANALYSIS_REPLY_LOG_CHARS]!r}{_R}")
        except Exception as analysis_error:
            elapsed_s = time.monotonic() - started
            self.analysis_failed = True
            self.analysis_format_error = isinstance(analysis_error, ValueError)
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Post-Processing] The call analysis could not be made ({self.model_text}, {elapsed_s:.1f}s): {describe_model_error(analysis_error)}{_R}")
            self.last_call_json = empty_call_analysis()

    def _matches_any_phrase(self, text: str, phrases: list, fuzzy: bool = False) -> bool:
        return matches_any_phrase(text, phrases, fuzzy and self.fuzzy_keywords)

    def _is_farewell(self, text: str, fuzzy: bool = False) -> bool:
        """True when the text holds a real farewell (farewell word neither denied nor merely mentioned).
        fuzzy=True tolerates recognition errors and is only for caller speech.

        The expressions of words.greeting_farewell_words ("buenas noches") are both a greeting and a farewell. They count as a
        farewell only after the greeting phase (GREETING_PHASE_TURNS finished assistant turns) and when the text does not go on
        with a question: "Buenas noches. Soy una asistente... ¿En qué le puedo ayudar?" is a greeting."""
        veto_words = self.words_data.get("goodbye_veto_words", [])
        meta_words = self.words_data.get("goodbye_meta_words", [])
        fuzzy_on = fuzzy and self.fuzzy_keywords
        if find_farewell(text, self.words_data.get("cut_words", []), veto_words, meta_words, fuzzy_on):
            return True
        ambiguous_words = self.words_data.get("greeting_farewell_words", [])
        if ambiguous_words and self.assistant_turns_done >= GREETING_PHASE_TURNS and not re.search(r"[?¿]", text):
            return find_farewell(text, ambiguous_words, veto_words, meta_words, fuzzy_on)
        return False

    def _cancel_pending_farewell(self, reason: str) -> None:
        self.dbg.log("farewell", action="cancel", reason=reason, state=self._state_snapshot())
        self.log_decision("hangup", gemini="assistant text had a goodbye", text=reason, result="cancelled")
        self.farewell_pending = False
        self.farewell_drained_since = 0.0
        self._farewell_caller_speech_until = 0.0
        self._pending_cancel_check = None
        self._hangup_tool_seen = False
        self._closing_vote = None
        self._caller_spoke_since_intent = False
        self._asst_chunk_buffer = ""
        print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_CONN}[SYSTEM]: Pending farewell cancelled ({reason}).{_R}")
        self._release_hangup_calls(reason)

    def _commit_farewell_hangup(self, reason: str) -> None:
        self.dbg.log("farewell", action="commit", reason=reason, state=self._state_snapshot())
        self.log_decision("hangup", gemini="hangup tool seen" if self._hangup_tool_seen else "no hangup tool call",
                          text="goodbye in the text" if not self._hangup_tool_seen else "goodbye intent", result="hangup", detail=reason)
        self.farewell_pending = False
        self.farewell_drained_since = 0.0
        self._farewell_caller_speech_until = 0.0
        self._pending_cancel_check = None
        self.hanging_up = self.hangup_triggered = True
        self.hangup_triggered_time = time.time()
        self.hangup_source = "tool" if self._hangup_tool_seen else "cut_words"
        self._hangup_tool_seen = False
        self._pending_hangup_calls = []
        self._closing_vote = None
        self._caller_spoke_since_intent = False
        self.hangup_reason = "completed"
        print(f"\n\n{_C_WARN}[{get_timestamp()}] {ICON_INFO}[HANGUP] Farewell confirmed ({reason}). Initiating clean call cut...{_R}")

    def _check_wait_return(self, text: str) -> bool:
        triggers = list(self.words_data.get("return_triggers", []))
        triggers.extend([self.assistant_name.lower(), self.boss_name.lower()])
        return self._matches_any_phrase(text, triggers, fuzzy=True)

    def _without_ignore_hold_words(self, text: str) -> str:
        safe = text.lower()
        for iw in self.words_data.get("ignore_hold_words", []):
            safe = safe.replace(iw.lower(), "")
        return safe

    def _is_farewell_ack(self, text: str) -> bool:
        """True when a caller turn is only an acknowledgement that goes with closing a call ('vale, gracias', 'no, nada
        más', 'igualmente'): after the assistant's goodbye it does not mean the caller wants to go on. Anything else
        ('espera, espera', '¿oye?', a question, a new request) does. Languages without farewell_ack_words keep the
        old rule: a turn of farewell_cancel_min_words words or more means the caller goes on."""
        phrases = self.words_data.get("farewell_ack_words")
        if not phrases:
            return len(text.split()) < self.farewell_cancel_min_words
        remainder = " " + fold_text(text) + " "
        for phrase in sorted((fold_text(p) for p in phrases if fold_text(p)), key=len, reverse=True):
            remainder = remainder.replace(" " + phrase + " ", " ")
            remainder = remainder.replace(" " + phrase + " ", " ")
        return not remainder.strip()

    def _caller_hold_phrases(self) -> list:
        """What the CALLER says to ask for a wait. wait_request_words holds clear requests only ('un momento', 'espere un
        momento', 'no cuelgue'...): the bare word 'espera' is left out on purpose, because callers also say it as a noun
        ('el modo de espera', 'estoy a la espera') and that opened false holds. Languages without the list keep hold_words."""
        return self.words_data.get("wait_request_words") or self.words_data.get("hold_words", [])

    def _is_wait_request(self, text: str) -> bool:
        """True when the caller clearly asks (or tells) the assistant to wait."""
        return self._matches_any_phrase(self._without_ignore_hold_words(text), self._caller_hold_phrases(), fuzzy=True)

    def _hold_acceptance_allowed(self, window: float = HOLD_ACCEPT_WINDOW_SECONDS) -> bool:
        """The assistant's own "I'll wait" phrase only starts a hold when the caller has just asked to wait.
        Without it, phrases such as "for a moment" or "I remain waiting for the details" opened false holds.
        Languages without a wait_request_words list keep the previous behaviour."""
        if not self.words_data.get("wait_request_words"):
            return True
        return self._last_wait_request_time > 0.0 and (time.time() - self._last_wait_request_time) <= window

    def _note_hold_phrase_without_request(self) -> None:
        now = time.time()
        if now - self._hold_gate_last_note > 4.0:
            self._hold_gate_last_note = now
            self.log_decision("hold", gemini="assistant said a waiting phrase", text="the caller did not ask to wait", result="not activated")
            self._spawn(self._semantic_resolve_blocked_hold())

    def _hold_note_dismissed_caller_turn(self, text: str) -> None:
        """A caller turn was dismissed during a hold (no return keyword). Remember it: if the assistant then answers it
        with a real reply, the conversation has in fact resumed. A new wait request is not such a turn."""
        if self._is_wait_request(text):
            return
        self._hold_pending_caller_time = time.time()

    def _register_hold_exchange(self) -> None:
        """Second opinion to leave a hold. The return keywords are a closed list, so a caller who comes back without
        using one stayed 'on hold' while the conversation went on. When the assistant gives a real, non-hold reply to
        HOLD_RESUME_EXCHANGES consecutive dismissed caller turns, the hold is considered over."""
        if not self.on_hold:
            self._hold_pending_caller_time = 0.0
            self._hold_resume_count = 0
            return
        if self._hold_pending_caller_time <= 0.0:
            return
        now = time.time()
        if now - self._hold_pending_caller_time > HOLD_RESUME_REPLY_SECONDS:
            self._hold_pending_caller_time = 0.0
            return
        turn = self._asst_turn_text
        if len(turn.split()) < HOLD_RESUME_MIN_WORDS:
            return
        if self._matches_any_phrase(self._without_ignore_hold_words(turn), self.words_data.get("hold_words", [])):
            return
        self._hold_pending_caller_time = 0.0
        if self._hold_resume_count == 0 or now - self._hold_resume_first_time > HOLD_RESUME_WINDOW_SECONDS:
            self._hold_resume_count = 1
            self._hold_resume_first_time = now
        else:
            self._hold_resume_count += 1
        if self._hold_resume_count >= HOLD_RESUME_EXCHANGES:
            self._hold_resume_count = 0
            self.log_system_message("Return from hold inferred: the assistant answered consecutive caller turns. Resuming conversation...", "⏳")
            self.log_decision("hold", gemini="assistant answered the caller", text="no return keyword", result="ended", detail="behaviour evidence")
            self.on_hold = False
            if self.current_wait_start > 0:
                self.accumulated_wait_time += (time.time() - self.current_wait_start)
            self.current_wait_start = 0.0

    @staticmethod
    def _resolve_adaptive_greeting(contact_match: Optional[Dict[str, Any]], category_rule: Optional[Dict[str, Any]]) -> bool:
        """Greeting style of this call. Priority: the style of a whitelist rule, then the style of the category, then the general setting."""
        rule_mode = str((contact_match or {}).get("greeting_mode", "") or "")
        if contact_match and contact_match.get("type") == "whitelist" and rule_mode in GREETING_MODES:
            return rule_mode == "adaptive"
        category_mode = str((category_rule or {}).get("greeting_mode", "") or "")
        if category_mode in GREETING_MODES:
            return category_mode == "adaptive"
        return get_config("greeting_mode", "exact") == "adaptive"

    def _resolve_greeting_category_rule(self, contact_match: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Category rule that applies to the greeting of this call: the tag of the number (or wildcard rule), or the tag of the
        previous call of this number. Returns None when no category has its own greeting text or style (no database lookup then)."""
        if not any(isinstance(rule, dict) and (str(rule.get("greeting", "") or "").strip() or str(rule.get("greeting_mode", "") or "") in GREETING_MODES)
                   for rule in self._memory_rules):
            return None
        target_tag = str((contact_match or {}).get("tag", "") or "").strip()
        if not target_tag and self.caller_candidates:
            conn = None
            try:
                conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                placeholders = ",".join(["?"] * len(self.caller_candidates))
                in_progress_lbl = self.gui_data.get("ui_in_progress", "IN PROGRESS")
                row = conn.execute(
                    f"SELECT tag FROM calls WHERE id != ? AND number IN ({placeholders}) AND COALESCE(transcript, '') != '' "
                    "AND COALESCE(tag, '') NOT IN (?, 'IN PROGRESS') ORDER BY id DESC LIMIT 1",
                    [self.call_id or -1] + list(self.caller_candidates) + [in_progress_lbl]
                ).fetchone()
                if row and row[0]:
                    target_tag = str(row[0])
            except Exception:
                pass
            finally:
                if conn:
                    conn.close()
        return self._find_memory_category(target_tag)

    def _resolve_greeting_phrase(self, contact_match: Optional[Dict[str, Any]], category_rule: Optional[Dict[str, Any]]) -> Tuple[str, str]:
        """Chooses the greeting text of this call. Priority: the greeting of the number (or wildcard rule), then the greeting
        of its category, then the general greeting. Returns (text, source) where source is 'number', 'category' or 'global'."""
        number_greeting = str((contact_match or {}).get("greeting", "") or "").strip()
        if number_greeting:
            return number_greeting, "number"
        category_greeting = str((category_rule or {}).get("greeting", "") or "").strip()
        if category_greeting:
            return category_greeting, "category"
        return get_config("initial_greeting", ""), "global"

    def _greeting_points_already_delivered(self) -> bool:
        """True when the assistant already spoke the essential points of the greeting before being interrupted."""
        if self.greeting_phrase and self._greeting_after_text:
            # The assistant said the greeting again by herself after the cut (for example when line noise cut it): the caller heard it
            repeated_words = [w for w in fold_text(self.greeting_phrase).split() if len(w) >= 4]
            heard_again = set(fold_text(self._greeting_after_text).split())
            if repeated_words and (sum(1 for w in repeated_words if w in heard_again) / len(repeated_words)) >= GREETING_POINTS_MIN_RATIO:
                return True
        if not self.greeting_phrase or not self._greeting_turn_text:
            return False
        phrase_words = [w for w in fold_text(self.greeting_phrase).split() if len(w) >= 4]
        spoken_words = set(fold_text(self._greeting_turn_text).split())
        if phrase_words and (sum(1 for w in phrase_words if w in spoken_words) / len(phrase_words)) >= 0.55:
            total_s = self._greeting_audio_bytes / PLAYBACK_BYTES_PER_SECOND
            played_s = max(0.0, self.greeting_interrupted_time - self.greeting_started_time - 0.5)
            if total_s <= 0 or played_s >= min(total_s * 0.60, max(0.0, total_s - 2.0)):
                return True
        return False

    # ------------------------------------------------------------------ model turns that are only markers
    def _reset_turn_tracking(self) -> None:
        self._turn_started = False
        self._turn_idle_at_start = False
        self._turn_raw_chars = 0
        self._turn_real_chars = 0
        self._turn_raw_text = ""

    def _turn_note_start(self) -> None:
        """Called with the first audio or text of a model turn: remembers whether the player was idle (nothing of an earlier turn left)."""
        if not self._turn_started:
            self._turn_started = True
            self._turn_idle_at_start = (not self.currently_playing) and self.audio_out_queue.qsize() == 0

    def _drop_queued_assistant_audio(self) -> int:
        """Throws away the model audio that is queued and stops the player (it starts again with the next audio). Returns the chunks dropped."""
        dropped = 0
        try:
            while True:
                self.audio_out_queue.get_nowait()
                self.audio_out_queue.task_done()
                dropped += 1
        except queue.Empty:
            pass
        proc = self._playback_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        self._flush_assistant_monitor()
        self.playback_end_time = time.time()
        return dropped

    def _finish_marker_turn(self) -> None:
        """End of the generation of a model turn. When everything the model said in it was markers or placeholders (<no speech>,
        {pause}, 'nothing'...), the audio of that turn is not played: it would be heard as strange words. Only when nothing of an
        earlier turn was still playing, so no real speech is cut. What was already played cannot be taken back."""
        raw_chars, real_chars, idle, raw_text = self._turn_raw_chars, self._turn_real_chars, self._turn_idle_at_start, self._turn_raw_text
        self._reset_turn_tracking()
        if raw_chars <= 0 or real_chars > 0 or not idle:
            return
        dropped = self._drop_queued_assistant_audio()
        self.dbg.log("marker_turn_audio_dropped", raw=raw_text, dropped_chunks=dropped, state=self._state_snapshot())
        print(f"{_C_MUTED}[{get_timestamp()}] [Live] The model turn held only markers ({raw_text.strip()[:40]!r}): its audio was dropped ({dropped} chunks){_R}", flush=True)

    # ------------------------------------------------------------------ noise / echo warning
    def _noise_register_interruption(self) -> None:
        """A caller interruption waits for caller speech with enough words; without it, it counts as a noise event."""
        if self.noise_warning_enabled and not self._noise_warning_sent:
            self._noise_pending.append(time.time())
            del self._noise_pending[:-NOISE_LIST_MAX]

    def _noise_register_caller_speech(self, text: str) -> None:
        if self.noise_warning_enabled and not self._noise_warning_sent and len(text.split()) >= self.noise_min_words:
            self._noise_speech_times.append(time.time())
            del self._noise_speech_times[:-NOISE_LIST_MAX]

    async def _check_noise_warning(self, session: Any) -> None:
        """Called when the assistant finishes a turn. Enough caller interruptions in a short time that no caller speech confirmed
        mean that the line is noisy or has echo: the assistant tells the caller once, with the sentence of assistant.json."""
        if self._noise_warning_sent:
            return
        now = time.time()
        still_pending: List[float] = []
        for moment in self._noise_pending:
            if any(moment <= spoke <= moment + self.noise_confirm_seconds for spoke in self._noise_speech_times):
                continue
            if now - moment > self.noise_confirm_seconds:
                self._noise_events.append(moment)
            else:
                still_pending.append(moment)
        self._noise_pending = still_pending
        del self._noise_events[:-NOISE_LIST_MAX]
        recent = [moment for moment in self._noise_events if now - moment <= self.noise_window_seconds]
        if len(recent) < self.noise_events_needed:
            return
        if self.hanging_up or self.on_hold or self.farewell_pending or not self._greeting_sent:
            return
        self._noise_warning_sent = True
        phrase = str(self.prompts_data.get("noise_warning_phrase", "")).strip()
        template = str(self.prompts_data.get("noise_warning", "")).strip()
        if not phrase or not template:
            return
        self._note_self_interrupt()
        await session.send_realtime_input(text=template.replace("{phrase}", phrase))
        self.dbg.log("noise_warning", events=len(recent), window_s=self.noise_window_seconds, confirm_s=self.noise_confirm_seconds, min_words=self.noise_min_words)
        logged_text = str(self.words_data.get("noise_warning_logged", "")).strip()
        if logged_text:
            self.log_system_message(logged_text, "🔊")

    async def _check_greeting_points(self, session: Any) -> None:
        """Adaptive greeting: makes sure the caller hears the essential points of the greeting even when the caller spoke over it.
        If the greeting finished without being cut (or the essential points were already spoken), nothing else is needed.
        If it was cut early, once the assistant has answered the caller it is reminded (once) to give the remaining points."""
        if self._greeting_points_already_delivered():
            self.greeting_points_pending = False
            self.dbg.log("greeting_points_skipped", reason="already_delivered", spoken=self._greeting_turn_text)
            return
        if self.greeting_interrupted_time <= 0:
            if self.last_chunk_audio_time > self.greeting_started_time:
                self.greeting_points_pending = False   # The greeting was spoken without being cut
            return
        if self.last_chunk_audio_time <= self.greeting_interrupted_time:
            return   # The assistant has not answered the caller yet
        self.greeting_points_pending = False
        reminder = self.prompts_data.get("greeting_adaptive_reminder", "").replace("{phrase}", self.greeting_phrase)
        if reminder.strip():
            self._note_self_interrupt()
            await session.send_realtime_input(text=reminder)
            self.dbg.log("greeting_points_reminder", source=self.greeting_phrase_source)

    async def _open_live_session(self, stack: Any, config: Any) -> Any:
        """Opens the first Gemini Live connection of the call. A temporary error of Google (for example 'resource exhausted')
        is tried again a couple of times before giving up, because on failure the call is left to the phone unanswered."""
        last_error: Optional[BaseException] = None
        for attempt in range(1, LIVE_CONNECT_ATTEMPTS + 1):
            try:
                live_session = await stack.enter_async_context(self.client_live.aio.live.connect(model=self.live_model_id, config=config))
                count_model_request(self.live_model_id)
                return live_session
            except asyncio.CancelledError:
                raise
            except Exception as connect_error:
                last_error = connect_error
                record_quota_error(self.live_model_id, connect_error)
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Live] Could not open the Gemini Live connection (try {attempt} of {LIVE_CONNECT_ATTEMPTS}): {connect_error}{_R}", flush=True)
                if attempt < LIVE_CONNECT_ATTEMPTS:
                    await asyncio.sleep(LIVE_CONNECT_RETRY_SECONDS)
        raise last_error

    # ------------------------------------------------------------------ long calls: reconnection of the Live session
    def _build_resume_config(self) -> Any:
        """Live configuration of a reconnection: the same as the first one, with the last resumption handle."""
        handle = self._live_resume_handle or None
        return self._live_config.model_copy(update={"session_resumption": types.SessionResumptionConfig(handle=handle)})

    async def _announce_resumed_session(self, session: Any) -> None:
        """Tells a reconnected session what happened. With a resumption handle Gemini Live already restored the conversation;
        without one (the connection was lost before any handle arrived, or the handle expired) the recent dialogue is sent as
        text, so the call does not depend only on what the model remembers."""
        self._live_session = session
        self._live_reconnects += 1
        self.last_user_spoke_time = time.time()
        if not self._greeting_sent:
            return   # The greeting never reached the model: the receive loop sends it now
        if self._live_resume_handle:
            text = self.prompts_data.get("session_resumed_prompt", "")
        else:
            dialogue = self._recent_dialogue(LIVE_RESTORE_DIALOGUE_CHARS, LIVE_RESTORE_DIALOGUE_LINES)
            text = self.prompts_data.get("session_restored_prompt", "").replace("{dialogue}", dialogue)
        if text.strip():
            self._note_self_interrupt()
            await session.send_realtime_input(text=text)

    async def live_session_supervisor(self, first_session: Any) -> None:
        """Keeps the AI conversation alive for the whole phone call. When the Live connection ends while the call is still
        going on (Google closes a connection after about 10 minutes) it opens a new one, resuming the same session with the
        last resumption handle. The microphone sender keeps running meanwhile and drops the audio of the gap."""
        try:
            await self.receive_audio_and_tools(first_session)
        except Exception as first_error:
            self._live_end_reason = repr(first_error)
        failures = 0
        while self.running:
            if self.hanging_up:
                # The goodbye was already decided: finish it even though the connection is gone
                await self.wait_for_playback_drain()
                self.hangup_call()
                await asyncio.sleep(0.5)
                self.running = False
                return
            if not self.live_long_calls:
                return
            if failures >= LIVE_RECONNECT_MAX_ATTEMPTS:
                self.log_system_message("Could not reconnect to Gemini Live. Ending the call...", "❌")
                self.dbg.log("live_reconnect_giveup", failures=failures, reason=self._live_end_reason)
                self.hangup_reason = "completed"
                self.hangup_call()
                self.running = False
                return
            self._live_session = None
            if failures:
                await asyncio.sleep(min(LIVE_RECONNECT_BACKOFF_MAX_SECONDS, LIVE_RECONNECT_BACKOFF_SECONDS * (2 ** (failures - 1))))
                if not self.running:
                    return
            if failures >= LIVE_STALE_HANDLE_FAILURES and self._live_resume_handle:
                self._live_resume_handle = ""   # The handle is not accepted any more: rebuild the context from the text
            self.dbg.log("live_reconnect", attempt=failures + 1, with_handle=bool(self._live_resume_handle), reason=self._live_end_reason)
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_CONN}[Live] Connection with Gemini Live ended ({self._live_end_reason or 'closed by the server'}). "
                  f"Reconnecting ({'resuming the session' if self._live_resume_handle else 'rebuilding the context'})...{_R}", flush=True)
            connected_at = 0.0
            try:
                async with self.client_live.aio.live.connect(model=self.live_model_id, config=self._build_resume_config()) as new_session:
                    connected_at = time.time()
                    await self._announce_resumed_session(new_session)
                    await self.receive_audio_and_tools(new_session)
            except asyncio.CancelledError:
                raise
            except Exception as reconnect_error:
                self._live_end_reason = repr(reconnect_error)
            # Only a connection that was really established and held for a while counts as a success; a slow failed attempt does not
            if connected_at and time.time() - connected_at >= LIVE_MIN_RESUME_RUN_SECONDS:
                failures = 0
            else:
                failures += 1

    # ------------------------------------------------------------------ calls that stay on the phone
    async def _set_bluetooth_card_profile(self, profiles: List[str]) -> str:
        """Sets the first accepted audio profile on the Bluetooth audio card of the phone. Returns it, or '' if none worked."""
        mac_match = re.search(r"dev_([0-9A-Z_]+)", self.dbus_path)
        if not mac_match:
            return ""
        mac_str = mac_match.group(1).upper()
        card_name = f"bluez_card.{mac_str}"
        try:
            proc = await asyncio.create_subprocess_exec(
                "pactl", "list", "cards", "short",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            stdout, _ = await proc.communicate()
            for line in stdout.decode("utf-8", errors="ignore").splitlines():
                if "bluez_card" in line and mac_str in line:
                    card_name = line.split()[1]
                    break
        except Exception:
            pass
        for profile in profiles:
            try:
                proc = await asyncio.create_subprocess_exec(
                    "pactl", "set-card-profile", card_name, profile,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
                )
                await proc.wait()
                if proc.returncode == 0:
                    return profile
            except Exception:
                pass
        return ""

    async def _read_card_profiles(self) -> Tuple[str, str, List[str]]:
        """Reads the Bluetooth audio card of the phone: (card name, active profile, usable profile names). Empty values when not found."""
        mac_match = re.search(r"dev_([0-9A-Z_]+)", self.dbus_path)
        if not mac_match:
            return "", "", []
        mac_str = mac_match.group(1).upper()
        try:
            proc = await asyncio.create_subprocess_exec("pactl", "list", "cards", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            stdout, _ = await proc.communicate()
            text = stdout.decode("utf-8", errors="ignore")
        except Exception:
            return "", "", []
        for block in re.split(r"(?m)^Card #\d+", text):
            name_match = re.search(r"(?m)^\s*Name:\s*(\S+)", block)
            if not name_match or "bluez_card" not in name_match.group(1) or mac_str not in name_match.group(1).upper():
                continue
            active_match = re.search(r"(?m)^\s*Active Profile:\s*(\S+)", block)
            names = re.findall(r"(?m)^[ \t]+(\S+):[ \t][^\n]*available:[ \t]*(?:yes|unknown)", block)
            return name_match.group(1), (active_match.group(1) if active_match else ""), names
        return "", "", []

    async def _call_profile_candidates(self) -> List[str]:
        """Call (hands-free) audio profiles to try, the fixed names first and then the ones the card really offers."""
        _, _, names = await self._read_card_profiles()
        found = [n for n in names if n != PASSTHROUGH_RELEASE_PROFILE and re.search(BT_CALL_PROFILE_PATTERN, n)]
        return list(dict.fromkeys(BT_CALL_PROFILES + found))

    def _read_call_state(self) -> str:
        """oFono state of this call ('incoming', 'active'...), or '' when the call does not exist any more."""
        try:
            iface = dbus.Interface(blocking_proxy(blocking_system_bus(), "org.ofono", self.dbus_path), "org.ofono.VoiceCall")
            return str(iface.GetProperties().get("State", ""))
        except dbus.exceptions.DBusException as dbus_error:
            if dbus_error.get_dbus_name() not in DBUS_OBJECT_GONE_ERRORS:
                reset_blocking_bus()
            return ""
        except Exception:
            reset_blocking_bus()
            return ""

    async def run_phone_passthrough(self, reason: str, contact_match: Optional[Dict[str, Any]] = None, spam_task: Optional["asyncio.Task[bool]"] = None) -> None:
        """The switchboard does NOT answer this call: it keeps ringing on the phone and, when the owner picks it up, its audio
        stays on the phone. The hands-free control link stays up the whole time, so the call can be followed until it ends; only
        the call audio is released: a moment after the call is answered, the audio card of the phone is switched off. That closes
        the audio channel and the phone keeps the sound. (Releasing it while the call still rings does not work: the call is
        then left without sound on the phone.)
        reason is 'contact' (whitelist rule with 'phone only' or SPAM filter mode), 'paused' (switchboard paused with the option on)
        or 'spam_filter' (SPAM filter mode, number not in the contact list). With a spam_task the SPAM check runs while the call
        rings: if the number turns out to be SPAM and nobody has answered yet, the call is hung up."""
        self._post_processed = True   # There is nothing to analyze after this call
        self.running = True
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Passthrough] Call from {self.caller_number} stays on the phone ({reason}). The switchboard does not answer it.{_R}")

        loop = asyncio.get_running_loop()
        deadline = time.time() + PASSTHROUGH_MAX_SECONDS
        # The audio system may send the phone audio straight to the local speakers while the audio channel is open, so the
        # speakers are silenced from the moment the call rings until just after the audio is released.
        speakers = SpeakerSilencer()
        speakers_silenced = False
        self.passthrough_active = True
        answered_at: Optional[float] = None
        released_at: Optional[float] = None
        next_release_try = 0.0
        next_profile_check = 0.0
        gone_since: Optional[float] = None   # Since when the call is not listed any more
        spam_verdict_handled = spam_task is None
        try:
            await loop.run_in_executor(None, speakers.engage)
            speakers_silenced = True
            if reason == "contact" and contact_match is not None:
                self._save_passthrough_record(contact_match)
            elif reason == "spam_filter":
                self._save_passthrough_record(None)

            # self.running is cleared by the D-Bus listener as soon as oFono reports that the call is gone
            while time.time() < deadline and self.running:
                await asyncio.sleep(PASSTHROUGH_POLL_SECONDS)
                now = time.time()
                call_state = await loop.run_in_executor(None, self._read_call_state)

                if not call_state:
                    gone_since = gone_since or now
                    if now - gone_since >= PASSTHROUGH_END_CONFIRM_SECONDS:
                        break
                    continue
                gone_since = None

                if not spam_verdict_handled and spam_task is not None and spam_task.done():
                    spam_verdict_handled = True
                    try:
                        spam_flagged = bool(spam_task.result())
                    except Exception:
                        spam_flagged = False
                    if spam_flagged and answered_at is None and call_state != "active":
                        self._reject_spam_call()
                        continue
                    if spam_flagged:
                        answered_message = str(self.assistant_data.get("spam_filter_answered_message", "SPAM suspected (risk {score}), but the call was answered on the phone.")).replace("{score}", str(self.network_spam_score))
                        passthrough_label = self.labels_data.get("passthrough", "📱 ON THE PHONE")
                        spam_label = self.labels_data.get("spam", "SPAM")
                        self._mark_call_record(
                            format_passthrough_tag(passthrough_label, spam_label),
                            f"⚠️ [{get_timestamp()}]: [SYSTEM]: {answered_message}",
                            answered_message,
                            base_tag=passthrough_label
                        )

                if call_state == "active" and answered_at is None:
                    answered_at = now
                    print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Passthrough] The call was answered on the phone. Releasing the call audio in {PASSTHROUGH_RELEASE_DELAY_SECONDS:g} s.{_R}")

                if answered_at is not None and released_at is None and now - answered_at >= PASSTHROUGH_RELEASE_DELAY_SECONDS and now >= next_release_try:
                    if await self._set_bluetooth_card_profile([PASSTHROUGH_RELEASE_PROFILE]):
                        released_at = now
                        next_profile_check = now + PASSTHROUGH_PROFILE_CHECK_SECONDS
                        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Passthrough] Call audio released: the sound stays on the phone. Following the call until it ends.{_R}")
                    else:
                        next_release_try = now + PASSTHROUGH_RELEASE_DELAY_SECONDS
                        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Passthrough] Could not release the call audio (audio card of the phone not available). Trying again.{_R}")

                if released_at is not None:
                    if now >= next_profile_check:
                        next_profile_check = now + PASSTHROUGH_PROFILE_CHECK_SECONDS
                        _, active_profile, _ = await self._read_card_profiles()
                        if active_profile and active_profile != PASSTHROUGH_RELEASE_PROFILE:
                            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Passthrough] The audio profile was switched on again ({active_profile}). Releasing it again.{_R}")
                            if not speakers_silenced:
                                await loop.run_in_executor(None, speakers.engage)
                                speakers_silenced = True
                            await self._set_bluetooth_card_profile([PASSTHROUGH_RELEASE_PROFILE])
                            released_at = now
                    if speakers_silenced and now - released_at >= PASSTHROUGH_SILENCE_TAIL_SECONDS:
                        await loop.run_in_executor(None, speakers.restore)
                        speakers_silenced = False
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Passthrough] The call has ended.{_R}")
        finally:
            if released_at is not None:
                # Give the audio card its call profile back, so the next call the switchboard handles finds it ready
                try:
                    restored = await self._set_bluetooth_card_profile(await self._call_profile_candidates())
                    if restored:
                        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Passthrough] Audio profile of the phone restored: {restored}.{_R}")
                    else:
                        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Passthrough] Could not restore the audio profile of the phone. It is set again when the next call is handled.{_R}")
                except Exception as restore_error:
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Passthrough] Could not restore the audio profile of the phone: {restore_error}{_R}")
            speakers.restore()   # Never leave the speakers silenced, whatever happened
            self.running = False
            self.passthrough_active = False

    def _save_passthrough_record(self, contact_match: Optional[Dict[str, Any]]) -> None:
        """Adds the call left to the phone to the call log (contact_match None: SPAM filter mode, number not in the contact list)."""
        label = self.labels_data.get("passthrough", "📱 ON THE PHONE")
        contact_match = contact_match or {}
        if contact_match:
            message = str(self.assistant_data.get("passthrough_message", "Call left to the phone: the switchboard did not answer it ({pattern}).")).replace("{pattern}", str(contact_match.get("pattern", "")))
        else:
            message = str(self.assistant_data.get("spam_filter_phone_message", "Call left to the phone: SPAM filter mode, the number is not in the contact list."))
        contact_tag = str(contact_match.get("tag", "") or "").strip()
        initial_tag = format_passthrough_tag(label, contact_tag)
        self.create_call_record_db(initial_tag=initial_tag, initial_transcript=f"📱 [{get_timestamp()}]: [SYSTEM]: {message}",
                                   audio_path_val="", base_tag=label, base_client_name="")
        conn = None
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute("UPDATE calls SET client_name=?, summary=? WHERE id=?", (contact_match.get("note", ""), message, self.call_id))
            conn.commit()
        except Exception as db_error:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Passthrough] Could not save the call record: {db_error}{_R}")
        finally:
            if conn:
                conn.close()

    async def receive_audio_and_tools(self, session) -> None:
        """Handles one Live connection until it ends. The greeting is sent only once per call: a later connection of the same
        call (see live_session_supervisor) continues the conversation without greeting again."""
        self._live_session = session
        self._live_end_reason = ""
        if not self._playback_thread_started:
            self._playback_thread_started = True
            threading.Thread(target=self.sync_playback_loop, daemon=True).start()

        self.last_user_spoke_time = time.time()
        self.last_chunk_audio_time = time.time()
        self.last_asst_text_time = time.time()

        global ICON_ASST, ICON_USER_STR
        ICON_ASST = "📞 " if USE_EMOJI else f"[{self.assistant_name}]: "
        ICON_USER_STR = "🗣  " if USE_EMOJI else f"[{self.labels_data.get('ui_user_label', 'Caller')}]: "

        if not self._greeting_sent:
            initial_greeting = self.greeting_phrase
            if initial_greeting:
                template = ""
                if self.adaptive_greeting:
                    template = self.prompts_data.get("greeting_adaptive", "")
                if not template:
                    template = self.prompts_data.get(
                        "greeting_exact",
                        "[SYSTEM: Start the call by saying EXACTLY this phrase, word by word, without adding anything else: '{phrase}']"
                    )
                try:
                    greeting = template.format(phrase=initial_greeting)
                except (KeyError, ValueError, IndexError):
                    greeting = template.replace("{phrase}", initial_greeting)
            else:
                greeting = self.prompts_data.get("greeting", "").format(assistant_name=self.assistant_name, boss_name=self.boss_name)

            print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_CONN}[{self.assistant_name}] Connecting to Gemini Live websocket...{_R}")
            if self.protect_initial_greeting or self.adaptive_greeting:
                self.greeting_in_progress = True
                self.greeting_started_time = time.time()
                self.greeting_audio_received = False

            await self._settle_routing()
            self._note_self_interrupt()

            self.greeting_started_time = time.time()
            await session.send_realtime_input(text=greeting)
            self._greeting_sent = True
            self.greeting_points_pending = bool(self.adaptive_greeting and initial_greeting)
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_OK}[{self.assistant_name}] Connected. Conversation started"
                  f"{' (adaptive greeting: ' + self.greeting_phrase_source + ')' if self.adaptive_greeting and initial_greeting else ''}.{_R}")
        else:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_OK}[{self.assistant_name}] Live connection {self._live_reconnects + 1} is up. The conversation goes on.{_R}", flush=True)

        while self.running:
            if self._pending_cancel_check is not None:
                if not self.farewell_pending or self.hanging_up:
                    self._pending_cancel_check = None
                elif time.time() - self._pending_cancel_check[0] >= FAREWELL_CANCEL_DEFER_SECONDS:
                    _, deferred_text = self._pending_cancel_check
                    self._pending_cancel_check = None
                    self._cancel_pending_farewell(f"the caller did not close the conversation: '{deferred_text}'")

            if self.farewell_pending and not self.hanging_up and self._pending_cancel_check is None:
                if time.time() < self._farewell_caller_speech_until:
                    self.farewell_drained_since = 0.0   # The caller was heard speaking: the transcription decides, not the silence
                elif self.is_playback_drained():
                    farewell_in_turn = self._is_farewell(self._asst_turn_text)
                    grace_needed = (
                        FAREWELL_CONFIRMED_GRACE_SECONDS
                        if (self._closing_vote is True and (self._hangup_tool_seen or farewell_in_turn))
                        else self.farewell_grace_seconds
                    )
                    if self.farewell_drained_since <= 0.0:
                        self.farewell_drained_since = time.time()
                    elif time.time() - self.farewell_drained_since >= grace_needed:
                        farewell_remembered = self._caller_spoke_since_intent and self._is_farewell(self._intent_text)
                        newer_turn = self._asst_turn_start_time > self._intent_time + 1.0   # a NEW assistant turn, not the goodbye's own
                        if not (self._hangup_tool_seen or farewell_in_turn or farewell_remembered):
                            self._cancel_pending_farewell("the farewell no longer stands in the full turn")
                        elif not farewell_in_turn and (newer_turn or "?" in self._asst_turn_text):
                            # The last thing the assistant said is a question or an answer, not a goodbye: it expects the caller
                            self._cancel_pending_farewell("the conversation went on after the goodbye request")
                        elif self._closing_vote is False:
                            # Silence is not a goodbye when the caller only mentioned / tested a goodbye or still has a request.
                            self._farewell_veto_time = time.time()
                            self._cancel_pending_farewell("the text model says the caller has not closed the conversation")
                        else:
                            self._commit_farewell_hangup("no caller reply after the farewell")
                else:
                    self.farewell_drained_since = 0.0

            if self.hanging_up:
                if self.hangup_triggered_time <= 0.0:
                    self.hangup_triggered_time = time.time()
                if self.is_playback_drained() or time.time() - self.hangup_triggered_time > HANGUP_MAX_WAIT_SECONDS:
                    print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_INFO}[HANGUP] Final goodbye audio finished playing. Cutting call.{_R}")
                    self.hangup_call()
                    await asyncio.sleep(0.5)
                    self.running = False
                    break

            if self.currently_playing:
                self.last_user_spoke_time = time.time()

            if not self.mic_node_active:
                self.last_user_spoke_time = time.time()
                if self.current_wait_start > 0:
                    self.current_wait_start = time.time()

            if not self.hanging_up:
                silence_threshold = self.category_wait_seconds if (self.on_hold or self.priority_call) else SILENCE_PROMPT_SECONDS
                time_without_user = time.time() - self.last_user_spoke_time
                total_hold_time = self.accumulated_wait_time + (time.time() - self.current_wait_start if self.on_hold and self.current_wait_start > 0 else 0)
                call_elapsed = (time.time() - self.call_start_time) if self.call_start_time > 0 else 0.0

                if self.call_limit_notice_time <= 0.0 and call_elapsed > CALL_MAX_TOTAL_SECONDS:
                    # Maximum length of a call: it overrides hold, category and silence settings and nothing the caller says cancels it
                    self.call_limit_notice_time = time.time()
                    self.log_system_message(f"Maximum call length ({int(CALL_MAX_TOTAL_SECONDS // 60)} mins) reached. Announcing the end of the call...", "⚠")
                    self._note_self_interrupt()
                    await session.send_realtime_input(text=self.prompts_data.get("call_time_limit", ""))
                elif self.call_limit_notice_time > 0.0:
                    if time.time() - self.call_limit_notice_time > CALL_LIMIT_GRACE_SECONDS:
                        self.hanging_up = self.forced_goodbye_active = self.hangup_triggered = True
                        self.hangup_reason = "completed"
                        self.log_system_message("Maximum call length reached. Forcing hangup...", "❌")
                        self._note_self_interrupt()
                        await session.send_realtime_input(text=self.prompts_data.get("silence_grace_end", ""))
                elif self.waiting_definitive_cut:
                    if time.time() - self.cut_warning_time > SILENCE_GRACE_SECONDS:
                        self.hanging_up = self.forced_goodbye_active = self.hangup_triggered = True
                        self.hangup_reason = "completed"
                        self.log_system_message("Grace period exhausted. Forcing hangup...", "❌")
                        self._note_self_interrupt()
                        await session.send_realtime_input(text=self.prompts_data.get("silence_grace_end", ""))

                elif self.on_hold and total_hold_time > HOLD_MAX_TOTAL_SECONDS and not self.waiting_definitive_cut:
                    self.waiting_definitive_cut = True
                    self.cut_warning_time = time.time()
                    self.log_system_message(f"Maximum accumulated hold time ({int(HOLD_MAX_TOTAL_SECONDS // 60)} mins) exceeded. Starting 15s grace warning...", "⚠")
                    self._note_self_interrupt()
                    await session.send_realtime_input(text=self.prompts_data.get("silence_grace_start", ""))

                elif time_without_user > silence_threshold and not self.hello_question_sent and not self.waiting_definitive_cut:
                    self.log_system_message(f"{int(silence_threshold)}s without response. Asking if someone is there...", "⏳")
                    self.hello_question_sent = True
                    self.last_user_spoke_time = time.time()
                    self._note_self_interrupt()
                    await session.send_realtime_input(text=self.prompts_data.get("hello_question", ""))

                elif self.hello_question_sent and not self.waiting_definitive_cut and time_without_user > SILENCE_AFTER_PROMPT_SECONDS:
                    self.waiting_definitive_cut = True
                    self.cut_warning_time = time.time()
                    self.last_user_spoke_time = time.time()
                    self.log_system_message("Continued silence. Starting 15s grace period...", "⏳")
                    self._note_self_interrupt()
                    await session.send_realtime_input(text=self.prompts_data.get("silence_grace_start", ""))

            self.flush_transcription_db()
            self._flush_pending_alternatives()
            self._log_playback_stats()
            try:
                msg = await asyncio.wait_for(session._receive(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            except Exception as receive_error:
                self._live_end_reason = repr(receive_error)
                self.dbg.log("live_receive_ended", reason=self._live_end_reason)
                break

            if getattr(msg, "tool_call", None):
                function_responses = []
                for fc in msg.tool_call.function_calls:
                    decision = self.policy_engine.evaluate({"name": fc.name, "args": dict(fc.args)}, self.last_call_json, self.words_data.get("cut_words", []) + self.words_data.get("greeting_farewell_words", []))
                    self.dbg.log("tool_call", name=fc.name, args=dict(fc.args), decision=decision.status, reason=getattr(decision, "reason", ""), state=self._state_snapshot())
                    if decision.status == "allow":
                        if fc.name == "hangup":
                            self._pending_hangup_calls.append((fc.id, fc.name))
                            self._request_hangup_from_tool()
                        elif fc.name == "save_message":
                            self.save_to_db(fc.args.get("caller_name"), fc.args.get("message_text"))
                            function_responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"ok": True}))
                    else:
                        print(f"\n\n{_C_WARN}[{get_timestamp()}] {ICON_INFO}[SECURITY POLICY]: Action '{fc.name}' denied. Reason: {decision.reason}{_R}")
                        function_responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"ok": False, "error": f"Action denied by security policy: {decision.reason}"}))
                if function_responses:
                    await session.send_tool_response(function_responses=function_responses)

            if getattr(msg, "go_away", None):
                self.dbg.log("go_away", info=str(msg.go_away))
                print(f"{_C_MUTED}[{get_timestamp()}] [Live] Gemini Live announced that this connection closes soon (time left: {getattr(msg.go_away, 'time_left', '?')}). The call goes on over a new connection.{_R}", flush=True)
            resume_update = getattr(msg, "session_resumption_update", None)
            if resume_update is not None and getattr(resume_update, "resumable", False) and getattr(resume_update, "new_handle", None):
                self._live_resume_handle = str(resume_update.new_handle)

            sc = getattr(msg, "server_content", None)
            if sc:
                if getattr(sc, "interrupted", False):
                    self._on_model_interrupted()
                for _event_flag in ("turn_complete", "generation_complete"):
                    if getattr(sc, _event_flag, False):
                        self.dbg.log(_event_flag)
                if getattr(sc, "generation_complete", False):
                    self._finish_marker_turn()
                if getattr(sc, "turn_complete", False):
                    self.assistant_turns_done += 1
                    self._reset_turn_tracking()
                if getattr(sc, "turn_complete", False) and self.greeting_points_pending:
                    await self._check_greeting_points(session)
                if getattr(sc, "turn_complete", False) and self.noise_warning_enabled and not self._noise_warning_sent:
                    await self._check_noise_warning(session)
                itx = getattr(sc, "input_transcription", None)
                if itx and itx.text and self.hanging_up and getattr(self, "hangup_triggered", False):
                    itx = None

                if itx and getattr(itx, "text", None):
                    raw_itx_text = itx.text
                    cleaned_caller_txt = self._strip_assistant_echo_from_input(itx.text)
                    echo_changed = (cleaned_caller_txt != raw_itx_text)
                    cleaned_caller_txt = re.sub(r"<[^<>\n]{1,40}>", "", cleaned_caller_txt or "")
                    cleaned_caller_txt = self._strip_foreign_words(cleaned_caller_txt)
                    drop_reason = ""
                    if not cleaned_caller_txt:
                        drop_reason = "empty_after_cleaning"
                    elif not self.is_valid_text(cleaned_caller_txt):
                        drop_reason = "invalid_text"
                    elif self._is_transcription_noise(cleaned_caller_txt):
                        drop_reason = "transcription_noise"
                    if self.dbg.enabled:
                        self.dbg.log("in_tx", raw=raw_itx_text, clean=cleaned_caller_txt, echo_stripped=echo_changed, dropped=drop_reason or None, state=self._state_snapshot())
                    if drop_reason:
                        self._show_filtered_turn(raw_itx_text, drop_reason)
                        itx = None
                    else:
                        if re.sub(r"\W+", "", raw_itx_text) != re.sub(r"\W+", "", cleaned_caller_txt):
                            self._show_filtered_turn(raw_itx_text, "original text before cleaning")
                        itx.text = cleaned_caller_txt

                if itx and getattr(itx, "text", None):
                    self.last_user_spoke_time = time.time()
                    self._noise_register_caller_speech(itx.text)
                    self.hello_question_sent = False
                    self._in_angle_tag = False
                    suspect_echo = self._itx_is_suspect_echo(itx.text)
                    if suspect_echo:
                        self.dbg.log("in_tx_suspect_echo", text=itx.text, state=self._state_snapshot())
                        print(f"{_C_MUTED}[{get_timestamp()}] [echo?] Heard while the assistant was speaking and it looks like her own voice: not used for decisions.{_R}", flush=True)
                    else:
                        now_c = time.time()
                        if self._is_wait_request(itx.text):
                            self._last_wait_request_time = now_c

                    # The caller's line goes first, so the state messages it causes (hold, goodbye, priority) come after it
                    entering_hold = self.on_hold
                    dismiss_turn = entering_hold and (suspect_echo or not self._check_wait_return(itx.text))
                    if not dismiss_turn:
                        ts = get_timestamp()
                        prefix = "> " if entering_hold else ""
                        print(f"\n\n{_C_MUTED}{prefix}[{ts}]{_R} {_C_AUDIO}{ICON_USER_STR}{itx.text}{_R}")
                        self.accumulated_transcript += f"\n\n🗣 [{ts}]: {itx.text}"
                        self.last_speaker = None
                        self._register_caller_line(ts, itx.text)
                        self.update_transcription_db()

                        if self.final_transcription_mode == "realtime" and len(self.user_turn_audio) > 0:
                            cloned_audio = list(self.user_turn_audio)
                            self.user_turn_audio.clear()
                            asyncio.create_task(self.heal_transcription_whisper(cloned_audio, itx.text, ts, suspect_echo))
                        else:
                            self.user_turn_audio.clear()

                        self._check_priority_keywords(itx.text, "gemini")

                    if self.farewell_pending and not suspect_echo:
                        self._farewell_caller_speech_until = 0.0   # The transcription of the caller who was heard speaking arrived: it decides now
                        if self._is_farewell(itx.text, fuzzy=True):
                            self._pending_cancel_check = None
                            self._commit_farewell_hangup("caller also said goodbye")
                        elif not self._is_farewell_ack(itx.text):
                            if len(fold_text(itx.text).split()) <= 2 and (self.online is not None or self.final_transcription_mode == "realtime" or self._closing_vote is True):
                                self._pending_cancel_check = (time.time(), itx.text)
                                self.farewell_drained_since = 0.0
                            else:
                                self._pending_cancel_check = None
                                self._cancel_pending_farewell(f"the caller did not close the conversation: '{itx.text}'")
                        else:
                            # Only an acknowledgement ('vale', 'no, nada'): the goodbye stands, but the silence time starts again
                            self._pending_cancel_check = None
                            self._caller_spoke_since_intent = True
                            self._intent_text = self._asst_turn_text or self._intent_text
                            self.farewell_drained_since = 0.0
                    self._asst_turn_text = ""

                    if self.waiting_definitive_cut:
                        print(f"\n\n{_C_WARN}[{get_timestamp()}] {ICON_CONN}[SYSTEM]: Interruption during grace period. Cancelling hangup...{_R}")
                        self.waiting_definitive_cut = False

                    just_activated_hold = False

                    if not self.hanging_up and not self.on_hold and not suspect_echo:
                        user_safe_text = itx.text.lower()
                        for iw in self.words_data.get("ignore_hold_words", []):
                            user_safe_text = user_safe_text.replace(iw.lower(), "")

                        if self._matches_any_phrase(user_safe_text, self._caller_hold_phrases(), fuzzy=True):
                            self.on_hold = True
                            just_activated_hold = True
                            self.current_wait_start = self.last_user_spoke_time = time.time()
                            self.last_speaker = None
                            self.log_system_message(f"Hold activated by caller. Silencing inactivity (Limit {int(self.category_wait_seconds)}s).", "⏳")
                            self.log_decision("hold", gemini="-", text=itx.text, result="activated", detail="caller keyword")

                    if self.on_hold:
                        if not just_activated_hold:
                            user_safe_text = itx.text.lower()
                            for iw in self.words_data.get("ignore_hold_words", []):
                                user_safe_text = user_safe_text.replace(iw.lower(), "")

                            if self._matches_any_phrase(user_safe_text, self._caller_hold_phrases(), fuzzy=True):
                                now = time.time()
                                self.last_user_spoke_time = now
                                if now - getattr(self, "last_renewal_printed_time", 0) > 1.5:
                                    self.last_renewal_printed_time = now
                                    self.log_system_message(
                                        self.words_data.get("hold_renewed_caller", "⏳ [SYSTEM]: Wait time renewed by caller request (Limit: {limit}s).").format(limit=int(self.category_wait_seconds)),
                                        "⏳"
                                    )

                            if dismiss_turn:
                                ts = get_timestamp()
                                self._show_filtered_turn(itx.text, "on hold: possible echo of the assistant" if suspect_echo else "on hold: no return keyword")
                                self._hold_note_dismissed_caller_turn(itx.text)
                                if not suspect_echo:
                                    self._spawn(self._semantic_resolve_resume())
                                self.dbg.log("hold_dismissed_turn", text=itx.text)
                                if self.final_transcription_mode == "realtime" and len(self.user_turn_audio) > 0:
                                    cloned_audio = list(self.user_turn_audio)
                                    self.user_turn_audio.clear()
                                    asyncio.create_task(self.heal_transcription_whisper(cloned_audio, itx.text, ts, suspect_echo))
                                else:
                                    self.user_turn_audio.clear()
                                itx = None
                            elif not self._matches_any_phrase(user_safe_text, self._caller_hold_phrases(), fuzzy=True):
                                self.log_system_message("Return from hold detected. Resuming conversation...", "⏳")
                                self.log_decision("hold", gemini="-", text=itx.text, result="ended", detail="return keyword")
                                self.on_hold = False
                                if self.current_wait_start > 0:
                                    self.accumulated_wait_time += (time.time() - self.current_wait_start)
                                self.current_wait_start = 0.0


                model_turn = getattr(sc, "model_turn", None)
                if model_turn:
                    for part in model_turn.parts:
                        try:
                            inline_data = getattr(part, "inline_data", None)
                            if inline_data and isinstance(getattr(inline_data, "data", None), bytes):
                                self.greeting_audio_received = True
                                self._turn_note_start()
                                if self.assistant_turns_done == 0:
                                    self._greeting_audio_bytes += len(inline_data.data)
                                target_byte_idx = int((time.time() - self.call_start_time) * 24000) * 2
                                current_len = len(self.recording_buffer_wav)
                                if current_len < target_byte_idx:
                                    self.recording_buffer_wav.extend(b"\x00" * (target_byte_idx - current_len))
                                self.recording_buffer_wav.extend(inline_data.data)
                                self.audio_out_queue.put(inline_data.data)
                                self._pb_in_bytes += len(inline_data.data)
                                self._monitor_write(self.asst_pacat, inline_data.data)
                                self.last_chunk_audio_time = time.time()
                        except Exception:
                            pass

                otx = getattr(sc, "output_transcription", None)
                if otx and getattr(otx, "text", None):
                    self.user_turn_audio.clear()
                    self.dbg.log("out_tx", raw=otx.text)
                    self._turn_note_start()
                    self._turn_raw_chars += len(otx.text.strip())
                    self._turn_raw_text = (self._turn_raw_text + otx.text)[-80:]
                    tag_stripped = self._strip_streamed_angle_tags(otx.text)
                    clean_otx = clean_ai_text(tag_stripped) if tag_stripped else ""
                    if clean_otx and self._is_assistant_placeholder(clean_otx):
                        # Placeholder utterance (e.g. "..." or "Nothing" or "<no speech detected>"): keep it out of the transcript and the memory
                        clean_otx = ""
                    if clean_otx:
                        self._turn_real_chars += len(clean_otx)
                        if self.assistant_turns_done == 0:
                            self._greeting_turn_text = (self._greeting_turn_text + " " + clean_otx).strip()
                        elif self.greeting_points_pending and self.greeting_interrupted_time > 0:
                            self._greeting_after_text = (self._greeting_after_text + " " + clean_otx).strip()
                        clean_norm = re.sub(r"[^\w\s]", "", clean_otx.lower()).strip()
                        now = time.time()
                        self.recent_asst_phrases = [p for p in self.recent_asst_phrases if now - p[1] < 18.0]
                        if len(clean_norm.split()) >= 3:
                            if any(clean_norm == p[0] and (now - p[1] < 4.0) for p in self.recent_asst_phrases):
                                self.dbg.log("out_tx_duplicate", text=clean_otx)
                                continue
                            self.recent_asst_phrases.append((clean_norm, now, clean_otx))

                        force_new_timestamp = (time.time() - self.last_asst_text_time > 4.0)
                        self.last_asst_text_time = time.time()

                        prefix = "> " if self.on_hold else ""
                        if self.last_speaker != self.assistant_name.lower() or force_new_timestamp:
                            ts_asst = get_timestamp()
                            print(f"\n\n{_C_MUTED}{prefix}[{ts_asst}]{_R} {_C_CONN}{ICON_ASST}{clean_otx}{_R}", end="", flush=True)
                            self.accumulated_transcript += f"\n\n📞 [{ts_asst}]: {clean_otx}"
                            self.last_speaker = self.assistant_name.lower()
                        else:
                            print(f"{_C_CONN}{clean_otx}{_R}", end="", flush=True)
                            self.accumulated_transcript += clean_otx

                        self.update_transcription_db()

                        now_chunk = time.time()
                        if now_chunk - self._asst_chunk_last_time < 2.5:
                            self._asst_chunk_buffer += " " + clean_otx
                        else:
                            self._asst_chunk_buffer = clean_otx
                        self._asst_chunk_last_time = now_chunk
                        eval_text = self._asst_chunk_buffer.lower()

                        safe_eval_text = eval_text
                        for iw in self.words_data.get("ignore_hold_words", []):
                            safe_eval_text = safe_eval_text.replace(iw.lower(), "")

                        if (self.on_hold and self._matches_any_phrase(safe_eval_text, self.words_data.get("hold_words", []))
                                and self._hold_acceptance_allowed(HOLD_RENEW_WINDOW_SECONDS)):
                            now = time.time()
                            self.last_user_spoke_time = now
                            if now - getattr(self, "last_renewal_printed_time", 0) > 1.5:
                                self.last_renewal_printed_time = now
                                self.log_system_message(
                                    self.words_data.get("hold_renewed_assistant", "⏳ [SYSTEM]: Wait time renewed by assistant response (Limit: {limit}s).").format(limit=int(self.category_wait_seconds)),
                                    "⏳"
                                )

                        now_turn = time.time()
                        if now_turn - self._asst_turn_last_time < ASSISTANT_TURN_GAP_SECONDS and self._asst_turn_text:
                            self._asst_turn_text += " " + clean_otx
                        else:
                            self._asst_turn_text = clean_otx
                            self._asst_turn_start_time = now_turn
                        self._asst_turn_last_time = now_turn
                        self._register_hold_exchange()

                        # The farewell is judged on the whole assistant turn (not only the latest chunk): the clause that
                        # holds the farewell word can still grow into an explanation or a denial in later chunks.
                        farewell_now = self._is_farewell(self._asst_turn_text)
                        if (farewell_now and not self.hangup_triggered and not self.farewell_pending and not self.waiting_definitive_cut
                                and not self.hello_question_sent and time.time() - self._farewell_veto_time >= FAREWELL_VETO_SECONDS):
                            self.farewell_pending = True
                            self.farewell_drained_since = 0.0
                            self._farewell_caller_speech_until = 0.0
                            self._pending_cancel_check = None
                            self._closing_vote = None
                            self._caller_spoke_since_intent = False
                            self._intent_text = self._asst_turn_text
                            self._intent_time = time.time()
                            self._spawn(self._semantic_resolve_closing())
                            print(f"\n\n{_C_WARN}[{get_timestamp()}] {ICON_INFO}[HANGUP] Goodbye detected in assistant text. Waiting for the audio to finish and the caller's reply...{_R}")
                        elif self.farewell_pending and not self.hanging_up:
                            if not farewell_now and (not self._hangup_tool_seen or self._caller_spoke_since_intent):
                                self._cancel_pending_farewell("farewell word is part of an explanation or was denied" if not self._hangup_tool_seen
                                                              else "the assistant went on with the conversation after the caller reacted")
                            elif self._matches_any_phrase(eval_text, self.words_data.get("cancel_goodbye_phrases", [])) and not self._is_farewell(eval_text):
                                self._cancel_pending_farewell("assistant asked if there is anything else")

                        if self.hanging_up and self.hangup_source == "cut_words":
                            cancel_phrases = self.words_data.get("cancel_goodbye_phrases", [])
                            has_goodbye = self._is_farewell(eval_text)
                            has_cancel = self._matches_any_phrase(eval_text, cancel_phrases)
                            if has_cancel and not has_goodbye:
                                self.hanging_up = self.hangup_triggered = False
                                self.hangup_triggered_time = 0.0
                                self.hangup_source = ""
                                self._asst_chunk_buffer = ""
                                print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_CONN}[SYSTEM]: Cancel-goodbye phrase detected without goodbye word. Cancelling hangup...{_R}")

                        assistant_hold_phrase = (not self.hanging_up and not self.on_hold
                                                 and self._matches_any_phrase(safe_eval_text, self.words_data.get("hold_words", [])))
                        if assistant_hold_phrase and not self._hold_acceptance_allowed():
                            self._note_hold_phrase_without_request()
                            assistant_hold_phrase = False
                        if assistant_hold_phrase:
                            self.on_hold = True
                            self.current_wait_start = self.last_user_spoke_time = time.time()
                            self.last_speaker = None
                            self.log_decision("hold", gemini="assistant accepted a wait", text="the caller asked to wait", result="activated", detail="assistant phrase after a caller request")
                            if self.category_wait_seconds < 60.0:
                                self.log_system_message(f"{self.assistant_name} accepted short hold ({int(self.category_wait_seconds)}s). Sending time limit warning...", "⏳")
                                self._note_self_interrupt()
                                await session.send_realtime_input(text=self.prompts_data.get("hold_reminder", "").format(wait_seconds=int(self.category_wait_seconds)))
                            else:
                                self.log_system_message(f"{self.assistant_name} accepted hold. Silencing inactivity (Limit {int(self.category_wait_seconds)}s).", "⏳")

    async def transcribe_file_whisper(self, wav_path: str) -> str:
        model_path = os.path.join(BASE_DIR, "models", f"ggml-{self.whisper_full_model}.bin")
        if not WHISPER_BIN or not os.path.exists(WHISPER_BIN) or not os.path.exists(model_path):
            return ""
        try:
            proc = await asyncio.create_subprocess_exec(
                WHISPER_BIN, "-l", WHISPER_AUTO_LANGUAGE if self.bilingual else self.current_lang.split("-")[0], "-t", "4", "-m", model_path, "-f", wav_path,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
            )
            stdout, _ = await proc.communicate()
            if stdout:
                return clean_whisper_output(stdout.decode("utf-8", errors="ignore"))
        except Exception:
            pass
        return ""

    async def correct_transcript_with_whisper(self, raw_whisper: str) -> str:
        template = self.assistant_data.get("transcript_fix_whisper_prompt") or (
            "We have two transcriptions of a call held in the language with code {lang}:\n1. LIVE TRANSCRIPT (📞 correct, 🗣 may have noise).\n2. RAW WHISPER (🗣 only).\n"
            "Task: correct only the 🗣 lines of the LIVE TRANSCRIPT using RAW WHISPER. Return one line for each 🗣 line, in the same order, without adding or removing any, in this exact format (without the < > signs): 🗣 [HH:MM:SS]: [Live]: live text | [Final ASR]: corrected text\n"
            "Write everything in the call language and treat words in any other language as noise. If noise, write [Noise Filtered]. Output ONLY those lines, without explanations.\n"
            "LIVE TRANSCRIPT:\n{live_transcript}\n\nRAW WHISPER:\n{raw_whisper}"
        )
        prompt = template.replace("{lang}", self.current_lang).replace("{live_transcript}", self.accumulated_transcript).replace("{raw_whisper}", raw_whisper)
        try:
            resp = await asyncio.to_thread(generate_text_sync, self.client_text, self.model_text, prompt, build_text_config(self.model_text))
            return extract_response_text(resp, default=self.accumulated_transcript)
        except Exception:
            return self.accumulated_transcript

    async def correct_transcript_with_gemini_audio(self, wav_path: str, model_override: Optional[str] = None) -> str:
        try:
            model_to_use = model_override if model_override else self.model_text
            with open(wav_path, "rb") as f:
                audio_bytes = f.read()
            audio_mime = "audio/mp3" if wav_path.lower().endswith(".mp3") else "audio/wav"
            template = self.assistant_data.get("transcript_fix_audio_prompt") or (
                "Task: the call is held in the language with code {lang}. Listen to the audio and correct only the 🗣 lines of the LIVE TRANSCRIPT.\nReturn one line for each 🗣 line, in the same order, without adding or removing any, in this exact format (without the < > signs): 🗣 [HH:MM:SS]: [Live]: live text | [Final ASR]: corrected text\n"
                "Write everything in the call language and treat words in any other language as noise. If noise, write [Noise Filtered]. Output ONLY those lines, without explanations.\nLIVE TRANSCRIPT:\n{live_transcript}"
            )
            prompt = template.replace("{lang}", self.current_lang).replace("{live_transcript}", self.accumulated_transcript)
            resp = await asyncio.to_thread(generate_text_sync, self.client_text, model_to_use,
                                           [types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime), prompt], build_text_config(model_to_use))
            return extract_response_text(resp, default=self.accumulated_transcript)
        except Exception:
            return self.accumulated_transcript

    async def post_process_call(self) -> None:
        if not getattr(self, "answered_call", False):
            contact_match = match_contact_rule(self.caller_number, self.spam_data)
            final_tag = (contact_match or {}).get("tag", "").strip() or self.labels_data.get("general", "GENERAL")
            client_n = (contact_match or {}).get("note", "").strip()
            unanswered_base_tag = self.labels_data.get("general", "GENERAL")
            unanswered_trans = f"❌ [{get_timestamp()}]: [SYSTEM]: {UNANSWERED_CALL_MARKER}"
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute(
                "UPDATE calls SET duration=0, tag=?, client_name=?, base_tag=?, base_client_name='', transcript=?, audio_path='', client_audio_path='', summary='' WHERE id=?",
                (final_tag, client_n, unanswered_base_tag, unanswered_trans, self.call_id)
            )
            conn.commit()
            conn.close()
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Post-Processing] Unanswered call recorded.{_R}")
            return

        print(f"\n{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Post-Processing] Saving recordings, generating summary, and evaluating categories...{_R}")

        caller_pcm_raw = b"".join(self.caller_recording_buffer) if self.caller_recording_buffer else b""
        asst_pcm_raw = bytes(self.recording_buffer_wav)
        
        self.caller_recording_buffer = []
        self.recording_buffer_wav = bytearray()
        self.user_turn_audio.clear()

        client_pcm_snapshot = caller_pcm_raw
        if self._total_mic_silence_injected > 0:
            print(f"{_C_AUDIO}[{get_timestamp()}] {ICON_INFO}[Audio] Silence inserted into the caller track: {self._total_mic_silence_injected:.1f}s{_R}")

        if caller_pcm_raw:
            try:
                await asyncio.to_thread(save_pcm_recording, self.client_recording_path, caller_pcm_raw, 16000, 1)
            except Exception as e:
                print(f"{_C_WARN}[{get_timestamp()}] Error saving caller audio: {e}{_R}")

        if caller_pcm_raw and asst_pcm_raw:
            try:
                if self.first_mic_time > 0 and self.call_start_time > 0:
                    mic_offset_bytes = int(max(0.0, self.first_mic_time - self.call_start_time) * 16000) * 2
                    if mic_offset_bytes > 0:
                        caller_pcm_raw = (b"\x00" * mic_offset_bytes) + caller_pcm_raw

                caller_pcm = await asyncio.to_thread(upsample_16k_to_24k, caller_pcm_raw)   # Worker thread: the main loop must stay free to answer the next call

                max_len = max(len(caller_pcm), len(asst_pcm_raw))
                if len(caller_pcm) < max_len:
                    caller_pcm += b"\x00" * (max_len - len(caller_pcm))
                if len(asst_pcm_raw) < max_len:
                    asst_pcm_raw += b"\x00" * (max_len - len(asst_pcm_raw))

                stereo_pcm = interleave_to_stereo(caller_pcm, asst_pcm_raw)
                await asyncio.to_thread(save_pcm_recording, self.recording_path, stereo_pcm, 24000, 2)
                print(f"{_C_AUDIO}[{get_timestamp()}] {ICON_OK}[Audio] Call synchronized stereo recording saved: {self.recording_path}{_R}")
            except Exception as e:
                print(f"{_C_WARN}[{get_timestamp()}] Error mixing stereo audio: {e}{_R}")
        elif asst_pcm_raw:
            try:
                await asyncio.to_thread(save_pcm_recording, self.recording_path, asst_pcm_raw, 24000, 1)
            except Exception as e:
                print(f"{_C_WARN}[{get_timestamp()}] Error saving assistant audio: {e}{_R}")

        if not getattr(self, "hangup_message_appended", False):
            self.hangup_message_appended = True
            if getattr(self, "hangup_triggered", False):
                lbl = (
                    self.words_data.get("call_spam", "❌ [SYSTEM]: Call automatically hung up due to network SPAM detection.")
                    if getattr(self, "hangup_reason", "completed") == "spam"
                    else self.words_data.get("call_finished", "❌ [SYSTEM]: Call successfully finished and saved.")
                )
            else:
                lbl = self.words_data.get("call_finished", "❌ [SYSTEM]: Call disconnected by caller and saved.")

            clean_lbl = lbl.replace("❌ [SYSTEM]:", "").replace("❌", "").replace("[SYSTEM]:", "").replace("❌ [SISTEMA]:", "").replace("[SISTEMA]:", "").strip()
            self.accumulated_transcript += f"\n\n❌ [{get_timestamp()}]: [SYSTEM]: {clean_lbl}"

        final_trans = re.sub(r"\[SYSTEM\]:\s*.*?-\s*Call Connected\.", "[SYSTEM]: Call Connected.", self.accumulated_transcript)

        try:
            await asyncio.to_thread(self.execute_blocking_generate_content, final_trans)
        except Exception as e:
            print(f"{_C_ERR}[Post-Processing] Final state extraction failed: {e}{_R}")

        caller_type = self.last_call_json.get("caller_type", "unknown")
        max_spam_score = max(self.last_call_json.get("risk_score", 0), self.network_spam_score)
        call_summary = str(self.last_call_json.get("summary", "") or "").strip()
        if self.analysis_failed and not call_summary:
            message_key = "analysis_invalid_message" if self.analysis_format_error else "analysis_unavailable_message"
            call_summary = str(self.assistant_data.get(message_key, "")).strip()

        if self.final_transcription_mode == "whisper_final" and os.path.exists(self.client_recording_path):
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Post-Processing] Running Whisper.cpp on caller audio...{_R}")
            tmp_whisper_wav = f"/tmp/whisper_final_{str(uuid.uuid4())[:8]}.wav"
            try:
                await asyncio.to_thread(save_pcm_recording, tmp_whisper_wav, client_pcm_snapshot, 16000, 1)
                raw_whisper = await self.transcribe_file_whisper(tmp_whisper_wav)
            finally:
                if os.path.exists(tmp_whisper_wav):
                    os.remove(tmp_whisper_wav)
            if raw_whisper:
                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Post-Processing] Aligning with {self.model_text}...{_R}")
                final_trans = merge_end_of_call_text(final_trans, await self.correct_transcript_with_whisper(raw_whisper),
                                                     f"Whisper.cpp {self.whisper_full_model} (end of call)")
        elif self.final_transcription_mode == "gemini_final" and os.path.exists(self.client_recording_path):
            if model_family(self.model_text) == "gemma":
                audio_model = next((str(option["id"]) for option in MODEL_CATALOG.get("text", {}).get("options", []) if option.get("audio")), default_text_model())
                print(f"{_C_WARN}[Post-Processing] Gemma models do not support native audio parsing. Falling back to {audio_model}...{_R}")
                final_trans = merge_end_of_call_text(
                    final_trans, await self.correct_transcript_with_gemini_audio(self.client_recording_path, model_override=audio_model),
                    f"{audio_model} (end of call)")
            else:
                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Post-Processing] Running {self.model_text} Audio alignment...{_R}")
                final_trans = merge_end_of_call_text(final_trans, await self.correct_transcript_with_gemini_audio(self.client_recording_path),
                                                     f"{self.model_text} (end of call)")

        contact_match = match_contact_rule(self.caller_number, self.spam_data)
        custom_contact_tag = (contact_match or {}).get("tag", "").strip()

        # Label chosen by the analysis of the call. It is saved as base_tag: the label the call goes back to when a
        # contact rule with a custom tag is removed or its tag is cleared in the Web GUI.
        if caller_type == "spam" or max_spam_score >= SPAM_SCORE_THRESHOLD or self.last_call_json.get("private_data_requested", False):
            analysis_tag = self.labels_data.get("spam", "SPAM")
        elif self.priority_call:
            analysis_tag = self.labels_data.get("priority", "PRIORITY")
        elif caller_type == "friend_family":
            analysis_tag = self.labels_data.get("personal", "PERSONAL")
        elif caller_type == "work":
            analysis_tag = self.labels_data.get("work", "WORK")
        elif caller_type == "commercial":
            analysis_tag = self.labels_data.get("spam", "SPAM")
        else:
            analysis_tag = self.labels_data.get("general", "GENERAL")
        final_tag = custom_contact_tag or analysis_tag

        client_n = self.last_call_json.get("caller_name", "")
        comp_n = self.last_call_json.get("company", "")
        if client_n.lower() in ["unknown", "null", "none"]:
            client_n = ""
        if comp_n.lower() in ["unknown", "null", "none"]:
            comp_n = ""
        analysis_client_name = client_n   # Name heard by the AI; the contact note only fills in when there is none
        if not client_n and (contact_match or {}).get("note"):
            client_n = contact_match["note"]

        duration_sec = max(0, int(time.time() - self.call_start_time))
        client_rec_val = self.client_recording_path if os.path.exists(self.client_recording_path) else ""
        rec_val = self.recording_path if os.path.exists(self.recording_path) else ""

        translated_json = ""
        try:
            translated_json = await asyncio.to_thread(self.translate_call_to_main_language, final_trans)
        except Exception as translation_failure:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Post-Processing] Translation skipped: {translation_failure}{_R}")

        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        conn.execute(
            "UPDATE calls SET duration=?, tag=?, client_name=?, base_tag=?, base_client_name=?, company=?, transcript=?, spam_score=?, audio_path=?, client_audio_path=?, summary=?, transcript_translated=? WHERE id=?",
            (duration_sec, final_tag, client_n, analysis_tag, analysis_client_name, comp_n, final_trans, max_spam_score, rec_val, client_rec_val, call_summary, translated_json, self.call_id)
        )
        conn.commit()
        conn.close()
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[Post-Processing] Complete. Tagged as: {final_tag}{_R}")

    def translate_call_to_main_language(self, final_trans: str) -> str:
        """When the caller spoke another language than the main one, translates the lines of the conversation and the messages left
        by the caller into the main language with the text model. The messages are saved translated (message_original keeps what the
        assistant wrote). Returns the JSON for calls.transcript_translated ('' when nothing was translated). Any failure leaves the
        original texts as they are."""
        if not knob_bool("translate_foreign_calls", True):
            return ""
        prompt_template = str(self.prompts_data.get("translation_prompt", "")).strip()
        language_name = str(self.assistant_data.get("main_language_name", "")).strip()
        if not prompt_template or not language_name:
            return ""
        main_code = self.current_lang.split("-")[0].lower()
        caller_code = re.split(r"[-_\s]", str(self.last_call_json.get("caller_language", "") or "").strip().lower())[0]
        if not caller_code or caller_code == main_code or caller_code in TRANSLATION_NO_LANGUAGE_CODES:
            return ""

        line_texts: Dict[str, str] = {}
        line_keys: Dict[str, str] = {}
        seen_keys = set()
        for block in final_trans.split("\n\n"):
            match = re.match(r"^[🗣📞]\s*\[\d{2}:\d{2}:\d{2}\]:\s*(.*)", block.strip(), re.DOTALL)
            if not match:
                continue
            main_text = main_line_text(match.group(1))
            key = translation_key(main_text)
            if not main_text or key in seen_keys:
                continue
            seen_keys.add(key)
            item_id = f"{TRANSLATION_LINE_PREFIX}{len(line_texts) + 1}"
            line_texts[item_id] = main_text
            line_keys[item_id] = key

        message_texts: Dict[str, str] = {}
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            try:
                for message_id, message_text in conn.execute(
                        "SELECT id, message_text FROM messages WHERE call_id=? AND (message_original IS NULL OR message_original='') ORDER BY id", (self.call_id,)).fetchall():
                    if str(message_text or "").strip():
                        message_texts[f"{TRANSLATION_MESSAGE_PREFIX}{message_id}"] = str(message_text).strip()
            finally:
                conn.close()
        except Exception as db_error:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Post-Processing] The messages of the call could not be read for the translation: {db_error}{_R}")

        everything: List[Tuple[str, str]] = list(message_texts.items()) + list(line_texts.items())
        if not everything:
            return ""

        chunk_limit = max(500, knob_int("translation_chunk_chars", int(DEFAULTS["settings"]["translation_chunk_chars"])))
        chunks: List[List[Tuple[str, str]]] = []
        current_chunk: List[Tuple[str, str]] = []
        current_chars = 0
        for item in everything:
            if current_chunk and current_chars + len(item[1]) > chunk_limit:
                chunks.append(current_chunk)
                current_chunk, current_chars = [], 0
            current_chunk.append(item)
            current_chars += len(item[1])
        if current_chunk:
            chunks.append(current_chunk)

        is_gemma = model_family(self.model_text) == "gemma"
        translated: Dict[str, str] = {}
        for chunk in chunks:
            payload = json.dumps([{"id": item_id, "text": text} for item_id, text in chunk], ensure_ascii=False)
            prompt = prompt_template.replace("{language}", language_name).replace("{items}", payload)
            if is_gemma:
                prompt += f"\n\nOUTPUT MUST BE STRICTLY A JSON OBJECT CONFORMING TO THIS SCHEMA:\n{json.dumps(TRANSLATION_SCHEMA, indent=2)}\n\nJSON:\n"
                config = build_text_config(self.model_text)
            else:
                config = build_text_config(self.model_text, TRANSLATION_SCHEMA, permissive_safety=True)
            try:
                response = generate_text_sync(self.client_text, self.model_text, prompt, config)
                parsed = json.loads(clean_json_text(extract_response_text(response, default="{}")))
                returned = parsed.get("items", []) if isinstance(parsed, dict) else parsed
                for entry in returned if isinstance(returned, list) else []:
                    if isinstance(entry, dict) and str(entry.get("id", "")) in dict(chunk) and str(entry.get("text", "") or "").strip():
                        translated[str(entry["id"])] = str(entry["text"]).strip()
            except Exception as translation_error:
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Post-Processing] The translation could not be made ({self.model_text}): {describe_model_error(translation_error)}{_R}")
                break

        lines_result: Dict[str, str] = {}
        for item_id, text in line_texts.items():
            new_text = translated.get(item_id, "")
            if new_text and fold_text(new_text) != fold_text(text):
                lines_result[line_keys[item_id]] = new_text
        messages_done = 0
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            try:
                for item_id, text in message_texts.items():
                    new_text = translated.get(item_id, "")
                    if new_text and fold_text(new_text) != fold_text(text):
                        conn.execute("UPDATE messages SET message_original=?, message_text=? WHERE id=?", (text, new_text, int(item_id[len(TRANSLATION_MESSAGE_PREFIX):])))
                        messages_done += 1
                conn.commit()
            finally:
                conn.close()
        except Exception as db_error:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Post-Processing] The translated messages could not be saved: {db_error}{_R}")
        if lines_result or messages_done:
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Post-Processing] Translated into {main_code}: {len(lines_result)} lines, {messages_done} messages (caller language: {caller_code}).{_R}")
        if not lines_result:
            return ""
        return json.dumps({"language": main_code, "lines": lines_result}, ensure_ascii=False)

    def build_category_rules(self) -> str:
        """Joins the instructions written in the categories (always added, like the rest of the general instructions).
        {boss_name} and {assistant_name} are replaced one by one, so any other braces typed by the user stay untouched."""
        header_template = self.assistant_data.get("category_rule_header", "RULES FOR THE CATEGORY {category} (MANDATORY):")
        blocks = []
        for rule in self._memory_rules:
            if not isinstance(rule, dict):
                continue
            rule_text = str(rule.get("prompt", "") or "").strip()
            if not rule_text:
                continue
            rule_text = rule_text.replace("{boss_name}", self.boss_name).replace("{assistant_name}", self.assistant_name)
            header = header_template.replace("{category}", str(rule.get("category", "")).strip())
            blocks.append(f"{header}\n{rule_text}")
        conflict_note = str(self.assistant_data.get("category_rules_conflict_note", "")).strip()
        if len(blocks) > 1 and conflict_note:
            blocks.insert(0, conflict_note)   # The order of the categories in the Web GUI is the order of priority
        return "\n\n".join(blocks)

    def _reject_blacklisted_call(self, contact_match: Dict[str, Any]) -> None:
        """A Blacklist rule matched: the call is logged and rejected."""
        blocked_tag = contact_match["tag"] or self.labels_data.get("blocked", "🚫 BLACKLISTED")
        blocked_msg = f"❌ [{get_timestamp()}]: [SYSTEM]: Call automatically rejected by Blacklist rule ({contact_match['pattern']})."
        self.create_call_record_db(initial_tag=blocked_tag, initial_transcript=blocked_msg, audio_path_val="",
                                   base_tag=self.labels_data.get("general", "GENERAL"), base_client_name="")
        if contact_match.get("note"):
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute("UPDATE calls SET client_name=?, summary=? WHERE id=?", (contact_match["note"], f"{BLOCKED_SUMMARY_PREFIX} {contact_match['pattern']}", self.call_id))
            conn.commit()
            conn.close()
        self._post_processed = True
        print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Blacklist] {self.caller_number} matched '{contact_match['pattern']}'. Logged and rejected.{_R}")
        self.hangup_call()

    def _mark_call_record(self, tag: str, transcript: str, summary: str, base_tag: Optional[str] = None) -> None:
        """Rewrites label, transcript and summary of this call's record (SPAM filter mode decisions)."""
        conn = None
        try:
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute("UPDATE calls SET tag=?, base_tag=?, transcript=?, summary=?, spam_score=? WHERE id=?",
                         (tag, base_tag if base_tag is not None else tag, transcript, summary, int(self.network_spam_score or 0), self.call_id))
            conn.commit()
        except Exception as db_error:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamFilter] Could not update the call record: {db_error}{_R}")
        finally:
            if conn:
                conn.close()
        self.accumulated_transcript = transcript

    def _reject_spam_call(self) -> None:
        """SPAM filter mode: the number was flagged as SPAM. The call is rejected and its record says so."""
        message = str(self.assistant_data.get("spam_filter_rejected_message", "Call rejected: the SPAM filter mode flagged the number (risk {score}).")).replace("{score}", str(self.network_spam_score))
        self._mark_call_record(self.labels_data.get("spam", "SPAM"), f"❌ [{get_timestamp()}]: [SYSTEM]: {message}", message)
        self._post_processed = True
        print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[SpamFilter] {self.caller_number} is SPAM (risk {self.network_spam_score}). Logged and rejected.{_R}")
        self.hangup_call()

    async def _wait_spam_verdict(self, spam_task: "asyncio.Task[bool]") -> bool:
        """Waits (while the call keeps ringing) for the SPAM verdict. No answer in time counts as 'not SPAM'; the check goes on
        and, if it ends as SPAM, the call is still hung up later (see monitor_spam)."""
        deadline = time.time() + SPAM_FILTER_LOOKUP_TIMEOUT_SECONDS
        while self.running and not spam_task.done() and time.time() < deadline:
            await asyncio.sleep(0.1)
        if not spam_task.done():
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[SpamFilter] No SPAM verdict after {SPAM_FILTER_LOOKUP_TIMEOUT_SECONDS:g} s: the call goes on.{_R}")
            return False
        try:
            return bool(spam_task.result())
        except Exception:
            return False

    async def run_spam_filter(self) -> None:
        """SPAM filter mode. Blacklist rules reject the call as always. Every number of the contact list (whitelist) and, by
        default, every unknown number stays on the phone; the SPAM check runs meanwhile and, if the number is SPAM and the call
        has not been answered yet, it is hung up. With the setting 'ai' the unknown numbers are answered by the AI instead (after
        the SPAM verdict). The other settings of the assistant (greetings, categories, memory, whitelist options) do not apply."""
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Caller] Raw: '{self.caller_number}' | Normalized: '{self.national_number}' (SPAM filter mode){_R}")
        contact_match = match_contact_rule(self.caller_number, self.spam_data)
        if contact_match:
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[ContactMatch] Matched pattern '{contact_match['pattern']}' ({contact_match['type'].upper()}){_R}")
            if contact_match["type"] == "blacklist":
                self._reject_blacklisted_call(contact_match)
                return
            await self.run_phone_passthrough("contact", contact_match)
            return
        unknown_action = get_config("spam_filter_unknown", SPAM_FILTER_UNKNOWN_CHOICES[0])
        if unknown_action == "ai":
            await self.run(spam_filter=True)
            return
        self.spam_filter_active = True
        spam_task = asyncio.create_task(self.check_network_spam(is_whitelisted=False))
        await self.run_phone_passthrough("spam_filter", spam_task=spam_task)

    async def run(self, spam_filter: bool = False) -> None:
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Caller] Raw: '{self.caller_number}' | Normalized: '{self.national_number}'{_R}")

        contact_match = match_contact_rule(self.caller_number, self.spam_data)
        if contact_match:
            print(
                f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[ContactMatch] Matched pattern '{contact_match['pattern']}' "
                f"({contact_match['type'].upper()}) Note: '{contact_match['note']}' Tag: '{contact_match['tag']}'{_R}"
            )

        if contact_match and contact_match["type"] == "blacklist":
            self._reject_blacklisted_call(contact_match)
            return

        if contact_match and contact_match["type"] == "whitelist" and contact_match.get("phone_passthrough"):
            await self.run_phone_passthrough("contact", contact_match)
            return

        self.create_call_record_db()
        greeting_category_rule = self._resolve_greeting_category_rule(contact_match)
        self.adaptive_greeting = self._resolve_adaptive_greeting(contact_match, greeting_category_rule)
        self.greeting_phrase, self.greeting_phrase_source = self._resolve_greeting_phrase(contact_match, greeting_category_rule)
        self.running = True
        self.answered_call = False
        self.recording_buffer_wav = bytearray()
        self.caller_recording_buffer = []

        early_spam_task: Optional["asyncio.Task[bool]"] = None
        if spam_filter:
            # SPAM filter mode with unknown numbers left to the AI: the check starts while the call rings
            self.spam_filter_active = True
            early_spam_task = asyncio.create_task(self.check_network_spam(is_whitelisted=False))

        delay = int(get_config("wait_seconds", "5"))
        if delay > 0 and self.running:
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Delay] Waiting {delay}s before answering...{_R}")
            for _ in range(delay * 10):
                if not self.running:
                    break
                await asyncio.sleep(0.1)

        if not self.running:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Delay] Call aborted by caller before answering.{_R}")
            return

        if early_spam_task is not None:
            if await self._wait_spam_verdict(early_spam_task):
                self._reject_spam_call()
                return
            if not self.running:
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Delay] Call aborted by caller before answering.{_R}")
                return

        raw_instruction = self.assistant_data.get("system_instruction", "")
        category_rules = self.build_category_rules()
        business_details = self.business_description
        if self.expected_calls.strip():
            expected_calls_header = self.assistant_data.get("expected_calls_header", "EXPECTED TYPES OF CALLS:")
            business_details = f"{business_details}\n\n{expected_calls_header}\n{self.expected_calls.strip()}".strip()
        category_rules_placed = "{category_rules}" in raw_instruction
        identification_key = "identification_rule_adaptive" if self.adaptive_greeting else "identification_rule_exact"
        identification_rule = str(self.prompts_data.get(identification_key, "")).replace("{boss_name}", self.boss_name)
        try:
            instruction = raw_instruction.format(
                assistant_name=self.assistant_name,
                role_assistant=pick_role_text(self.assistant_data.get("role_mappings", {}), is_female_gender(self.assistant_gender, self.gui_data), "Secretary"),
                owner_desc=pick_owner_text(self.assistant_data.get("owner_type_mappings", {}), self.owner_type, "Private"),
                boss_name=self.boss_name,
                business_details=business_details,
                category_rules=category_rules,
                identification_rule=identification_rule
            )
        except (KeyError, ValueError):
            instruction = raw_instruction
            category_rules_placed = False
        if category_rules and not category_rules_placed:
            # Language files that do not have the {category_rules} marker still get the category instructions
            instruction += f"\n\n{category_rules}"

        memory_block = self.build_memory_context(contact_match)
        if memory_block:
            instruction += memory_block

        if self.bilingual:
            if self.bilingual_languages:
                bilingual_text = str(self.assistant_data.get("bilingual_instruction_listed", "")).replace("{languages}", ", ".join(self.bilingual_languages))
            else:
                bilingual_text = str(self.assistant_data.get("bilingual_instruction_any", ""))
            if bilingual_text:
                instruction = f"{bilingual_text}\n\n{instruction}"   # First thing she reads: the language rules of the main prompt were already adapted

        instruction += self.assistant_data.get("system_date", "\nDATE: {today_str}").format(today_str=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))

        # Category rules apply from call start ONLY when the caller's contact rule carries the tag
        # (including a tag inherited from a matching wildcard of the same type). Previous AI-assigned call tags are never used here.
        number_category = self._find_memory_category(str((contact_match or {}).get("tag", "") or "").strip())
        if number_category:
            cat_name = str(number_category.get("category", "")).strip()
            try:
                cat_wait = float(number_category.get("wait_seconds", 0) or 0)
            except (TypeError, ValueError):
                cat_wait = 0.0
            if cat_wait > 0:
                self.category_wait_seconds = cat_wait
                self.priority_call = True
            tag_origin = f", tag inherited from {contact_match['tag_source']}" if contact_match and contact_match.get("tag_source") else ""
            print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Category] Caller belongs to '{cat_name}'{tag_origin} (wait: {int(self.category_wait_seconds)}s).{_R}")
            cat_prompt = str(number_category.get("prompt", "") or "").strip()
            self.dbg.log(
                "caller_category",
                category=cat_name,
                tag=(contact_match or {}).get("tag", ""),
                tag_source=(contact_match or {}).get("tag_source", ""),
                wait_seconds=self.category_wait_seconds,
                has_prompt=bool(cat_prompt)
            )
            if cat_prompt:
                cat_prompt = cat_prompt.replace("{boss_name}", self.boss_name).replace("{assistant_name}", self.assistant_name)
                note_template = str(self.assistant_data.get(
                    "caller_category_note",
                    "PRIORITY OVERRIDE — THIS NUMBER BELONGS TO THE CATEGORY “{category}”: apply the following rules from the very start of the call (including language and behavior), overriding any conflicting general rule above. If this number has its own custom rule below, that one prevails:\n{rules}"
                ))
                if "{rules}" in note_template:
                    note = note_template.replace("{category}", cat_name).replace("{rules}", cat_prompt)
                else:
                    note = f"{note_template.replace('{category}', cat_name)}\n{cat_prompt}"
                instruction += "\n\n" + note

        if contact_match and contact_match.get("prompt_rules"):
            instruction += self.assistant_data.get("custom_contact_rule", "\nRule: {rule}").format(rule=contact_match["prompt_rules"])

        extra_prompt = get_config("extra_prompt", "")
        if extra_prompt:
            extra_header = self.assistant_data.get("extra_prompt_header", "EXTRA INSTRUCTIONS/PERSONALITY:")
            instruction += f"\n\n{extra_header}\n{extra_prompt}"

        tool_texts = self.assistant_data.get("tool_descriptions", {})
        tools_list = [types.Tool(function_declarations=[
            types.FunctionDeclaration(
                name="hangup",
                description=tool_texts.get("hangup", "Terminates the call immediately if spam or successfully finished."),
                parameters_json_schema={"type": "object", "properties": {"reason": {"type": "string"}}}
            ),
            types.FunctionDeclaration(
                name="save_message",
                description=tool_texts.get("save_message", "MANDATORY: Execute this tool to save ANY actionable message, task, delivery notice, or completed appointment details for the owner. Do not say it is noted without invoking this tool."),
                parameters_json_schema={
                    "type": "object",
                    "properties": {"caller_name": {"type": "string"}, "message_text": {"type": "string"}},
                    "required": ["caller_name", "message_text"]
                }
            )
        ])]

        start_sens_enum = (
            types.StartSensitivity.START_SENSITIVITY_LOW
            if self.vad_start_sens == "LOW"
            else types.StartSensitivity.START_SENSITIVITY_HIGH
        )
        end_sens_enum = (
            types.EndSensitivity.END_SENSITIVITY_LOW
            if self.vad_end_sens == "LOW"
            else types.EndSensitivity.END_SENSITIVITY_HIGH
        )

        is_female_voice = is_female_gender(self.assistant_gender, self.gui_data)
        chosen_voice = get_config(f"{ASSISTANT_VOICE_BY_GENDER_PREFIX}{'female' if is_female_voice else 'male'}", VOICE_FROM_GENDER)   # Voice saved in the Web GUI for this gender and language
        voice_name, voice_source = resolve_voice_name(chosen_voice, self.assistant_data.get("voice_names", {}), is_female_voice)
        if voice_source == VOICE_SOURCE_GENDER_UNKNOWN_CHOICE:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Voice] The voice '{chosen_voice}' saved in the Web GUI is not in the voices list of defaults.json: using the voice of the assistant gender.{_R}")
        elif voice_source == VOICE_SOURCE_GENDER_MISMATCH:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Voice] The voice '{chosen_voice}' saved in the Web GUI belongs to the other gender than the assistant gender: using the voice of the assistant gender.{_R}")
        voice_origin = "picked in the Web GUI" if voice_source == VOICE_SOURCE_CHOSEN else "voice of the assistant gender"
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Voice] {voice_name} ({voice_origin}){_R}")
        voice_config = types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name or None)
        )
        # Optional explicit speech language (BCP-47) from the language file; empty disables it.
        speech_lang_code = str(self.assistant_data.get("speech_language_code", "")).strip()
        if not self.send_speech_language_code or self.bilingual:
            speech_lang_code = ""   # Bilingual: the voice is not tied to one language, it follows the caller
        speech_config = None
        if speech_lang_code:
            try:
                speech_config = types.SpeechConfig(voice_config=voice_config, language_code=speech_lang_code)
            except Exception as e:
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Voice] language_code not supported by this SDK, ignoring it: {e}{_R}")
        if speech_config is None:
            speech_config = types.SpeechConfig(voice_config=voice_config)

        live_thinking_level = str(self.live_model.get("thinking_level") or "").strip().upper()
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=types.Content(parts=[types.Part(text=instruction)]),
            tools=tools_list,
            speech_config=speech_config,
            thinking_config=types.ThinkingConfig(thinking_level=live_thinking_level) if live_thinking_level else None,   # None = not sent (Gemini 4 Live then answers as MINIMAL)
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    start_of_speech_sensitivity=start_sens_enum,
                    end_of_speech_sensitivity=end_sens_enum,
                    prefix_padding_ms=self.vad_prefix_padding_ms,
                    silence_duration_ms=self.vad_silence_duration_ms,
                )
            ),
            # Long calls: Google closes one connection after about 10 minutes and one audio session after 15 minutes without
            # compression. Resumption lets the call continue over a new connection; the sliding window keeps the context bounded.
            session_resumption=types.SessionResumptionConfig() if self.live_long_calls else None,
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()) if self.live_long_calls else None,
        )
        self._live_config = config

        self.dbg.log(
            "live_config", app_version=APP_VERSION, model=self.live_model_id, api_version=self.live_model.get("api_version") or None, thinking_level=self.live_model.get("thinking_level") or None, voice=voice_name, voice_source=voice_source, language=self.current_lang,
            speech_language_code_sent=speech_lang_code or None,
            vad={"start": self.vad_start_sens, "end": self.vad_end_sens, "prefix_ms": self.vad_prefix_padding_ms, "silence_ms": self.vad_silence_duration_ms},
            hybrid_vad={"enabled": self.hybrid_vad_enabled, "silence_ms": self.hybrid_vad.silence_ms, "level_ratio": self.hybrid_vad.level_ratio, "min_speech_ms": self.hybrid_vad.min_speech_ms},
            caller_gain=self.caller_gain, noise_gate_base=self.noise_gate_base, gate_hangover_chunks=self.mic_gate_hangover_chunks,
            echo_suppression=self.software_echo_suppression, protect_greeting=self.protect_initial_greeting,
            transcription_mode=self.final_transcription_mode, whisper_signals=self.whisper_signals, whisper_bin=WHISPER_BIN or None,
            whisper_model=self.whisper_full_model, whisper_threads=self.whisper_threads, flush_on_interrupt=self.flush_on_interrupt,
            audioop=audioop is not None, instruction_chars=len(instruction), bilingual=self.bilingual, bilingual_languages=self.bilingual_languages, bilingual_word_languages=self.bilingual_word_languages,
            pw_record_target=self.pw_record_target, pw_playback_target=self.pw_playback_target,
            monitor_mode=getattr(self, "monitor_mode", None), python=sys.version.split()[0],
            noise_warning={"enabled": self.noise_warning_enabled, "events": self.noise_events_needed, "window_s": self.noise_window_seconds,
                           "confirm_s": self.noise_confirm_seconds, "min_words": self.noise_min_words},
        )
        is_whitelisted = bool(contact_match and contact_match.get("type") == "whitelist")
        spam_task = early_spam_task or asyncio.create_task(self.check_network_spam(is_whitelisted=is_whitelisted))
        asyncio.create_task(self.monitor_routing_manager())

        try:
            async with contextlib.AsyncExitStack() as live_stack:
                session = await self._open_live_session(live_stack, config)
                self.answer_call()
                self.answered_call = True
                self.call_start_time = time.time()

                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Bluetooth] Waiting for audio channel...{_R}")
                await asyncio.sleep(0.15)
                if not await self._has_active_call_profile():
                    await self.enforce_bluetooth_call_profile()

                (ready_in, resolved_in), (ready_out, resolved_out) = await asyncio.gather(
                    self.wait_for_pw_node(self.pw_record_target, timeout=12.0, poll_interval=0.15),
                    self.wait_for_pw_node(self.pw_playback_target, timeout=12.0, poll_interval=0.15),
                )
                self.pw_record_target, self.pw_playback_target = resolved_in, resolved_out

                if self.running and ready_in and ready_out:
                    print(f"{_C_SERVER}[{get_timestamp()}] {ICON_OK}[PipeWire] Nodes ready. Isolating channels...{_R}")
                    try:
                        await asyncio.create_subprocess_exec("pactl", "set-source-mute", resolved_in, "false", stderr=asyncio.subprocess.DEVNULL)
                        await asyncio.create_subprocess_exec("pactl", "set-source-mute", resolved_out, "false", stderr=asyncio.subprocess.DEVNULL)
                        print(f"{_C_AUDIO}[{get_timestamp()}] {ICON_OK}[PipeWire] Channels unmuted.{_R}")
                    except Exception:
                        pass
                    await asyncio.sleep(0.2)
                    self._spawn(self._probe_bluetooth_audio())
                elif not self.running:
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[PipeWire] Call aborted during initialization.{_R}")
                    return
                else:
                    print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[PipeWire] Timeout waiting for audio nodes. Audio may fail.{_R}")

                async def monitor_spam() -> None:
                    while self.running:
                        if spam_task.done():
                            try:
                                if spam_task.result() and (self.spam_filter_active or get_config("auto_block_spam", "false") == "true"):
                                    print(f"\n{_C_WARN}[{get_timestamp()}] [SpamCheck] SPAM confirmed. Terminating call (Auto-Block ON)...{_R}")
                                    self.hangup_reason = "spam"
                                    self.hangup_triggered = True
                                    self.accumulated_transcript += "\n\n❌ [SYSTEM]: Call hung up — network SPAM detected."
                                    self.update_transcription_db()
                                    self._note_self_interrupt()
                                    await session.send_realtime_input(text=self.prompts_data.get("spam_detected", ""))
                                    await asyncio.sleep(4)
                                    await self.wait_for_playback_drain()
                                    self.hangup_call()
                                    self.running = False
                                    break
                            except Exception:
                                pass
                            break
                        await asyncio.sleep(0.5)

                if self.final_transcription_mode == "online_realtime":
                    self.online = OnlineTranscriber(self)
                    self.online.start()
                    self.dbg.log("online_start", language_codes=self.online.language_codes, vocabulary=self.online.vocabulary)

                await asyncio.gather(self.send_mic_audio(session), self.live_session_supervisor(session), monitor_spam())

        except Exception as e:
            print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Session] Unexpected error: {e}{_R}")
            if not getattr(self, "answered_call", False):
                print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[AI Engine] Gemini Live is unavailable. Delegating call to native phone handler.{_R}")
        finally:
            self.running = False
            self._flush_pending_alternatives(force=True)
            self.flush_transcription_db(force=True)
            self._playback_summary()
            if self._whisper_worker_task is not None:
                self._whisper_worker_task.cancel()
            if self.online is not None:
                self.online.stop()
                usage = self.online.usage()
                self.dbg.log("online_usage", **usage)
                usage["agreed_with_gemini"] = self._alt_agree
                usage["compared"] = self._alt_total
                print(f"{_C_MUTED}[{get_timestamp()}] [Online] {usage['audio_sent_s']} s of audio sent in {usage['sessions']} session(s), "
                      f"{usage['finals']} texts ({self._alt_agree} of {self._alt_total} compared were identical to Gemini's).{_R}", flush=True)
            self.dbg.log("call_end", reason=getattr(self, "hangup_reason", ""), source=getattr(self, "hangup_source", ""), state=self._state_snapshot())
            self.dbg.close()
            if getattr(self, "answered_call", False):
                self.hangup_call()


# =============================================================================
# PRIVATE TOR ONION SERVICE (optional remote access to the Web GUI)
# =============================================================================
# Switched on/off from the Web GUI through the 'tor_enabled' setting. The daemon owns the
# Tor process: it starts and stops it and publishes its state in SQLite ('tor_status',
# 'tor_progress', 'tor_onion', 'tor_error') so the GUI can display it. These values are
# language-neutral codes; the GUI translates them through gui.json.
# Keys and the onion address live in <BASE_DIR>/onion_data (same layout as onion_poc.py,
# so an address and devices created earlier with that script keep working).

ONION_DIR = os.path.join(BASE_DIR, "onion_data")
ONION_CLIENT_NAME = "phone1"
ONION_RETRY_SECONDS = 30.0


def _set_runtime_setting(key: str, value: Any) -> None:
    """Writes a runtime value (status, progress...) into the SQLite settings table."""
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))
        conn.commit()
    except Exception:
        pass
    finally:
        if conn:
            conn.close()


def _torrc_quote(path: str) -> str:
    """Quotes a path for torrc so folders containing spaces work."""
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


# -----------------------------------------------------------------------------
# PUSH-STYLE NOTIFICATIONS FOR THE ANDROID APP (polled through Tor)
# -----------------------------------------------------------------------------
# A tiny read-only JSON endpoint bound to 127.0.0.1 only. It is published as a second port of the
# same onion service, so it is protected by the same client authorization as the Web GUI.
# The Android app polls it periodically and shows a local notification for each new item.

NOTIFY_MAX_ITEMS = 20
NOTIFY_MAX_WAIT_SECONDS = 30        # upper bound for the optional long-poll ("wait") parameter
NOTIFY_WAIT_STEP_SECONDS = 1.0      # how often the database is re-checked while waiting
NOTIFY_SPAM_THRESHOLD = SPAM_SCORE_THRESHOLD   # same threshold used to tag a call as SPAM
_NOTIFY_SERVER: Optional[ThreadingHTTPServer] = None


def build_notify_payload(since_message: Optional[int], since_call: Optional[int]) -> Dict[str, Any]:
    """Returns the newest caller messages and finished calls after the given ids.
    If a cursor is missing (first poll) no items are returned, only the current cursors,
    so enabling notifications never floods the phone with old items."""
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        max_message = conn.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]
        # Only finished calls have a summary; calls are processed one at a time, so ids grow in finish order.
        max_call = conn.execute(
            "SELECT COALESCE(MAX(id), 0) FROM calls WHERE summary IS NOT NULL AND summary != ''"
        ).fetchone()[0]

        messages: List[Dict[str, Any]] = []
        calls: List[Dict[str, Any]] = []

        if since_message is not None:
            rows = conn.execute(
                "SELECT id, caller_name, message_text, date, time FROM messages "
                "WHERE id > ? ORDER BY id ASC LIMIT ?", (since_message, NOTIFY_MAX_ITEMS)
            ).fetchall()
            messages = [
                {"id": r[0], "caller": r[1] or "", "text": r[2] or "", "date": r[3] or "", "time": r[4] or ""}
                for r in rows
            ]

        if since_call is not None:
            # Calls that already left a message are skipped: the message notification covers them.
            rows = conn.execute(
                "SELECT id, client_name, company, summary, date FROM calls "
                "WHERE id > ? AND summary IS NOT NULL AND summary != '' "
                "AND summary NOT LIKE 'Blocked by rule%' "
                "AND COALESCE(spam_score, 0) < ? AND COALESCE(tag, '') NOT LIKE '%SPAM%' "
                "AND id NOT IN (SELECT call_id FROM messages WHERE call_id IS NOT NULL) "
                "ORDER BY id ASC LIMIT ?", (since_call, NOTIFY_SPAM_THRESHOLD, NOTIFY_MAX_ITEMS)
            ).fetchall()
            calls = [
                {"id": r[0], "caller": r[1] or "", "company": r[2] or "", "summary": r[3] or "", "date": r[4] or ""}
                for r in rows
            ]

        return {"max_message_id": max_message, "max_call_id": max_call, "messages": messages, "calls": calls}
    finally:
        conn.close()


class _NotifyHandler(BaseHTTPRequestHandler):
    """Serves GET /api/events?since_message=<id>&since_call=<id>[&wait=<seconds>] as JSON.

    Without "wait" the answer is immediate. With "wait" (only honoured when both cursors are
    given) the request is held open until something new exists or the time runs out, which
    gives near-instant alerts to a client that keeps one request open at all times.
    """

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/events":
            self.send_error(404)
            return
        query = urllib.parse.parse_qs(parsed.query)

        def _int_param(name: str) -> Optional[int]:
            try:
                return int(query[name][0])
            except (KeyError, IndexError, ValueError):
                return None

        since_message = _int_param("since_message")
        since_call = _int_param("since_call")
        has_cursors = since_message is not None and since_call is not None
        wait_seconds = (_int_param("wait") or 0) if has_cursors else 0
        wait_seconds = max(0, min(wait_seconds, NOTIFY_MAX_WAIT_SECONDS))
        deadline = time.monotonic() + wait_seconds

        try:
            while True:
                payload = build_notify_payload(since_message, since_call)
                if payload["messages"] or payload["calls"] or time.monotonic() >= deadline:
                    break
                time.sleep(NOTIFY_WAIT_STEP_SECONDS)
        except Exception:
            self.send_error(500)
            return
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # The client went away while waiting (normal for phones changing networks).
            return

    def log_message(self, format: str, *args: Any) -> None:
        """Silences the default per-request console logging."""
        return


def start_notify_server(port: int) -> None:
    """Starts the notification endpoint once (localhost only; Tor forwards the onion port to it)."""
    global _NOTIFY_SERVER
    if _NOTIFY_SERVER is not None:
        return
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), _NotifyHandler)
    except OSError as e:
        print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Notify] Could not listen on 127.0.0.1:{port}: {e}{_R}")
        return
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _NOTIFY_SERVER = server
    print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Notify] Notification endpoint ready on 127.0.0.1:{port}{_R}")


class OnionService:
    """Runs a private Tor instance that publishes the Web GUI as a v3 onion service
    protected with client authorization (only paired devices can even find it)."""

    def __init__(self) -> None:
        self.proc: Optional[subprocess.Popen] = None
        self.last_failure: float = 0.0
        self.progress: int = 0
        self.state: str = "off"        # What this daemon knows about its own Tor: off, starting, running or error
        self.onion: str = ""

    # ---- key material (same scheme as onion_poc.py) -------------------------------------

    @staticmethod
    def _b32(raw: bytes) -> str:
        return base64.b32encode(raw).decode().rstrip("=")

    def _generate_client(self, name: str) -> dict:
        priv_der = subprocess.run(
            ["openssl", "genpkey", "-algorithm", "x25519", "-outform", "DER"],
            capture_output=True, check=True).stdout
        pub_der = subprocess.run(
            ["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"],
            input=priv_der, capture_output=True, check=True).stdout
        return {"name": name, "priv": self._b32(priv_der[-32:]), "pub": self._b32(pub_der[-32:])}

    def _load_clients(self) -> list:
        """Returns all authorized devices; creates the first one if there is none yet."""
        clients_dir = os.path.join(ONION_DIR, "clients")
        os.makedirs(clients_dir, exist_ok=True)
        clients = []
        for fname in sorted(os.listdir(clients_dir)):
            if fname.endswith(".json"):
                try:
                    with open(os.path.join(clients_dir, fname), "r", encoding="utf-8") as f:
                        clients.append(json.load(f))
                except Exception:
                    pass
        if not clients:
            client = self._generate_client(ONION_CLIENT_NAME)
            path = os.path.join(clients_dir, f"{ONION_CLIENT_NAME}.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(client, f)
            os.chmod(path, 0o600)
            clients.append(client)
        return clients

    def _write_torrc(self, port: int, clients: list, notify_port: int) -> str:
        hs = os.path.join(ONION_DIR, "hs")
        auth = os.path.join(hs, "authorized_clients")
        data = os.path.join(ONION_DIR, "data")
        for d in (ONION_DIR, hs, auth, data):
            os.makedirs(d, exist_ok=True)
            os.chmod(d, 0o700)
        valid = {f"{c['name']}.auth" for c in clients}
        for fname in os.listdir(auth):                       # revoke devices that no longer exist
            if fname.endswith(".auth") and fname not in valid:
                os.remove(os.path.join(auth, fname))
        for c in clients:
            with open(os.path.join(auth, f"{c['name']}.auth"), "w", encoding="utf-8") as f:
                f.write(f"descriptor:x25519:{c['pub']}\n")
        torrc = os.path.join(ONION_DIR, "torrc")
        with open(torrc, "w", encoding="utf-8") as f:
            f.write(
                f"DataDirectory {_torrc_quote(data)}\n"
                f"HiddenServiceDir {_torrc_quote(hs)}\n"
                f"HiddenServicePort 80 127.0.0.1:{port}\n"
                f"HiddenServicePort {notify_port} 127.0.0.1:{notify_port}\n"
                "SocksPort 0\n"
                "Log notice stdout\n"
            )
        return torrc

    # ---- process control ----------------------------------------------------------------

    def _fail(self, code: str) -> None:
        self.last_failure = time.time()
        self.state, self.onion = "error", ""
        _set_runtime_setting("tor_status", "error")
        _set_runtime_setting("tor_error", code)
        _set_runtime_setting("tor_onion", "")
        _set_runtime_setting("tor_progress", "0")

    def _publish_address(self, proc: subprocess.Popen) -> None:
        hostname_file = os.path.join(ONION_DIR, "hs", "hostname")
        onion = ""
        for _ in range(10):
            try:
                with open(hostname_file, "r", encoding="utf-8") as f:
                    onion = f.read().strip()
            except Exception:
                onion = ""
            if onion:
                break
            time.sleep(0.5)
        if not onion:
            print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Tor] Onion hostname file not found.{_R}")
            self._fail("start_failed")
            if proc.poll() is None:
                proc.terminate()
            return
        self.state, self.onion = "running", onion
        _set_runtime_setting("tor_onion", onion)
        _set_runtime_setting("tor_error", "")
        _set_runtime_setting("tor_status", "running")
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Tor] Remote access active: http://{onion}{_R}")

    def _read_output(self, proc: subprocess.Popen) -> None:
        """Follows Tor's log: bootstrap progress and warnings."""
        pattern = re.compile(r"Bootstrapped (\d+)%")
        try:
            for line in proc.stdout:
                line = line.rstrip()
                m = pattern.search(line)
                if m:
                    self.progress = int(m.group(1))
                    if proc is self.proc and self.progress < 100:
                        _set_runtime_setting("tor_progress", self.progress)
                    elif proc is self.proc:
                        _set_runtime_setting("tor_progress", 100)
                        self._publish_address(proc)
                elif "[warn]" in line or "[err]" in line:
                    print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Tor] {line}{_R}")
        except Exception:
            pass

    def start(self) -> None:
        if shutil.which("tor") is None:
            self._fail("tor_missing")
            return
        if shutil.which("openssl") is None:
            self._fail("openssl_missing")
            return
        try:
            port = int(get_config("tor_gui_port", "8501"))
            notify_port = int(get_config("tor_notify_port", "8502"))
            start_notify_server(notify_port)
            torrc = self._write_torrc(port, self._load_clients(), notify_port)
            self.progress = 0
            # __OwningControllerProcess makes Tor exit by itself if this daemon dies.
            self.proc = subprocess.Popen(
                ["tor", "-f", torrc, "--__OwningControllerProcess", str(os.getpid())],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        except Exception as e:
            print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Tor] Could not start: {e}{_R}")
            self._fail("start_failed")
            return
        self.state, self.onion = "starting", ""
        _set_runtime_setting("tor_error", "")
        _set_runtime_setting("tor_onion", "")
        _set_runtime_setting("tor_progress", "0")
        _set_runtime_setting("tor_status", "starting")
        print(f"{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[Tor] Starting private Tor instance (first bootstrap can take a minute)...{_R}")
        threading.Thread(target=self._read_output, args=(self.proc,), daemon=True).start()

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Tor] Remote access stopped.{_R}")
        self.state, self.onion = "off", ""
        _set_runtime_setting("tor_status", "off")
        _set_runtime_setting("tor_error", "")
        _set_runtime_setting("tor_onion", "")
        _set_runtime_setting("tor_progress", "0")

    def _restore_published_state(self) -> None:
        """Self-repair: if the status stored in the database no longer matches this running Tor (something else overwrote it),
        the real state is published again. Without this the Web GUI could show "Starting (0%)" for as long as Tor stays up."""
        if self.state not in ("starting", "running"):
            return
        if get_config("tor_status", "off") == self.state and (self.state != "running" or get_config("tor_onion", "") == self.onion):
            return
        print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Tor] The published status did not match the running Tor. Publishing it again.{_R}")
        _set_runtime_setting("tor_error", "")
        _set_runtime_setting("tor_onion", self.onion)
        _set_runtime_setting("tor_progress", 100 if self.state == "running" else self.progress)
        _set_runtime_setting("tor_status", self.state)

    def sync(self, enabled: bool) -> None:
        """Called every few seconds by the heartbeat loop: makes reality match the GUI switch."""
        if self.proc is not None and self.proc.poll() is not None:
            code = self.proc.returncode
            self.proc = None
            print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Tor] Process ended (exit code {code}).{_R}")
            if get_config("tor_status", "off") != "error":
                self._fail("exited")
        if enabled:
            if self.proc is None and time.time() - self.last_failure >= ONION_RETRY_SECONDS:
                self.start()
            elif self.proc is not None:
                self._restore_published_state()
        elif self.proc is not None or get_config("tor_status", "off") != "off":
            self.stop()


ONION = OnionService()


def _remove_recording_files(audio_path: str) -> None:
    """Deletes a recording together with any legacy compressed copy."""
    for path in (audio_path, os.path.splitext(audio_path)[0] + LEGACY_AAC_EXT if audio_path else ""):
        try:
            if path and os.path.exists(path):
                os.remove(path)
        except Exception:
            pass


def _cleanup_days(key: str) -> int:
    """Days stored for the cleanup (never below 1, so a wrong value cannot delete everything)."""
    try:
        return max(1, int(float(get_config(key, "30"))))
    except ValueError:
        return 30


def run_auto_cleanup() -> Tuple[int, int, int]:
    """Automatic cleanup configured in the Web GUI: deletes the recordings and the call records (with their audio and messages)
    older than the stored days. Messages are matched by their own date, and the unread ones are always kept: only the buttons of
    the Web GUI delete them. Returns (recordings deleted, records deleted, messages deleted)."""
    now = datetime.datetime.now()
    audio_cutoff = now - datetime.timedelta(days=_cleanup_days("auto_cleanup_audio_days"))
    records_cutoff = (now - datetime.timedelta(days=_cleanup_days("auto_cleanup_records_days"))).strftime("%Y-%m-%d %H:%M:%S")
    deleted_audio = deleted_records = deleted_messages = 0

    recordings_dir = os.path.join(BASE_DIR, "recordings")
    if os.path.isdir(recordings_dir):
        for file_name in os.listdir(recordings_dir):
            file_path = os.path.join(recordings_dir, file_name)
            try:
                if os.path.isfile(file_path) and datetime.datetime.fromtimestamp(os.path.getmtime(file_path)) < audio_cutoff:
                    os.remove(file_path)
                    deleted_audio += 1
            except Exception:
                pass

    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        for call_id, audio_path, client_audio_path in conn.execute(
                "SELECT id, audio_path, client_audio_path FROM calls WHERE date < ?", (records_cutoff,)).fetchall():
            for path in (audio_path, client_audio_path):
                if path:
                    _remove_recording_files(path)
            conn.execute("DELETE FROM calls WHERE id=?", (call_id,))
            deleted_messages += conn.execute("DELETE FROM messages WHERE call_id=? AND is_read=1", (call_id,)).rowcount
            deleted_records += 1
        deleted_messages += conn.execute("DELETE FROM messages WHERE is_read=1 AND date || ' ' || time < ?", (records_cutoff,)).rowcount
        for call_id, audio_path, client_audio_path in conn.execute("SELECT id, audio_path, client_audio_path FROM calls").fetchall():
            if audio_path and not os.path.exists(audio_path):
                conn.execute("UPDATE calls SET audio_path='' WHERE id=?", (call_id,))
            if client_audio_path and not os.path.exists(client_audio_path):
                conn.execute("UPDATE calls SET client_audio_path='' WHERE id=?", (call_id,))
        conn.commit()
    finally:
        conn.close()
    return deleted_audio, deleted_records, deleted_messages


async def auto_cleanup_loop() -> None:
    """Runs the automatic cleanup when it is enabled in the Web GUI: at start and then every AUTO_CLEANUP_INTERVAL_SECONDS, never during a call."""
    last_run = 0.0
    while True:
        try:
            call_running = ACTIVE_ASSISTANT is not None and getattr(ACTIVE_ASSISTANT, "running", False)
            if get_config("auto_cleanup_enabled", "false") == "true" and not call_running and time.time() - last_run >= AUTO_CLEANUP_INTERVAL_SECONDS:
                last_run = time.time()
                audio, records, messages = await asyncio.get_running_loop().run_in_executor(None, run_auto_cleanup)
                print(f"{_C_SERVER}[{get_timestamp()}] {ICON_INFO}[Cleanup] Recordings deleted: {audio} | call records deleted: {records} | read messages deleted: {messages}{_R}")
        except Exception as e:
            print(f"{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Cleanup] The automatic cleanup failed: {e}{_R}")
        await asyncio.sleep(AUTO_CLEANUP_CHECK_SECONDS)


async def daemon_heartbeat_loop(main_loop: asyncio.AbstractEventLoop) -> None:
    """Periodically updates the daemon heartbeat in SQLite and checks for pause/stop signals from the GUI."""
    last_logged_state = "running"
    heartbeat_failing = False
    phone_released = False
    while True:
        try:
            if not write_ram_state("daemon_heartbeat", time.time()):
                set_runtime_setting("daemon_heartbeat", time.time())   # No RAM directory available: fall back to the database
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            try:
                row = conn.execute("SELECT value FROM settings WHERE key='daemon_state'").fetchone()
            finally:
                conn.close()

            state = row[0] if row else "running"
            if state != last_logged_state:
                print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_INFO}[DaemonState] State changed to: {state.upper()}{_R}")
                last_logged_state = state

            # Paused with "leave the calls to the phone": the phone is released from the switchboard, so its calls and their audio
            # never go through Bluetooth (no delay when answering). When the switchboard is resumed, the watchdog connects it again.
            want_released = state == "paused" and get_config("paused_calls_to_phone", "false") == "true"
            call_running = ACTIVE_ASSISTANT is not None and getattr(ACTIVE_ASSISTANT, "running", False)
            if want_released and not phone_released and not call_running:
                phone_released = True
                BT_PURPOSE["released"] = True
                await asyncio.get_running_loop().run_in_executor(None, release_bluetooth_phones)
            elif not want_released and phone_released:
                phone_released = False   # The watchdog reconnects the phone in its next cycle

            try:
                ONION.sync(get_config("tor_enabled", "false").strip().lower() == "true")
            except Exception as tor_err:
                print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Tor] {tor_err}{_R}")

            if state == "stopped":
                if ACTIVE_ASSISTANT is None or not getattr(ACTIVE_ASSISTANT, "running", False):
                    print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Daemon] Stop requested via Web GUI. Shutting down cleanly...{_R}")
                    if GLIB_LOOP is not None:
                        try:
                            GLIB_LOOP.quit()
                        except Exception:
                            pass
                    release_bluetooth_phones()
                    ONION.stop()
                    main_loop.stop()
                    os._exit(0)
        except Exception as heartbeat_error:
            if not heartbeat_failing:
                heartbeat_failing = True
                print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}[Heartbeat] Could not update the daemon heartbeat: {heartbeat_error}{_R}")
        else:
            heartbeat_failing = False
        await asyncio.sleep(3.0)


DAEMON_LOCK_WAIT_SECONDS = 10.0     # A daemon that is being replaced (service restart) may still hold the lock for a moment
_DAEMON_LOCK_FILE = None


def acquire_daemon_lock() -> bool:
    """Allows only one daemon at a time. The lock is held on this script file (no extra file is needed) and the system
    releases it by itself when the process ends, even after a crash."""
    global _DAEMON_LOCK_FILE
    lock_file = open(os.path.abspath(__file__), "rb")
    deadline = time.time() + DAEMON_LOCK_WAIT_SECONDS
    while True:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _DAEMON_LOCK_FILE = lock_file   # It must stay open for as long as the daemon runs
            return True
        except OSError:
            if time.time() >= deadline:
                lock_file.close()
                return False
            time.sleep(0.5)


async def run_cli_spam_test(test_number: str) -> None:
    """CLI utility to test a phone number against all configured SPAM providers and the LLM."""
    ensure_database_exists()
    dummy = PhoneAssistant(dbus_path="/org/ofono/test", caller_number=test_number)
    print(f"{_C_SERVER}Testing number {test_number} (Normalized: {dummy.national_number}) against SPAM providers...{_R}")
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    conn.execute("DELETE FROM spam_cache WHERE number=?", (dummy.national_number or dummy.digits_number,))
    conn.commit()
    conn.close()
    is_spam = await dummy.check_network_spam(is_whitelisted=False)
    print(f"{_C_AUDIO}Result: is_spam={is_spam} | risk_score={dummy.network_spam_score}{_R}")


def print_models_in_use() -> None:
    """Tells at start which Google model does what and which plan the user declared (the Web GUI shows the same with the limits)."""
    text_model = get_config("text_model", default_text_model())
    plan = get_config("api_plan", "free")
    live_model = selected_live_model()
    print(f"{_C_SERVER}{ICON_INFO}Models: voice of the calls = {live_model} (API {live_model_info(live_model).get('api_version') or 'default'}) | text (SPAM check, summaries) = {text_model} | API plan declared = {plan}{_R}")
    if get_config("final_transcription_mode", "disabled") == "online_realtime":
        print(f"{_C_SERVER}{ICON_INFO}Models: online transcription = {MODEL_TRANSCRIBE_LIVE}{_R}")
    if plan == "free":
        print(f"{_C_MUTED}{ICON_INFO}Free plan: daily limits per model apply (see the Models panel of the Web GUI).{_R}")
    migrated_from = get_config("text_model_migrated_from", "")
    if migrated_from:
        print(f"{_C_WARN}{ICON_WARN}The saved text model '{migrated_from}' is no longer offered: '{text_model}' is used now.{_R}")
    live_migrated_from = get_config(LIVE_MODEL_MIGRATED_KEY, "")
    if live_migrated_from:
        print(f"{_C_WARN}{ICON_WARN}The saved voice model '{live_migrated_from}' is no longer offered: '{live_model}' is used now.{_R}")
    if get_config("spam_filter_mode", "false") == "true":
        print(f"{_C_WARN}{ICON_INFO}SPAM filter mode is ON: calls stay on the phone except SPAM (unknown numbers: {get_config('spam_filter_unknown', SPAM_FILTER_UNKNOWN_CHOICES[0])}).{_R}")


def run_dbus_loop(main_loop: asyncio.AbstractEventLoop) -> None:
    """Listens for CallAdded and CallRemoved events over D-Bus from oFono."""
    global GLIB_LOOP

    def on_call_added(path: str, properties: dict) -> None:
        global ACTIVE_ASSISTANT
        if properties.get("State") != "incoming":
            return
        if ACTIVE_ASSISTANT is not None and getattr(ACTIVE_ASSISTANT, "passthrough_active", False):
            print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_WARN}[D-Bus] New call event while a call is being left to the phone: ignored (state: {properties.get('State')}, path: {path}).{_R}")
            return   # A call is being left to the phone: another call that arrives meanwhile stays on the phone too
        number = properties.get("LineIdentification", "Unknown")

        daemon_state = get_config("daemon_state", "running")
        if daemon_state == "paused":
            if get_config("paused_calls_to_phone", "false") == "true":
                print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Paused] Incoming call from {number} is left to the phone with its own audio (Switchboard is PAUSED).{_R}")
                paused_assistant = PhoneAssistant(dbus_path=path, caller_number=number)
                paused_assistant._post_processed = True
                ACTIVE_ASSISTANT = paused_assistant
                paused_future = asyncio.run_coroutine_threadsafe(paused_assistant.run_phone_passthrough("paused"), main_loop)
                ACTIVE_TASKS.add(paused_future)
                paused_future.add_done_callback(ACTIVE_TASKS.discard)
                return
            print(f"\n{_C_WARN}[{get_timestamp()}] {ICON_WARN}[Paused] Incoming call from {number} ignored (Switchboard is PAUSED).{_R}")
            return
        if daemon_state == "stopped":
            return

        print(f"\n{_C_SERVER}[{get_timestamp()}] {ICON_SERVER}[D-Bus] Incoming call from: {number}{_R}")
        assistant = PhoneAssistant(dbus_path=path, caller_number=number)
        ACTIVE_ASSISTANT = assistant
        spam_filter_on = get_config("spam_filter_mode", "false") == "true"
        future = asyncio.run_coroutine_threadsafe(assistant.run_spam_filter() if spam_filter_on else assistant.run(), main_loop)
        ACTIVE_TASKS.add(future)
        future.add_done_callback(ACTIVE_TASKS.discard)

    def on_call_removed(path: str) -> None:
        if ACTIVE_ASSISTANT and ACTIVE_ASSISTANT.dbus_path == path:
            print(f"\n{_C_WARN}[{get_timestamp()}] [D-Bus] Call hung up.{_R}")
            ACTIVE_ASSISTANT.running = False
            if not getattr(ACTIVE_ASSISTANT, "_post_processed", False):
                ACTIVE_ASSISTANT._post_processed = True
                asyncio.run_coroutine_threadsafe(ACTIVE_ASSISTANT.post_process_call(), main_loop)

    try:
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        bus = dbus.SystemBus()
        bus.add_signal_receiver(on_call_added, dbus_interface="org.ofono.VoiceCallManager", signal_name="CallAdded")
        bus.add_signal_receiver(on_call_removed, dbus_interface="org.ofono.VoiceCallManager", signal_name="CallRemoved")
        GLIB_LOOP = GLib.MainLoop()
        GLIB_LOOP.run()
    except Exception as e:
        print(f"{_C_ERR}[{get_timestamp()}] {ICON_ERR}Error in D-Bus listener: {e}{_R}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--show-debug":
        print_debug_timeline(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
        sys.exit(0)
    if "--debug" in sys.argv:
        os.environ["SWITCHBOARD_DEBUG"] = "1"

    if not API_KEY:
        print(f"{_C_ERR}{ICON_ERR}Error: GEMINI_API_KEY environment variable not set.{_R}")
        sys.exit(1)

    if not default_live_model() or not default_text_model():
        print(f"{_C_ERR}{ICON_ERR}Error: {DEFAULTS_FILE} is missing or unreadable.{_R}")
        sys.exit(1)

    if len(sys.argv) >= 3 and sys.argv[1] == "--test-spam":
        asyncio.run(run_cli_spam_test(sys.argv[2]))
        sys.exit(0)

    if not acquire_daemon_lock():
        print(f"{_C_ERR}{ICON_ERR}Another instance of the switchboard daemon is already running. Stop it first (or use ./my_gui.sh --logs to watch it).{_R}")
        sys.exit(1)

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)

    ensure_database_exists(reset_runtime_state=True)
    _truthy = ("1", "true", "yes", "on")
    if os.environ.get("SWITCHBOARD_SKIP_SYSTEM_CONFIG", "").strip().lower() in _truthy:
        print(f"{_C_WARN}{ICON_WARN}SWITCHBOARD_SKIP_SYSTEM_CONFIG: WirePlumber / null-sink / oFono configuration left untouched.{_R}")
    else:
        ensure_system_dependencies()

    initialize_ofono_modems()
    initialize_bluez_devices()

    restart_audio_services()

    restore_speakers_left_silenced()
    unblock_phones_left_blocked()
    main_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(main_loop)
    main_loop.create_task(daemon_heartbeat_loop(main_loop))
    main_loop.create_task(bluetooth_watchdog_loop())
    main_loop.create_task(bluetooth_command_loop())
    main_loop.create_task(auto_cleanup_loop())

    dbus_thread = threading.Thread(target=run_dbus_loop, args=(main_loop,), daemon=True)
    dbus_thread.start()

    print(f"{_C_SERVER}{ICON_SERVER}--- BLUETOOTH AI SWITCHBOARD v{APP_VERSION} ---{_R}")
    print_models_in_use()
    print("Waiting for incoming calls via oFono...\n")

    try:
        main_loop.run_forever()
    except KeyboardInterrupt:
        print(f"\n{_C_WARN}{ICON_WARN}Switchboard manually stopped.{_R}")
        ONION.stop()
        os._exit(0)
