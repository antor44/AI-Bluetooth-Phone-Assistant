#!/usr/bin/env python3
"""
AI Switchboard Web Interface - Streamlit UI for managing configurations, inbox messages,
contacts/wildcards, audio/VAD parameters, Whisper models, daemon controls, and call logs.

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

import streamlit as st
import streamlit.components.v1 as components
import fnmatch
import hashlib
import shlex
import uuid
import sys
import html
import sqlite3
import os
import json
import datetime
import time
import threading
import re
import shutil
import subprocess
import urllib.request
import urllib.parse
import asyncio
import io
import wave
from typing import Any, Callable, Dict, List, Optional, Tuple
from google import genai
from google.genai import types

try:
    from curl_cffi import requests as curl_requests
except ImportError:
    curl_requests = None

from zoneinfo import ZoneInfo

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "switchboard.db")
APP_VERSION = "4.4"
HIDDEN_SECTIONS_SETTING = "hidden_gui_sections"   # Comma separated keys of the panel sections the user chose to hide
BILINGUAL_MODE_SETTING = "bilingual_mode"
BILINGUAL_LANGUAGES_SETTING = "bilingual_languages"
SECTION_ORDER_SETTING = "gui_section_order"      # Comma separated keys of the panel sections, in the order the user chose (each section only moves inside its own column)
COLUMN_FIRST = "column_1"                         # Ids of the three columns of the page; on a narrow screen they are shown one below the other in this order
COLUMN_SECOND = "column_2"
COLUMN_THIRD = "column_3"
GUI_COLUMNS: List[str] = [COLUMN_FIRST, COLUMN_SECOND, COLUMN_THIRD]
COLUMNS_WITH_FIXED_HEADER = {COLUMN_THIRD}       # Columns that start with fixed elements (title and language menu): their first section is separated from them by a line
GUI_SECTIONS: List[Tuple[str, str, str, str, bool]] = [   # (key, translation key of the title, fallback title, default column, only concerns calls answered by the AI): the sections that can be hidden and reordered; the list order is the default order
    ("call_log", "call_log_title", "📝 Call Log & Recordings", COLUMN_FIRST, False),
    ("messages", "messages_inbox_title", "📬 Caller Messages", COLUMN_SECOND, False),
    ("contacts", "ui_managed_contacts", "Managed contacts & wildcard rules:", COLUMN_SECOND, False),
    ("identity", "identity_title", "👤 Identity", COLUMN_THIRD, True),
    ("owner", "owner_settings_title", "👤 Owner", COLUMN_THIRD, True),
    ("wait_time", "wait_seconds_label", "Wait before answer:", COLUMN_THIRD, False),
    ("monitor", "monitor_mode_title", "🔊 PC Speaker Monitoring", COLUMN_THIRD, True),
    ("audio", "audio_mode_title", "🎚️ Audio, Echo & Gemini Live VAD Tuning", COLUMN_THIRD, True),
    ("daemon", "ui_daemon_control_title", "Switchboard & Linux Server Control", COLUMN_THIRD, False),
    ("bluetooth", "ui_bt_title", "Phone Bluetooth connection", COLUMN_THIRD, False),
    ("tor", "ui_tor_title", "Remote access (Tor)", COLUMN_THIRD, False),
    ("system_update", "ui_update_title", "Linux system update", COLUMN_THIRD, False),
    ("network_spam", "ui_spam_title", "🛡️ Network SPAM Protection", COLUMN_THIRD, False),
    ("spam_filter", "ui_spam_filter_title", "🛡️ SPAM filter mode", COLUMN_THIRD, False),
    ("cleanup", "ui_cleanup_title", "Data Cleanup", COLUMN_THIRD, False),
    ("models", "ui_models_title", "🤖 Models in use", COLUMN_THIRD, False),
    ("transcription", "transcription_mode_title", "🎙️ Transcription Mode", COLUMN_THIRD, True),
    ("priority_keywords", "priority_keywords_title", "🚨 Priority Keywords", COLUMN_THIRD, True),
    ("memory", "memory_title", "🧠 Call Memory & Category Rules", COLUMN_THIRD, True),
]
AI_OPTION_SECTIONS = {section[0] for section in GUI_SECTIONS if section[4]}   # Greyed out while the SPAM filter mode leaves the AI without calls
DB_BUSY_TIMEOUT_SECONDS = 15.0          # How long a SQLite connection waits for the lock held by the other process (daemon / Web GUI)
DAEMON_HEARTBEAT_STALE_SECONDS = 45.0    # The daemon is shown as stopped only after this long without a heartbeat (the board is busy while it processes a finished call)
BT_COMMAND_SETTING = "bt_command"                # Pairing / removal commands: written here, run by the daemon (phone_assistant.py has the same names: keep them in sync)
BT_RESULT_SETTING = "bt_command_result"          # How the last command went (written by the daemon)
BT_DEVICES_STATE_KEY = "bt_devices"              # Bluetooth devices BlueZ knows (published by the daemon)
BT_SUDO_FILE_PREFIX = "ai-switchboard-bt-sudo-"  # RAM file that carries the sudo password of one command to the daemon (mode 0600, deleted by the daemon as soon as it reads it)
BT_GUI_MANAGE_SETTING = "bt_gui_manage"          # Setting: the panel may pair and remove phones
BT_STATUS_PENDING = "pending"                    # Written here when the command is sent, until the daemon takes it
BT_STATUS_RUNNING = "running"
BT_STATUS_OK = "ok"
BT_STATUS_ERROR = "error"
BT_STATUS_BUSY = "busy"
BT_PENDING_STALE_SECONDS = 15.0                  # A command the daemon has not taken after this long means the daemon is not running
BT_RUNNING_STALE_SECONDS = 300.0                 # A command that has not finished after this long is not shown as running any more
BT_SIGNAL_LEVELS = ((-60, "▂▄▆█"), (-75, "▂▄▆"), (-90, "▂▄"))   # (RSSI from, bars): stronger signals first
BT_SIGNAL_WEAKEST = "▂"
BT_SIGNAL_UNKNOWN = ""
BT_ICON_PHONE = "📱"
BT_ICON_OTHER = "🔹"
BT_PANEL_REFRESH_SECONDS = 15           # Bluetooth status & phone battery (<= 60 s)
BT_MANAGER_BUSY_REFRESH_SECONDS = 5     # Pairing / scanning / removal in progress
BT_MANAGER_IDLE_REFRESH_SECONDS = 30    # Pairing panel idle (<= 60 s)
TOR_ACTIVE_REFRESH_SECONDS = 5          # Tor starting / stopping
TOR_IDLE_REFRESH_SECONDS = 15           # Tor steady off / running (<= 60 s)
DAEMON_STATUS_REFRESH_SECONDS = 15      # Switchboard status badge (<= 60 s)
BT_FAILURES_KEY = "bt_watchdog_failures"       # Written by the daemon: Bluetooth checks that failed in a row
BT_FAILURES_WARN_COUNT = 3                      # Failed checks in a row from which the panel warns
BT_STATE_STALE_SECONDS = 60.0            # The daemon watchdog heartbeat older than this means the Bluetooth state is unknown
BATTERY_UNKNOWN = -1                     # Value published by the daemon when the phone does not report its battery
DEFAULTS_FILE = os.path.join(BASE_DIR, "defaults.json")   # Initial values of the settings and names of the Google models: shared with phone_assistant.py, so whichever starts first creates the same database


def load_defaults() -> Dict[str, Any]:
    """Reads defaults.json. phone_assistant.py keeps a copy of this helper: keep them in sync."""
    try:
        with open(DEFAULTS_FILE, "r", encoding="utf-8") as defaults_file:
            data = json.load(defaults_file)
        if isinstance(data, dict) and data.get("settings") and data.get("models"):
            return data
    except (OSError, ValueError):
        pass
    st.error(f"{DEFAULTS_FILE} is missing or unreadable (it holds the initial settings and the names of the Google models).")
    st.stop()
    return {}


DEFAULTS = load_defaults()
DEFAULT_LANGUAGE = DEFAULTS["settings"]["language"]  # Language of a fresh install, until another one is selected in the Web GUI
DEFAULT_CALLER_GAIN = float(DEFAULTS["settings"]["caller_gain"])                 # Default caller microphone gain (x)
DEFAULT_NOISE_GATE_BASE = int(DEFAULTS["settings"]["noise_gate_base"])             # Default base noise gate (RMS)
DEFAULT_VAD_START_SENSITIVITY = DEFAULTS["settings"]["vad_start_sensitivity"]  # Default VAD start sensitivity (how easily speech is detected)
MEMORY_DETAIL_FULL = "full"   # Value of the memory detail setting that sends the conversation of each remembered call instead of only its summary
DEFAULT_MEMORY_MAX_CALLS = int(DEFAULTS["settings"]["memory_max_calls"])   # Default number of earlier calls remembered (0 = no memory unless a number or category rule sets its own)
DEFAULT_MEMORY_DETAIL = DEFAULTS["settings"]["memory_detail"]   # Default detail of each remembered call
DEFAULT_MEMORY_CALL_CHARS = int(DEFAULTS["settings"]["memory_call_chars"])   # Default maximum characters of the conversation of one remembered call
DEFAULT_VAD_PREFIX_PADDING_MS = int(DEFAULTS["settings"]["vad_prefix_padding_ms"])      # Default VAD prefix padding (ms)
HYBRID_VAD_SILENCE_MAX_MS = 1500   # Highest silence of the hybrid VAD slider
HYBRID_VAD_SILENCE_OFFSET_MS = int(DEFAULTS["settings"]["hybrid_vad_silence_offset_ms"])   # The hybrid VAD silence is the one of the server VAD plus this (ms), by default and every time the server one is changed
BOSS_NAME_KEY = "boss_name"   # Global setting (the same for every language and for both genders of the secretary); its first value is in defaults.json
DEFAULT_VAD_SILENCE_DURATION_MS = int(DEFAULTS["settings"]["vad_silence_duration_ms"])  # Default VAD silence (ms) before Gemini Live considers that the caller finished speaking
LANG_DIR = os.path.join(BASE_DIR, "languages")
QUOTA_USAGE_KEY_PREFIX = "model_usage:"   # Settings key model_usage:<quota day>:<model> = requests made that day (written by the daemon)
QUOTA_STATE_KEY_PREFIX = "model_quota:"   # Settings key model_quota:<model> = JSON with the last quota error of that model (written by the daemon)
QUOTA_BLOCK_MIN_SECONDS = 5.0             # A quota error that asks for a shorter wait than this does not block the model
SPAM_FILTER_UNKNOWN_CHOICES = ("phone", "ai")   # What the SPAM filter mode does with a number that is not in the contact list
API_PLAN_CHOICES = ("free", "paid")       # What the user says about the Google API key
SAFETY_CATEGORIES_OFF = ("HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")


MODEL_CATALOG = DEFAULTS["models"]
VOICES_CATALOG = DEFAULTS.get("voices", {})   # Prebuilt Gemini Live voices the assistant voice menu offers
VOICE_FROM_GENDER = ""                        # Value of the voice setting that means "use the voice of the assistant gender"
GENDER_KEYS = ("female", "male")              # Gender keys, the same words as voice_names and the voices catalog
ASSISTANT_NAME_BY_GENDER_PREFIX = "assistant_name_"   # Setting that keeps the name of the assistant for each gender: prefix + gender key
ASSISTANT_VOICE_BY_GENDER_PREFIX = "assistant_voice_" # Setting that keeps the voice of the assistant for each gender: prefix + gender key (each language has its own)
VOICE_TEST_TIMEOUT_SECONDS = 30               # Maximum wait for the voice test of the Web GUI
VOICE_TEST_SAMPLE_RATE = 24000                # Gemini Live output: 24 kHz, 16-bit, mono PCM
VOICE_TEST_SAMPLE_WIDTH_BYTES = 2
VOICE_TEST_NO_KEY = "no_key"                  # Kinds of voice test failure; any other value is an error text
VOICE_TEST_NO_AUDIO = "no_audio"


def gender_key_from_label(gender_label: str, gender_labels: List[str]) -> str:
    """Gender key (female or male) of a localized gender label; the first gender of gender_types is the female one."""
    return "female" if gender_label not in gender_labels or gender_labels.index(gender_label) == 0 else "male"


def model_info(model_id: str) -> Dict[str, Any]:
    """Catalog entry of a text model ({} when the model is not in defaults.json)."""
    for option in MODEL_CATALOG.get("text", {}).get("options", []):
        if option.get("id") == model_id:
            return option
    return {}


def model_family(model_id: str) -> str:
    """'gemini' or 'gemma'. Gemma answers JSON only when asked in the prompt and has no audio input."""
    family = str(model_info(model_id).get("family", "")).lower()
    if family:
        return family
    return "gemma" if "gemma" in model_id.lower() else "gemini"


def default_text_model() -> str:
    return str(MODEL_CATALOG.get("text", {}).get("default", ""))


LIVE_MODEL_SETTING = "live_model"                         # Settings key with the real-time voice model chosen here (the daemon reads it at the start of each call)
LIVE_MODEL_MIGRATED_KEY = "live_model_migrated_from"      # Settings key that keeps the name of a saved voice model that is no longer offered
LIVE_MODEL_PLACEHOLDER = "{live_model}"                   # In the language files: replaced by the name of the voice model in use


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


def live_model_label(model_id: str) -> str:
    """Name shown to the user for a voice model (its id when the catalog has no label)."""
    return str(live_model_info(model_id).get("label", "") or model_id)


def selected_live_model() -> str:
    """Voice model chosen in this panel; the catalog default when nothing valid is saved."""
    chosen = get_config(LIVE_MODEL_SETTING, default_live_model())
    return chosen if live_model_info(chosen) else default_live_model()


def localize_live_model(data: Any) -> Any:
    """Replaces the {live_model} placeholder of the language texts by the name of the voice model in use."""
    if isinstance(data, str):
        return data.replace(LIVE_MODEL_PLACEHOLDER, live_model_label(selected_live_model()))
    if isinstance(data, dict):
        return {key: localize_live_model(value) for key, value in data.items()}
    if isinstance(data, list):
        return [localize_live_model(value) for value in data]
    return data


def build_text_config(model_id: str, json_schema: Optional[Dict[str, Any]] = None) -> Any:
    """Request settings of a text-model call: no sampling parameters (Google ignores them and the next models reject them)
    and the thinking level of the catalog."""
    options: Dict[str, Any] = {}
    gemini = model_family(model_id) != "gemma"
    if gemini and json_schema is not None:
        options["response_mime_type"] = "application/json"
        options["response_json_schema"] = json_schema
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


def parse_quota_error(error: BaseException) -> Optional[Dict[str, Any]]:
    """Facts of a 'quota exceeded' (429) error, or None when the error is something else."""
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


def describe_model_error(error: BaseException) -> str:
    """Short text of a model error (the quota errors of Google are very long)."""
    facts = parse_quota_error(error)
    if facts is None:
        return f"{type(error).__name__}: {error}"
    limit = f" (limit {facts['limit']})" if facts["limit"] else ""
    renewed = ""
    if facts["retry_seconds"] > 0 or facts["daily"]:
        wait = facts["retry_seconds"] if facts["retry_seconds"] > 0 else next_quota_reset_epoch() - time.time()
        renewed = f", available again at {datetime.datetime.fromtimestamp(time.time() + wait).strftime('%H:%M')}"
    return f"{'daily' if facts['daily'] else 'per-minute'} quota exceeded{limit}{renewed}"


def migrate_text_model_choice(conn: sqlite3.Connection) -> None:
    """A saved text model that is no longer in defaults.json is replaced by the entry that lists it in 'replaces'
    (or by the default text model otherwise). The old name is kept (key text_model_migrated_from) so the Web GUI
    can tell the user once. phone_assistant.py keeps a copy: keep them in sync."""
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
    (key live_model_migrated_from) so this panel can tell the user once. phone_assistant.py keeps a copy: keep them in sync."""
    options = [str(option.get("id", "")) for option in live_model_options()]
    new_default = default_live_model()
    if not options or not new_default:
        return
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (LIVE_MODEL_SETTING,)).fetchone()
    if row and row[0] not in options:
        conn.execute("UPDATE settings SET value=? WHERE key=?", (new_default, LIVE_MODEL_SETTING))
        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (LIVE_MODEL_MIGRATED_KEY, row[0]))


CONTACT_TAG_HELP_DEFAULT = ("Shown on every call of this number or pattern, past calls included. If you clear it or delete the rule, "
                            "those calls go back to their previous classification (or the one you chose by hand in the call log).")
# Fallback icons offered for custom tags (the language file key "contact_tag_icons" overrides them). The first one is the
# default for new tags and is not used by the standard call labels, so a custom tag stands out from them.
CONTACT_TAG_ICONS_DEFAULT = ["🟣", "🟤", "⚫", "⚪", "🔴", "🟠", "🟡", "🟢", "🔵", "🟪", "🟫", "⬛", "⬜", "🟥", "🟧", "🟨", "🟩", "🟦"]
CONTACT_NOTE_HELP_DEFAULT = "Used as the caller name on every call of this number or pattern, past calls included, when no name was heard during the call."
SPAM_SCORE_THRESHOLD = 65               # Risk score from which a call is tagged as SPAM (same value as phone_assistant.py)
CALL_MAX_TOTAL_SECONDS = 1800.0         # Maximum length of a call answered by the switchboard (same value as phone_assistant.py)
# Texts that phone_assistant.py saves in the call log and this panel recognizes (keep them in sync with that file).
BLOCKED_SUMMARY_PREFIX = "Blocked by rule"                          # Summary of a call rejected by a Blacklist rule
UNANSWERED_CALL_MARKER = "Call ended by caller before answering."   # Transcript of a call the caller ended before it was answered
RAM_STATE_DIR = "/dev/shm"               # Same RAM-backed directory as phone_assistant.py: the volatile heartbeats are not written to the database
DAEMON_SCRIPT_NAME = "phone_assistant.py"
LAUNCHER_SCRIPT_NAME = "my_gui.sh"   # Starts the daemon supervised (option --daemon-only)
DAEMON_SERVICE_NAME = "ai-switchboard.service"
DAEMON_START_WAIT_SECONDS = 8.0          # How long the Web GUI waits for the first heartbeat of a daemon it has just started
UPDATE_EXIT_MARKER = "[UPDATE-EXIT-CODE]"  # Line written at the end of the system update log with the exit code
UPDATE_LOG_TAIL_BYTES = 20000            # How much of the update log is shown
UPDATE_ERROR_PREFIXES = ("E:", "Err:", "W: Failed", "dpkg: error", "sudo:")   # Lines of the apt / dpkg output that point to a problem
MODELS_DIR = os.path.join(BASE_DIR, "models")
WHISPER_CPP_DIR = os.path.expanduser("~/whisper.cpp")

WHISPER_BASE_MODELS = [
    "tiny", "tiny.en", "base", "base.en", "small", "small.en",
    "medium", "medium.en", "large-v1", "large-v2", "large-v3", "large-v3-turbo"
]
WHISPER_QUANT_SUFFIXES = ["-q4_0", "-q4_1", "-q5_0", "-q5_1", "-q8_0"]
SUPPORTED_TERMINALS = [
    "xfce4-terminal", "gnome-terminal", "konsole",
    "mate-terminal", "lxterm", "mlterm", "xterm", "background"
]


def find_whisper_bin() -> str:
    """Dynamically searches for the Whisper CLI executable across common build paths."""
    paths_to_check = [
        shutil.which("whisper-cli"),
        shutil.which("main"),
        os.path.join(WHISPER_CPP_DIR, "build", "bin", "whisper-cli"),
        os.path.join(WHISPER_CPP_DIR, "build", "bin", "main"),
        os.path.join(BASE_DIR, "build", "bin", "whisper-cli"),
        os.path.join(BASE_DIR, "build", "bin", "main"),
        os.path.join(BASE_DIR, "whisper-cli")
    ]
    for p in paths_to_check:
        if p and os.path.exists(p) and os.access(p, os.X_OK):
            return p
    return ""


def find_quantize_bin() -> str:
    """Dynamically searches for the whisper-quantize executable across common paths."""
    paths_to_check = [
        shutil.which("whisper-quantize"),
        shutil.which("quantize"),
        os.path.join(WHISPER_CPP_DIR, "build", "bin", "whisper-quantize"),
        os.path.join(WHISPER_CPP_DIR, "build", "bin", "quantize"),
        os.path.join(BASE_DIR, "build", "bin", "whisper-quantize"),
        os.path.join(BASE_DIR, "build", "bin", "quantize")
    ]
    for p in paths_to_check:
        if p and os.path.exists(p) and os.access(p, os.X_OK):
            return p
    return ""


def get_home_numbering(lang_code: str = "") -> Dict[str, Any]:
    """Loads the home country numbering plan (home_country_code, home_national_length) from the active language's spam.json."""
    active_lang = lang_code
    if not active_lang:
        try:
            active_lang = get_config("language", DEFAULT_LANGUAGE)
        except Exception:
            active_lang = DEFAULT_LANGUAGE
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
    """Normalizes a phone number into (digits_only, national_or_full_digits, matching_candidates) using the active numbering plan."""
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


def normalize_phone_pattern(raw_input: str, numbering: Optional[Dict[str, Any]] = None) -> str:
    """Normalizes a phone number or wildcard pattern while preserving * and ? characters."""
    if numbering is None:
        numbering = get_home_numbering()
    raw = (raw_input or "").strip()
    cleaned = re.sub(r"[^\d\*\?\+]", "", raw)
    has_intl_prefix = cleaned.startswith("+") or cleaned.startswith("00")
    if cleaned.startswith("00"):
        cleaned = cleaned[2:]
    elif cleaned.startswith("+"):
        cleaned = cleaned[1:]

    if not any(ch in cleaned for ch in ("*", "?")):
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
    return cleaned or raw


def load_contact_rules(conn: sqlite3.Connection, numbering: Dict[str, Any]) -> List[Dict[str, str]]:
    """Loads the contact rules in the same order as the daemon, with their patterns already normalized."""
    rules = []
    for pattern_raw, rule_type, tag, note in conn.execute("SELECT number, type, tag, note FROM contacts").fetchall():
        pattern_norm = normalize_phone_pattern(pattern_raw, numbering)
        if not pattern_norm:
            continue
        rules.append({
            "pattern_raw": pattern_raw or "",
            "pattern_norm": pattern_norm,
            "type": rule_type or "whitelist",
            "tag": (tag or "").strip(),
            "note": (note or "").strip()
        })
    return rules


def find_contact_rule(candidates: List[str], rules: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    """Returns the rule that applies to a number: exact match first, then the most specific wildcard.
    If an exact rule has an empty tag, it inherits the tag from the most specific matching wildcard
    of the same type (whitelist/blacklist), matching phone_assistant.py."""
    if not candidates:
        return None
    exact_match: Optional[Dict[str, str]] = None
    wildcard_matches: List[Tuple[Tuple[int, int], Dict[str, str]]] = []
    for rule in rules:
        pattern = rule["pattern_norm"]
        if "*" in pattern or "?" in pattern:
            if any(fnmatch.fnmatchcase(cand, pattern) for cand in candidates):
                key = (len(re.sub(r"[\*\?]", "", pattern)), len(pattern))
                wildcard_matches.append((key, rule))
        elif exact_match is None and (pattern in candidates or rule["pattern_raw"].strip() in candidates):
            exact_match = rule

    if wildcard_matches:
        wildcard_matches.sort(key=lambda item: item[0], reverse=True)

    if exact_match is not None:
        if not exact_match["tag"].strip() and wildcard_matches:
            for _, wc_rule in wildcard_matches:
                if wc_rule["type"] == exact_match["type"] and wc_rule["tag"].strip():
                    inherited = dict(exact_match)
                    inherited["tag"] = wc_rule["tag"]
                    inherited["tag_source"] = wc_rule["pattern_raw"]
                    return inherited
        return exact_match

    if wildcard_matches:
        return wildcard_matches[0][1]
    return None


def format_passthrough_tag(passthrough_label: str, secondary_tag: str = "") -> str:
    """Keeps the passthrough badge together with any custom contact or manual tag."""
    clean_secondary = (secondary_tag or "").strip()
    if not clean_secondary or clean_secondary == passthrough_label:
        return passthrough_label
    if clean_secondary.startswith(passthrough_label):
        return clean_secondary
    return f"{passthrough_label} · {clean_secondary}"


FILTER_SECTION_CALLS = "calls"
FILTER_SECTION_MESSAGES = "messages"
FILTER_SECTIONS = (FILTER_SECTION_CALLS, FILTER_SECTION_MESSAGES)
CONTACT_FILTER_KEY_PREFIX = "contact_filter_"         # Session state prefix per section: contact_filter_calls / contact_filter_messages
FILTER_TOKEN_CATEGORY = "cat:"                        # Token of a category: cat:<name in lower case>
FILTER_TOKEN_RULE = "rule:"                           # Token of a contact or wildcard rule: rule:<number or wildcard as saved>
FILTER_SELECT_KEY_PREFIX = "contact_filter_select_"   # Widget key prefix per section (mirrors the section state key)
FILTER_SETTING_KEYS: Dict[str, str] = {               # SQLite settings key where each section's filter list is persisted
    FILTER_SECTION_CALLS: "contact_filter_calls",
    FILTER_SECTION_MESSAGES: "contact_filter_messages",
}
FILTER_PAGE_KEYS: Dict[str, str] = {                  # Session state pagination key for each section
    FILTER_SECTION_CALLS: "calls_page",
    FILTER_SECTION_MESSAGES: "messages_page",
}
FILTER_TEXT_KEYS: Dict[str, Dict[str, str]] = {       # gui.json keys and fallback texts for each section's filter UI
    FILTER_SECTION_CALLS: {
        "label": "ui_contact_filter_label_calls",
        "label_fallback": "Show only the calls of these categories or numbers:",
        "placeholder": "ui_contact_filter_placeholder_calls",
        "placeholder_fallback": "All calls (choose categories or numbers to filter)",
        "empty": "ui_contact_filter_empty_calls",
        "empty_fallback": "No calls match the selected categories or numbers.",
    },
    FILTER_SECTION_MESSAGES: {
        "label": "ui_contact_filter_label_messages",
        "label_fallback": "Show only the messages of these categories or numbers:",
        "placeholder": "ui_contact_filter_placeholder_messages",
        "placeholder_fallback": "All messages (choose categories or numbers to filter)",
        "empty": "ui_contact_filter_empty_messages",
        "empty_fallback": "No messages match the selected categories or numbers.",
    },
}
CATEGORY_ICON = "📁"
CONTACT_ICON = "📞"


def load_memory_rules() -> List[Dict[str, Any]]:
    """Categories (rules by category) saved in the settings, in their order of priority."""
    try:
        rules = json.loads(get_config("memory_rules", "[]"))
    except ValueError:
        return []
    return rules if isinstance(rules, list) else []


def category_index_of_tag(tag: str, rules: List[Dict[str, Any]]) -> int:
    """Index of the first category whose name or keywords appear in the tag (the same test of the daemon), -1 when none does."""
    tag_low = str(tag or "").lower()
    if not tag_low:
        return -1
    for index, rule in enumerate(rules):
        name = str(rule.get("category", "")).strip().lower()
        keywords = [str(keyword).strip().lower() for keyword in rule.get("keywords", []) if str(keyword).strip()]
        if name and (name in tag_low or any(keyword in tag_low for keyword in keywords)):
            return index
    return -1


def contact_filter_catalog() -> Tuple[Dict[str, str], Dict[str, List[str]]]:
    """What can be chosen to filter the call log and the messages: (label of each token, numbers of each token).
    A number belongs to the rule that handles it (exact number first, then the most specific wildcard, as in the daemon) and a rule
    belongs to the first category that fits its tag (inheriting a matching wildcard tag when an exact rule's tag is empty)."""
    cached_catalog = getattr(_RUN_CACHE, "catalog", None)
    if cached_catalog is not None:
        return cached_catalog

    numbering = get_home_numbering()
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        rules = load_contact_rules(conn, numbering)
        contact_rows = conn.execute("SELECT number, tag, note FROM contacts ORDER BY number").fetchall()
        numbers = [row[0] for row in conn.execute("SELECT number FROM calls UNION SELECT number FROM messages") if row[0]]
    finally:
        conn.close()
    numbers_by_pattern: Dict[str, List[str]] = {}
    for number in numbers:
        _, _, candidates = normalize_phone_candidates(number, numbering)
        rule = find_contact_rule(candidates, rules)
        if rule:
            numbers_by_pattern.setdefault(rule["pattern_raw"], []).append(number)
    categories = load_memory_rules()
    labels: Dict[str, str] = {}
    numbers_by_token: Dict[str, List[str]] = {}
    for rule in categories:
        name = str(rule.get("category", "")).strip()
        if name:
            token = FILTER_TOKEN_CATEGORY + name.lower()
            labels[token] = f"{CATEGORY_ICON} {name}"
            numbers_by_token[token] = []
    for pattern, tag, note in contact_rows:
        token = FILTER_TOKEN_RULE + pattern
        labels[token] = f"{CONTACT_ICON} {pattern}" + (f" — {note}" if note else "")
        numbers_by_token[token] = list(numbers_by_pattern.get(pattern, []))
        effective_tag = tag
        if not (effective_tag or "").strip() and not any(ch in pattern for ch in ("*", "?")):
            effective_rule = find_contact_rule(normalize_phone_candidates(pattern, numbering)[2], rules)
            if effective_rule and effective_rule["tag"]:
                effective_tag = effective_rule["tag"]
        category_index = category_index_of_tag(effective_tag, categories)
        if category_index >= 0:
            category_name = str(categories[category_index].get("category", "")).strip().lower()
            numbers_by_token.setdefault(FILTER_TOKEN_CATEGORY + category_name, []).extend(numbers_by_pattern.get(pattern, []))

    result = (labels, numbers_by_token)
    _RUN_CACHE.catalog = result
    return result


def contact_filter_state_key(section: str) -> str:
    """Session state key holding the selected filter tokens for one section."""
    return f"{CONTACT_FILTER_KEY_PREFIX}{section}"


def _load_contact_filter(section: str) -> List[str]:
    """Reads the persisted filter tokens of one section from SQLite."""
    raw = get_config(FILTER_SETTING_KEYS[section], "[]")
    try:
        data = json.loads(raw) if raw else []
    except ValueError:
        return []
    return [str(token) for token in data if isinstance(token, str) and token]


def _get_contact_filter(section: str) -> List[str]:
    """Returns the current filter tokens of one section, loading them from SQLite once per session."""
    state_key = contact_filter_state_key(section)
    if state_key not in st.session_state:
        st.session_state[state_key] = _load_contact_filter(section)
    return list(st.session_state[state_key])


def _set_contact_filter(section: str, tokens: List[str], reset_page: bool = True) -> None:
    """Saves the filter of one section in session state and SQLite without touching the other section."""
    clean_tokens = list(dict.fromkeys(tokens))
    st.session_state[contact_filter_state_key(section)] = clean_tokens
    st.session_state[FILTER_SELECT_KEY_PREFIX + section] = list(clean_tokens)
    set_config(FILTER_SETTING_KEYS[section], json.dumps(clean_tokens, ensure_ascii=False))
    if reset_page:
        st.session_state[FILTER_PAGE_KEYS[section]] = 1


def active_contact_filter(section: str) -> Tuple[str, str, List[str]]:
    """(unused label, SQL condition, parameters) of one section's filter; empty when nothing is chosen.
    Tokens that no longer exist are dropped from both session state and SQLite."""
    chosen = _get_contact_filter(section)
    if not chosen:
        return "", "", []
    _, numbers_by_token = contact_filter_catalog()
    valid = [token for token in chosen if token in numbers_by_token]
    if valid != chosen:
        _set_contact_filter(section, valid, reset_page=False)
    if not valid:
        return "", "", []
    numbers = sorted({number for token in valid for number in numbers_by_token[token]})
    return ", ".join(valid), " AND number IN (SELECT value FROM json_each(?))", [json.dumps(numbers)]


def render_contact_filter(section: str) -> None:
    """Independent selector of categories and numbers for one section (call log or messages), persisted in SQLite,
    with a button that clears only this section's filter."""
    labels, _ = contact_filter_catalog()
    if not labels:
        return
    widget_key = FILTER_SELECT_KEY_PREFIX + section
    chosen = _get_contact_filter(section)
    valid = [token for token in chosen if token in labels]
    if valid != chosen:
        _set_contact_filter(section, valid, reset_page=False)
    st.session_state[widget_key] = list(valid)

    def _on_selection_change() -> None:
        _set_contact_filter(section, st.session_state[widget_key])

    text_keys = FILTER_TEXT_KEYS[section]
    selector_col, clear_col = st.columns([3.2, 1.2])
    selector_col.multiselect(
        trans.get(text_keys["label"], text_keys["label_fallback"]),
        list(labels),
        key=widget_key,
        format_func=lambda token: labels[token],
        on_change=_on_selection_change,
        placeholder=trans.get(text_keys["placeholder"], text_keys["placeholder_fallback"]),
    )
    if valid:
        clear_col.markdown("&nbsp;", unsafe_allow_html=True)
        clear_col.button(
            trans.get("ui_btn_clear_contact_filter", "✖ Show everything"),
            key=f"btn_clear_contact_filter_{section}",
            on_click=_set_contact_filter,
            args=(section, []),
            use_container_width=True,
        )


def apply_category_number_changes(changes: List[Tuple[int, str, List[str], List[str]]], rules: List[Dict[str, Any]]) -> Tuple[int, int]:
    """Gives the numbers and wildcards chosen in each category the tag of that category, and takes it from those that were removed.
    changes: (position, saved name, members before, members chosen). The link between a contact and a category is its tag, so:
    a chosen contact gets the name of the category as tag (keeping its icon); a removed one loses the tag only when the tag was exactly the
    name of the category, any other text, or a match through keywords, is not touched. Returns (contacts changed, removed ones that stay)."""
    icons = get_contact_tag_icons()
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    changed = 0
    kept = 0
    try:
        tags = {pattern: tag or "" for pattern, tag in conn.execute("SELECT number, tag FROM contacts")}
        # First what is removed from every category, then what is added: a number that moves from one category to another keeps the new one
        for _, old_name, members, chosen in changes:
            for pattern in members:
                if pattern in chosen or pattern not in tags:
                    continue
                icon, text = split_contact_tag(tags[pattern], icons)
                if text.strip().lower() == old_name.strip().lower():
                    conn.execute("UPDATE contacts SET tag='' WHERE number=?", (pattern,))
                    tags[pattern] = ""
                    changed += 1
                else:
                    kept += 1
        for position, old_name, members, chosen in changes:
            new_name = str(rules[position].get("category", "")).strip() if position < len(rules) else old_name
            if not new_name:
                continue
            for pattern in chosen:
                if pattern not in tags:
                    continue
                icon, text = split_contact_tag(tags[pattern], icons)
                already_there = pattern in members
                if already_there and text.strip().lower() != old_name.strip().lower():
                    continue   # It belongs by keywords or by a longer tag: not touched
                if already_there and new_name.lower() == old_name.strip().lower():
                    continue
                new_tag = f"{icon} {new_name}" if icon else new_name
                if new_tag != tags[pattern]:
                    conn.execute("UPDATE contacts SET tag=? WHERE number=?", (new_tag, pattern))
                    tags[pattern] = new_tag
                    changed += 1
        conn.commit()
    finally:
        conn.close()
    return changed, kept


def is_passthrough_tag(tag_value: str, passthrough_label: str) -> bool:
    clean = (tag_value or "").strip()
    return bool(clean) and (clean == passthrough_label or clean.startswith(f"{passthrough_label} · ") or clean.startswith("📱"))


def recalculate_call_labels(labels: Dict[str, str], in_progress_label: str) -> int:
    """Applies the current contact rules to ALL finished calls, so past calls follow every change of the rules.
    Tag: the custom tag of the matching rule; otherwise the blocked label if the rule is a Blacklist rule;
    otherwise the call's own base label (the AI classification, or the one you chose by hand in the call log).
    Passthrough calls always keep the 📱 ON THE PHONE badge combined with any contact or manual tag.
    Name: the name heard by the AI (or typed by hand); the rule's note only fills in when there is none.
    Returns how many calls changed."""
    numbering = get_home_numbering()
    blocked_label = labels.get("blocked", "🚫 BLACKLISTED")
    passthrough_label = labels.get("passthrough", "📱 ON THE PHONE")
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        rules = load_contact_rules(conn, numbering)
        rows = conn.execute(
            "SELECT id, number, tag, client_name, base_tag, base_client_name FROM calls "
            "WHERE base_tag IS NOT NULL AND COALESCE(tag, '') != ?",
            (in_progress_label,)
        ).fetchall()
        rule_by_number: Dict[str, Optional[Dict[str, str]]] = {}
        updates = []
        for call_id, number, tag, client_name, base_tag, base_client_name in rows:
            if number not in rule_by_number:
                _, _, candidates = normalize_phone_candidates(number, numbering)
                rule_by_number[number] = find_contact_rule(candidates, rules)
            rule = rule_by_number[number]
            passthrough_call = is_passthrough_tag(base_tag or "", passthrough_label)
            if rule and rule["tag"]:
                new_tag = format_passthrough_tag(passthrough_label, rule["tag"]) if passthrough_call else rule["tag"]
            elif rule and rule["type"] == "blacklist":
                new_tag = format_passthrough_tag(passthrough_label, blocked_label) if passthrough_call else blocked_label
            else:
                new_tag = base_tag
            new_name = base_client_name or (rule["note"] if rule else "")
            if new_tag != tag or new_name != (client_name or ""):
                updates.append((new_tag, new_name, call_id))
        if updates:
            conn.executemany("UPDATE calls SET tag=?, client_name=? WHERE id=?", updates)
            conn.commit()
        return len(updates)
    finally:
        conn.close()


def backfill_call_base_labels(labels: Dict[str, str], extra_standard_tags: List[str], in_progress_label: str) -> int:
    """Gives a base label and base name to the finished calls saved by versions that did not store them.
    Base tag: the saved tag when it is one of the standard labels (it may be the AI classification or a manual choice);
    otherwise (a custom tag or a blacklist label) SPAM if the risk score reached the SPAM threshold, else the general label.
    Base name: empty for calls rejected by a Blacklist rule or ended before answering (their name came from the contact
    note); the saved name for the rest. Returns how many calls were filled in."""
    blocked_label = labels.get("blocked", "🚫 BLACKLISTED")
    spam_label = labels.get("spam", "SPAM")
    general_label = labels.get("general", "GENERAL")
    passthrough_label = labels.get("passthrough", "📱 ON THE PHONE")
    standard_tags = {labels[key] for key in ("spam", "priority", "personal", "work", "general", "passthrough") if labels.get(key)}
    standard_tags.update(tag for tag in extra_standard_tags if tag and tag != blocked_label)
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        rows = conn.execute(
            "SELECT id, tag, spam_score, summary, transcript, client_name FROM calls "
            "WHERE base_tag IS NULL AND COALESCE(tag, '') != ?",
            (in_progress_label,)
        ).fetchall()
        updates = []
        for call_id, tag, spam_score, summary, transcript, client_name in rows:
            current_tag = (tag or "").strip()
            if (transcript or "").lstrip().startswith("📱"):
                base_tag = passthrough_label
            elif current_tag in standard_tags:
                base_tag = current_tag
            elif (spam_score or 0) >= SPAM_SCORE_THRESHOLD:
                base_tag = spam_label
            else:
                base_tag = general_label
            name_came_from_rule = (summary or "").startswith(BLOCKED_SUMMARY_PREFIX) or UNANSWERED_CALL_MARKER in (transcript or "")
            updates.append((base_tag, "" if name_came_from_rule else (client_name or ""), call_id))
        if updates:
            conn.executemany("UPDATE calls SET base_tag=?, base_client_name=? WHERE id=?", updates)
            conn.commit()
        return len(updates)
    finally:
        conn.close()


def rescue_passthrough_call_labels(labels: Dict[str, str], in_progress_label: str) -> int:
    """One-time rescue for existing passthrough calls whose 📱 label was overwritten by a contact tag."""
    passthrough_label = labels.get("passthrough", "📱 ON THE PHONE")
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        cur = conn.execute("INSERT OR IGNORE INTO settings VALUES ('passthrough_labels_rescued_v35', '1')")
        if cur.rowcount == 0:
            return 0
        rows = conn.execute(
            "SELECT id, tag, base_tag FROM calls WHERE COALESCE(transcript, '') LIKE '📱%' AND COALESCE(tag, '') != ?",
            (in_progress_label,)
        ).fetchall()
        updates = []
        for call_id, tag, base_tag in rows:
            new_base = base_tag if is_passthrough_tag(base_tag or "", passthrough_label) else passthrough_label
            new_tag = format_passthrough_tag(passthrough_label, tag or "")
            if new_tag != tag or new_base != base_tag:
                updates.append((new_tag, new_base, call_id))
        if updates:
            conn.executemany("UPDATE calls SET tag=?, base_tag=? WHERE id=?", updates)
        conn.commit()
        return len(updates)
    finally:
        conn.close()


def format_spam_test_url(url_template: str, raw_number: str, numbering: Optional[Dict[str, Any]] = None) -> str:
    """Formats a SPAM provider URL template using {number}, {national}, and {e164} (URL-encoded, "+" becomes %2B)."""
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


def fetch_spam_page_sync(url: str, lang_code: str = DEFAULT_LANGUAGE) -> Tuple[int, str]:
    """Fetches a SPAM lookup URL using curl_cffi (Chrome TLS), system curl with browser headers, or urllib."""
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
            resp = curl_requests.get(url, headers=chrome_headers, impersonate="chrome", timeout=6)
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
            cmd = [
                "curl", "-sL", "--max-time", "6",
                "-w", "\n__HTTP_STATUS__:%{http_code}",
                "-A", headers["User-Agent"],
                "-H", f"Accept: {headers['Accept']}",
                "-H", f"Accept-Language: {headers['Accept-Language']}",
                "-H", f"Referer: {headers['Referer']}",
                url
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=7)
            if "__HTTP_STATUS__:" in res.stdout:
                body, status_part = res.stdout.rsplit("__HTTP_STATUS__:", 1)
                status_code = int(status_part.strip() or "0")
                if status_code > 0:
                    return status_code, body
        except Exception:
            pass

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=6) as resp:
        return resp.status, resp.read().decode("utf-8", errors="ignore")


def evaluate_spam_text_with_ai(clean_text: str, raw_number: str, model_name: str, lang_code: str) -> Dict[str, Any]:
    """Evaluates extracted lookup text with Gemini/Gemma and returns {is_spam, risk_score, reason}."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return {"is_spam": False, "risk_score": 0, "reason": "GEMINI_API_KEY environment variable not set."}

    client = genai.Client(api_key=api_key)
    lang_note = "Spanish" if lang_code.startswith("es") else "English"
    schema = {
        "type": "object",
        "properties": {"is_spam": {"type": "boolean"}, "risk_score": {"type": "integer"}, "reason": {"type": "string"}},
        "required": ["is_spam", "risk_score", "reason"]
    }

    prompt = (
        f"Analyze this text extracted from a phone lookup website for number {raw_number}.\n"
        f"1. Ignore website menus or boilerplate.\n"
        f"2. If there are no negative reports or complaints, set is_spam=false and risk_score=0.\n"
        f"3. If ratings or user comments indicate scam, spam, telemarketing, or harassment, set is_spam=true and risk_score between 75 and 100.\n"
        f"4. Write the 'reason' field briefly in {lang_note}.\n\n"
        f"TEXT:\n{clean_text[:15000]}\n\nJSON:"
    )

    try:
        config = build_text_config(model_name, schema)
        count_model_request(model_name)
        try:
            response = client.models.generate_content(model=model_name, contents=prompt, config=config)
        except Exception as request_error:
            record_quota_error(model_name, request_error)
            raise
        raw_out = getattr(response, "text", "") or "{}"
        m = re.search(r"\{.*\}", raw_out, re.DOTALL)
        return json.loads(m.group(0)) if m else {"is_spam": False, "risk_score": 0, "reason": "Could not parse AI response."}
    except Exception as e:
        return {"is_spam": False, "risk_score": 0, "reason": f"AI evaluation error: {describe_model_error(e)}"}


def parse_model_name(model_name: str) -> Tuple[str, str]:
    """Splits a full Whisper model name into its base model and quantization suffix."""
    suffix = ""
    base_model = model_name
    if model_name in WHISPER_BASE_MODELS:
        base_model = model_name
    else:
        for model in WHISPER_BASE_MODELS:
            for sfx in WHISPER_QUANT_SUFFIXES:
                if f"{model}{sfx}" == model_name:
                    base_model = model
                    suffix = sfx
                    break
            if suffix:
                break
    return base_model, suffix


def find_make_model_processes(base_model: str) -> List[str]:
    """Finds active process IDs running 'make <base_model>' or downloading the model."""
    try:
        result = subprocess.run(["ps", "x"], capture_output=True, text=True)
        process_ids = []
        for line in result.stdout.split("\n"):
            columns = line.split()
            if len(columns) > 4:
                full_command = " ".join(columns[4:])
                if f"make {base_model}" in full_command or f"download-ggml-model.sh {base_model}" in full_command:
                    process_ids.append(columns[0])
        return process_ids
    except Exception:
        return []


def wait_for_process_completion(pids: List[str], process_name: str) -> None:
    """Waits until all specified process IDs finish executing."""
    for pid in pids:
        while True:
            time.sleep(1)
            try:
                check_pid = subprocess.run(
                    ["ps", "-p", str(pid), "-o", "command"],
                    capture_output=True, text=True, timeout=5
                ).stdout.strip()
                if process_name not in check_pid:
                    break
            except subprocess.TimeoutExpired:
                break


def install_whisper_model(model_name: str, terminal: str) -> Tuple[bool, str]:
    """Downloads and optionally quantizes a Whisper model using the selected terminal or background shell."""
    base_model, suffix = parse_model_name(model_name)
    quantize_executable = find_quantize_bin()

    if suffix and not quantize_executable:
        return False, "Quantize executable (whisper-quantize) does not exist."

    os.makedirs(MODELS_DIR, exist_ok=True)
    work_dir = WHISPER_CPP_DIR if os.path.isdir(WHISPER_CPP_DIR) else BASE_DIR
    os.makedirs(os.path.join(work_dir, "models"), exist_ok=True)

    link_cmds = (
        f"ln -sf \"{work_dir}/models/ggml-{base_model}.bin\" \"{MODELS_DIR}/ggml-{base_model}.bin\" 2>/dev/null || true; "
        f"ln -sf \"{work_dir}/models/ggml-{model_name}.bin\" \"{MODELS_DIR}/ggml-{model_name}.bin\" 2>/dev/null || true"
    )

    if suffix:
        core_cmd = (
            f"cd \"{work_dir}\" && "
            f"(make {base_model} || bash ./models/download-ggml-model.sh {base_model}) && "
            f"\"{quantize_executable}\" \"./models/ggml-{base_model}.bin\" \"./models/ggml-{model_name}.bin\" {suffix.lstrip('-')} && "
            f"{link_cmds}"
        )
    else:
        core_cmd = (
            f"cd \"{work_dir}\" && "
            f"(make {model_name} || bash ./models/download-ggml-model.sh {model_name}) && "
            f"{link_cmds}"
        )

    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

    try:
        if has_display and terminal != "background":
            if terminal == "gnome-terminal" and shutil.which("gnome-terminal") and subprocess.run(["gnome-terminal", "--version"], capture_output=True).returncode == 0:
                subprocess.Popen(["gnome-terminal", "--tab", "--", "/bin/bash", "-c", f"{core_cmd}; exit"])
            elif terminal == "konsole" and shutil.which("konsole") and subprocess.run(["konsole", "--version"], capture_output=True).returncode == 0:
                subprocess.Popen(["konsole", "-e", f"bash -c '{core_cmd}'"])
            elif terminal == "lxterm" and shutil.which("lxterm") and subprocess.run(["lxterm", "-version"], capture_output=True).returncode == 0:
                subprocess.Popen(["lxterm", "-e", "bash", "-c", core_cmd])
            elif terminal == "mate-terminal" and shutil.which("mate-terminal") and subprocess.run(["mate-terminal", "--version"], capture_output=True).returncode == 0:
                subprocess.Popen(["mate-terminal", "-e", f"bash -c '{core_cmd}'"])
            elif terminal == "mlterm" and shutil.which("mlterm"):
                result = subprocess.run(["mlterm", "--version"], capture_output=True, text=True)
                if "mlterm" in result.stdout:
                    subprocess.Popen(["bash", "-c", f"mlterm -e bash -c '{core_cmd}'"])
            elif terminal == "xfce4-terminal" and shutil.which("xfce4-terminal") and subprocess.run(["xfce4-terminal", "--version"], capture_output=True).returncode == 0:
                subprocess.Popen(["xfce4-terminal", "-x", "bash", "-c", core_cmd])
            elif terminal == "xterm" and shutil.which("xterm") and subprocess.run(["xterm", "-version"], capture_output=True).returncode == 0:
                subprocess.Popen(["xterm", "-e", "bash", "-c", core_cmd])
            else:
                subprocess.Popen(["/bin/bash", "-c", core_cmd])
        else:
            subprocess.Popen(["/bin/bash", "-c", core_cmd])

        time.sleep(3)
        process_ids = find_make_model_processes(base_model)
        if process_ids:
            wait_for_process_completion(process_ids, base_model)

        target_file = os.path.join(MODELS_DIR, f"ggml-{model_name}.bin")
        alt_file = os.path.join(work_dir, "models", f"ggml-{model_name}.bin")
        if os.path.exists(alt_file) and not os.path.exists(target_file):
            try:
                os.symlink(alt_file, target_file)
            except Exception:
                pass

        return True, f"Model {model_name} installation completed."
    except OSError as e:
        return False, f"Error executing command: {e}"


@st.cache_data(ttl=60)
def daemon_service_exists() -> bool:
    """True when the systemd user service of the switchboard is installed (cached: it is checked on every page refresh)."""
    try:
        return subprocess.run(["systemctl", "--user", "cat", DAEMON_SERVICE_NAME], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def daemon_service_is_active() -> bool:
    try:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", DAEMON_SERVICE_NAME], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def daemon_start_method() -> str:
    """How this Web GUI can start the daemon: 'process', 'systemd', or '' when it cannot.
    The service of a normal installation runs this very panel together with the daemon (my_gui.sh), so it is already active
    when only the daemon was stopped: starting the service again would do nothing. The daemon is then launched as a process
    that inherits the environment of the panel (GEMINI_API_KEY, audio and D-Bus variables)."""
    if os.path.isfile(os.path.join(BASE_DIR, DAEMON_SCRIPT_NAME)) and os.environ.get("GEMINI_API_KEY"):
        return "process"
    if daemon_service_exists() and not daemon_service_is_active():
        return "systemd"
    return ""


def start_daemon_process() -> Tuple[bool, str]:
    """Starts the daemon from the Web GUI. Returns (started, text_key); the text lives in gui.json.
    The daemon writes to the same output as the panel, so its messages show up in the usual log (./my_gui.sh --logs)."""
    method = daemon_start_method()
    if not method:
        return False, "ui_daemon_start_impossible"
    proc = None
    if method == "systemd":
        try:
            result = subprocess.run(["systemctl", "--user", "start", DAEMON_SERVICE_NAME], capture_output=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return False, "ui_daemon_start_failed"
        if result.returncode != 0:
            return False, "ui_daemon_start_failed"
    else:
        try:
            # Through the launcher, so the daemon is started again if it dies by itself (as in the normal start); without it, as a plain process
            launcher = os.path.join(BASE_DIR, LAUNCHER_SCRIPT_NAME)
            command = ["bash", launcher, "--daemon-only"] if os.path.isfile(launcher) else [sys.executable, "-u", os.path.join(BASE_DIR, DAEMON_SCRIPT_NAME)]
            proc = subprocess.Popen(command, cwd=BASE_DIR, stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            return False, "ui_daemon_start_failed"
    deadline = time.time() + DAEMON_START_WAIT_SECONDS
    started_at = time.time()
    while time.time() < deadline:
        try:
            if float(get_volatile("daemon_heartbeat", "0")) >= started_at - 1:
                return True, "ui_daemon_start_ok"
        except ValueError:
            pass
        if proc is not None and proc.poll() is not None:
            return False, "ui_daemon_start_failed"
        time.sleep(0.5)
    return True, "ui_daemon_start_slow"


def update_log_paths() -> Tuple[str, str]:
    """RAM-backed log and pid files of the system update (so the update output does not wear the SD card)."""
    return (os.path.join(RAM_STATE_DIR, f"ai-switchboard-update-{os.getuid()}.log"),
            os.path.join(RAM_STATE_DIR, f"ai-switchboard-update-{os.getuid()}.pid"))


def pid_is_running(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8") as stat_file:
            return stat_file.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, IndexError):
        return False


def start_system_update(sudo_password: str) -> bool:
    """Runs 'apt-get update' and 'apt-get upgrade' as a detached process whose output goes to a RAM log file."""
    log_path, pid_path = update_log_paths()
    inner_command = "apt-get update && apt-get -y -o Dpkg::Options::=--force-confold upgrade"
    sudo_part = 'sudo -S -p ""' if sudo_password else "sudo -n"
    shell_command = f'{sudo_part} env LC_ALL=C DEBIAN_FRONTEND=noninteractive bash -c {shlex.quote(inner_command)}; echo "{UPDATE_EXIT_MARKER} $?"'
    try:
        with open(log_path, "w", encoding="utf-8") as log_file:
            proc = subprocess.Popen(["bash", "-c", shell_command], stdin=subprocess.PIPE, stdout=log_file, stderr=subprocess.STDOUT,
                                    text=True, start_new_session=True)
        with open(pid_path, "w", encoding="utf-8") as pid_file:
            pid_file.write(str(proc.pid))
        try:
            proc.stdin.write(sudo_password + "\n")
            proc.stdin.close()
        except OSError:
            pass
        return True
    except OSError:
        return False


def read_system_update() -> Dict[str, Any]:
    """State of the system update: {'state': 'idle'|'running'|'done', 'log': str, 'exit_code': Optional[int], 'errors': List[str]}."""
    log_path, pid_path = update_log_paths()
    if not os.path.exists(log_path):
        return {"state": "idle", "log": "", "exit_code": None, "errors": []}
    try:
        with open(log_path, "rb") as log_file:
            log_file.seek(0, os.SEEK_END)
            log_file.seek(max(0, log_file.tell() - UPDATE_LOG_TAIL_BYTES))
            log_text = log_file.read().decode("utf-8", errors="replace")
    except OSError:
        log_text = ""
    exit_code: Optional[int] = None
    for line in log_text.splitlines():
        if line.startswith(UPDATE_EXIT_MARKER):
            try:
                exit_code = int(line.split()[-1])
            except ValueError:
                exit_code = None
    marker_seen = UPDATE_EXIT_MARKER in log_text
    running = False
    if not marker_seen:
        try:
            with open(pid_path, "r", encoding="utf-8") as pid_file:
                running = pid_is_running(int(pid_file.read().strip()))
        except (OSError, ValueError):
            running = False
    errors = [line.strip() for line in log_text.splitlines() if line.strip().startswith(UPDATE_ERROR_PREFIXES)]
    return {"state": "running" if running else "done", "log": log_text, "exit_code": exit_code, "errors": errors}


def init_db() -> None:
    """Initializes the database schema, runs safe column migrations, and defines global settings."""
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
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

    migrate_text_model_choice(conn)
    migrate_live_model_choice(conn)

    conn.commit()
    conn.close()


LOCALIZED_KEYS = [
    "assistant_name", "assistant_gender", "owner_type",
    "priority_keywords", "memory_rules", "business_description",
    "expected_calls", "initial_greeting", "extra_prompt", "text_model",
    "spam_providers",
    "assistant_name_female", "assistant_name_male",   # The name saved for each gender (ASSISTANT_NAME_BY_GENDER_PREFIX + gender key)
    "assistant_voice_female", "assistant_voice_male"   # The voice saved for each gender (ASSISTANT_VOICE_BY_GENDER_PREFIX + gender key)
]

_RUN_CACHE = threading.local()


def begin_settings_cache() -> None:
    """Loads all settings once into a thread-local dict and resets the per-run filter catalog cache."""
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        values = dict(conn.execute("SELECT key, value FROM settings").fetchall())
    finally:
        conn.close()
    _RUN_CACHE.settings = values
    _RUN_CACHE.catalog = None


def invalidate_settings_cache() -> None:
    """Clears the thread-local caches so the next read queries SQLite."""
    _RUN_CACHE.settings = None
    _RUN_CACHE.catalog = None

def get_config(key: str, default_value: str) -> str:
    """Retrieves standard or localized configuration elements from the per-run cache (or SQLite)."""
    values = getattr(_RUN_CACHE, "settings", None)
    if values is None:
        begin_settings_cache()
        values = _RUN_CACHE.settings
    current_lang = values.get("language", DEFAULT_LANGUAGE)

    if key in LOCALIZED_KEYS:
        lang_key = f"{current_lang}_{key}"
        if lang_key in values:
            return values[lang_key]
        if key == "spam_providers":
            return default_value

    return values.get(key, default_value)


def has_config(key: str) -> bool:
    """True when a setting has ever been stored (an empty value still counts), using the same lookup order as get_config."""
    values = getattr(_RUN_CACHE, "settings", None)
    if values is None:
        begin_settings_cache()
        values = _RUN_CACHE.settings
    current_lang = values.get("language", DEFAULT_LANGUAGE)

    if key == "spam_providers":
        return f"{current_lang}_{key}" in values
    if key in LOCALIZED_KEYS:
        return (f"{current_lang}_{key}" in values) or (key in values)
    return key in values


def set_config(key: str, value: Any) -> None:
    """Persists standard or localized settings dynamically to the database and updates the per-run cache."""
    str_value = str(value)
    values = getattr(_RUN_CACHE, "settings", None)
    if values is not None:
        current_lang = values.get("language", DEFAULT_LANGUAGE)
    else:
        conn_lang = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        try:
            res_lang = conn_lang.execute("SELECT value FROM settings WHERE key='language'").fetchone()
            current_lang = res_lang[0] if res_lang else DEFAULT_LANGUAGE
        finally:
            conn_lang.close()

    db_key = f"{current_lang}_{key}" if key in LOCALIZED_KEYS else key

    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    try:
        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (db_key, str_value))
        conn.commit()
    finally:
        conn.close()

    if values is not None:
        values[db_key] = str_value
        if key in ("language", "memory_rules"):
            _RUN_CACHE.catalog = None


def ram_state_path() -> str:
    """Path of the RAM-backed state file written by the daemon (same logic as phone_assistant.py)."""
    if os.path.isdir(RAM_STATE_DIR) and os.access(RAM_STATE_DIR, os.W_OK):
        return os.path.join(RAM_STATE_DIR, f"ai-switchboard-state-{os.getuid()}.json")
    return ""


def get_volatile(key: str, default_value: str) -> str:
    """Reads a volatile value (heartbeats) from RAM, and from the database when the daemon had no RAM directory."""
    path = ram_state_path()
    if path:
        try:
            with open(path, "r", encoding="utf-8") as state_file:
                data = json.load(state_file)
            if isinstance(data, dict) and key in data:
                return str(data[key])
        except (OSError, ValueError):
            pass
    return get_config(key, default_value)


def count_model_request(model_id: str) -> None:
    """Counts one request of the current quota day (the daemon counts its own; both are shown in the Models panel)."""
    key = f"{QUOTA_USAGE_KEY_PREFIX}{quota_day_stamp()}:{model_id}"
    try:
        set_config(key, int(get_config(key, "0")) + 1)
    except ValueError:
        set_config(key, 1)


def record_quota_error(model_id: str, error: BaseException) -> None:
    """Saves the quota error of a model so the Models panel (and the daemon) know it is blocked until the quota is renewed."""
    facts = parse_quota_error(error)
    if facts is None:
        return
    now = time.time()
    wait = facts["retry_seconds"]
    if facts["daily"] and wait <= 0:
        wait = next_quota_reset_epoch(now) - now
    facts.update({"model": model_id, "at": now, "until": now + wait if wait >= QUOTA_BLOCK_MIN_SECONDS else 0.0})
    set_config(QUOTA_STATE_KEY_PREFIX + model_id, json.dumps(facts))


def read_model_usage_today(model_id: str) -> int:
    try:
        return int(get_config(f"{QUOTA_USAGE_KEY_PREFIX}{quota_day_stamp()}:{model_id}", "0"))
    except ValueError:
        return 0


def read_model_quota_state(model_id: str) -> Dict[str, Any]:
    """Last quota error of a model ({} when it never hit its limit)."""
    try:
        state = json.loads(get_config(QUOTA_STATE_KEY_PREFIX + model_id, "") or "{}")
        return state if isinstance(state, dict) else {}
    except ValueError:
        return {}


def db_slider(label: str, config_key: str, widget_key: str, default_value: str, cast, after_save: Optional[Callable[[Any], None]] = None, **slider_kwargs) -> Any:
    """Slider bound to a database setting through a stable widget key.

    The widget identity no longer depends on the value read from the database, and the value is saved
    inside the on_change callback (before the script reruns). This avoids the slider falling back to its
    previous value when the stored value changes in the middle of a rerun."""
    if widget_key not in st.session_state:
        try:
            st.session_state[widget_key] = cast(float(get_config(config_key, default_value)))
        except ValueError:
            st.session_state[widget_key] = cast(float(default_value))

    def _save_value() -> None:
        if widget_key in st.session_state:
            set_config(config_key, st.session_state[widget_key])
            if after_save is not None:
                after_save(st.session_state[widget_key])   # Runs in the same callback, before the script reruns

    return st.slider(label, key=widget_key, on_change=_save_value, **slider_kwargs)


def _follow_server_silence(server_silence_ms: Any) -> None:
    """When the silence of the server VAD changes, the hybrid VAD silence becomes that value plus HYBRID_VAD_SILENCE_OFFSET_MS."""
    hybrid_silence_ms = int(server_silence_ms) + HYBRID_VAD_SILENCE_OFFSET_MS
    set_config("hybrid_vad_silence_ms", hybrid_silence_ms)
    st.session_state["slider_hybrid_vad_silence"] = hybrid_silence_ms


def db_checkbox(label: str, config_key: str, widget_key: str, default_value: bool = False) -> bool:
    """Checkbox bound to a database setting through a stable widget key.

    The stored value is loaded once per browser session and written inside the on_change callback,
    so the choice survives page reloads, new sessions and other devices (e.g. the Android app)."""
    if widget_key not in st.session_state:
        st.session_state[widget_key] = get_config(config_key, "true" if default_value else "false") == "true"

    def _save_value() -> None:
        if widget_key in st.session_state:
            set_config(config_key, "true" if st.session_state[widget_key] else "false")

    return st.checkbox(label, key=widget_key, on_change=_save_value)


def db_number(label: str, config_key: str, widget_key: str, default_value: str, **number_kwargs: Any) -> int:
    """Integer input bound to a database setting through a stable widget key (same pattern as db_checkbox and db_slider):
    the stored value is loaded when the browser session starts and written inside the on_change callback."""
    if widget_key not in st.session_state:
        try:
            st.session_state[widget_key] = int(float(get_config(config_key, default_value)))
        except ValueError:
            st.session_state[widget_key] = int(float(default_value))

    def _save_value() -> None:
        if widget_key in st.session_state:
            set_config(config_key, int(st.session_state[widget_key]))

    return int(st.number_input(label, key=widget_key, on_change=_save_value, step=1, **number_kwargs))


def db_choice(label: str, options: Any, config_key: str, widget_key: str, default_value: str, widget: str = "radio",
              format_func: Any = None, on_save: Any = None, **widget_kwargs: Any) -> str:
    """Radio or selectbox bound to a database setting through a stable widget key (same pattern as db_checkbox and db_slider):
    the stored value is loaded when the browser session starts (or when it is no longer one of the options) and the new one is
    written inside the on_change callback, before the page reruns. on_save(value) runs after the value is saved."""
    options = list(options)
    if st.session_state.get(widget_key) not in options:
        stored = get_config(config_key, default_value)
        st.session_state[widget_key] = stored if stored in options else default_value

    def _save_value() -> None:
        value = st.session_state.get(widget_key)
        if value in options:
            set_config(config_key, value)
            if on_save is not None:
                on_save(value)

    control = st.radio if widget == "radio" else st.selectbox
    return control(label, options, key=widget_key, format_func=format_func or str, on_change=_save_value, **widget_kwargs)


ONION_DIR = os.path.join(BASE_DIR, "onion_data")


def load_onion_clients() -> List[Dict[str, Any]]:
    """Reads the paired-device keys written by the daemon (folder <BASE_DIR>/onion_data/clients)."""
    clients: List[Dict[str, Any]] = []
    clients_dir = os.path.join(ONION_DIR, "clients")
    if os.path.isdir(clients_dir):
        for fname in sorted(os.listdir(clients_dir)):
            if fname.endswith(".json"):
                try:
                    with open(os.path.join(clients_dir, fname), "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if data.get("name") and data.get("priv"):
                        clients.append(data)
                except Exception:
                    pass
    return clients


def make_qr_png(text: str):
    """Returns the QR code as PNG bytes, or None if the optional 'qrcode' package is missing."""
    try:
        import io
        import qrcode
        buf = io.BytesIO()
        qrcode.make(text).save(buf)
        return buf.getvalue()
    except Exception:
        return None


def _rerun_fragment() -> None:
    """Refreshes only the Tor panel when it runs as a fragment, otherwise the whole page."""
    try:
        st.rerun(scope="fragment")
    except st.errors.StreamlitAPIException:
        st.rerun()


@st.fragment(run_every=2)
def render_system_update_panel() -> None:
    """System update panel (apt update + apt upgrade). A fragment that refreshes itself, so the output follows the update live."""
    update = read_system_update()
    if update["state"] == "idle":
        st.caption(trans.get("ui_update_desc", "Runs 'apt update' and 'apt upgrade' on this Linux server and shows the output here. Do it when no call is in progress; some services may restart and a reboot may be needed afterwards."))
        if not st.session_state.get("confirm_system_update", False):
            if st.button(trans.get("ui_btn_update_system", "🔄 Update Linux (apt update + upgrade)"), key="btn_update_system", use_container_width=True):
                st.session_state.confirm_system_update = True
                st.rerun(scope="fragment")
        else:
            conn_u = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            call_active = conn_u.execute("SELECT COUNT(*) FROM calls WHERE tag=?", (in_progress_label,)).fetchone()[0] > 0
            conn_u.close()
            if call_active:
                st.warning(trans.get("ui_update_call_active", "A call is in progress. Wait until it ends before updating."))
            update_pwd = st.text_input(trans.get("ui_sudo_password_label_update", "Sudo password (required to update):"), type="password", key="update_sudo_pwd")
            uc1, uc2 = st.columns(2)
            with uc1:
                if st.button(trans.get("ui_btn_update_start", "✅ Start the update"), key="btn_update_start", use_container_width=True, disabled=call_active):
                    st.session_state.confirm_system_update = False
                    if not start_system_update(update_pwd):
                        st.error(trans.get("ui_update_start_failed", "The update could not be started."))
                    st.rerun(scope="fragment")
            with uc2:
                if st.button(trans.get("modal_btn_cancel", "❌ Cancel"), key="btn_update_cancel", use_container_width=True):
                    st.session_state.confirm_system_update = False
                    st.rerun(scope="fragment")
        return

    if update["state"] == "running":
        st.info(trans.get("ui_update_running", "⏳ Update in progress... do not turn off the server."))
    elif update["exit_code"] == 0 and not update["errors"]:
        st.success(trans.get("ui_update_ok", "✅ The update finished without errors."))
    elif update["exit_code"] is None:
        st.error(trans.get("ui_update_interrupted", "❌ The update was interrupted before it finished. Check the output below."))
    else:
        st.error(trans.get("ui_update_failed", "❌ The update finished with errors (exit code {code}). Check the output below.").format(code=update["exit_code"]))
    if update["errors"]:
        st.markdown(f"**{trans.get('ui_update_error_lines', 'Lines with errors:')}**")
        st.code("\n".join(update["errors"][-15:]), language=None)
    st.code("\n".join(update["log"].splitlines()[-60:]) or "...", language=None)
    if update["state"] == "done":
        if os.path.exists("/var/run/reboot-required"):
            st.warning(trans.get("ui_update_reboot_required", "🔁 The system asks for a reboot to finish the update."))
        if st.button(trans.get("ui_update_clear", "🧹 Close this result"), key="btn_update_clear", use_container_width=True):
            for leftover in update_log_paths():
                try:
                    os.remove(leftover)
                except OSError:
                    pass
            st.rerun(scope="fragment")


def bt_read_result() -> Dict[str, Any]:
    """Last command of the daemon ({} when there is none)."""
    try:
        data = json.loads(get_config(BT_RESULT_SETTING, ""))
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def bt_result_is_active(result: Dict[str, Any]) -> bool:
    """True while a command is waiting for the daemon or running."""
    age = time.time() - float(result.get("time", 0) or 0)
    status = result.get("status", "")
    return (status == BT_STATUS_PENDING and age < BT_PENDING_STALE_SECONDS) or (status == BT_STATUS_RUNNING and age < BT_RUNNING_STALE_SECONDS)


def bt_read_devices() -> List[Dict[str, Any]]:
    try:
        data = json.loads(get_volatile(BT_DEVICES_STATE_KEY, "[]"))
        return data if isinstance(data, list) else []
    except ValueError:
        return []


def bt_signal_bars(rssi: Any) -> str:
    if rssi is None:
        return BT_SIGNAL_UNKNOWN
    for minimum, bars in BT_SIGNAL_LEVELS:
        if rssi >= minimum:
            return bars
    return BT_SIGNAL_WEAKEST


def bt_remove_stale_sudo_files(active_command_id: str) -> None:
    """Deletes password files of commands that are over (the daemon deletes the one it reads; this covers a daemon that never did)."""
    if not os.path.isdir(RAM_STATE_DIR):
        return
    prefix = f"{BT_SUDO_FILE_PREFIX}{os.getuid()}-"
    for file_name in os.listdir(RAM_STATE_DIR):
        if file_name.startswith(prefix) and file_name[len(prefix):] != active_command_id:
            try:
                os.remove(os.path.join(RAM_STATE_DIR, file_name))
            except OSError:
                pass


def bt_send_command(action: str, address: str = "", reset_services: bool = False, sudo_password: str = "") -> None:
    """Writes a command for the daemon. The sudo password (only for restarting system services) travels in a RAM file and never touches the disk."""
    command_id = uuid.uuid4().hex
    has_password = False
    if sudo_password and os.path.isdir(RAM_STATE_DIR):
        password_path = os.path.join(RAM_STATE_DIR, f"{BT_SUDO_FILE_PREFIX}{os.getuid()}-{command_id}")
        file_descriptor = os.open(password_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as password_file:
            password_file.write(sudo_password)
        has_password = True
    set_config(BT_RESULT_SETTING, json.dumps({"id": command_id, "action": action, "address": address, "status": BT_STATUS_PENDING, "code": "", "detail": "", "passkey": "", "time": time.time()}))
    set_config(BT_COMMAND_SETTING, json.dumps({"id": command_id, "action": action, "address": address, "reset_services": reset_services, "has_password": has_password}))


def _safe_bt_manager_refresh_seconds() -> int:
    try:
        if bt_result_is_active(bt_read_result()):
            return BT_MANAGER_BUSY_REFRESH_SECONDS
    except Exception:
        pass
    return BT_MANAGER_IDLE_REFRESH_SECONDS


def _safe_tor_refresh_seconds() -> int:
    try:
        status = get_config("tor_status", "off")
        enabled = get_config("tor_enabled", "false").strip().lower() == "true"
        if status in ("starting", "stopping") or (enabled and status == "off"):
            return TOR_ACTIVE_REFRESH_SECONDS
    except Exception:
        pass
    return TOR_IDLE_REFRESH_SECONDS


@st.fragment(run_every=_safe_bt_manager_refresh_seconds())
def render_bluetooth_manager() -> None:
    """Pair a new phone and remove old ones with the mouse. The daemon does the work (BlueZ, bluetoothctl, systemctl); this panel
    sends the commands and shows the device list and the result."""
    begin_settings_cache()
    manage_enabled = db_checkbox(trans.get("ui_btm_enable", "Allow pairing and removing phones from this panel"), BT_GUI_MANAGE_SETTING, "chk_bt_gui_manage", True)
    if not manage_enabled:
        st.caption(trans.get("ui_btm_disabled", "Turned off: phones can only be paired from the terminal (see the README)."))
        return


    try:
        daemon_online = time.time() - float(get_volatile("daemon_heartbeat", "0")) <= DAEMON_HEARTBEAT_STALE_SECONDS
    except ValueError:
        daemon_online = False
    result = bt_read_result()
    busy = bt_result_is_active(result)
    bt_remove_stale_sudo_files(str(result.get("id", "")) if busy else "")
    if not daemon_online:
        st.warning(trans.get("ui_btm_daemon_offline", "The switchboard is not running: start it to pair or remove phones."))
    controls_disabled = busy or not daemon_online

    # --- What the last command did ---
    texts = trans.get("ui_btm_result_texts", {})
    code = str(result.get("code", ""))
    detail = str(result.get("detail", ""))
    if busy:
        if result.get("status") == BT_STATUS_PENDING:
            st.info("⏳ " + trans.get("ui_btm_waiting_daemon", "Sending the order to the switchboard..."))
        elif code == "pair_confirm" and result.get("passkey"):
            st.info("🔐 " + trans.get("ui_btm_confirm_code", "Check that this code is the same on the phone and accept the pairing there:") + f"\n\n## {result['passkey']}")
        else:
            st.info("⏳ " + texts.get(code, trans.get("ui_btm_working", "Working...")))
    elif result.get("status") in (BT_STATUS_OK, BT_STATUS_ERROR, BT_STATUS_BUSY) and code:
        message = texts.get(code, code).format(detail=detail, address=result.get("address", ""))
        (st.success if result.get("status") == BT_STATUS_OK else st.warning)(message)

    devices = bt_read_devices()
    paired_devices = [device for device in devices if device.get("paired")]

    # --- Pair a new phone ---
    st.markdown("**" + trans.get("ui_btm_pair_title", "➕ Pair a new phone") + "**")
    st.caption(trans.get("ui_btm_pair_help", "On the phone: turn Bluetooth on, keep its Bluetooth settings screen open and the screen on. Press Search, choose the phone and accept the request on it when it appears (compare the code)."))
    if any(device.get("is_phone") for device in paired_devices):
        st.warning(trans.get("ui_btm_old_phone_warning", "A phone is already paired. The switchboard works with one phone at a time: remove the old one below first, or oFono may fail and the calls may be silent."))
    if st.button(trans.get("ui_btm_scan", "🔍 Search for devices"), key="btn_bt_scan", disabled=controls_disabled, use_container_width=True):
        bt_send_command("scan")
        st.rerun()
    show_all = st.checkbox(trans.get("ui_btm_show_all", "Show also devices that are not phones or have no name"), key="chk_bt_show_all")
    candidates = [device for device in devices if not device.get("paired") and (show_all or (device.get("is_phone") and device.get("named")))]
    if not candidates:
        st.caption(trans.get("ui_btm_no_candidates", "No phones found yet. Press Search."))
    for device in candidates:
        name_col, action_col = st.columns([3, 1.2])
        name_col.markdown(f"{BT_ICON_PHONE if device.get('is_phone') else BT_ICON_OTHER} **{device.get('name', '')}**  \n`{device.get('address', '')}` {bt_signal_bars(device.get('rssi'))}")
        if action_col.button(trans.get("ui_btm_pair_button", "Pair"), key=f"btn_bt_pair_{device.get('address')}", disabled=controls_disabled, use_container_width=True):
            bt_send_command("pair", str(device.get("address", "")))
            st.rerun()

    # --- Remove a phone and reset the audio / telephony services ---
    st.markdown("**" + trans.get("ui_btm_remove_title", "🗑️ Remove a phone and reset audio and telephony") + "**")
    st.caption(trans.get("ui_btm_remove_help", "Needed when you change your phone. It removes the phone from Bluetooth and restarts Bluetooth, oFono and the audio services, like the commands of the README."))
    reset_after = st.checkbox(trans.get("ui_btm_reset_after", "Also restart Bluetooth, oFono and the audio services (recommended)"), value=True, key="chk_bt_reset_after")
    needs_password_field = reset_after and os.geteuid() != 0   # Not tested by running sudo: every try would be written to the system log

    def _confirmation_form(form_key: str, submit_label: str) -> Tuple[bool, str]:
        """Password box and confirmation button in one form: the browser sends both together, so the password is never left behind."""
        with st.form(key=form_key, border=False):
            typed_password = st.text_input(trans.get("ui_btm_sudo_label", "Sudo password (only if your user needs it to restart Bluetooth and oFono; otherwise leave it empty):"), type="password") if needs_password_field else ""
            confirmed = st.form_submit_button(submit_label, disabled=controls_disabled, use_container_width=True)
        return confirmed, typed_password

    if not paired_devices:
        st.caption(trans.get("ui_btm_no_paired", "No paired devices."))
    for device in paired_devices:
        name_col, action_col = st.columns([3, 1.2])
        state_icon = "🟢" if device.get("connected") else "⚪"
        name_col.markdown(f"{BT_ICON_PHONE if device.get('is_phone') else BT_ICON_OTHER} **{device.get('name', '')}** {state_icon}  \n`{device.get('address', '')}`")
        address = str(device.get("address", ""))
        if st.session_state.get("bt_confirm_remove") == address:
            st.warning(trans.get("ui_btm_remove_confirm", "Remove {name}? The phone will have to be paired again to use it.").format(name=device.get("name", address)))
            confirmed, typed_password = _confirmation_form(f"form_bt_remove_{address}", trans.get("ui_btm_confirm_yes", "Yes, remove"))
            if confirmed:
                st.session_state["bt_confirm_remove"] = ""
                bt_send_command("remove", address, reset_services=reset_after, sudo_password=typed_password)
                st.rerun()
            if st.button(trans.get("ui_btm_confirm_no", "Cancel"), key=f"btn_bt_remove_no_{address}", use_container_width=True):
                st.session_state["bt_confirm_remove"] = ""
                st.rerun()
        elif action_col.button(trans.get("ui_btm_remove_button", "Remove"), key=f"btn_bt_remove_{address}", disabled=controls_disabled, use_container_width=True):
            st.session_state["bt_confirm_remove"] = address
            st.rerun()
    if st.session_state.get("bt_confirm_reset"):
        confirmed, typed_password = _confirmation_form("form_bt_reset", trans.get("ui_btm_reset_confirm", "Yes, restart"))
        if confirmed:
            st.session_state["bt_confirm_reset"] = False
            bt_send_command("reset", sudo_password=typed_password)
            st.rerun()
        if st.button(trans.get("ui_btm_confirm_no", "Cancel"), key="btn_bt_reset_no", use_container_width=True):
            st.session_state["bt_confirm_reset"] = False
            st.rerun()
    elif st.button(trans.get("ui_btm_reset_only", "🔄 Only restart Bluetooth, oFono and audio services"), key="btn_bt_reset_only", disabled=controls_disabled, use_container_width=True):
        st.session_state["bt_confirm_reset"] = True
        st.rerun()
    st.caption(trans.get("ui_btm_during_call", "Nothing is done while a call is in progress."))


@st.fragment(run_every=BT_PANEL_REFRESH_SECONDS)
def render_bluetooth_panel() -> None:
    """Phone Bluetooth link status and the error counters kept by the daemon's reconnection watchdog.
    It is a fragment that refreshes itself, so the status follows the daemon without reloading the page."""
    begin_settings_cache()
    def _counter(key: str) -> int:
        try:
            return int(float(get_config(key, "0")))
        except ValueError:
            return 0

    with st.container(border=True):
        try:
            heartbeat_age = time.time() - float(get_volatile("daemon_heartbeat", "0"))
        except ValueError:
            heartbeat_age = float("inf")

        bt_state = get_config("bt_state", "unknown")
        bt_device = get_config("bt_device_name", "")
        try:
            bt_heartbeat_age = time.time() - float(get_volatile("bt_heartbeat", "0"))
        except ValueError:
            bt_heartbeat_age = float("inf")
        if heartbeat_age > DAEMON_HEARTBEAT_STALE_SECONDS or bt_state == "unknown" or bt_heartbeat_age > BT_STATE_STALE_SECONDS:
            bt_badge = trans.get("ui_bt_status_unknown", "⚪ Unknown (daemon offline or not checked yet)")
        elif bt_state == "connected":
            bt_badge = trans.get("ui_bt_status_connected", "🟢 Connected ({device})").format(device=bt_device)
        elif bt_state == "profile_not_ready":
            bt_badge = trans.get("ui_bt_status_profile_not_ready", "🟠 Connected, call profile not ready ({device})").format(device=bt_device)
        elif bt_state == "no_device":
            bt_badge = trans.get("ui_bt_status_no_device", "⚪ No paired phone found")
        else:
            bt_badge = trans.get("ui_bt_status_disconnected", "🔴 Disconnected ({device}) - reconnecting automatically").format(device=bt_device)
        st.markdown(f"**{trans.get('ui_bt_status_label', 'Status:')}** {bt_badge}")
        failed_checks = _counter(BT_FAILURES_KEY)
        if failed_checks >= BT_FAILURES_WARN_COUNT and heartbeat_age <= DAEMON_HEARTBEAT_STALE_SECONDS:
            st.warning(trans.get("ui_bt_watchdog_failing", "The daemon is running, but the last {count} Bluetooth checks failed: the system service (usually oFono) does not answer. If it does not recover by itself, use *Only restart Bluetooth, oFono and audio services* in *Pair or remove phones*.").format(count=failed_checks))
        try:
            battery_percent = int(float(get_config("bt_battery", str(BATTERY_UNKNOWN))))
        except ValueError:
            battery_percent = BATTERY_UNKNOWN
        if bt_state == "connected" and bt_heartbeat_age <= BT_STATE_STALE_SECONDS and battery_percent >= 0:
            battery_text = trans.get("ui_bt_battery", "🔋 Phone battery: {percent}%").format(percent=battery_percent)
        else:
            battery_text = trans.get("ui_bt_battery_unknown", "🔋 Phone battery: not reported")
        st.caption(battery_text)

        st.caption(trans.get(
            "ui_bt_counters",
            "Lost connections: {lost} | Restored connections: {restored} | Failed reconnection attempts: {failed}"
        ).format(
            lost=_counter("bt_lost_count"),
            restored=_counter("bt_restored_count"),
            failed=_counter("bt_failed_attempts_count")
        ))

        last_event = get_config("bt_last_event", "")
        if last_event:
            event_code, _, event_rest = last_event.partition("|")
            event_time, _, event_detail = event_rest.partition("|")
            event_labels = trans.get("ui_bt_event_labels", {
                "lost": "Connection lost",
                "restored": "Connection restored",
                "failed": "Reconnection attempt failed"
            })
            event_text = event_labels.get(event_code, event_code)
            if event_detail:
                event_text = f"{event_text}: {event_detail}"
            st.caption(trans.get("ui_bt_last_event", "Last event ({time}): {event}").format(time=event_time, event=event_text))

        if st.button(trans.get("ui_btn_bt_reset_counters", "🧹 Reset counters"), key="btn_bt_reset_counters", use_container_width=True):
            for counter_key in ("bt_lost_count", "bt_restored_count", "bt_failed_attempts_count"):
                set_config(counter_key, 0)
            set_config("bt_last_event", "")
            st.toast(trans.get("ui_toast_bt_counters_reset", "Bluetooth counters reset"))
            _rerun_fragment()


@st.fragment(run_every=_safe_tor_refresh_seconds())
def render_tor_panel() -> None:
    """Remote-access (Tor) panel. It is a fragment that refreshes itself automatically
    (5 s while starting/stopping, 15 s when steady) without reloading the whole page."""
    begin_settings_cache()
    with st.container(border=True):
        st.caption(trans.get("ui_tor_desc", "Lets the Android app reach this panel through a private Tor onion service."))

        tor_enabled = get_config("tor_enabled", "false").strip().lower() == "true"
        tor_status = get_config("tor_status", "off")
        tor_progress = get_config("tor_progress", "0")
        tor_onion = get_config("tor_onion", "")
        tor_error = get_config("tor_error", "")
        try:
            tor_hb_age = time.time() - float(get_volatile("daemon_heartbeat", "0"))
        except ValueError:
            tor_hb_age = 1e9

        # What the user should see: the daemon needs a few seconds to react to the switch.
        if tor_hb_age > DAEMON_HEARTBEAT_STALE_SECONDS:
            tor_shown = "off"                       # daemon offline: its Tor instance is gone too
        elif tor_enabled and tor_status == "off":
            tor_shown, tor_progress = "starting", "0"
        elif not tor_enabled and tor_status != "off":
            tor_shown = "stopping"
        else:
            tor_shown = tor_status

        if tor_shown == "running":
            tor_badge = trans.get("ui_tor_status_running", "🟢 Active")
        elif tor_shown == "starting":
            tor_badge = trans.get("ui_tor_status_starting", "🟡 Starting ({progress}%)").format(progress=tor_progress)
        elif tor_shown == "stopping":
            tor_badge = trans.get("ui_tor_status_stopping", "🟡 Stopping...")
        elif tor_shown == "error":
            tor_reason = trans.get(f"ui_tor_error_{tor_error}", trans.get("ui_tor_error_unknown", "Unknown error."))
            tor_badge = trans.get("ui_tor_status_error", "🔴 Error: {reason}").format(reason=tor_reason)
        else:
            tor_badge = trans.get("ui_tor_status_off", "⚫ Off")
        st.markdown(f"**{trans.get('ui_tor_status_label', 'Status:')}** {tor_badge}")

        if "confirm_tor_disable" not in st.session_state:
            st.session_state.confirm_tor_disable = False

        if not tor_enabled:
            if st.button(trans.get("ui_btn_tor_enable", "▶️ Enable remote access"), key="btn_tor_enable", use_container_width=True):
                st.session_state.confirm_tor_disable = False
                set_config("tor_enabled", "true")
                st.toast(trans.get("ui_toast_tor_enabled", "Remote access enabled"))
                st.rerun()
        elif not st.session_state.confirm_tor_disable:
            if st.button(trans.get("ui_btn_tor_disable", "⏹️ Disable remote access"), key="btn_tor_disable", use_container_width=True):
                st.session_state.confirm_tor_disable = True
                _rerun_fragment()
        else:
            st.warning(trans.get("ui_tor_disable_warning", "⚠️ If you are using this panel through the Android app, disabling remote access will cut your connection."))
            tc1, tc2 = st.columns(2)
            with tc1:
                if st.button(trans.get("ui_btn_tor_disable_yes", "✅ Yes, disable"), key="btn_tor_disable_yes", use_container_width=True):
                    st.session_state.confirm_tor_disable = False
                    set_config("tor_enabled", "false")
                    st.toast(trans.get("ui_toast_tor_disabled", "Remote access disabled"))
                    st.rerun()
            with tc2:
                if st.button(trans.get("modal_btn_cancel", "❌ Cancel"), key="btn_tor_disable_no", use_container_width=True):
                    st.session_state.confirm_tor_disable = False
                    _rerun_fragment()

        if "show_tor_pairing" not in st.session_state:
            st.session_state.show_tor_pairing = False

        if tor_shown == "running" and tor_onion:
            st.markdown(f"**{trans.get('ui_tor_onion_label', 'Onion address:')}**")
            st.code(tor_onion, language=None)
            copy_button(tor_onion, trans.get("ui_btn_copy", "📋 Copy"), trans.get("ui_copied", "✓ Copied"))
            if not st.session_state.show_tor_pairing:
                if st.button(trans.get("ui_btn_tor_show_pairing", "🔑 Show pairing code"), key="btn_tor_show_pairing", use_container_width=True):
                    st.session_state.show_tor_pairing = True
                    _rerun_fragment()
            else:
                st.warning(trans.get("ui_tor_pairing_warning", "🔑 Keep this code secret: anyone who has it can reach this panel through Tor."))
                st.caption(trans.get("ui_tor_pairing_hint", "Android app: scan the QR code, or paste the onion address and the access key in its two boxes, or paste the full pairing link in the first box. Tor Browser (PC): open the onion address and paste the access key when it asks for it."))
                copy_label = trans.get("ui_btn_copy", "📋 Copy")
                copied_label = trans.get("ui_copied", "✓ Copied")
                for client_idx, tor_client in enumerate(load_onion_clients()):
                    pairing_uri = f"aiphone://pair?onion={tor_onion}&key={tor_client['priv']}"
                    st.markdown(f"**{trans.get('ui_tor_pairing_device', 'Device: {name}').format(name=tor_client['name'])}**")
                    st.caption(trans.get("ui_tor_key_label", "Access key:"))
                    st.code(tor_client["priv"], language=None)
                    copy_button(tor_client["priv"], copy_label, copied_label)
                    with st.expander(trans.get("ui_tor_full_link", "Full pairing link (advanced)")):
                        st.code(pairing_uri, language=None)
                        copy_button(pairing_uri, copy_label, copied_label)
                    qr_png = make_qr_png(pairing_uri)
                    if qr_png:
                        st.image(qr_png, width=240)
                if st.button(trans.get("ui_btn_tor_hide_pairing", "🙈 Hide pairing code"), key="btn_tor_hide_pairing", use_container_width=True):
                    st.session_state.show_tor_pairing = False
                    _rerun_fragment()
        else:
            st.session_state.show_tor_pairing = False


def copy_button(text: str, label: str, done_label: str) -> None:
    """Renders a copy-to-clipboard button that also works on plain HTTP (LAN) pages, where the
    Clipboard API is unavailable, by falling back to a temporary selection and execCommand."""
    page_html = (
        f"""
        <style>
            html, body {{ margin: 0; padding: 0; overflow: hidden; background: transparent; }}
            #copy_btn {{ box-sizing: border-box; width: 100%; height: 38px; padding: 0 12px; cursor: pointer;
                        border: 1px solid #c4c8d0; border-radius: 8px; background: #f0f2f6; color: #31333f;
                        font: 14px "Source Sans Pro", sans-serif; }}
            #copy_btn:hover {{ border-color: #ff4b4b; color: #ff4b4b; }}
        </style>
        <button id="copy_btn">{html.escape(label)}</button>
        <script>
        const textToCopy = {json.dumps(text)};
        const button = document.getElementById("copy_btn");
        button.addEventListener("click", async () => {{
            let copied = false;
            try {{
                if (navigator.clipboard && window.isSecureContext) {{
                    await navigator.clipboard.writeText(textToCopy);
                    copied = true;
                }}
            }} catch (e) {{}}
            if (!copied) {{
                const area = document.createElement("textarea");
                area.value = textToCopy;
                area.style.position = "fixed";
                area.style.opacity = "0";
                document.body.appendChild(area);
                area.focus();
                area.select();
                try {{ copied = document.execCommand("copy"); }} catch (e) {{}}
                document.body.removeChild(area);
            }}
            if (copied) {{
                button.textContent = {json.dumps(done_label)};
                setTimeout(() => {{ button.textContent = {json.dumps(label)}; }}, 2000);
            }}
        }});
        </script>
        """
    )
    # st.iframe replaces st.components.v1.html in recent Streamlit releases; keep the old call for older ones.
    if hasattr(st, "iframe"):
        st.iframe(page_html, height=40)
    else:
        components.html(page_html, height=40)


def legacy_aac_copy_path(audio_path: str) -> str:
    """Path of the small AAC copy that older versions created next to a recording."""
    return os.path.splitext(audio_path)[0] + ".m4a"


_ALT_SPLIT_RE = re.compile(r"\s\|\s\[([^\]\n]{1,80})\]:\s")


def split_alternative_texts(text: str) -> Tuple[str, List[Tuple[str, str]]]:
    """'<Gemini text> | [Engine]: <alternative text>' -> (Gemini text, [(engine, alternative text), ...]).
    The old end-of-call format '[Live]: <text>' is shown without the '[Live]:' label."""
    cleaned = re.sub(r"^\[Live\]:\s*", "", text)
    parts = _ALT_SPLIT_RE.split(cleaned)
    alts = [(parts[i].strip(), parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]
    return parts[0].strip(), alts


def alternatives_markdown(alts: List[Tuple[str, str]]) -> str:
    """The alternative transcriptions, in grey, right after the Gemini text."""
    def esc(value: str) -> str:
        return value.replace("[", "\\[").replace("]", "\\]")
    return "".join(f" :gray[| **{esc(label)}:** {esc(alt)}]" for label, alt in alts)


def translation_key(text: str) -> str:
    """Key of the translation of one transcript line in calls.transcript_translated (the daemon computes the same key): a short hash
    of the normalized text of the line. A line edited by hand gets another key, so its old translation is no longer shown."""
    normalized = " ".join(str(text or "").split()).lower()
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]


def load_line_translations(transcript_translated: Any) -> Dict[str, str]:
    """Translations of the lines of a call: {translation_key: translated text}. Empty when the call has none."""
    if not transcript_translated:
        return {}
    try:
        lines = json.loads(transcript_translated).get("lines", {})
    except Exception:
        return {}
    return {str(key): str(value) for key, value in lines.items()} if isinstance(lines, dict) else {}


def transcript_table_markdown(rows: List[Tuple[str, str]], header_original: str, header_translation: str) -> str:
    """The lines of a translated call as a two-column table: the original on the left and its translation on the right."""
    def cell(value: str) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")
    table = [f"| {cell(header_original)} | {cell(header_translation)} |", "| --- | --- |"]
    table.extend(f"| {cell(original)} | {cell(translation)} |" for original, translation in rows)
    return "\n".join(table)


def render_pending_transcript(pending_lines: List[str], pending_rows: List[Tuple[str, str]], header_original: str, header_translation: str) -> None:
    """Draws the transcript lines gathered so far: a table when the call has translations, a single text otherwise."""
    if pending_rows:
        st.markdown(transcript_table_markdown(pending_rows, header_original, header_translation))
    elif pending_lines:
        st.markdown("\n\n".join(pending_lines))


def audio_mime_type(audio_path: str) -> str:
    """Returns the MIME type used to play a call recording."""
    return "audio/mpeg" if audio_path.lower().endswith(".mp3") else "audio/wav"


def remove_audio_files(wav_path: str) -> None:
    """Deletes a recording together with any legacy compressed copy."""
    for path in (wav_path, legacy_aac_copy_path(wav_path)):
        try:
            if path and os.path.exists(path):
                os.remove(path)
        except Exception:
            pass


def get_available_languages() -> List[str]:
    if not os.path.exists(LANG_DIR):
        return [DEFAULT_LANGUAGE]
    return sorted([d for d in os.listdir(LANG_DIR) if os.path.isdir(os.path.join(LANG_DIR, d))])


def pcm_to_wav_bytes(pcm_audio: bytes) -> bytes:
    """Wraps the raw output of Gemini Live (24 kHz, 16-bit, mono PCM) in a WAV container that the browser can play."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(VOICE_TEST_SAMPLE_WIDTH_BYTES)
        wav_file.setframerate(VOICE_TEST_SAMPLE_RATE)
        wav_file.writeframes(pcm_audio)
    return buffer.getvalue()


async def collect_live_voice_audio(api_key: str, model_id: str, speech_config: Any, prompt_text: str, api_version: str = "") -> bytes:
    """Opens a short Gemini Live session with the given voice, asks it to say prompt_text and returns the raw audio of that turn."""
    client = genai.Client(api_key=api_key, http_options={"api_version": api_version}) if api_version else genai.Client(api_key=api_key)
    config = types.LiveConnectConfig(response_modalities=["AUDIO"], speech_config=speech_config)
    pcm_audio = bytearray()
    async with client.aio.live.connect(model=model_id, config=config) as session:
        await session.send_realtime_input(text=prompt_text)
        async for message in session.receive():
            server_content = getattr(message, "server_content", None)
            if server_content is None:
                continue
            model_turn = getattr(server_content, "model_turn", None)
            for part in (getattr(model_turn, "parts", None) or []):
                inline_data = getattr(part, "inline_data", None)
                if inline_data and isinstance(getattr(inline_data, "data", None), bytes):
                    pcm_audio.extend(inline_data.data)
            if getattr(server_content, "turn_complete", False):
                break
    return bytes(pcm_audio)


def synthesize_voice_preview(phrase: str, voice_name: str, speech_language_code: str, prompt_template: str) -> Tuple[Optional[bytes], str]:
    """Says the phrase with a Gemini Live voice (the same model of the calls). Returns (WAV audio, "") or (None, VOICE_TEST_NO_KEY,
    VOICE_TEST_NO_AUDIO or the text of the error)."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None, VOICE_TEST_NO_KEY
    template = prompt_template or "[SYSTEM: Say EXACTLY this phrase, word by word, without adding anything else: '{phrase}']"
    try:
        prompt_text = template.format(phrase=phrase)
    except (KeyError, ValueError, IndexError):
        prompt_text = template.replace("{phrase}", phrase)
    voice_config = types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name or None))
    speech_config = None
    if speech_language_code:   # The accent of the language file, as in the calls
        try:
            speech_config = types.SpeechConfig(voice_config=voice_config, language_code=speech_language_code)
        except Exception:
            speech_config = None
    if speech_config is None:
        speech_config = types.SpeechConfig(voice_config=voice_config)
    live_model_id = selected_live_model()
    live_api_version = str(live_model_info(live_model_id).get("api_version", "") or "")
    count_model_request(live_model_id)
    event_loop = asyncio.new_event_loop()
    try:
        pcm_audio = event_loop.run_until_complete(asyncio.wait_for(
            collect_live_voice_audio(api_key, live_model_id, speech_config, prompt_text, live_api_version), timeout=VOICE_TEST_TIMEOUT_SECONDS))
    except Exception as request_error:
        record_quota_error(live_model_id, request_error)
        return None, describe_model_error(request_error)
    finally:
        event_loop.run_until_complete(event_loop.shutdown_asyncgens())   # Closes the stream of the session that was left when the turn ended
        event_loop.close()
    if not pcm_audio:
        return None, VOICE_TEST_NO_AUDIO
    return pcm_to_wav_bytes(pcm_audio), ""


@st.cache_data(show_spinner=False)
def _load_language_json_cached(path: str, mtime_ns: int) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_language_data(lang_code: str, file_name: str = "gui.json") -> Dict[str, Any]:
    path = os.path.join(LANG_DIR, lang_code, file_name)
    try:
        return _load_language_json_cached(path, os.stat(path).st_mtime_ns)
    except Exception:
        return {}


def apply_language_defaults(lang_code: str) -> None:
    gui_data = load_language_data(lang_code, "gui.json")
    spam_data = load_language_data(lang_code, "spam.json")
    defaults = gui_data.get("defaults", {})
    conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
    if defaults:
        for key, val in defaults.items():
            if key == BOSS_NAME_KEY:
                continue   # Global setting: a language never changes it
            db_key = f"{lang_code}_{key}"
            str_val = json.dumps(val, ensure_ascii=False) if isinstance(val, (list, dict)) else str(val)
            conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (db_key, str_val))
    for g_key, g_val in [(restored_key, str(DEFAULTS["settings"][restored_key])) for restored_key in DEFAULTS["restored_by_language_defaults"]]:
        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (g_key, g_val))
    # Restore the default greeting (legal notice) and default SPAM provider URLs of the selected language
    default_greeting = gui_data.get("default_legal_warning", "")
    if default_greeting:
        conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (f"{lang_code}_initial_greeting", default_greeting))
    for gender_key in GENDER_KEYS:   # The name and the voice saved for each gender go back to the default ones
        for per_gender_prefix in (ASSISTANT_NAME_BY_GENDER_PREFIX, ASSISTANT_VOICE_BY_GENDER_PREFIX):
            conn.execute("DELETE FROM settings WHERE key=?", (f"{lang_code}_{per_gender_prefix}{gender_key}",))
    default_providers = spam_data.get("providers", [])
    conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (f"{lang_code}_spam_providers", json.dumps(default_providers, ensure_ascii=False)))
    conn.execute("DELETE FROM settings WHERE key='spam_providers'")
    conn.commit()
    conn.close()


def migrate_category_prompts() -> None:
    """One-time migration (per language). The courier and workshop rules used to be part of the general
    instructions; they are now editable instructions of their categories. Saved categories get them once:
    a missing default category is added, and a saved one that has no instructions yet receives them.
    Duplicated in phone_assistant.py on purpose, so the result is the same whichever of the two starts first."""
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        for lang_code in get_available_languages():
            flag_key = f"category_prompts_migrated_{lang_code}"
            if conn.execute("SELECT 1 FROM settings WHERE key=?", (flag_key,)).fetchone():
                continue
            row = conn.execute("SELECT value FROM settings WHERE key=?", (f"{lang_code}_memory_rules",)).fetchone()
            if row is not None:
                try:
                    rules = json.loads(row[0])
                    default_rules = load_language_data(lang_code, "gui.json").get("defaults", {}).get("memory_rules", [])
                except Exception:
                    continue   # Unreadable data: try again on the next run, nothing is changed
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


init_db()
begin_settings_cache()

# Clear widget session state at the very start of the rerun (before any widgets are instantiated)
if st.session_state.pop("_clear_session_on_rerun", False):
    for k in list(st.session_state.keys()):
        del st.session_state[k]

migrate_category_prompts()

available_langs = get_available_languages()
current_lang = get_config("language", DEFAULT_LANGUAGE)
if current_lang not in available_langs and available_langs:
    current_lang = available_langs[0]

trans = localize_live_model(load_language_data(current_lang, "gui.json"))
assistant_labels = load_language_data(current_lang, "assistant.json").get("labels", {})
in_progress_label = trans.get("ui_in_progress", "IN PROGRESS")

# Calls saved by older versions get their base label once (the daemon fills it in for new calls).
# Existing passthrough calls whose 📱 label had been overwritten by a contact tag are also rescued once,
# and contact rules are then re-applied across all calls.
if not st.session_state.get("call_base_labels_ready"):
    changed_backfill = backfill_call_base_labels(assistant_labels, list(trans.get("tags", [])), in_progress_label)
    changed_rescue = rescue_passthrough_call_labels(assistant_labels, in_progress_label)
    if changed_backfill or changed_rescue:
        recalculate_call_labels(assistant_labels, in_progress_label)
    st.session_state["call_base_labels_ready"] = True

# Language defaults are written only on the first run of a language, never because a field was left empty.
if not has_config("assistant_name"):
    apply_language_defaults(current_lang)
    invalidate_settings_cache()

if not has_config("initial_greeting"):
    set_config("initial_greeting", trans.get("default_legal_warning", ""))

current_assistant_name = get_config("assistant_name", "Assistant")

st.set_page_config(
    page_title=f"{trans.get('gui_title', 'AI Switchboard')} - {current_assistant_name}",
    page_icon="📞",
    layout="wide"
)
st.title(f"{trans.get('gui_header', 'AI Switchboard Panel')} ({current_assistant_name}) — v{APP_VERSION}")

st.markdown("""
<style>
    div[data-testid="stExpander"] { margin-bottom: 10px; }
    .cleanup-container { 
        border: 1px solid #444; 
        border-radius: 8px; 
        padding: 15px; 
        margin-bottom: 20px; 
        background-color: rgba(255, 255, 255, 0.05); 
    }

    /* Small screens: smaller page title and section headings */
    @media (max-width: 640px) {
        h1 { font-size: 1.6rem !important; line-height: 1.25 !important; }
        h2 { font-size: 1.35rem !important; line-height: 1.3 !important; }
        h3 { font-size: 1.2rem !important; line-height: 1.3 !important; }
        h4 { font-size: 1.05rem !important; line-height: 1.3 !important; }
    }
    /* Conversation phrases: text on the left, small edit/delete buttons on the same line (any width) */
    [class*="st-key-phrase_"] [data-testid="stHorizontalBlock"] {
        flex-wrap: nowrap !important;
        align-items: center !important;
        gap: 0.25rem !important;
    }
    [class*="st-key-phrase_"] [data-testid="stColumn"] {
        min-width: 0 !important;
        width: auto !important;
        flex: 0 0 auto !important;
    }
    [class*="st-key-phrase_"] [data-testid="stColumn"]:first-child {
        flex: 1 1 0 !important;
    }
    [class*="st-key-phrase_"] [data-testid="stColumn"] [data-testid="stColumn"] {
        flex: 0 0 auto !important;
    }
    [class*="st-key-phrase_"] button {
        min-width: 2rem !important;
        min-height: 2rem !important;
        padding: 0 0.4rem !important;
        line-height: 1 !important;
    }
    /* Section selector: checkbox and the two arrows on the same line (any width) */
    [class*="st-key-sectionorder_"] [data-testid="stHorizontalBlock"] {
        flex-wrap: nowrap !important;
        align-items: center !important;
        gap: 0.25rem !important;
    }
    [class*="st-key-sectionorder_"] [data-testid="stColumn"] {
        min-width: 0 !important;
        width: auto !important;
        flex: 0 0 auto !important;
    }
    [class*="st-key-sectionorder_"] [data-testid="stColumn"]:first-child {
        flex: 1 1 0 !important;
    }
    [class*="st-key-sectionorder_"] button {
        min-width: 2rem !important;
        min-height: 2rem !important;
        padding: 0 0.4rem !important;
        line-height: 1 !important;
    }
    /* Pager: first / previous / page number / next / last on a single centered row (any width) */
    [class*="st-key-pager_"] [data-testid="stHorizontalBlock"] {
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 0.35rem !important;
    }
    [class*="st-key-pager_"] [data-testid="stColumn"] {
        min-width: 0 !important;
        width: auto !important;
        flex: 0 0 auto !important;
    }
    [class*="st-key-pager_"] [data-testid="stButton"] button {
        min-width: 2.2rem !important;
        min-height: 2.2rem !important;
        padding: 0 0.5rem !important;
        line-height: 1 !important;
    }
    [class*="st-key-pager_"] [data-testid="stTextInput"] {
        width: 4.5rem !important;
    }
    [class*="st-key-pager_"] input {
        text-align: center !important;
    }
</style>
""", unsafe_allow_html=True)

pending_lang = st.session_state.get("pending_lang", None)
target_trans = localize_live_model(load_language_data(pending_lang, "gui.json")) if pending_lang else trans


@st.dialog(target_trans.get("modal_confirm_lang_title", "Language Change").format(lang=st.session_state.get("pending_lang", "")))
def confirm_language_dialog() -> None:
    st.markdown(target_trans.get("modal_confirm_lang_body", ""))
    c_saved, c_defaults, c_keep, c_cancel = st.columns(4)
    with c_saved:
        if st.button(target_trans.get("modal_btn_saved", "📂 Load Saved"), key="modal_saved_btn"):
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('language', ?)", (st.session_state.pending_lang,))
            conn.commit()
            conn.close()
            st.session_state.pending_lang = None
            st.session_state["_clear_session_on_rerun"] = True
            st.rerun()
    with c_defaults:
        if st.button(target_trans.get("modal_btn_defaults", "🔄 Load Defaults"), key="modal_defaults_btn"):
            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('language', ?)", (st.session_state.pending_lang,))
            conn.commit()
            conn.close()
            apply_language_defaults(st.session_state.pending_lang)
            invalidate_settings_cache()
            st.session_state.pending_lang = None
            st.session_state["_clear_session_on_rerun"] = True
            st.rerun()
    with c_keep:
        if st.button(target_trans.get("modal_btn_keep", "📌 Keep Current"), key="modal_keep_btn"):
            old_lang = get_config("language", DEFAULT_LANGUAGE)
            target_lang = st.session_state.pending_lang

            conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
            for key in LOCALIZED_KEYS:
                old_key = f"{old_lang}_{key}"
                res = conn.execute("SELECT value FROM settings WHERE key=?", (old_key,)).fetchone()
                if res is None and key != "spam_providers":
                    res = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
                val = res[0] if res else ""
                target_key = f"{target_lang}_{key}"
                conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (target_key, val))
            conn.execute("INSERT OR REPLACE INTO settings VALUES ('language', ?)", (target_lang,))
            conn.commit()
            conn.close()

            st.session_state.pending_lang = None
            st.session_state["_clear_session_on_rerun"] = True
            st.rerun()
    with c_cancel:
        if st.button(target_trans.get("modal_btn_cancel", "❌ Cancel"), key="modal_cancel_btn"):
            st.session_state.pending_lang = None
            st.rerun()


CALLS_PAGE_SIZE = 10
MESSAGES_PAGE_SIZE = 10
CONTACTS_PAGE_SIZE = 10


def clamp_page(state_key: str, total_items: int, page_size: int) -> int:
    """Returns the current page (0-based). The page number (1-based) lives in session state under state_key and is
    kept inside the pages that exist."""
    total_pages = max(1, -(-total_items // page_size))
    try:
        page = int(st.session_state.get(state_key, 1))
    except (TypeError, ValueError):
        page = 1
    page = min(max(page, 1), total_pages)
    st.session_state[state_key] = page
    return page - 1


def set_page(state_key: str, target_page: int) -> None:
    """Callback of the pager buttons."""
    st.session_state[state_key] = target_page


def jump_to_page(state_key: str, box_key: str, total_pages: int) -> None:
    """Callback of the page number box: goes to the typed page, limited to the existing pages. Text that is not a
    number is ignored (the box is then reset to the current page)."""
    try:
        target = int(str(st.session_state.get(box_key, "")).strip())
    except ValueError:
        return
    st.session_state[state_key] = min(max(target, 1), total_pages)


def render_pager(state_key: str, total_items: int, page_size: int, key_prefix: str) -> None:
    """First / previous / page number box / next / last controls. Nothing is drawn when everything fits in one page."""
    total_pages = max(1, -(-total_items // page_size))
    if total_pages <= 1:
        return
    page = clamp_page(state_key, total_items, page_size) + 1
    with st.container(key=f"pager_{key_prefix}"):
        col_first, col_prev, col_input, col_total, col_next, col_last = st.columns(6)
        with col_first:
            st.button("⏮", key=f"{key_prefix}_first_page", help=trans.get("ui_btn_first_page", "First page"),
                      disabled=page <= 1, on_click=set_page, args=(state_key, 1))
        with col_prev:
            st.button("◀", key=f"{key_prefix}_prev_page", help=trans.get("ui_btn_prev_page", "Previous page"),
                      disabled=page <= 1, on_click=set_page, args=(state_key, page - 1))
        with col_input:
            # A text box instead of a number input: a number input marks any value outside its limits as invalid
            # (red field) and blocks the other controls on phones. The typed text is validated in jump_to_page().
            box_key = f"{state_key}_box"
            st.session_state[box_key] = str(page)
            st.text_input(trans.get("ui_page_go_to", "Go to page"), key=box_key, max_chars=len(str(total_pages)) + 1,
                          label_visibility="collapsed", on_change=jump_to_page, args=(state_key, box_key, total_pages))
        with col_total:
            st.markdown(f"<div style='white-space:nowrap; padding-top:0.45rem'>/ {total_pages}</div>", unsafe_allow_html=True)
        with col_next:
            st.button("▶", key=f"{key_prefix}_next_page", help=trans.get("ui_btn_next_page", "Next page"),
                      disabled=page >= total_pages, on_click=set_page, args=(state_key, page + 1))
        with col_last:
            st.button("⏭", key=f"{key_prefix}_last_page", help=trans.get("ui_btn_last_page", "Last page"),
                      disabled=page >= total_pages, on_click=set_page, args=(state_key, total_pages))


CONTACT_MEMORY_MODES = ["inherit", "none", "custom"]
MEMORY_MODE_ALIASES = {"per_number": "only_numbers", "per_category": "only_categories", "global": "only_global"}

def get_contact_tag_icons() -> List[str]:
    """Returns the icons offered for custom tags: the list of the language file, or the built-in fallback."""
    configured = trans.get("contact_tag_icons", CONTACT_TAG_ICONS_DEFAULT)
    icons = [str(icon).strip() for icon in configured if str(icon).strip()]
    return icons or list(CONTACT_TAG_ICONS_DEFAULT)


def split_contact_tag(tag: str, icons: List[str]) -> Tuple[str, str]:
    """Splits a stored custom tag into (icon, text). The icon is the first word of the tag when it is one of the
    available icons; a tag without one keeps an empty icon, so it is shown and saved exactly as it was."""
    clean = (tag or "").strip()
    first_word, _, remainder = clean.partition(" ")
    if first_word in icons and remainder.strip():
        return first_word, remainder.strip()
    return "", clean


def contact_tag_widgets(key_prefix: str, tag_db: str = "") -> str:
    """Renders the icon picker and the text of a custom tag side by side and returns the tag ready for the
    database: icon + text, or an empty string when the text is empty."""
    icons = get_contact_tag_icons()
    options = [""] + icons
    current_icon, current_text = split_contact_tag(tag_db, icons) if tag_db else (icons[0], "")
    none_label = trans.get("ui_form_tag_icon_none", "No icon")

    icon_key = f"{key_prefix}_tag_icon"
    icon_sync_key = f"{key_prefix}_tag_icon_synced"
    if st.session_state.get(icon_key) not in options or st.session_state.get(icon_sync_key) != current_icon:
        st.session_state[icon_key] = current_icon
        st.session_state[icon_sync_key] = current_icon

    col_icon, col_text = st.columns([2, 5])
    with col_icon:
        chosen_icon = st.selectbox(
            trans.get("ui_form_tag_icon", "Icon:"),
            options,
            format_func=lambda x: x or none_label,
            key=icon_key,
            help=trans.get("ui_form_tag_icon_help", "Icon (color) shown before the tag. Choose \"No icon\" to show only the text.")
        )
    with col_text:
        tag_text = st.text_input(
            trans.get("ui_form_tag", "Custom Tag (optional):"),
            value=current_text,
            key=f"{key_prefix}_tag_text",
            help=trans.get("ui_form_tag_help", CONTACT_TAG_HELP_DEFAULT)
        )
    clean_text = tag_text.strip()
    return f"{chosen_icon} {clean_text}" if chosen_icon and clean_text else clean_text


CONTACT_GREETING_MODES = ["", "adaptive", "exact"]   # Greeting style of a whitelist rule: empty = the general setting (daemon: GREETING_MODES)


def contact_greeting_mode_widget(key: str, current_mode: str = "", label_key: str = "ui_form_greeting_mode", help_key: str = "ui_form_greeting_mode_help", disabled: bool = False) -> str:
    """Selector of the greeting style of one contact rule or category. Returns "", "adaptive" or "exact"."""
    labels = trans.get("ui_form_greeting_mode_options", {"": "Use the general setting", "adaptive": "Adaptive (natural, adapts to the caller)", "exact": "Exact (word for word)"})
    current_mode = current_mode if current_mode in CONTACT_GREETING_MODES else ""
    return st.selectbox(
        trans.get(label_key, "Greeting style for this number (whitelist only):"),
        CONTACT_GREETING_MODES,
        index=CONTACT_GREETING_MODES.index(current_mode),
        format_func=lambda opt: labels.get(opt, opt),
        key=key,
        help=trans.get(help_key, "Overrides the general greeting style for this number or wildcard rule."),
        disabled=disabled
    )


def contact_memory_widgets(key_prefix: str, mem_mode_db: str = "", mem_calls=None, mem_days=None, disabled: bool = False, limits_follow_mode: bool = False):
    """Renders the per-number memory controls and returns (mem_mode, mem_calls, mem_days) ready for the database.
    limits_follow_mode greys out the limits unless "custom" is chosen (only possible outside a form, which does not rerun on each change)."""
    labels = trans.get("ui_contact_memory_opts_labels", {
        "inherit": "Inherit (category / default)",
        "none": "No memory for this number",
        "custom": "Custom limits"
    })
    current = mem_mode_db if mem_mode_db in ("none", "custom") else "inherit"
    mode_key = f"{key_prefix}_mem_mode"
    mode_sync_key = f"{key_prefix}_mem_mode_synced"
    if st.session_state.get(mode_key) not in CONTACT_MEMORY_MODES or st.session_state.get(mode_sync_key) != current:
        st.session_state[mode_key] = current
        st.session_state[mode_sync_key] = current

    chosen = st.selectbox(
        trans.get("ui_contact_memory_label", "Memory for this number:"),
        CONTACT_MEMORY_MODES,
        format_func=lambda x: labels.get(x, x),
        key=mode_key,
        disabled=disabled
    )
    mc1, mc2 = st.columns(2)
    with mc1:
        calls_default = int(mem_calls or 1)
        calls_key = f"{key_prefix}_mem_calls"
        calls_sync_key = f"{key_prefix}_mem_calls_synced"
        if calls_key not in st.session_state or st.session_state.get(calls_sync_key) != calls_default:
            st.session_state[calls_key] = calls_default
            st.session_state[calls_sync_key] = calls_default
        calls_val = st.number_input(
            trans.get("ui_contact_memory_calls", "Calls to remember:"),
            min_value=1, max_value=20, step=1, key=calls_key, disabled=disabled or (limits_follow_mode and chosen != "custom")
        )
    with mc2:
        days_default = int(mem_days or 30)
        days_key = f"{key_prefix}_mem_days"
        days_sync_key = f"{key_prefix}_mem_days_synced"
        if days_key not in st.session_state or st.session_state.get(days_sync_key) != days_default:
            st.session_state[days_key] = days_default
            st.session_state[days_sync_key] = days_default
        days_val = st.number_input(
            trans.get("ui_contact_memory_days", "Max age (days):"),
            min_value=1, max_value=365, step=1, key=days_key, disabled=disabled or (limits_follow_mode and chosen != "custom")
        )
    if not limits_follow_mode:
        st.caption(trans.get("ui_contact_memory_limits_hint", "These limits are only used with Custom limits."))
    if chosen == "custom":
        return "custom", int(calls_val), int(days_val)
    return ("none" if chosen == "none" else ""), None, None


def hidden_sections() -> set:
    return {key for key in get_config(HIDDEN_SECTIONS_SETTING, "").split(",") if key}


def section_visible(section_key: str) -> bool:
    """False when the user hid this section: its code is then skipped, so the page loads faster (useful on the phone)."""
    return section_key not in hidden_sections()


def ordered_section_keys(column_id: str) -> List[str]:
    """Keys of the sections of one column in the order the user chose. A section without a saved position (new, or never moved) goes after the saved ones in its default order."""
    column_keys = [section[0] for section in GUI_SECTIONS if section[3] == column_id]
    saved_keys = [key for key in get_config(SECTION_ORDER_SETTING, "").split(",") if key in column_keys]
    ordered = list(dict.fromkeys(saved_keys))
    return ordered + [key for key in column_keys if key not in ordered]


def save_column_order(column_id: str, column_order: List[str]) -> None:
    """Saves the order of one column together with the current order of the other columns."""
    full_order: List[str] = []
    for other_column in GUI_COLUMNS:
        full_order.extend(column_order if other_column == column_id else ordered_section_keys(other_column))
    set_config(SECTION_ORDER_SETTING, ",".join(full_order))


def move_section_callback(column_id: str, section_key: str, step: int) -> None:
    """Moves a section one place up (-1) or down (+1) inside its own column."""
    column_order = ordered_section_keys(column_id)
    if section_key not in column_order:
        return
    position = column_order.index(section_key)
    target = position + step
    if not 0 <= target < len(column_order):
        return
    column_order[position], column_order[target] = column_order[target], column_order[position]
    save_column_order(column_id, column_order)


def render_section_selector() -> None:
    """Collapsed panel where the user chooses which sections of the page are shown and in which order inside each column. Nothing is erased: a hidden section keeps its settings."""
    def _section_key(key: str) -> str:
        return f"chk_section_{key}"

    for section in GUI_SECTIONS:
        if _section_key(section[0]) not in st.session_state:
            st.session_state[_section_key(section[0])] = section_visible(section[0])

    def _save_sections() -> None:
        hidden = [section[0] for section in GUI_SECTIONS if not st.session_state.get(_section_key(section[0]), True)]
        set_config(HIDDEN_SECTIONS_SETTING, ",".join(hidden))

    def _show_all() -> None:
        for section in GUI_SECTIONS:
            st.session_state[_section_key(section[0])] = True
        set_config(HIDDEN_SECTIONS_SETTING, "")

    def _reset_order() -> None:
        set_config(SECTION_ORDER_SETTING, "")

    section_titles = {section[0]: (section[1], section[2]) for section in GUI_SECTIONS}
    hidden_count = len(hidden_sections())
    title = trans.get("ui_sections_title", "👁️ Visible sections")
    if hidden_count:
        title = f"{title} ({trans.get('ui_sections_hidden_count', '{n} hidden').format(n=hidden_count)})"
    with st.expander(title, expanded=False):
        st.caption(trans.get("ui_sections_help", "Hide the sections you do not use and move the others up or down inside their column. Column 1 is the left one; on the phone the columns are shown one below the other in this order. The page loads faster with fewer sections. Nothing is erased; the settings of a hidden section are kept."))
        for column_number, column_id in enumerate(GUI_COLUMNS, start=1):
            st.markdown(f"**{trans.get('ui_sections_column', 'Column {n}').format(n=column_number)}**")
            column_order = ordered_section_keys(column_id)
            for position, section_key in enumerate(column_order):
                title_key, fallback = section_titles[section_key]
                with st.container(key=f"sectionorder_{section_key}"):
                    col_check, col_up, col_down = st.columns([6, 1, 1])
                    with col_check:
                        st.checkbox(trans.get(title_key, fallback).strip().rstrip(":"), key=_section_key(section_key), on_change=_save_sections)
                    with col_up:
                        st.button("▲", key=f"sectionup_{section_key}", disabled=position == 0, on_click=move_section_callback, args=(column_id, section_key, -1),
                                  help=trans.get("ui_section_move_up", "Move up in its column"))
                    with col_down:
                        st.button("▼", key=f"sectiondown_{section_key}", disabled=position >= len(column_order) - 1, on_click=move_section_callback, args=(column_id, section_key, 1),
                                  help=trans.get("ui_section_move_down", "Move down in its column"))
        st.button(trans.get("ui_btn_show_all_sections", "↩️ Show all sections"), key="btn_show_all_sections", on_click=_show_all, disabled=hidden_count == 0)
        st.button(trans.get("ui_btn_reset_section_order", "↩️ Restore the original order"), key="btn_reset_section_order", on_click=_reset_order, disabled=not get_config(SECTION_ORDER_SETTING, "").strip())


spam_filter_on = get_config("spam_filter_mode", "false") == "true"
spam_filter_unknown = get_config("spam_filter_unknown", SPAM_FILTER_UNKNOWN_CHOICES[0])
spam_filter_ai = spam_filter_on and spam_filter_unknown == "ai"
ai_options_inactive = spam_filter_on and not spam_filter_ai   # In SPAM filter mode the AI answers nobody (or only unknown numbers): its options do nothing

SECTION_RENDERERS: Dict[str, Any] = {}   # Section key -> function that draws it; filled by register_section while the page is built


def register_section(section_key: str):
    """Decorator: registers the function that draws one section of the page (it is called by render_column_sections, in the order the user chose)."""
    def decorator(render_function):
        SECTION_RENDERERS[section_key] = render_function
        return render_function
    return decorator


# Lists whose widgets only change what they show: a click in one reruns that section, not the whole page.
# Their actions that change data call st.rerun(), which still reloads everything.
FRAGMENT_SECTIONS = {"call_log", "messages", "contacts"}


def render_column_sections(column_id: str) -> None:
    """Draws the visible sections of one column in the order the user chose, with a line between them. A hidden section is skipped (its code does not run).
    The options that only concern calls answered by the AI are greyed out, not changed, while the SPAM filter mode leaves the AI without calls."""
    is_first = True
    inactive_note_shown = False
    for section_key in ordered_section_keys(column_id):
        render_function = SECTION_RENDERERS.get(section_key)
        if render_function is None or not section_visible(section_key):
            continue
        if section_key in FRAGMENT_SECTIONS:
            render_function = st.fragment(render_function)
        if not is_first or column_id in COLUMNS_WITH_FIXED_HEADER:
            st.write("---")
        is_first = False
        if ai_options_inactive and section_key in AI_OPTION_SECTIONS:
            if not inactive_note_shown:
                st.markdown("<style>div[class*='st-key-ai_options_zone']{opacity:0.4;pointer-events:none;filter:grayscale(1);}</style>", unsafe_allow_html=True)
                st.info(trans.get("ui_spam_filter_inactive_note", "🛡️ SPAM filter mode is on and the AI answers nobody, so the greyed-out options do nothing now. They keep their values and work again when you turn the mode off or let the AI answer the unknown numbers."))
                inactive_note_shown = True
            try:
                ai_options_zone = st.container(key=f"ai_options_zone_{section_key}")
            except TypeError:   # Streamlit without container keys: the options stay usable, only the note above is shown
                ai_options_zone = st.container()
            with ai_options_zone:
                render_function()
        else:
            render_function()



def format_local_time(epoch: float) -> str:
    return datetime.datetime.fromtimestamp(epoch).strftime("%H:%M")


def describe_free_limit(info: Dict[str, Any]) -> str:
    """Free-plan limits of one model, as read from the catalog."""
    if not any(info.get(limit_key) for limit_key in ("free_rpd", "free_rpm", "free_tpm")):
        return trans.get("ui_limit_unknown", "No free limits are listed for this model: see AI Studio")
    parts = []
    if info.get("free_rpd"):
        parts.append(trans.get("ui_limit_per_day", "{n} requests/day").format(n=f"{int(info['free_rpd']):,}"))
    else:
        parts.append(trans.get("ui_limit_no_daily", "no daily request limit"))
    if info.get("free_rpm"):
        parts.append(trans.get("ui_limit_per_minute", "{n}/min").format(n=f"{int(info['free_rpm']):,}"))
    if info.get("free_tpm"):
        parts.append(trans.get("ui_limit_tokens_per_minute", "~{n} tokens/min").format(n=f"{int(info['free_tpm']):,}"))
    return ", ".join(parts)


def describe_paid_price(info: Dict[str, Any], kind: str) -> str:
    """Price of one model on the paid plan, as read from the catalog (kind: text, live, online)."""
    if kind == "text":
        if info.get("price_in_per_million") is None:
            return trans.get("ui_price_no_paid_plan", "no paid plan exists")
        return trans.get("ui_price_text", "${price_in} in / ${price_out} out per million tokens").format(price_in=info["price_in_per_million"], price_out=info["price_out_per_million"])
    if kind == "live":
        return trans.get("ui_price_live", "${price_in}/min of call audio + ${price_out}/min of assistant voice").format(price_in=info.get("price_audio_in_per_min", ""), price_out=info.get("price_audio_out_per_min", ""))
    return trans.get("ui_price_online", "~${price}/min").format(price=info.get("price_per_min", ""))


def model_status_text(model_id: str) -> str:
    state = read_model_quota_state(model_id)
    until = float(state.get("until", 0) or 0)
    if until > time.time():
        return "⛔ " + trans.get("ui_status_blocked", "limit reached, back at {time}").format(time=format_local_time(until))
    if state and quota_day_stamp(float(state.get("at", 0) or 0)) == quota_day_stamp():
        return "⚠️ " + trans.get("ui_status_limit_hit_today", "limit hit today at {time}").format(time=format_local_time(float(state["at"])))
    return "✅ " + trans.get("ui_status_ok", "ok")


def render_models_panel() -> None:
    """Which Google model does each task, the plan of the API key, today's requests, the limits that go with the plan and the quota state."""
    plan_labels = trans.get("ui_api_plan_opts", {"free": "Free (no billing)", "paid": "Paid (billing enabled)"})
    chosen_plan = db_choice(
        trans.get("ui_api_plan_label", "My Google API key is:"), API_PLAN_CHOICES, "api_plan", "api_plan_radio", API_PLAN_CHOICES[0],
        format_func=lambda option: plan_labels.get(option, option), horizontal=True,
        help=trans.get("ui_api_plan_help", "The program cannot know it: say it here so this panel shows the limits and the privacy terms that go with your key. It changes nothing else.")
    )
    free_plan = chosen_plan == "free"

    options = [str(option.get("id", "")) for option in MODEL_CATALOG.get("text", {}).get("options", [])]
    live_options = [str(option.get("id", "")) for option in live_model_options()]
    if not options or not live_options:
        st.error(trans.get("ui_models_catalog_missing", "defaults.json is missing or unreadable: the models cannot be shown."))
        return

    migrated_from = get_config("text_model_migrated_from", "")
    if migrated_from:
        st.warning(trans.get("ui_text_model_migrated", "The text model '{old}' is no longer offered. '{new}' is used now.").format(old=migrated_from, new=get_config("text_model", default_text_model())))
        if st.button(trans.get("ui_dismiss", "Got it"), key="btn_dismiss_model_migration"):
            set_config("text_model_migrated_from", "")
            st.rerun()

    live_migrated_from = get_config(LIVE_MODEL_MIGRATED_KEY, "")
    if live_migrated_from:
        st.warning(trans.get("ui_live_model_migrated", "The voice model '{old}' is no longer offered. '{new}' is used now.").format(old=live_migrated_from, new=live_model_label(selected_live_model())))
        if st.button(trans.get("ui_dismiss", "Got it"), key="btn_dismiss_live_model_migration"):
            set_config(LIVE_MODEL_MIGRATED_KEY, "")
            st.rerun()

    chosen_live_model = db_choice(trans.get("ui_live_model_label", "Voice model of the calls:"), live_options, LIVE_MODEL_SETTING,
                                  "live_model_select", default_live_model(), widget="selectbox", format_func=live_model_label,
                                  help=trans.get("ui_live_model_help", "Applies from the next call; a call in progress keeps its model."))
    st.caption(trans.get("ui_live_model_notes", {}).get(chosen_live_model, ""))

    def _after_text_model_saved(saved_model: str) -> None:
        if model_family(saved_model) == "gemma" and get_config("final_transcription_mode", "disabled") == "gemini_final":
            set_config("final_transcription_mode", "disabled")   # Gemma cannot listen to the recording

    chosen_model = db_choice(trans.get("ui_text_model_label", "Text model (SPAM check, summaries, end-of-call text):"), options, "text_model",
                             "text_model_select", default_text_model(), widget="selectbox", on_save=_after_text_model_saved)
    st.caption(trans.get("ui_text_model_notes", {}).get(chosen_model, ""))
    if not model_info(chosen_model).get("paid_plan", True):
        st.warning(trans.get("ui_model_free_only_warning", "This model exists only on the free plan of the Gemini API: there is no paid plan to choose, so the terms of the free plan always apply (see Privacy below)."))

    live_info = live_model_info(chosen_live_model)
    online_info = MODEL_CATALOG.get("online_transcription", {})
    rows = [(trans.get("ui_role_live", "Voice of the calls"), chosen_live_model, live_info, "live"),
            (trans.get("ui_role_text", "Text analysis"), chosen_model, model_info(chosen_model), "text")]
    if get_config("final_transcription_mode", "disabled") == "online_realtime":
        rows.insert(1, (trans.get("ui_role_online", "Online transcription"), str(online_info.get("model", "")), online_info, "online"))
    table = []
    for role, model_id, info, kind in rows:
        table.append({
            trans.get("ui_col_task", "Task"): role,
            trans.get("ui_col_model", "Model"): model_id,
            trans.get("ui_col_used_today", "Used today"): read_model_usage_today(model_id),
            trans.get("ui_col_limit_free", "Free limit") if free_plan else trans.get("ui_col_price_paid", "Price (paid)"): describe_free_limit(info) if free_plan else describe_paid_price(info, kind),
            trans.get("ui_col_status", "Status"): model_status_text(model_id),
        })
    st.table(table)
    st.caption(trans.get("ui_models_reference_note", "Limits and prices are reference values read on {date}. Google changes them without notice: the real limits of your project are in AI Studio ({url}). The calls and the Live sessions are counted by this program.").format(date=MODEL_CATALOG.get("catalog_checked", ""), url=MODEL_CATALOG.get("limits_url", "")))
    if free_plan:
        st.caption(trans.get("ui_quota_reset_note", "Daily limits renew at midnight Pacific time ({time} here).").format(time=format_local_time(next_quota_reset_epoch())))
    with st.expander(trans.get("ui_privacy_title", "🔒 Privacy and terms of use")):
        st.markdown(trans.get("ui_privacy_free_text" if free_plan else "ui_privacy_paid_text", "Free plan: Google may use what you send to improve its products. Paid plan: it does not.") + "\n\n" + trans.get("ui_privacy_eu_text", "") + f"\n\n[{MODEL_CATALOG.get('terms_url', '')}]({MODEL_CATALOG.get('terms_url', '')})")


def render_spam_filter_panel() -> None:
    """Switch and options of the SPAM filter mode (what it changes is explained in the texts and shown in the rest of the panel)."""
    st.subheader(trans.get("ui_spam_filter_title", "🛡️ SPAM filter mode"))
    db_checkbox(trans.get("ui_spam_filter_label", "Turn on the SPAM filter mode"), "spam_filter_mode", "chk_spam_filter_mode", False)
    st.caption(trans.get("ui_spam_filter_help", "Every call stays on the phone, with its own audio, except SPAM, which is hung up. The AI does not answer anybody. Nothing you configured is erased: the options that do nothing meanwhile are greyed out and come back as they were when you turn the mode off."))
    labels = trans.get("ui_spam_filter_unknown_opts", {"phone": "Leave them on the phone", "ai": "Let the AI answer them"})
    db_choice(
        trans.get("ui_spam_filter_unknown_label", "Numbers that are not in your contact list (and are not SPAM):"),
        SPAM_FILTER_UNKNOWN_CHOICES, "spam_filter_unknown", "spam_filter_unknown_radio", SPAM_FILTER_UNKNOWN_CHOICES[0],
        format_func=lambda option: labels.get(option, option)
    )
    if spam_filter_on:
        st.info(trans.get("ui_spam_filter_active_ai" if spam_filter_ai else "ui_spam_filter_active_phone", "SPAM filter mode is on."))


if spam_filter_on:
    st.warning(trans.get("ui_spam_filter_banner", "🛡️ SPAM filter mode is ON: calls stay on the phone except SPAM. Greyed-out options do nothing until you turn it off; their values are kept.").format(
        unknown=trans.get("ui_spam_filter_unknown_opts", {"phone": "Leave them on the phone", "ai": "Let the AI answer them"}).get(spam_filter_unknown, spam_filter_unknown)))

render_section_selector()

col1, col2, col3 = st.columns([1.45, 1.15, 1.25])

# =============================================================================
# COLUMN 1: CALL LOG & RECORDINGS
# =============================================================================
with col1:
    @register_section("call_log")
    def _render_section_call_log():
        begin_settings_cache()
        st.subheader(trans.get("call_log_title", "📝 Call Log & Recordings"))
        show_system_msg = st.checkbox(
            trans.get("show_system_msg_label", "Show system messages"),
            value=True,
            key="toggle_sys_msg"
        )
        show_filtered_msg = st.checkbox(
            trans.get("show_filtered_msg_label", "🔇 Show filtered speech and alternative readings (noise, TV, echo, online)"),
            value=True,
            key="toggle_filtered_msg"
        )

        render_contact_filter(FILTER_SECTION_CALLS)
        _, filter_condition, filter_params = active_contact_filter(FILTER_SECTION_CALLS)

        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        total_calls = conn.execute(f"SELECT COUNT(*) FROM calls WHERE 1=1{filter_condition}", filter_params).fetchone()[0]
        calls_page = clamp_page("calls_page", total_calls, CALLS_PAGE_SIZE)
        calls = conn.execute(
            "SELECT id, number, date, spam_score, transcript, audio_path, client_audio_path, tag, client_name, company, summary, transcript_translated "
            f"FROM calls WHERE 1=1{filter_condition} ORDER BY id DESC LIMIT ? OFFSET ?",
            (*filter_params, CALLS_PAGE_SIZE, calls_page * CALLS_PAGE_SIZE)
        ).fetchall()
        conn.close()

        if calls:
            for call in calls:
                id_call, number, date, spam_score, transcript, audio_path, client_audio_path, tag, client_name, company, summary, transcript_translated = call
                line_translations = load_line_translations(transcript_translated)

                in_progress_str = trans.get("ui_in_progress", "IN PROGRESS")
                if tag and tag.strip() == in_progress_str:
                    prefix = in_progress_str
                else:
                    prefix = "📞"

                caller_display = ""
                if client_name and company:
                    caller_display = f" — {client_name} ({company})"
                elif client_name:
                    caller_display = f" — {client_name}"
                elif company:
                    caller_display = f" — {company}"

                tag_display = tag if tag and tag != in_progress_str else trans.get("ui_general_call", "GENERAL CALL")

                risk_label = trans.get("ui_call_risk", "Risk: {score}/100").format(score=spam_score)
                with st.expander(f"{prefix} {number}{caller_display} — {date} | {tag_display} ({risk_label})"):
                    if summary and summary.strip():
                        st.info(f"**📋 {trans.get('ui_call_summary', 'AI Summary:')}** {summary}")

                    st.write(f"**{trans.get('ui_transcript', 'Transcript:')}**")

                    # Reading mode renders the transcript as a single text element. The per-phrase edit and delete
                    # controls (several widgets per phrase) are built only while this switch is on.
                    edit_mode = st.toggle(trans.get("ui_toggle_edit_phrases", "Edit phrases"), key=f"edit_mode_{id_call}")
                    pending_lines: List[str] = []
                    pending_rows: List[Tuple[str, str]] = []
                    header_original = trans.get("ui_translation_original", "Original")
                    header_translation = trans.get("ui_translation_main", "Translation")

                    blocks_raw = [b.strip() for b in (transcript or "").split("\n\n") if b.strip()]
                    edit_key = f"edit_phrase_{id_call}"
                    if edit_key not in st.session_state:
                        st.session_state[edit_key] = None

                    for idx_b, block in enumerate(blocks_raw):
                        if not show_system_msg:
                            if any(marker in block for marker in ["[SYSTEM]", "[Active Hold]", "❌", "⏳", "⏸"]):
                                continue
                        if not show_filtered_msg and (block.startswith("🔇") or block.startswith("🌐")):
                            continue

                        is_user = block.startswith("🗣")
                        is_assistant = block.startswith("📞")

                        m_ts = re.match(r"^[🗣📞]\s*\[(\d{2}:\d{2}:\d{2})\]:\s*(.*)", block, re.DOTALL)
                        if m_ts:
                            ts_str = f"[{m_ts.group(1)}]"
                            pure_text = m_ts.group(2).strip()
                        else:
                            ts_str = ""
                            pure_text = block
                            for pref in ["🗣", "📞"]:
                                pure_text = pure_text.replace(pref, "")
                            pure_text = pure_text.lstrip(": ").strip()

                        main_text, alt_texts = split_alternative_texts(pure_text) if (is_user or is_assistant) else (pure_text, [])
                        shown_text = main_text + alternatives_markdown(alt_texts)
                        translated_text = line_translations.get(translation_key(main_text), "") if (is_user or is_assistant) else ""
                        alt_suffix = "".join(f" | [{label_alt}]: {text_alt}" for label_alt, text_alt in alt_texts)

                        if is_user:
                            label_caller = client_name or company or number
                            prefix_md = f"🗣 {ts_str} **[{label_caller}]:**"
                        elif is_assistant:
                            prefix_md = f"📞 {ts_str} **[{current_assistant_name}]:**"
                        else:
                            render_pending_transcript(pending_lines, pending_rows, header_original, header_translation)
                            pending_lines = []
                            pending_rows = []
                            m_filtered = re.match(r"^🔇\s*\[(\d{2}:\d{2}:\d{2})\]:\s*\[FILTERED:\s*([^\]]*)\]:\s*(.*)", block, re.DOTALL)
                            if m_filtered:
                                st.caption(f"🔇 [{m_filtered.group(1)}] **{trans.get('ui_filtered_label', 'Filtered')}** ({m_filtered.group(2).strip()}): {m_filtered.group(3).strip()}")
                            else:
                                m_online = re.match(r"^🌐\s*\[(\d{2}:\d{2}:\d{2})\]:\s*\[([^\]]+)\]:\s*(.*)", block, re.DOTALL)
                                if m_online:
                                    st.caption(f"🌐 [{m_online.group(1)}] **{m_online.group(2).strip()}**: {m_online.group(3).strip()}")
                                else:
                                    st.caption(block)
                            continue

                        if not edit_mode:
                            if line_translations:
                                pending_rows.append((f"{prefix_md} {shown_text}", translated_text))
                            else:
                                pending_lines.append(f"{prefix_md} {shown_text}")
                            continue

                        with st.container(key=f"phrase_{id_call}_{idx_b}"):
                            if st.session_state[edit_key] == idx_b:
                                col_inp, col_ok, col_cancel = st.columns([5, 0.6, 0.8])
                                with col_inp:
                                    new_txt = st.text_input(
                                        f"Edit {prefix_md}",
                                        value=main_text,
                                        key=f"edit_inp_{id_call}_{idx_b}",
                                        label_visibility="collapsed"
                                    )
                                with col_ok:
                                    if st.button("✅", key=f"ok_{id_call}_{idx_b}"):
                                        emoji_orig = "🗣" if is_user else "📞"
                                        blocks_raw[idx_b] = (f"{emoji_orig} {ts_str}: {new_txt}" if ts_str else f"{emoji_orig}: {new_txt}") + alt_suffix
                                        new_trans = "\n\n".join(blocks_raw)
                                        conn2 = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                                        conn2.execute("UPDATE calls SET transcript=? WHERE id=?", (new_trans, id_call))
                                        conn2.commit()
                                        conn2.close()
                                        st.session_state[edit_key] = None
                                        st.toast(trans.get("ui_toast_phrase_updated", "Updated"))
                                        st.rerun(scope="fragment")
                                with col_cancel:
                                    if st.button("✖", key=f"cancel_{id_call}_{idx_b}"):
                                        st.session_state[edit_key] = None
                                        st.rerun(scope="fragment")
                            else:
                                col_txt, col_edit, col_del = st.columns([6, 0.55, 0.55])
                                with col_txt:
                                    st.markdown(f"{prefix_md} {shown_text}")
                                    if translated_text:
                                        st.caption(f"↳ {translated_text}")
                                with col_edit:
                                    if st.button("✏️", key=f"edit_btn_{id_call}_{idx_b}"):
                                        st.session_state[edit_key] = idx_b
                                        st.rerun(scope="fragment")
                                with col_del:
                                    del_confirm_key = f"del_confirm_{id_call}_{idx_b}"
                                    if del_confirm_key not in st.session_state:
                                        st.session_state[del_confirm_key] = False

                                    if not st.session_state[del_confirm_key]:
                                        if st.button("🗑️", key=f"del_phrase_{id_call}_{idx_b}"):
                                            st.session_state[del_confirm_key] = True
                                            st.rerun(scope="fragment")
                                    else:
                                        c_yes, c_no = st.columns(2)
                                        with c_yes:
                                            if st.button("✓", key=f"del_yes_{id_call}_{idx_b}"):
                                                blocks_raw.pop(idx_b)
                                                new_trans = "\n\n".join(blocks_raw)
                                                conn2 = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                                                conn2.execute("UPDATE calls SET transcript=? WHERE id=?", (new_trans, id_call))
                                                conn2.commit()
                                                conn2.close()
                                                st.session_state[del_confirm_key] = False
                                                st.toast(trans.get("ui_toast_phrase_deleted", "Deleted"))
                                                st.rerun(scope="fragment")
                                        with c_no:
                                            if st.button("X", key=f"del_no_{id_call}_{idx_b}"):
                                                st.session_state[del_confirm_key] = False
                                                st.rerun(scope="fragment")

                    render_pending_transcript(pending_lines, pending_rows, header_original, header_translation)

                    # Two players side by side: the stereo conversation, and the caller track alone. The caller track is
                    # saved before any noise filtering, so it still holds the noise / TV / speech that was filtered out.
                    call_audio_ok = bool(audio_path and os.path.exists(audio_path))
                    caller_audio_ok = bool(client_audio_path and os.path.exists(client_audio_path))
                    if call_audio_ok or caller_audio_ok:
                        col_audio_call, col_audio_caller = st.columns(2)
                        for col_audio, path_audio, ok_audio, label_audio in (
                            (col_audio_call, audio_path, call_audio_ok, trans.get("ui_audio_call_label", "🔊 Conversation (caller + assistant)")),
                            (col_audio_caller, client_audio_path, caller_audio_ok, trans.get("ui_audio_caller_label", "🎤 Caller only (unfiltered, noise included)")),
                        ):
                            if not ok_audio:
                                continue
                            with col_audio:
                                st.caption(label_audio)
                                try:
                                    st.audio(path_audio, format=audio_mime_type(path_audio))
                                except Exception:
                                    pass

                    st.write("---")
                    c_edit1, c_edit2 = st.columns([2, 2])
                    with c_edit1:
                        tag_options = list(trans.get("tags", ["GENERAL CALL"]))
                        passthrough_label = assistant_labels.get("passthrough", "📱 ON THE PHONE")
                        if is_passthrough_tag(tag_display, passthrough_label) and passthrough_label not in tag_options:
                            tag_options.append(passthrough_label)
                        if tag_display and tag_display not in tag_options:
                            tag_options.append(tag_display)
                        tag_current_val = tag_display if tag_display in tag_options else tag_options[-1]

                        # The widget state is the single source of truth: it is seeded through
                        # session_state (no "index" argument) and re-synced only when the stored
                        # value changes outside of this widget.
                        tag_widget_key = f"tag_{id_call}"
                        tag_synced_key = f"tag_synced_{id_call}"
                        if (
                            st.session_state.get(tag_widget_key) not in tag_options
                            or st.session_state.get(tag_synced_key) != tag_current_val
                        ):
                            st.session_state[tag_widget_key] = tag_current_val
                            st.session_state[tag_synced_key] = tag_current_val

                        new_tag = st.selectbox(
                            trans.get("ui_tag_label", "Classification:"),
                            tag_options,
                            key=tag_widget_key
                        )
                        if new_tag != tag_current_val:
                            if is_passthrough_tag(tag_current_val, passthrough_label) and not is_passthrough_tag(new_tag, passthrough_label):
                                tag_to_save = format_passthrough_tag(passthrough_label, new_tag)
                            else:
                                tag_to_save = new_tag
                            conn_loc = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                            conn_loc.execute("UPDATE calls SET tag=?, base_tag=? WHERE id=?", (tag_to_save, tag_to_save, id_call))
                            conn_loc.commit()
                            conn_loc.close()
                            st.toast(trans.get("ui_toast_tag_updated", "Tag updated"))
                            st.rerun(scope="fragment")

                    with c_edit2:
                        corr_name = st.text_input(
                            trans.get("ui_caller_name", "Caller Name:"),
                            value=client_name or "",
                            key=f"name_{id_call}"
                        )
                        corr_company = st.text_input(
                            trans.get("ui_company", "Company:"),
                            value=company or "",
                            key=f"comp_{id_call}"
                        )
                        if corr_name != (client_name or "") or corr_company != (company or ""):
                            conn_loc = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                            conn_loc.execute(
                                "UPDATE calls SET client_name=?, base_client_name=?, company=? WHERE id=?",
                                (corr_name, corr_name, corr_company, id_call)
                            )
                            conn_loc.commit()
                            conn_loc.close()
                            st.toast(trans.get("ui_toast_caller_updated", "Caller data updated"))
                            st.rerun(scope="fragment")

                    st.write("")
                    c_act1, c_act2, c_act3, c_act4, c_act5 = st.columns(5)
                    with c_act1:
                        if (audio_path and os.path.exists(audio_path)) or (client_audio_path and os.path.exists(client_audio_path)):
                            if st.button(trans.get("ui_btn_delete_audio", "Delete Audio"), key=f"delaud_{id_call}"):
                                for ap_to_del in (audio_path, client_audio_path):
                                    if ap_to_del:
                                        remove_audio_files(ap_to_del)
                                conn_loc = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                                conn_loc.execute("UPDATE calls SET audio_path='', client_audio_path='' WHERE id=?", (id_call,))
                                conn_loc.commit()
                                conn_loc.close()
                                st.toast(trans.get("ui_toast_audio_deleted", "Audio deleted"))
                                st.rerun(scope="fragment")
                    with c_act2:
                        if st.button(trans.get("ui_btn_delete_record", "Delete Record"), key=f"delreg_{id_call}"):
                            for ap_to_del in (audio_path, client_audio_path):
                                if ap_to_del:
                                    remove_audio_files(ap_to_del)
                            conn_loc = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                            conn_loc.execute("DELETE FROM calls WHERE id=?", (id_call,))
                            conn_loc.commit()
                            conn_loc.close()
                            st.toast(trans.get("ui_toast_record_deleted", "Record deleted"))
                            st.rerun(scope="fragment")
                    with c_act3:
                        if st.button(trans.get("ui_btn_whitelist", "Whitelist"), key=f"wht_{id_call}"):
                            norm_num = normalize_phone_pattern(number)
                            conn_loc = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                            cur = conn_loc.execute("UPDATE contacts SET type='whitelist' WHERE number=?", (norm_num,))
                            if cur.rowcount == 0:
                                conn_loc.execute(
                                    "INSERT INTO contacts (number, type, prompt_rules, tag, note) VALUES (?, 'whitelist', '', '', '')",
                                    (norm_num,)
                                )
                            conn_loc.commit()
                            conn_loc.close()
                            recalculate_call_labels(assistant_labels, in_progress_label)
                            st.toast(trans.get("ui_toast_saved", "Saved successfully"))
                            st.rerun()
                    with c_act5:
                        if st.button(trans.get("ui_btn_check_spam", "Check SPAM"), key=f"spamchk_{id_call}"):
                            st.session_state["spam_test_num_inp"] = number
                            st.session_state["spam_test_expanded"] = True
                            st.toast(trans.get("ui_toast_spam_prefilled", "Number copied to the SPAM test box in the settings column."))
                            st.rerun()
                    with c_act4:
                        if st.button(trans.get("ui_btn_blacklist", "Blacklist"), key=f"blk_{id_call}"):
                            norm_num = normalize_phone_pattern(number)
                            conn_loc = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                            cur = conn_loc.execute("UPDATE contacts SET type='blacklist' WHERE number=?", (norm_num,))
                            if cur.rowcount == 0:
                                conn_loc.execute(
                                    "INSERT INTO contacts (number, type, prompt_rules, tag, note) VALUES (?, 'blacklist', '', '', '')",
                                    (norm_num,)
                                )
                            conn_loc.commit()
                            conn_loc.close()
                            recalculate_call_labels(assistant_labels, in_progress_label)
                            st.toast(trans.get("ui_toast_saved", "Saved successfully"))
                            st.rerun()
            render_pager("calls_page", total_calls, CALLS_PAGE_SIZE, "calls")
        else:
            calls_text_keys = FILTER_TEXT_KEYS[FILTER_SECTION_CALLS]
            st.info(trans.get(calls_text_keys["empty"], calls_text_keys["empty_fallback"]) if _get_contact_filter(FILTER_SECTION_CALLS) else trans.get("ui_no_calls", "No calls recorded yet."))

    render_column_sections(COLUMN_FIRST)

# =============================================================================
# COLUMN 2: CALLER MESSAGES INBOX & CONTACT FILTERS / WILDCARDS
# =============================================================================
with col2:
    @register_section("messages")
    def _render_section_messages():
        begin_settings_cache()
        _, filter_condition, filter_params = active_contact_filter(FILTER_SECTION_MESSAGES)
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        messages_rows = conn.execute(
            "SELECT id, call_id, number, date, time, caller_name, message_text, is_read, message_original "
            f"FROM messages WHERE 1=1{filter_condition} ORDER BY id DESC",
            filter_params
        ).fetchall()
        conn.close()

        unread_count = sum(1 for m in messages_rows if m[7] == 0)
        badge_str = f" 🔴 ({unread_count} {trans.get('ui_messages_unread', 'unread')})" if unread_count > 0 else f" ({len(messages_rows)})"
        st.subheader(f"{trans.get('messages_inbox_title', '📬 Caller Messages')}{badge_str}")

        with st.container(border=True):
            render_contact_filter(FILTER_SECTION_MESSAGES)
            show_unread_only = db_checkbox(
                trans.get("ui_messages_unread_only", "Show unread only"),
                "show_unread_only",
                "chk_unread_msgs",
                False
            )

            if unread_count > 0 and st.button(trans.get("ui_btn_mark_all_read", "✓ Mark all as read"), key="msg_mark_all_read", use_container_width=True):
                conn_m = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                conn_m.execute(f"UPDATE messages SET is_read=1 WHERE is_read=0{filter_condition}", filter_params)   # Only the shown messages when a messages filter is active
                conn_m.commit()
                conn_m.close()
                st.rerun(scope="fragment")

            filtered_msgs = [m for m in messages_rows if (not show_unread_only or m[7] == 0)]
            if filtered_msgs:
                messages_page = clamp_page("messages_page", len(filtered_msgs), MESSAGES_PAGE_SIZE)
                messages_start = messages_page * MESSAGES_PAGE_SIZE
                for msg in filtered_msgs[messages_start:messages_start + MESSAGES_PAGE_SIZE]:
                    msg_id, msg_call_id, msg_num, msg_date, msg_time, msg_caller, msg_text, msg_read, msg_original = msg
                    status_icon = "🟢" if msg_read == 0 else "✅"
                    header_label = f"{status_icon} [{msg_date} {msg_time}] {msg_caller or msg_num} ({msg_num})"
                    with st.expander(header_label, expanded=(msg_read == 0)):
                        st.markdown(f"**{trans.get('ui_message_date_time', 'Date & Exact Time:')}** `{msg_date} {msg_time}`")
                        st.markdown(f"**{trans.get('ui_caller_name', 'Caller Name:')}** {msg_caller or '-'} | **📞** `{msg_num}`")
                        st.write(msg_text)
                        if msg_original:
                            st.caption(f"{trans.get('ui_message_original_label', 'Original:')} {msg_original}")
                        mc1, mc2 = st.columns(2)
                        with mc1:
                            toggle_label = trans.get("ui_btn_mark_read", "✓ Mark Read") if msg_read == 0 else trans.get("ui_btn_mark_unread", "✉️ Mark Unread")
                            if st.button(toggle_label, key=f"msg_read_{msg_id}", use_container_width=True):
                                new_state = 1 if msg_read == 0 else 0
                                conn_m = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                                conn_m.execute("UPDATE messages SET is_read=? WHERE id=?", (new_state, msg_id))
                                conn_m.commit()
                                conn_m.close()
                                st.rerun(scope="fragment")
                        with mc2:
                            if st.button(trans.get("ui_btn_delete_msg", "🗑️ Delete"), key=f"msg_del_{msg_id}", use_container_width=True):
                                conn_m = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                                conn_m.execute("DELETE FROM messages WHERE id=?", (msg_id,))
                                conn_m.commit()
                                conn_m.close()
                                st.rerun(scope="fragment")
                render_pager("messages_page", len(filtered_msgs), MESSAGES_PAGE_SIZE, "messages")
            else:
                msgs_text_keys = FILTER_TEXT_KEYS[FILTER_SECTION_MESSAGES]
                st.caption(trans.get(msgs_text_keys["empty"], msgs_text_keys["empty_fallback"]) if _get_contact_filter(FILTER_SECTION_MESSAGES) else trans.get("ui_no_messages", "No saved caller messages yet."))

    @register_section("contacts")
    def _render_section_contacts():
        begin_settings_cache()
        st.subheader(trans.get("ui_managed_contacts", "Managed contacts & wildcard rules:"))
        if spam_filter_on:
            st.info(trans.get("ui_spam_filter_contacts_note", "SPAM filter mode is on: every number of the whitelist stays on the phone and the blacklist still rejects. The instructions, greeting, memory and phone options of each rule are kept but not used until you turn the mode off."))
        conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        contacts = conn.execute("SELECT number, type, prompt_rules, tag, note, mem_mode, mem_calls, mem_days, greeting, phone_passthrough, greeting_mode FROM contacts ORDER BY number ASC").fetchall()
        conn.close()

        if contacts:
            st.info(trans.get(
                "ui_contact_manual_save_notice",
                "Unlike the general settings (which save automatically), changes in a rule or contact are NOT saved until you press “Update” (or “Save Rule” for a new one)."
            ))
            contacts_page = clamp_page("contacts_page", len(contacts), CONTACTS_PAGE_SIZE)
            contacts_start = contacts_page * CONTACTS_PAGE_SIZE
            for c_row in contacts[contacts_start:contacts_start + CONTACTS_PAGE_SIZE]:
                c_num, c_type, c_prompt, c_tag, c_note, c_mem_mode, c_mem_calls, c_mem_days, c_greeting, c_passthrough, c_greeting_mode = c_row
                # Widget keys come from the stored contact itself, not from its position in the list: Streamlit keeps the
                # state of a key and ignores the new default values, so position-based keys showed the data of another
                # contact after an insertion. The key also changes when the stored row changes (e.g. the quick
                # Whitelist/Blacklist buttons), so the fields are rebuilt from the database.
                ckey = hashlib.md5(repr(c_row).encode("utf-8")).hexdigest()[:12]
                badge = "🛡️ WHITELIST" if c_type == "whitelist" else "🚫 BLACKLIST"
                wildcard_badge = " [WILDCARD]" if any(w in c_num for w in ("*", "?")) else ""
                note_str = f" — {c_note}" if c_note else ""
                tag_has_icon = bool(split_contact_tag(c_tag, get_contact_tag_icons())[0])
                tag_str = (f" | {c_tag}" if tag_has_icon else f" | 🏷️ {c_tag}") if c_tag else ""

                passthrough_badge = " 📱" if (c_passthrough and c_type == "whitelist") else ""
                with st.expander(f"{c_num}{wildcard_badge} -> [{badge}]{passthrough_badge}{note_str}{tag_str}"):
                    edit_num = st.text_input(
                        trans.get("ui_form_phone", "Phone / Pattern:"),
                        value=c_num,
                        key=f"edit_c_num_{ckey}"
                    )
                    edit_type = st.selectbox(
                        trans.get("ui_form_category", "Action:"),
                        ["whitelist", "blacklist"],
                        index=0 if c_type == "whitelist" else 1,
                        key=f"edit_c_type_{ckey}"
                    )
                    edit_tag = contact_tag_widgets(f"edit_c_{ckey}", c_tag or "")
                    edit_note = st.text_input(
                        trans.get("ui_form_note", "Note:"),
                        value=c_note or "",
                        key=f"edit_c_note_{ckey}",
                        help=trans.get("ui_form_note_help", CONTACT_NOTE_HELP_DEFAULT)
                    )
                    edit_prompt = st.text_area(
                        trans.get("ui_form_prompt", "Custom Instructions:"),
                        value=c_prompt or "",
                        key=f"edit_c_prompt_{ckey}",
                        disabled=spam_filter_on
                    )
                    edit_greeting = st.text_area(
                        trans.get("ui_form_greeting", "Greeting for this number (empty = the one of its category or the general one):"),
                        value=c_greeting or "",
                        key=f"edit_c_greeting_{ckey}",
                        disabled=spam_filter_on
                    )
                    edit_greeting_mode = contact_greeting_mode_widget(f"edit_c_gm_{ckey}", c_greeting_mode or "", disabled=spam_filter_on)
                    edit_passthrough = st.checkbox(
                        trans.get("ui_form_passthrough", "📱 Leave these calls to the phone (whitelist only)"),
                        value=bool(c_passthrough),
                        key=f"edit_c_pt_{ckey}",
                        disabled=spam_filter_on,
                        help=trans.get("ui_form_passthrough_help", "The switchboard does not answer: the call rings on the phone and, when you answer, the audio stays on the phone instead of going through Bluetooth.")
                    )
                    edit_mem_mode, edit_mem_calls, edit_mem_days = contact_memory_widgets(f"edit_c_{ckey}", c_mem_mode, c_mem_calls, c_mem_days, disabled=spam_filter_on, limits_follow_mode=True)
                    has_unsaved_contact_changes = (
                        normalize_phone_pattern(edit_num) != normalize_phone_pattern(c_num)
                        or edit_type != c_type
                        or edit_tag != (c_tag or "")
                        or edit_note.strip() != (c_note or "")
                        or edit_prompt.strip() != (c_prompt or "")
                        or edit_greeting.strip() != (c_greeting or "")
                        or edit_greeting_mode != (c_greeting_mode or "")
                        or bool(edit_passthrough) != bool(c_passthrough)
                        or edit_mem_mode != (c_mem_mode or "")
                        or edit_mem_calls != (int(c_mem_calls) if c_mem_mode == "custom" and c_mem_calls is not None else None)
                        or edit_mem_days != (int(c_mem_days) if c_mem_mode == "custom" and c_mem_days is not None else None)
                    )
                    if has_unsaved_contact_changes:
                        st.warning(trans.get(
                            "ui_contact_unsaved_warning",
                            "You have unsaved changes in this rule. Press “Update” to apply them."
                        ))
                    eb1, eb2 = st.columns(2)
                    with eb1:
                        if st.button(
                            trans.get("ui_btn_update_contact", "💾 Update"),
                            key=f"btn_upd_c_{ckey}",
                            type="primary" if has_unsaved_contact_changes else "secondary",
                            use_container_width=True
                        ):
                            norm_new_num = normalize_phone_pattern(edit_num)
                            conn_c = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                            if norm_new_num != c_num:
                                conn_c.execute("DELETE FROM contacts WHERE number=?", (c_num,))
                            conn_c.execute(
                                "INSERT OR REPLACE INTO contacts (number, type, prompt_rules, tag, note, mem_mode, mem_calls, mem_days, greeting, phone_passthrough, greeting_mode) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (norm_new_num, edit_type, edit_prompt.strip(), edit_tag, edit_note.strip(), edit_mem_mode, edit_mem_calls, edit_mem_days,
                                 edit_greeting.strip(), 1 if edit_passthrough else 0, edit_greeting_mode)
                            )
                            conn_c.commit()
                            conn_c.close()
                            recalculate_call_labels(assistant_labels, in_progress_label)
                            st.toast(trans.get("ui_toast_saved", "Saved successfully"))
                            st.rerun()
                    with eb2:
                        if st.button(trans.get("ui_btn_delete_contact", "🗑️ Delete"), key=f"btn_del_c_{ckey}", use_container_width=True):
                            conn_c = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                            conn_c.execute("DELETE FROM contacts WHERE number=?", (c_num,))
                            conn_c.commit()
                            conn_c.close()
                            recalculate_call_labels(assistant_labels, in_progress_label)
                            st.toast(trans.get("ui_toast_record_deleted", "Deleted"))
                            st.rerun()
            render_pager("contacts_page", len(contacts), CONTACTS_PAGE_SIZE, "contacts")
        else:
            st.caption(trans.get("ui_no_contacts", "No contacts or wildcard rules configured yet."))

        st.write("---")

        st.markdown(f"#### {trans.get('ui_new_rule_title', 'Add a new rule:')}")
        st.caption(trans.get("ui_wildcard_hint", "Supports exact numbers (600123456) and wildcards (* and ?, e.g. 626288*)."))
        st.info(trans.get(
            "ui_wildcard_help",
            "Wildcards let one rule cover many numbers. * replaces any group of digits and ? replaces exactly one digit. "
            "Example: 626288* blocks or whitelists every number that starts with 626288. "
            "If several rules match, the exact number wins, then the most specific wildcard."
        ))

        with st.form("new_contact"):
            phone_num = st.text_input(trans.get("ui_form_phone", "Phone Number or Wildcard (e.g. 626288*):"))
            contact_type = st.selectbox(trans.get("ui_form_category", "Action:"), ["whitelist", "blacklist"])
            contact_tag = contact_tag_widgets("new_contact")
            contact_note = st.text_input(trans.get("ui_form_note", "Label / Note (e.g. Aunt Mary, Telemarketer):"), value="", help=trans.get("ui_form_note_help", CONTACT_NOTE_HELP_DEFAULT))
            prompt_rules = st.text_area(trans.get("ui_form_prompt", "Custom Instructions for AI:"), disabled=spam_filter_on)
            new_greeting_c = st.text_area(trans.get("ui_form_greeting", "Greeting for this number (empty = the one of its category or the general one):"), disabled=spam_filter_on)
            new_greeting_mode = contact_greeting_mode_widget("new_contact_gm", disabled=spam_filter_on)
            new_passthrough = st.checkbox(
                trans.get("ui_form_passthrough", "📱 Leave these calls to the phone (whitelist only)"),
                disabled=spam_filter_on,
                help=trans.get("ui_form_passthrough_help", "The switchboard does not answer: the call rings on the phone and, when you answer, the audio stays on the phone instead of going through Bluetooth.")
            )
            new_mem_mode, new_mem_calls, new_mem_days = contact_memory_widgets("new_contact", disabled=spam_filter_on)
            submit = st.form_submit_button(trans.get("ui_form_save_rule", "💾 Save Rule"), use_container_width=True)

            if submit and phone_num.strip():
                norm_number = normalize_phone_pattern(phone_num)
                conn = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                conn.execute(
                    "INSERT OR REPLACE INTO contacts (number, type, prompt_rules, tag, note, mem_mode, mem_calls, mem_days, greeting, phone_passthrough, greeting_mode) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (norm_number, contact_type, prompt_rules.strip(), contact_tag, contact_note.strip(), new_mem_mode, new_mem_calls, new_mem_days,
                     new_greeting_c.strip(), 1 if new_passthrough else 0, new_greeting_mode)
                )
                conn.commit()
                conn.close()
                recalculate_call_labels(assistant_labels, in_progress_label)
                st.success(trans.get("ui_toast_saved", "Saved successfully"))
                st.rerun()

    render_column_sections(COLUMN_SECOND)

# =============================================================================
# COLUMN 3: SYSTEM CONTROLS & ASSISTANT SETTINGS
# =============================================================================
with col3:
    st.subheader(trans.get("settings_title", "⚙️ Assistant Settings"))

    if "pending_lang" not in st.session_state:
        st.session_state.pending_lang = None
    selected_lang = st.selectbox(
        trans.get("language_label", "System Language:"),
        available_langs,
        index=available_langs.index(current_lang)
    )

    if selected_lang != current_lang and st.session_state.pending_lang != selected_lang:
        st.session_state.pending_lang = selected_lang
        st.rerun()

    if st.session_state.pending_lang:
        confirm_language_dialog()

    @st.fragment(run_every=DAEMON_STATUS_REFRESH_SECONDS)
    def render_daemon_status_badge() -> None:
        begin_settings_cache()
        daemon_state = get_config("daemon_state", "running")
        try:
            last_hb = float(get_volatile("daemon_heartbeat", "0"))
        except ValueError:
            last_hb = 0.0
        hb_age = time.time() - last_hb
        if daemon_state == "stopped" or hb_age > DAEMON_HEARTBEAT_STALE_SECONDS:
            status_badge = trans.get("ui_daemon_status_stopped", "🔴 Stopped / Offline")
        elif daemon_state == "paused":
            status_badge = trans.get("ui_daemon_status_paused", "⏸️ Paused (Calls ring without answering)")
        else:
            status_badge = trans.get("ui_daemon_status_running", "🟢 Active (Listening for calls)")
        st.markdown(f"**{trans.get('ui_daemon_status_label', 'Status:')}** {status_badge}")

    @register_section("daemon")
    def _render_section_daemon():
        # --- DAEMON CONTROLS & FULL LINUX SERVER REBOOT (WITH SUDO PASSWORD INPUT) ---
        st.markdown(f"**🎛️ {trans.get('ui_daemon_control_title', 'Switchboard & Linux Server Control')}**")
        with st.container(border=True):
            daemon_state = get_config("daemon_state", "running")
            try:
                last_hb = float(get_volatile("daemon_heartbeat", "0"))
            except ValueError:
                last_hb = 0.0
            hb_age = time.time() - last_hb

            render_daemon_status_badge()

            daemon_stopped = daemon_state == "stopped" or hb_age > DAEMON_HEARTBEAT_STALE_SECONDS
            can_restart_from_gui = bool(daemon_start_method())
            dc1, dc2 = st.columns(2)
            with dc1:
                if daemon_state == "paused":
                    if st.button(trans.get("ui_btn_resume_daemon", "▶️ Resume Switchboard"), key="btn_daemon_resume", use_container_width=True, disabled=daemon_stopped):
                        set_config("daemon_state", "running")
                        st.toast(trans.get("ui_toast_daemon_resumed", "Switchboard resumed"))
                        st.rerun()
                else:
                    if st.button(trans.get("ui_btn_pause_daemon", "⏸️ Pause Switchboard"), key="btn_daemon_pause", use_container_width=True, disabled=daemon_stopped):
                        set_config("daemon_state", "paused")
                        st.toast(trans.get("ui_toast_daemon_paused", "Switchboard paused"))
                        st.rerun()
            with dc2:
                if daemon_stopped:
                    if st.button(trans.get("ui_btn_start_daemon", "▶️ Start Daemon"), key="btn_daemon_start", use_container_width=True):
                        with st.spinner(trans.get("ui_daemon_starting", "Starting the switchboard...")):
                            started_ok, start_text_key = start_daemon_process()
                        start_text = trans.get(start_text_key, start_text_key)
                        if started_ok:
                            st.toast(start_text)
                            st.rerun()
                        else:
                            st.error(start_text)
                elif can_restart_from_gui:
                    if st.button(trans.get("ui_btn_stop_daemon", "⏹️ Stop Daemon"), key="btn_daemon_stop", use_container_width=True):
                        set_config("daemon_state", "stopped")
                        st.toast(trans.get("ui_toast_daemon_stopped", "Stop signal sent to daemon"))
                        st.rerun()
                else:
                    # The daemon cannot be started again from this panel: the user must know before stopping it
                    if not st.session_state.get("confirm_daemon_stop", False):
                        if st.button(trans.get("ui_btn_stop_daemon", "⏹️ Stop Daemon"), key="btn_daemon_stop", use_container_width=True):
                            st.session_state.confirm_daemon_stop = True
                            st.rerun()
                    else:
                        st.warning(trans.get("ui_daemon_stop_warning", "⚠️ The switchboard will stop completely and it cannot be started again from this panel. Start it again from a terminal or restart the server."))
                        sc1, sc2 = st.columns(2)
                        with sc1:
                            if st.button(trans.get("ui_btn_confirm_stop_yes", "✅ Yes, stop it"), key="btn_daemon_stop_yes", use_container_width=True):
                                st.session_state.confirm_daemon_stop = False
                                set_config("daemon_state", "stopped")
                                st.toast(trans.get("ui_toast_daemon_stopped", "Stop signal sent to daemon"))
                                st.rerun()
                        with sc2:
                            if st.button(trans.get("modal_btn_cancel", "❌ Cancel"), key="btn_daemon_stop_no", use_container_width=True):
                                st.session_state.confirm_daemon_stop = False
                                st.rerun()

            db_checkbox(trans.get("ui_paused_to_phone", "While paused, leave the calls to the phone with their own audio"), "paused_calls_to_phone", "chk_paused_to_phone", False)
            st.caption(trans.get("ui_paused_to_phone_help", "The calls keep ringing on the phone and, when you answer, the audio stays on the phone instead of going through Bluetooth to the switchboard."))

            st.write("")
            if "confirm_server_reboot" not in st.session_state:
                st.session_state.confirm_server_reboot = False

            if not st.session_state.confirm_server_reboot:
                if st.button(trans.get("ui_btn_reboot_server", "🔄 Reboot Linux Server"), key="btn_reboot_host", use_container_width=True):
                    st.session_state.confirm_server_reboot = True
                    st.rerun()
            else:
                st.warning(trans.get("ui_confirm_reboot_warning", "⚠️ Are you sure you want to reboot the entire Linux server?"))
                sudo_pwd = st.text_input(
                    trans.get("ui_sudo_password_label", "Sudo password (required to reboot):"),
                    type="password",
                    key="reboot_sudo_pwd"
                )
                rc1, rc2 = st.columns(2)
                with rc1:
                    if st.button(trans.get("ui_btn_confirm_reboot_yes", "✅ Yes, Reboot Now"), key="btn_reboot_yes", use_container_width=True):
                        st.session_state.confirm_server_reboot = False
                        st.toast(trans.get("ui_toast_rebooting", "Rebooting Linux server..."))
                        if sudo_pwd:
                            proc = subprocess.Popen(
                                ["sudo", "-S", "reboot"],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True
                            )
                            try:
                                proc.stdin.write(sudo_pwd + "\n")
                                proc.stdin.flush()
                            except Exception:
                                pass
                        else:
                            subprocess.Popen(["sudo", "-n", "reboot"])
                with rc2:
                    if st.button(trans.get("modal_btn_cancel", "❌ Cancel"), key="btn_reboot_no", use_container_width=True):
                        st.session_state.confirm_server_reboot = False
                        st.rerun()

    @register_section("spam_filter")
    def _render_section_spam_filter():
        # --- SPAM FILTER MODE ---
        render_spam_filter_panel()

    @register_section("system_update")
    def _render_section_system_update():
        # --- LINUX SYSTEM UPDATE (apt update + upgrade, with live output) ---
        st.markdown(f"**🛠️ {trans.get('ui_update_title', 'Linux system update')}**")
        render_system_update_panel()

    @register_section("bluetooth")
    def _render_section_bluetooth():
        # --- PHONE BLUETOOTH LINK: STATUS & ERROR COUNTERS (reconnection handled by the daemon) ---
        st.markdown(f"**📶 {trans.get('ui_bt_title', 'Phone Bluetooth connection')}**")
        render_bluetooth_panel()
        with st.expander(trans.get("ui_btm_title", "📲 Pair or remove phones"), expanded=False):
            render_bluetooth_manager()

    @register_section("tor")
    def _render_section_tor():
        # --- REMOTE ACCESS: PRIVATE TOR ONION SERVICE (switch handled by the daemon) ---
        st.markdown(f"**🧅 {trans.get('ui_tor_title', 'Remote access (Tor)')}**")
        render_tor_panel()

    @register_section("cleanup")
    def _render_section_cleanup():
        # --- DATA CLEANUP (manual buttons and automatic daily cleanup done by the switchboard) ---
        st.markdown(f"**🗑️ {trans.get('ui_cleanup_title', 'Data Cleanup')}**")
        with st.container(border=True):
            st.caption(trans.get("ui_cleanup_intro", "The two numbers set how many days of data are kept. The buttons delete right now; the checkbox makes the switchboard do it by itself once a day."))
            db_checkbox(trans.get("ui_cleanup_auto_label", "Clean up automatically once a day"), "auto_cleanup_enabled", "cleanup_auto_enabled")
            st.caption(trans.get("ui_cleanup_auto_help", "Runs when the switchboard starts and then every 24 hours, never during a call. Unread messages are always kept; only the buttons below delete them."))
            cl1, cl2 = st.columns(2)
            with cl1:
                days_audio = db_number(
                    trans.get("ui_cleanup_audio_label", "Delete audio older than (days):"),
                    "auto_cleanup_audio_days", "cleanup_audio_days", "30", min_value=1, max_value=3650
                )
                st.caption(trans.get("ui_cleanup_audio_help", "Deletes only the audio files. The call records and their transcripts stay."))
                if st.button(trans.get("ui_cleanup_audio_btn", "🗑️ Delete Audio"), key="btn_cleanup_audio"):
                    cutoff_audio = datetime.datetime.now() - datetime.timedelta(days=int(days_audio))
                    recs_dir = os.path.join(BASE_DIR, "recordings")
                    deleted_audio = 0
                    if os.path.exists(recs_dir):
                        for fname in os.listdir(recs_dir):
                            fpath = os.path.join(recs_dir, fname)
                            if os.path.isfile(fpath):
                                mtime = datetime.datetime.fromtimestamp(os.path.getmtime(fpath))
                                if mtime < cutoff_audio:
                                    try:
                                        os.remove(fpath)
                                        deleted_audio += 1
                                    except Exception:
                                        pass
                    conn_cl = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                    all_audio = conn_cl.execute("SELECT id, audio_path, client_audio_path FROM calls").fetchall()
                    for row in all_audio:
                        aid, ap, cap = row
                        if ap and not os.path.exists(ap):
                            conn_cl.execute("UPDATE calls SET audio_path='' WHERE id=?", (aid,))
                        if cap and not os.path.exists(cap):
                            conn_cl.execute("UPDATE calls SET client_audio_path='' WHERE id=?", (aid,))
                    conn_cl.commit()
                    conn_cl.close()
                    st.toast(trans.get("ui_cleanup_audio_done", "Recordings deleted: {count}").format(count=deleted_audio))
                    st.rerun()

            with cl2:
                days_records = db_number(
                    trans.get("ui_cleanup_records_label", "Delete records older than (days):"),
                    "auto_cleanup_records_days", "cleanup_record_days", "30", min_value=1, max_value=3650
                )
                st.caption(trans.get("ui_cleanup_records_help", "Deletes the call records, their transcripts and audio, and the messages older than that, read or not."))
                if st.button(trans.get("ui_cleanup_records_btn", "❌ Delete Records"), key="btn_cleanup_records"):
                    cutoff_rec = datetime.datetime.now() - datetime.timedelta(days=int(days_records))
                    conn_cl = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                    old_rows = conn_cl.execute(
                        "SELECT id, audio_path, client_audio_path FROM calls WHERE date < ?",
                        (cutoff_rec.strftime("%Y-%m-%d %H:%M:%S"),)
                    ).fetchall()
                    deleted_recs = 0
                    for row in old_rows:
                        rid, ap, cap = row
                        for fpath in [ap, cap, legacy_aac_copy_path(ap) if ap else None]:
                            if fpath and os.path.exists(fpath):
                                try:
                                    os.remove(fpath)
                                except Exception:
                                    pass
                        conn_cl.execute("DELETE FROM calls WHERE id=?", (rid,))
                        conn_cl.execute("DELETE FROM messages WHERE call_id=?", (rid,))
                        deleted_recs += 1
                    # Messages have their own date: also delete the old ones whose call no longer exists or was already removed
                    conn_cl.execute("DELETE FROM messages WHERE date || ' ' || time < ?", (cutoff_rec.strftime("%Y-%m-%d %H:%M:%S"),))
                    conn_cl.commit()
                    conn_cl.close()
                    st.toast(trans.get("ui_cleanup_records_done", "Records deleted: {count}").format(count=deleted_recs))
                    st.rerun()

            st.write("")
            st.caption(trans.get("ui_cleanup_all_help", "Empties the call log, the messages and the recordings. It cannot be undone."))
            if st.button(trans.get("ui_cleanup_all_btn", "🔥 Delete ALL Records and Recordings"), key="btn_cleanup_all", use_container_width=True):
                recs_dir = os.path.join(BASE_DIR, "recordings")
                deleted_all_audio = 0
                if os.path.exists(recs_dir):
                    for fname in os.listdir(recs_dir):
                        fpath = os.path.join(recs_dir, fname)
                        if os.path.isfile(fpath):
                            try:
                                os.remove(fpath)
                                deleted_all_audio += 1
                            except Exception:
                                pass
                conn_cl = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                all_rows = conn_cl.execute("SELECT id, audio_path, client_audio_path FROM calls").fetchall()
                deleted_all_recs = len(all_rows)
                for row in all_rows:
                    _, ap, cap = row
                    for fpath in [ap, cap, legacy_aac_copy_path(ap) if ap else None]:
                        if fpath and os.path.exists(fpath):
                            try:
                                os.remove(fpath)
                                deleted_all_audio += 1
                            except Exception:
                                pass
                conn_cl.execute("DELETE FROM calls")
                conn_cl.execute("DELETE FROM messages")
                conn_cl.execute("DELETE FROM sqlite_sequence WHERE name IN ('calls', 'messages')")
                conn_cl.commit()
                conn_cl.close()
                st.toast(trans.get("ui_cleanup_all_done", "All records ({records}) and recordings ({audio}) deleted.").format(records=deleted_all_recs, audio=deleted_all_audio))
                st.rerun()

    @register_section("wait_time")
    def _render_section_wait_time():
        db_slider(
            trans.get("wait_seconds_label", "Wait before answer:"),
            "wait_seconds", "slider_wait_seconds", "5", int,
            min_value=0, max_value=15, disabled=ai_options_inactive
        )

    # --- MODELS IN USE ---
    @register_section("models")
    def _render_section_models():
        st.subheader(trans.get("ui_models_title", "🤖 Models in use"))
        render_models_panel()

    # --- NETWORK SPAM PROTECTION, CACHE & LIVE AI TESTER ---
    @register_section("network_spam")
    def _render_section_network_spam():
        st.subheader(trans.get("ui_spam_title", "🛡️ Network SPAM Protection"))
        current_spam = get_config("auto_block_spam", "false") == "true"
        block_spam_chk = st.checkbox(trans.get("auto_block_spam_label", "Auto hang up Spam"), value=current_spam, disabled=spam_filter_on)
        if spam_filter_on:
            st.caption(trans.get("ui_spam_filter_autoblock_note", "Always on while the SPAM filter mode is on. Your choice is kept."))
        elif block_spam_chk != current_spam:
            set_config("auto_block_spam", "true" if block_spam_chk else "false")

        db_slider(
            trans.get("spam_block_threshold_label", "Hang-up cut-off score (AI risk, 0-100):"),
            "spam_block_threshold", "slider_spam_block_threshold", "70", int,
            min_value=0, max_value=100, step=5,
            help=trans.get("spam_block_threshold_help", "The AI rates every unknown number from 0 (safe) to 100 (certain SPAM). The call is hung up only when the score reaches this value. Lower = more aggressive (more wrong hang-ups); higher = more cautious (some SPAM gets through). Doubtful cases, with mixed or contradictory comments, usually get a score in the middle.")
        )

        sc1, sc2 = st.columns([2, 1])
        with sc1:
            current_cache_days = int(get_config("spam_cache_days", "7"))
            new_cache_days = st.number_input(
                trans.get("ui_spam_cache_days_label", "SPAM Cache expiration (days):"),
                min_value=0, max_value=90, value=current_cache_days, step=1
            )
            if new_cache_days != current_cache_days:
                set_config("spam_cache_days", new_cache_days)
        with sc2:
            st.write("")
            if st.button(trans.get("ui_btn_clear_spam_cache", "🧹 Clear Cache"), key="btn_clr_spam_cache", use_container_width=True):
                conn_sc = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
                conn_sc.execute("DELETE FROM spam_cache")
                conn_sc.commit()
                conn_sc.close()
                st.toast(trans.get("ui_toast_spam_cache_cleared", "SPAM cache cleared"))

        spam_data = load_language_data(current_lang, "spam.json")
        spam_providers_json = get_config("spam_providers", "")
        spam_urls_list = []
        if spam_providers_json:
            try:
                spam_urls_list = json.loads(spam_providers_json)
            except Exception:
                spam_urls_list = []
        if not spam_urls_list:
            spam_urls_list = spam_data.get("providers", [])

        st.caption(trans.get("ui_spam_providers_desc", "Add one URL per line. Placeholders: {number}, {national}, {e164}"))
        current_spam_text = "\n".join(spam_urls_list)
        new_spam_text = st.text_area(
            trans.get("ui_spam_providers_label", "SPAM URLs:"),
            value=current_spam_text,
            key=f"spam_urls_textarea_{current_lang}",
            label_visibility="collapsed"
        )

        if new_spam_text != current_spam_text:
            new_list = [url.strip() for url in new_spam_text.split("\n") if url.strip()]
            set_config("spam_providers", json.dumps(new_list, ensure_ascii=False))
            spam_urls_list = new_list

        with st.expander(trans.get("ui_spam_test_expander", "🔍 Test Phone Number Against SPAM Providers"), expanded=bool(st.session_state.get("spam_test_expanded", False))):
            test_num_inp = st.text_input(trans.get("ui_spam_test_input", "Phone number to test:"), key="spam_test_num_inp")
            if st.button(trans.get("ui_spam_test_btn", "Run SPAM Test"), key="btn_run_spam_test") and test_num_inp.strip():
                active_text_model = get_config("text_model", default_text_model())
                for tpl in spam_urls_list:
                    formatted_url = format_spam_test_url(tpl, test_num_inp.strip(), spam_data)
                    try:
                        status_code, raw_html = fetch_spam_page_sync(formatted_url, current_lang)
                        if status_code == 200:
                            clean_txt = clean_html_for_spam(raw_html)
                            st.success(trans.get("ui_spam_test_http_ok", "HTTP {status} — {url} ({chars} chars)").format(status=status_code, url=formatted_url, chars=len(clean_txt)))
                            st.caption(clean_txt[:500] + ("..." if len(clean_txt) > 500 else ""))
                            verdict = evaluate_spam_text_with_ai(clean_txt, test_num_inp.strip(), active_text_model, current_lang)
                            v_spam = bool(verdict.get("is_spam"))
                            v_score = int(verdict.get("risk_score", 0))
                            v_reason = verdict.get("reason", "")
                            if v_spam or v_score > 70:
                                st.error(trans.get("ui_spam_test_verdict_spam", "🚨 **AI Verdict: SPAM ({score}/100)** — {reason}").format(score=v_score, reason=v_reason))
                            else:
                                st.info(trans.get("ui_spam_test_verdict_clean", "✅ **AI Verdict: CLEAN ({score}/100)** — {reason}").format(score=v_score, reason=v_reason))
                        else:
                            st.error(trans.get("ui_spam_test_http_error", "HTTP {status} — {url}").format(status=status_code, url=formatted_url))
                    except Exception as e:
                        st.error(trans.get("ui_spam_test_failed", "Failed: {url} -> {error}").format(url=formatted_url, error=e))


    # --- CONFIGURABLE CONTEXT MEMORY & SUMMARIES ---
    @register_section("memory")
    def _render_section_memory():
        st.subheader(trans.get("memory_title", "🧠 Call Memory & Category Rules"))

        mem_mode_opts = ["priority", "disabled", "only_categories", "only_numbers", "only_global"]
        mem_mode_labels = trans.get("memory_mode_labels", {
            "priority": "Priority system (number > category > default)",
            "disabled": "Disable all (No past call memory)",
            "only_categories": "Only categories / contact tags",
            "only_numbers": "Only phone numbers",
            "only_global": "Only global (All non-SPAM calls)"
        })
        current_mem_mode = get_config("memory_mode", "priority")
        current_mem_mode = MEMORY_MODE_ALIASES.get(current_mem_mode, current_mem_mode)
        if current_mem_mode not in mem_mode_opts:
            current_mem_mode = "priority"

        new_mem_mode = st.selectbox(
            trans.get("memory_mode_select_label", "Memory Scope:"),
            mem_mode_opts,
            format_func=lambda x: mem_mode_labels.get(x, x),
            index=mem_mode_opts.index(current_mem_mode)
        )
        if new_mem_mode != current_mem_mode:
            set_config("memory_mode", new_mem_mode)
            st.rerun()

        if new_mem_mode == "priority":
            st.info(trans.get(
                "memory_priority_info",
                "Priority system: each call uses the first level that applies. "
                "1) Memory rule of the number (contact or wildcard), 2) rule of its category, 3) default: previous calls of the same number with the general limits below."
            ))

        if new_mem_mode == "only_global":
            st.warning(trans.get(
                "memory_global_warning",
                "⚠️ Warning: In Global mode, the AI knows summaries of recent non-SPAM calls from all numbers. An unknown caller could attempt social engineering to ask about other callers."
            ))

        if new_mem_mode != "disabled":
            mm1, mm2, mm3 = st.columns(3)
            with mm1:
                curr_max_calls = int(get_config("memory_max_calls", str(DEFAULT_MEMORY_MAX_CALLS)))
                new_max_calls = st.number_input(
                    trans.get("memory_max_calls_label", "Calls to remember:"),
                    min_value=0, max_value=20, value=curr_max_calls, step=1,
                    help=trans.get("memory_max_calls_help", "0 = no memory. A rule of a number or of a category can still set its own number of calls.")
                )
                if new_max_calls != curr_max_calls:
                    set_config("memory_max_calls", new_max_calls)
            with mm2:
                curr_max_days = int(get_config("memory_max_days", "30"))
                new_max_days = st.number_input(
                    trans.get("memory_max_days_label", "Max age (days):"),
                    min_value=1, max_value=365, value=curr_max_days, step=1
                )
                if new_max_days != curr_max_days:
                    set_config("memory_max_days", new_max_days)
            with mm3:
                curr_max_chars = int(get_config("memory_max_chars", "2500"))
                new_max_chars = st.number_input(
                    trans.get("memory_max_chars_label", "Max characters:"),
                    min_value=500, max_value=12000, value=curr_max_chars, step=250
                )
                if new_max_chars != curr_max_chars:
                    set_config("memory_max_chars", new_max_chars)

            memory_detail_opts = ["summary", MEMORY_DETAIL_FULL]
            memory_detail_labels = trans.get("memory_detail_labels", {
                "summary": "Summary only (recommended)",
                "full": "Full conversation (more detail)"
            })
            curr_memory_detail = get_config("memory_detail", DEFAULT_MEMORY_DETAIL)
            if curr_memory_detail not in memory_detail_opts:
                curr_memory_detail = DEFAULT_MEMORY_DETAIL
            new_memory_detail = st.selectbox(
                trans.get("memory_detail_label", "Detail of each remembered call:"),
                memory_detail_opts,
                format_func=lambda x: memory_detail_labels.get(x, x),
                index=memory_detail_opts.index(curr_memory_detail),
                help=trans.get("memory_detail_help", "Applies only to the memory of the same phone number: the memory by category and the general one always use summaries.")
            )
            if new_memory_detail != curr_memory_detail:
                set_config("memory_detail", new_memory_detail)
            if new_memory_detail == MEMORY_DETAIL_FULL:
                st.warning(trans.get(
                    "memory_detail_warning",
                    "⚠️ Sending the full conversations makes the instructions of every call much longer: it can use a lot more of your Gemini quota (or cost more on the paid plan) and slow down limited devices such as an Orange Pi Zero 3. Raise Max characters so that the calls fit."
                ))
                curr_call_chars = int(get_config("memory_call_chars", str(DEFAULT_MEMORY_CALL_CHARS)))
                new_call_chars = st.number_input(
                    trans.get("memory_call_chars_label", "Max characters per call:"),
                    min_value=300, max_value=6000, value=curr_call_chars, step=100
                )
                if new_call_chars != curr_call_chars:
                    set_config("memory_call_chars", new_call_chars)

        rules_json = get_config("memory_rules", "[]")
        try:
            rules = json.loads(rules_json)
        except Exception:
            rules = []

        new_category_input_key = "new_category_name_input"
        open_category_key = "category_to_keep_open"
        category_feedback_key = "category_create_feedback"

        def create_category_callback() -> None:
            """Adds the typed category as a new rule, leaves it open for editing and clears the input box."""
            typed_name = str(st.session_state.get(new_category_input_key, "")).strip()
            if not typed_name:
                st.session_state[category_feedback_key] = ("empty", "")
                return
            try:
                saved_rules = json.loads(get_config("memory_rules", "[]"))
            except Exception:
                saved_rules = []
            if any(isinstance(r, dict) and str(r.get("category", "")).strip().lower() == typed_name.lower() for r in saved_rules):
                st.session_state[category_feedback_key] = ("duplicate", typed_name)
                return
            saved_rules.append({"category": typed_name, "keywords": [], "days": 7, "wait_seconds": 120, "prompt": ""})
            set_config("memory_rules", json.dumps(saved_rules, ensure_ascii=False))
            st.session_state[open_category_key] = typed_name.lower()
            st.session_state[new_category_input_key] = ""
            st.session_state[category_feedback_key] = ("created", typed_name)

        category_widget_prefixes = ("cat", "kw", "days", "calls", "chars", "wait", "prompt", "greeting", "greeting_mode", "catnums", "catnums_sync")

        def purge_category_widget_state() -> None:
            """Forgets what the category fields hold, so that after the list changes (a category moved or deleted) every field is
            drawn again from the saved rules: the fields are tied to the position of the category, and a kept value would show the
            data of another category in that position."""
            for position in range(len(rules) + 1):
                for prefix in category_widget_prefixes:
                    st.session_state.pop(f"{prefix}_{position}_{current_lang}", None)

        def move_category_callback(from_index: int, to_index: int) -> None:
            """Swaps two categories (their order is their priority) and saves the list, including typed fields and pending number selections."""
            try:
                saved_rules = json.loads(get_config("memory_rules", "[]"))
            except Exception:
                saved_rules = []
            if not (0 <= from_index < len(saved_rules) and 0 <= to_index < len(saved_rules)):
                return
            rules_now: List[Dict[str, Any]] = []
            pending_number_changes: List[Tuple[int, str, List[str], List[str]]] = []
            for position, saved_rule in enumerate(saved_rules):
                suffix = f"{position}_{current_lang}"
                if f"cat_{suffix}" in st.session_state:
                    rules_now.append({
                        "category": st.session_state.get(f"cat_{suffix}", saved_rule.get("category", "")),
                        "keywords": [p.strip().lower() for p in str(st.session_state.get(f"kw_{suffix}", "")).split(",") if p.strip()],
                        "days": st.session_state.get(f"days_{suffix}", saved_rule.get("days", 7)),
                        "calls": st.session_state.get(f"calls_{suffix}", saved_rule.get("calls", 0)),
                        "chars": st.session_state.get(f"chars_{suffix}", saved_rule.get("chars", 0)),
                        "wait_seconds": st.session_state.get(f"wait_{suffix}", saved_rule.get("wait_seconds", 120)),
                        "prompt": str(st.session_state.get(f"prompt_{suffix}", "")).strip(),
                        "greeting": str(st.session_state.get(f"greeting_{suffix}", "")).strip(),
                        "greeting_mode": st.session_state.get(f"greeting_mode_{suffix}", saved_rule.get("greeting_mode", ""))
                    })
                    if f"catnums_{suffix}" in st.session_state and f"catnums_sync_{suffix}" in st.session_state:
                        members_before = list(st.session_state.get(f"catnums_sync_{suffix}", ()))
                        chosen_now = list(st.session_state.get(f"catnums_{suffix}", members_before))
                        pending_number_changes.append((position, str(saved_rule.get("category", "")), members_before, chosen_now))
                else:
                    rules_now.append(saved_rule)
            if pending_number_changes:
                contacts_changed, _ = apply_category_number_changes(pending_number_changes, rules_now)
                if contacts_changed:
                    recalculate_call_labels(assistant_labels, in_progress_label)
            rules_now[from_index], rules_now[to_index] = rules_now[to_index], rules_now[from_index]
            set_config("memory_rules", json.dumps(rules_now, ensure_ascii=False))
            purge_category_widget_state()
            st.session_state[open_category_key] = str(rules_now[to_index].get("category", "")).strip().lower()

        st.text_input(trans.get("add_category_label", "Add category:"), key=new_category_input_key)
        st.button(trans.get("create_category_btn", "+ Create"), on_click=create_category_callback)

        category_feedback = st.session_state.pop(category_feedback_key, None)
        if category_feedback:
            feedback_kind, feedback_name = category_feedback
            if feedback_kind == "created":
                st.success(trans.get("ui_cat_created", "Category '{name}' created. Fill in its fields below and save.").format(name=feedback_name))
            elif feedback_kind == "empty":
                st.warning(trans.get("ui_cat_empty_name", "Type a name for the category first."))
            else:
                st.warning(trans.get("ui_cat_duplicate", "A category named '{name}' already exists.").format(name=feedback_name))

        if len(rules) > 1:
            st.caption(trans.get("ui_cat_order_help", ""))
        if rules:
            st.info(trans.get(
                "ui_cat_manual_save_notice",
                "Unlike the general settings above (which save automatically), changes inside categories and their number/wildcard selectors are NOT saved until you press Save Configuration below."
            ))

        saved_rules_snapshot = [dict(saved_rule) for saved_rule in rules]
        
        def _normalize_category_rule(rule: Dict[str, Any]) -> Dict[str, Any]:
            return {
                "category": str(rule.get("category", "")).strip(),
                "keywords": [str(k).strip().lower() for k in rule.get("keywords", []) if str(k).strip()],
                "days": int(rule.get("days", 7) or 7),
                "calls": int(rule.get("calls", 0) or 0),
                "chars": int(rule.get("chars", 0) or 0),
                "wait_seconds": int(rule.get("wait_seconds", 120) or 120),
                "prompt": str(rule.get("prompt", "") or "").strip(),
                "greeting": str(rule.get("greeting", "") or "").strip(),
                "greeting_mode": str(rule.get("greeting_mode", "") or "").strip(),
            }
        
        conn_cat = sqlite3.connect(DB_PATH, timeout=DB_BUSY_TIMEOUT_SECONDS)
        category_contact_rows = conn_cat.execute("SELECT number, tag, note FROM contacts ORDER BY number").fetchall()
        conn_cat.close()
        category_number_labels = {pattern: f"{CONTACT_ICON} {pattern}" + (f" — {note}" if note else "") for pattern, _, note in category_contact_rows}
        category_number_changes: List[Tuple[int, str, List[str], List[str]]] = []

        for idx, rule in enumerate(rules):
            widget_suffix = f"{idx}_{current_lang}"
            rule_category = rule.get("category", "Unknown")
            rule_keywords = rule.get("keywords", [])
            rule_days = rule.get("days", 7)
            rule_wait = rule.get("wait_seconds", 120)
            rule_calls = int(rule.get("calls", 0) or 0)
            rule_chars = int(rule.get("chars", 0) or 0)

            with st.expander(f"📁 {idx + 1}. {rule_category}", expanded=str(rule_category).strip().lower() == st.session_state.get(open_category_key)):
                new_cat_title = st.text_input(trans.get("ui_cat_name", "Category Name:"), value=rule_category, key=f"cat_{widget_suffix}")
                keywords_val = st.text_input(trans.get("ui_cat_keywords", "Keywords:"), value=", ".join(rule_keywords), key=f"kw_{widget_suffix}")
                days_val = st.number_input(trans.get("ui_cat_days", "Days:"), min_value=1, value=rule_days, key=f"days_{widget_suffix}")
                calls_val = st.number_input(trans.get("ui_cat_calls", "Calls to remember (0 = general value):"), min_value=0, max_value=20, value=rule_calls, key=f"calls_{widget_suffix}")
                chars_val = st.number_input(trans.get("ui_cat_chars", "Max characters (0 = general value):"), min_value=0, max_value=12000, value=rule_chars, step=250, key=f"chars_{widget_suffix}")
                wait_val = st.number_input(trans.get("ui_cat_wait", "Wait Seconds:"), min_value=10, value=rule_wait, key=f"wait_{widget_suffix}")
                prompt_val = st.text_area(trans.get("ui_cat_prompt", "Category instructions:"), value=str(rule.get("prompt", "") or ""), height=160, key=f"prompt_{widget_suffix}")
                st.caption(trans.get("ui_cat_prompt_help", ""))
                greeting_val = st.text_area(trans.get("ui_cat_greeting", "Greeting for this category (empty = the general greeting):"), value=str(rule.get("greeting", "") or ""), height=100, key=f"greeting_{widget_suffix}")
                greeting_mode_val = contact_greeting_mode_widget(f"greeting_mode_{widget_suffix}", str(rule.get("greeting_mode", "") or ""), "ui_cat_greeting_mode", "ui_cat_greeting_mode_help")

                members = [pattern for pattern, tag, _ in category_contact_rows if category_index_of_tag(tag, saved_rules_snapshot) == idx]
                numbers_key = f"catnums_{widget_suffix}"
                numbers_sync_key = f"catnums_sync_{widget_suffix}"
                if st.session_state.get(numbers_sync_key) != tuple(members) or numbers_key not in st.session_state:
                    st.session_state[numbers_key] = list(members)   # Follows the contacts when they change somewhere else
                    st.session_state[numbers_sync_key] = tuple(members)
                st.session_state[numbers_key] = [pattern for pattern in st.session_state[numbers_key] if pattern in category_number_labels]
                chosen_numbers = st.multiselect(trans.get("ui_cat_numbers", "Numbers and wildcards of this category:"), list(category_number_labels), key=numbers_key,
                                                format_func=lambda pattern: category_number_labels[pattern],
                                                help=trans.get("ui_cat_numbers_help", "When you save, the chosen contacts get the name of this category as their tag (keeping their icon)."))
                category_number_changes.append((idx, str(rule_category), list(members), list(chosen_numbers)))

                rules[idx] = {
                    "category": new_cat_title,
                    "keywords": [p.strip().lower() for p in keywords_val.split(",") if p.strip()],
                    "days": days_val,
                    "calls": calls_val,
                    "chars": chars_val,
                    "wait_seconds": wait_val,
                    "prompt": prompt_val.strip(),
                    "greeting": greeting_val.strip(),
                    "greeting_mode": greeting_mode_val
                }

                col_cat_up, col_cat_down, col_cat_del = st.columns(3)
                with col_cat_up:
                    st.button("▲", key=f"catup_{widget_suffix}", disabled=idx == 0, on_click=move_category_callback, args=(idx, idx - 1),
                              help=trans.get("ui_cat_move_up", "Move up (higher priority)"))
                with col_cat_down:
                    st.button("▼", key=f"catdown_{widget_suffix}", disabled=idx >= len(rules) - 1, on_click=move_category_callback, args=(idx, idx + 1),
                              help=trans.get("ui_cat_move_down", "Move down (lower priority)"))
                with col_cat_del:
                    if st.button("🗑️", key=f"delcat_{widget_suffix}"):
                        rules.pop(idx)
                        set_config("memory_rules", json.dumps(rules, ensure_ascii=False))
                        purge_category_widget_state()
                        st.rerun()

        has_unsaved_category_changes = (
            [_normalize_category_rule(r) for r in rules] != [_normalize_category_rule(r) for r in saved_rules_snapshot]
            or any(sorted(chosen) != sorted(members) for _, _, members, chosen in category_number_changes)
        )
        if has_unsaved_category_changes:
            st.warning(trans.get(
                "ui_cat_unsaved_warning",
                "You have unsaved changes in the categories. Press Save Category Config to apply them."
            ))

        if st.button(
            trans.get("save_memory_btn", "💾 Save Category Config"),
            type="primary" if has_unsaved_category_changes else "secondary"
        ):
            set_config("memory_rules", json.dumps(rules, ensure_ascii=False))
            contacts_changed, numbers_kept = apply_category_number_changes(category_number_changes, rules)
            if contacts_changed:
                recalculate_call_labels(assistant_labels, in_progress_label)
            st.success(trans.get("ui_toast_saved", "Saved successfully"))
            if numbers_kept:
                st.info(trans.get("ui_cat_numbers_kept", "{count} removed number(s) keep this category: their tag has other text or they match through the keywords. Edit their tag in Contacts.").format(count=numbers_kept))
            st.rerun()

    @register_section("priority_keywords")
    def _render_section_priority_keywords():
        st.subheader(trans.get("priority_keywords_title", "🚨 Priority Keywords"))
        current_kw = get_config("priority_keywords", "")
        new_kw = st.text_area(trans.get("priority_keywords_desc", "Keywords:"), value=current_kw)
        if new_kw != current_kw:
            set_config("priority_keywords", new_kw)

    # --- TRANSCRIPTION MODE & WHISPER MODEL DOWNLOADER ---
    @register_section("transcription")
    def _render_section_transcription():
        st.subheader(trans.get("transcription_mode_title", "🎙️ Transcription Mode"))
        st.caption(trans.get("gemini_live_trans_note", "ℹ️ Gemini Live already transcribes calls natively in real time. Local Whisper.cpp is optional."))

        current_model = get_config("text_model", default_text_model())

        whisper_bin_path = find_whisper_bin()
        whisper_installed = bool(whisper_bin_path)

        trans_mode_opts = ["disabled"]
        if whisper_installed:
            trans_mode_opts.append("realtime")
        trans_mode_opts.append("online_realtime")       # Gemini 3.5 Transcribe Live: needs no local software
        if whisper_installed:
            trans_mode_opts.append("whisper_final")
        if model_family(current_model) != "gemma":
            trans_mode_opts.append("gemini_final")

        trans_mode_labels = trans.get("trans_mode_opts_labels", {
            "disabled": "Disabled (Gemini Live only)",
            "realtime": "Real-time (Whisper.cpp)",
            "online_realtime": "Online real-time (Gemini 3.5 Transcribe Live)",
            "whisper_final": "Whisper.cpp at end of call",
            "gemini_final": "Gemini at end of call"
        })

        current_trans_mode = get_config("final_transcription_mode", "disabled")
        if current_trans_mode not in trans_mode_opts:
            current_trans_mode = "disabled"
            set_config("final_transcription_mode", current_trans_mode)

        selected_mode = st.selectbox(
            trans.get("transcription_mode_label", "Select mode:"),
            trans_mode_opts,
            format_func=lambda x: trans_mode_labels.get(x, x),
            index=trans_mode_opts.index(current_trans_mode)
        )
        if selected_mode != current_trans_mode:
            set_config("final_transcription_mode", selected_mode)
            st.rerun()

        current_store_filtered = get_config("show_filtered_in_transcript", "true") == "true"
        new_store_filtered = st.checkbox(
            trans.get("store_filtered_label", "Save filtered speech in the transcript (heard but not used: noise, TV, echo)"),
            value=current_store_filtered
        )
        if new_store_filtered != current_store_filtered:
            set_config("show_filtered_in_transcript", "true" if new_store_filtered else "false")
            st.rerun()

        if current_trans_mode == "online_realtime":
            current_vocab = get_config("online_vocabulary", "")
            new_vocab = st.text_input(
                trans.get("online_vocabulary_label", "Online transcription: extra names or terms (comma-separated):"),
                value=current_vocab,
                help=trans.get("online_vocabulary_help", "ℹ️ Online mode streams only the caller's speech to Google (gemini-3.5-transcribe-live) in parallel with the call.")
            )
            if new_vocab != current_vocab:
                set_config("online_vocabulary", new_vocab)

        if not whisper_installed:
            st.info(trans.get(
                "whisper_not_installed_info",
                "whisper-cli is not installed. Run './install_system_deps.sh --with-whisper' if you want local Whisper.cpp support."
            ))
        else:
            st.write("---")
            st.subheader(trans.get("whisper_model_label", "Whisper Local Model (GGML)"))
            w_model_opts = ["tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en", "large-v2", "large-v3", "large-v3-turbo"]
            w_quant_opts = {"": "default (fp16)", "-q4_0": "q4_0", "-q5_0": "q5_0", "-q8_0": "q8_0"}

            col_wm, col_wq = st.columns(2)
            with col_wm:
                current_w_model = get_config("whisper_model", "medium")
                new_w_model = st.selectbox(
                    trans.get("ui_whisper_base", "Model Base:"),
                    w_model_opts,
                    index=w_model_opts.index(current_w_model) if current_w_model in w_model_opts else 6
                )
                if new_w_model != current_w_model:
                    set_config("whisper_model", new_w_model)
                    st.rerun()

            with col_wq:
                current_w_quant = get_config("whisper_quant", "")
                quant_keys = list(w_quant_opts.keys())
                new_w_quant = st.selectbox(
                    trans.get("ui_whisper_quant", "Quantization:"),
                    quant_keys,
                    format_func=lambda x: w_quant_opts[x],
                    index=quant_keys.index(current_w_quant) if current_w_quant in quant_keys else 0
                )
                if new_w_quant != current_w_quant:
                    set_config("whisper_quant", new_w_quant)
                    st.rerun()

            full_selected_model = f"{new_w_model}{new_w_quant}"
            model_file_path = os.path.join(MODELS_DIR, f"ggml-{full_selected_model}.bin")
            if os.path.exists(model_file_path):
                st.success(f"✅ `models/ggml-{full_selected_model}.bin` {trans.get('ui_model_installed', 'is installed.')}")
            else:
                st.warning(f"⚠️ `models/ggml-{full_selected_model}.bin` {trans.get('ui_model_missing', 'is not downloaded yet.')}")

            wt1, wt2 = st.columns([1.4, 1.6])
            with wt1:
                selected_terminal = st.selectbox(
                    trans.get("ui_terminal_select", "Installer Terminal:"),
                    SUPPORTED_TERMINALS,
                    index=0
                )
            with wt2:
                st.write("")
                if st.button(
                    trans.get("ui_btn_install_whisper_model", "⬇️ Download / Quantize Model"),
                    key="btn_dl_whisper_model",
                    use_container_width=True
                ):
                    with st.spinner(trans.get("ui_installing_model_wait", "Installing {model} model. Please wait...").format(model=full_selected_model)):
                        ok_status, status_msg = install_whisper_model(full_selected_model, selected_terminal)
                    if ok_status:
                        st.toast(status_msg)
                        st.rerun()
                    else:
                        st.error(status_msg)

    # --- PC SPEAKER MONITORING ---
    @register_section("monitor")
    def _render_section_monitor():
        st.subheader(trans.get("monitor_mode_title", "🔊 PC Speaker Monitoring"))
        monitor_mode_opts = ["none", "both", "caller", "assistant"]
        monitor_mode_labels = trans.get("monitor_mode_opts_labels", {
            "none": "None (Total silence on PC)",
            "both": "Both (Caller & Secretary)",
            "caller": "Caller Only",
            "assistant": "Secretary Only"
        })
        current_monitor_mode = get_config("monitor_mode", "none")
        selected_monitor_mode = st.selectbox(
            trans.get("monitor_mode_label", "Select what you want to hear locally:"),
            monitor_mode_opts,
            format_func=lambda x: monitor_mode_labels.get(x, x),
            index=monitor_mode_opts.index(current_monitor_mode) if current_monitor_mode in monitor_mode_opts else 0
        )
        if selected_monitor_mode != current_monitor_mode:
            set_config("monitor_mode", selected_monitor_mode)
            st.rerun()

        db_slider(
            trans.get("monitor_volume_label", "Monitoring volume (%):"),
            "monitor_volume", "slider_monitor_volume", "100", int,
            min_value=0, max_value=100, step=5,
            help=trans.get("monitor_volume_help", "Only changes what you hear through the monitoring speakers; the call itself is not affected.")
        )

        st.caption(trans.get("allow_pc_mic_desc", "PC microphone is isolated to prevent leakage and echo."))

    # --- GEMINI LIVE AUDIO & VAD TUNING PANEL ---
    @register_section("audio")
    def _render_section_audio():
        with st.expander(trans.get("audio_mode_title", "🎚️ Audio, Echo & Gemini Live VAD Tuning"), expanded=False):

            current_echo = get_config("software_echo_suppression", "false") == "true"
            new_echo_chk = st.checkbox(
                trans.get("software_echo_label", "Enable Software Echo Suppression (Half-Duplex)"),
                value=current_echo
            )
            if new_echo_chk != current_echo:
                set_config("software_echo_suppression", "true" if new_echo_chk else "false")
                st.rerun()

            current_prot_greet = get_config("protect_initial_greeting", "true") == "true"
            new_prot_greet = st.checkbox(
                trans.get("protect_greeting_label", "Protect Initial Greeting from Early Line Interruptions"),
                value=current_prot_greet
            )
            if new_prot_greet != current_prot_greet:
                set_config("protect_initial_greeting", "true" if new_prot_greet else "false")
                st.rerun()
            st.caption(trans.get("protect_greeting_help", "Only for the Exact greeting style. The Adaptive style does not use it: it only ignores the first second and a half of line noise after answering."))

            db_checkbox(trans.get("live_long_calls_label", "Long calls: keep the AI session alive beyond Google's connection limits (recommended)"), "live_long_calls", "chk_live_long_calls", True)
            st.caption(trans.get(
                "live_long_calls_help",
                "Google cuts the AI connection after about 10 minutes (and the audio session after 15). With this on, the call goes on over a new connection "
                "and the old conversation is summarized, so a long call is not cut. With this off, the call is cut when Google closes the connection. "
                "Whatever you choose, no call lasts more than {minutes} minutes."
            ).replace("{minutes}", str(int(CALL_MAX_TOTAL_SECONDS // 60))))

            db_checkbox(trans.get("noise_warning_label", "Warn the caller when the line has noise or echo"), "noise_warning_enabled", "chk_noise_warning", False)
            st.caption(trans.get("noise_warning_help", ""))
            if get_config("noise_warning_enabled", "false") == "true":
                nw1, nw2 = st.columns(2)
                with nw1:
                    db_slider(trans.get("noise_warning_events_label", "Interruptions without speech needed:"), "noise_warning_events", "slider_noise_warning_events",
                              DEFAULTS["settings"]["noise_warning_events"], int, min_value=2, max_value=10, step=1)
                    db_slider(trans.get("noise_warning_confirm_label", "Seconds to wait for speech after an interruption:"), "noise_warning_confirm_seconds", "slider_noise_warning_confirm",
                              DEFAULTS["settings"]["noise_warning_confirm_seconds"], int, min_value=3, max_value=30, step=1)
                with nw2:
                    db_slider(trans.get("noise_warning_window_label", "Time window (seconds):"), "noise_warning_window_seconds", "slider_noise_warning_window",
                              DEFAULTS["settings"]["noise_warning_window_seconds"], int, min_value=20, max_value=300, step=10)
                    db_slider(trans.get("noise_warning_min_words_label", "Words that count as caller speech:"), "noise_warning_min_words", "slider_noise_warning_min_words",
                              DEFAULTS["settings"]["noise_warning_min_words"], int, min_value=1, max_value=8, step=1)

            av1, av2 = st.columns(2)
            with av1:
                db_slider(
                    trans.get("caller_gain_label", "Caller Mic Gain (x):"),
                    "caller_gain", "slider_caller_gain", str(DEFAULT_CALLER_GAIN), float,
                    min_value=0.5, max_value=5.0, step=0.5
                )

                vad_sens_opts = ["HIGH", "LOW"]
                curr_vad_start = get_config("vad_start_sensitivity", DEFAULT_VAD_START_SENSITIVITY)
                if curr_vad_start not in vad_sens_opts:
                    curr_vad_start = DEFAULT_VAD_START_SENSITIVITY
                new_vad_start = st.selectbox(
                    trans.get("vad_start_sens_label", "VAD Start Sensitivity:"),
                    vad_sens_opts,
                    index=vad_sens_opts.index(curr_vad_start)
                )
                if new_vad_start != curr_vad_start:
                    set_config("vad_start_sensitivity", new_vad_start)

                db_slider(
                    trans.get("vad_prefix_padding_label", "VAD Prefix Padding (ms):"),
                    "vad_prefix_padding_ms", "slider_vad_prefix_padding", str(DEFAULT_VAD_PREFIX_PADDING_MS), int,
                    min_value=50, max_value=1000, step=50
                )

            with av2:
                db_slider(
                    trans.get("noise_gate_label", "Base Noise Gate (RMS):"),
                    "noise_gate_base", "slider_noise_gate", str(DEFAULT_NOISE_GATE_BASE), int,
                    min_value=0, max_value=100, step=5
                )

                curr_vad_end = get_config("vad_end_sensitivity", "HIGH")
                if curr_vad_end not in vad_sens_opts:
                    curr_vad_end = "HIGH"
                new_vad_end = st.selectbox(
                    trans.get("vad_end_sens_label", "VAD End Sensitivity:"),
                    vad_sens_opts,
                    index=vad_sens_opts.index(curr_vad_end)
                )
                if new_vad_end != curr_vad_end:
                    set_config("vad_end_sensitivity", new_vad_end)

                db_slider(
                    trans.get("vad_silence_duration_label", "VAD Silence Duration (ms):"),
                    "vad_silence_duration_ms", "slider_vad_silence_duration", str(DEFAULT_VAD_SILENCE_DURATION_MS), int,
                    after_save=_follow_server_silence,
                    min_value=200, max_value=2000, step=50
                )

            st.markdown("**" + trans.get("hybrid_vad_title", "Hybrid VAD (end of the caller's speech)") + "**")
            hybrid_vad_on = db_checkbox(trans.get("hybrid_vad_label", "Tell Gemini Live when the caller stops speaking"), "hybrid_vad_enabled", "chk_hybrid_vad_enabled",
                                        DEFAULTS["settings"]["hybrid_vad_enabled"] == "true")
            st.caption(trans.get("hybrid_vad_help", "The switchboard signals the end of the caller's speech itself, so the secretary answers without waiting for the server to find a silence. It helps when a TV or other steady noise keeps the turn open. If words of the caller are cut, lower the ratio or raise the silence."))
            if hybrid_vad_on:
                hv1, hv2 = st.columns(2)
                with hv1:
                    server_silence_ms = int(st.session_state.get("slider_vad_silence_duration", get_config("vad_silence_duration_ms", str(DEFAULT_VAD_SILENCE_DURATION_MS))))
                    hybrid_silence_key = "slider_hybrid_vad_silence"
                    stored_hybrid_silence_ms = int(st.session_state.get(hybrid_silence_key, get_config("hybrid_vad_silence_ms", DEFAULTS["settings"]["hybrid_vad_silence_ms"])))
                    if stored_hybrid_silence_ms < server_silence_ms:
                        st.session_state[hybrid_silence_key] = server_silence_ms   # The hybrid VAD may never cut earlier than the server VAD
                        set_config("hybrid_vad_silence_ms", server_silence_ms)
                    db_slider(trans.get("hybrid_vad_silence_label", "Silence that ends the speech (ms):"), "hybrid_vad_silence_ms", hybrid_silence_key,
                              DEFAULTS["settings"]["hybrid_vad_silence_ms"], int, min_value=server_silence_ms, max_value=max(HYBRID_VAD_SILENCE_MAX_MS, server_silence_ms + HYBRID_VAD_SILENCE_OFFSET_MS), step=50,
                              help=trans.get("hybrid_vad_silence_help", "It cannot be lower than the VAD Silence Duration above: the hybrid VAD must not cut a sentence earlier than the server would."))
                with hv2:
                    db_slider(trans.get("hybrid_vad_ratio_label", "Noise level counted as silence (fraction of the voice level):"), "hybrid_vad_level_ratio", "slider_hybrid_vad_ratio",
                              DEFAULTS["settings"]["hybrid_vad_level_ratio"], float, min_value=0.1, max_value=0.8, step=0.05)

            st.markdown("**" + trans.get("playback_start_title", "Start of the secretary's audio") + "**")
            db_checkbox(trans.get("playback_prewarm_label", "Open the Bluetooth voice link while the AI connects"), "playback_prewarm", "chk_playback_prewarm",
                        DEFAULTS["settings"]["playback_prewarm"] == "true")
            db_slider(trans.get("playback_first_lead_label", "Silence before the first audio of a call (ms):"), "playback_first_lead_silence_ms", "slider_playback_first_lead",
                      DEFAULTS["settings"]["playback_first_lead_silence_ms"], int, min_value=0, max_value=2000, step=50,
                      help=trans.get("playback_first_lead_help", "If the first words of the secretary do not reach the caller, raise it. The link that has just been opened swallows the beginning of the audio; the silence is played while the AI connects, so it hardly delays the greeting."))

    # --- OWNER & IDENTITY CONFIGURATION ---
    @register_section("owner")
    def _render_section_owner():
        st.subheader(trans.get("owner_settings_title", "👤 Owner"))
        current_boss_name = get_config(BOSS_NAME_KEY, DEFAULTS["settings"][BOSS_NAME_KEY])
        new_boss_name = st.text_input(trans.get("owner_name_label", "Boss Name:"), value=current_boss_name)
        if new_boss_name != current_boss_name:
            set_config(BOSS_NAME_KEY, new_boss_name.strip())

        current_owner_type = get_config("owner_type", "private")
        owner_type_opts = trans.get("owner_types", ["private", "professional", "business"])
        idx_owner = owner_type_opts.index(current_owner_type) if current_owner_type in owner_type_opts else 0
        new_owner_type = st.selectbox(trans.get("owner_type_label", "Owner Type:"), owner_type_opts, index=idx_owner)

        if new_owner_type != current_owner_type:
            set_config("owner_type", new_owner_type)
            if not has_config("initial_greeting"):
                set_config("initial_greeting", trans.get("default_legal_warning", ""))
            st.rerun()

        current_desc = get_config("business_description", "")
        new_desc = st.text_area(trans.get("activity_desc_label", "Activity:"), value=current_desc)
        if new_desc != current_desc:
            set_config("business_description", new_desc.strip())

        current_calls = get_config("expected_calls", "")
        new_calls = st.text_area(trans.get("expected_calls_label", "Expected calls:"), value=current_calls)
        if new_calls != current_calls:
            set_config("expected_calls", new_calls.strip())

    @register_section("identity")
    def _render_section_identity():
        st.subheader(trans.get("identity_title", "👤 Identity"))
        assistant_name_val = st.text_input(trans.get("assistant_name_label", "Name:"), value=current_assistant_name)
        if assistant_name_val != current_assistant_name:
            set_config("assistant_name", assistant_name_val.strip())
            st.rerun()

        current_gender = get_config("assistant_gender", "female")
        gender_opts = trans.get("gender_types", ["female", "male"])
        idx_gender = gender_opts.index(current_gender) if current_gender in gender_opts else 0
        new_gender = st.selectbox(trans.get("assistant_gender_label", "Gender:"), gender_opts, index=idx_gender)
        if new_gender != current_gender:
            old_gender_key = gender_key_from_label(current_gender, gender_opts)
            new_gender_key = gender_key_from_label(new_gender, gender_opts)
            set_config("assistant_gender", new_gender)
            # Each gender keeps its own name: the name of the gender being left is saved, and the new gender gets the name saved for it
            # or, when there is none, the default name of the language
            set_config(f"{ASSISTANT_NAME_BY_GENDER_PREFIX}{old_gender_key}", current_assistant_name)
            new_gender_name = (
                get_config(f"{ASSISTANT_NAME_BY_GENDER_PREFIX}{new_gender_key}", "").strip()
                or str(trans.get("default_assistant_names", {}).get(new_gender_key, "")).strip()
                or str(trans.get("defaults", {}).get("assistant_name", "")).strip()
                or current_assistant_name
            )
            set_config("assistant_name", new_gender_name)
            st.rerun()
        st.caption(trans.get("assistant_gender_warning", "⚠️ When you change the gender, the name and the voice change to the ones saved for that gender (or to the default ones if you did not set any). Also review the initial greeting: if it mentions the secretary or uses words of the previous gender, it may need editing."))

        voice_catalog_options = [option for option in VOICES_CATALOG.get("options", []) if isinstance(option, dict) and option.get("id")]
        if voice_catalog_options:
            gender_voice_key = gender_key_from_label(new_gender, gender_opts)
            voice_details_by_id = {
                str(option["id"]): (str(option.get("tone", "")), str(option.get("pitch", "")))
                for option in voice_catalog_options if str(option.get("gender", "")) in ("", gender_voice_key)   # Only the voices of the selected gender
            }
            voice_tone_names = trans.get("voice_tones", {})
            voice_pitch_names = trans.get("voice_pitches", {})
            gender_voice_name = load_language_data(current_lang, "assistant.json").get("voice_names", {}).get(gender_voice_key) or VOICES_CATALOG.get("fallback", {}).get(gender_voice_key, "")
            voice_select_opts = [VOICE_FROM_GENDER] + list(voice_details_by_id)

            def format_voice_option(voice_id: str) -> str:
                if voice_id == VOICE_FROM_GENDER:
                    return trans.get("assistant_voice_default_option", "Voice of the gender ({voice})").replace("{voice}", gender_voice_name)
                tone, pitch = voice_details_by_id[voice_id]
                details = [voice_tone_names.get(tone, tone), voice_pitch_names.get(pitch, pitch)]
                details_text = trans.get("assistant_voice_details_separator", ", ").join(detail for detail in details if detail)
                if not details_text:
                    return voice_id
                return trans.get("assistant_voice_option_format", "{voice} ({details})").replace("{voice}", voice_id).replace("{details}", details_text)

            voice_setting_key = f"{ASSISTANT_VOICE_BY_GENDER_PREFIX}{gender_voice_key}"   # Each gender keeps its own voice in each language
            current_voice = get_config(voice_setting_key, VOICE_FROM_GENDER)
            if current_voice not in voice_select_opts:
                current_voice = VOICE_FROM_GENDER
            new_voice = st.selectbox(
                trans.get("assistant_voice_label", "Voice:"), voice_select_opts,
                index=voice_select_opts.index(current_voice), format_func=format_voice_option,
                help=trans.get("assistant_voice_help", "Pick one of the Gemini Live voices of the selected gender. Each gender keeps its own voice in each language, and Voice of the gender uses the female or male voice defined for each language. The change applies from the next call.")
            )
            if new_voice != current_voice:
                set_config(voice_setting_key, new_voice)
            if st.button(trans.get("assistant_voice_test_button", "🔊 Test voice"), key="assistant_voice_test_btn",
                         help=trans.get("assistant_voice_test_help", "The selected voice says the initial greeting written below. It makes one short request to the Live model and uses a little quota.")):
                test_phrase = get_config("initial_greeting", "").strip() or str(trans.get("default_legal_warning", "")).strip()
                if not test_phrase:
                    st.warning(trans.get("assistant_voice_test_no_greeting", "There is no initial greeting to test: write it first."))
                else:
                    test_language_data = load_language_data(current_lang, "assistant.json")
                    test_language_code = "" if get_config(BILINGUAL_MODE_SETTING, "false") == "true" else str(test_language_data.get("speech_language_code", "")).strip()
                    with st.spinner(trans.get("assistant_voice_test_spinner", "Preparing the test voice...")):
                        test_audio, test_error = synthesize_voice_preview(
                            test_phrase, new_voice or gender_voice_name, test_language_code,
                            str(test_language_data.get("inline_prompts", {}).get("greeting_exact", "")))
                    if test_audio:
                        st.audio(test_audio, format="audio/wav", autoplay=True)
                    elif test_error == VOICE_TEST_NO_KEY:
                        st.error(trans.get("assistant_voice_test_no_key", "The voice cannot be tested: the Gemini API key is missing in the environment of the panel."))
                    elif test_error == VOICE_TEST_NO_AUDIO:
                        st.warning(trans.get("assistant_voice_test_no_audio", "The model returned no audio. Try again."))
                    else:
                        st.error(trans.get("assistant_voice_test_error", "The voice could not be tested: {error}").replace("{error}", test_error))
            st.caption(trans.get("assistant_voice_note", "Only the voices of the selected gender are shown. In brackets: the tone Google describes and the kind of voice (a guide, from a third-party table). They sometimes do not match what you hear: try them with a real call. The result (accent, interruptions) may vary from one voice to another."))

        db_checkbox(trans.get("ui_bilingual_label", "Multilanguage: answer in the language of the caller"), BILINGUAL_MODE_SETTING, "chk_bilingual_mode", False)
        st.caption(trans.get("ui_bilingual_help", "She greets in the system language and goes on in the language of the caller. With allowed languages she only switches to those; left blank, she speaks any. Off, she only speaks the system language."))
        if get_config(BILINGUAL_MODE_SETTING, "false") == "true":
            current_bilingual_languages = get_config(BILINGUAL_LANGUAGES_SETTING, "")
            new_bilingual_languages = st.text_input(
                trans.get("ui_bilingual_languages_label", "Allowed languages (blank: any):"), value=current_bilingual_languages,
                placeholder=trans.get("ui_bilingual_languages_placeholder", "en-US, fr-FR"),
                help=trans.get("ui_bilingual_languages_help", "Codes separated by commas, for example en-US, fr-FR. Besides the system language she will only speak those. Blank: any language."))
            if new_bilingual_languages.strip() != current_bilingual_languages:
                set_config(BILINGUAL_LANGUAGES_SETTING, new_bilingual_languages.strip())

        db_checkbox(trans.get("ui_translate_label", "Translate calls in other languages into the main language"), "translate_foreign_calls", "chk_translate_foreign_calls", True)
        st.caption(trans.get("ui_translate_help", ""))

        greeting_mode_opts = ["exact", "adaptive"]
        greeting_mode_labels = trans.get("greeting_mode_labels", {"exact": "Exact (word for word)", "adaptive": "Adaptive (natural, adapts to the caller)"})
        current_greeting_mode = get_config("greeting_mode", "exact")
        if current_greeting_mode not in greeting_mode_opts:
            current_greeting_mode = "exact"
        new_greeting_mode = st.selectbox(
            trans.get("ui_greeting_mode", "Greeting style:"), greeting_mode_opts,
            index=greeting_mode_opts.index(current_greeting_mode),
            format_func=lambda opt: greeting_mode_labels.get(opt, opt), key="greeting_mode_select"
        )
        if new_greeting_mode != current_greeting_mode:
            set_config("greeting_mode", new_greeting_mode)
            st.rerun()
        st.caption(trans.get("ui_greeting_mode_help", "Adaptive: the assistant says the greeting in its own natural words, listens to the caller from the first second and answers what they say first. Exact: it says the text word for word and the line is protected while it speaks. Use Exact for legal notices."))

        current_greeting = get_config("initial_greeting", "")
        new_greeting = st.text_area(trans.get("ui_initial_greeting", "Exact Initial Greeting:"), value=current_greeting)
        if new_greeting != current_greeting:
            set_config("initial_greeting", new_greeting.strip())

        current_extra = get_config("extra_prompt", "")
        new_extra = st.text_area(trans.get("ui_extra_prompt", "Personality & Extra Instructions:"), value=current_extra)
        if new_extra != current_extra:
            set_config("extra_prompt", new_extra.strip())

    render_column_sections(COLUMN_THIRD)

