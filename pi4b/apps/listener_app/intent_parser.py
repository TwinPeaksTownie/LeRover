#!/usr/bin/env python3
"""apps/listener_app/intent_parser.py - Regex and Pattern-Matched Intent Extractor.
Extracts typed intent dictionaries and entities from transcribed command strings.
Strict Fail-Fast schema compliance: Zero .get(k, default) fallbacks.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
from typing import Dict, Any, Optional

logger = logging.getLogger("so101.listener_app.intent_parser")

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
if not CONFIG_PATH.exists():
    raise FileNotFoundError(f"Missing required ListenerApp config: {CONFIG_PATH}")
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    _CONFIG = json.load(f)

APP_ALIAS_MAP = {
    "teleop": "joycon_app",
    "teleoperation": "joycon_app",
    "joystick": "joycon_app",
    "joycon": "joycon_app",
    "rover": "joycon_app",
    "controller": "joycon_app",
    "drive": "joycon_app",
    "driving": "joycon_app",
    "preset": "preset_app",
    "pose": "preset_app",
    "clack": "preset_app",
    "piranha": "preset_app",
    "ornith": "listener_app",
    "voice": "listener_app",
    "listener": "listener_app",
}

POSTURE_COMMANDS: Dict[str, str] = _CONFIG["posture_aliases"]

POSTURE_PATTERNS = [
    (re.compile(r"\bstand\s+up\b"), "stand"),
    (re.compile(r"\bget\s+up\b"), "stand"),
    (re.compile(r"\bsit\s+down\b"), "sit"),
    (re.compile(r"\bplay\s+dead\b"), "play_dead"),
    (re.compile(r"\bbang\s+(?:(?:youre|your|you\s+are|you)\s+)?dead\b"), "play_dead"),
    (re.compile(r"\btippy\s+toes?\b"), "tiptoes"),
    (re.compile(r"\btiptoes\b"), "tiptoes"),
    (re.compile(r"\btiptoe\b"), "tiptoes"),
    (re.compile(r"\bstand\b"), "stand"),
    (re.compile(r"\bsit\b"), "sit"),
]


def strip_hallucinated_the(text: str) -> str:
    """Smart filtering: strips the isolated word 'the' if it occurs at the start, end,
    both, or if the transcription consists entirely of 'the'. Words with 'the' inside
    the sentence or as subwords (e.g. 'theme', 'breathe', 'to the beat') are preserved.
    """
    if not text:
        return ""
    s = text.strip()
    s = re.sub(r"^(?:the\b[^\w\s]*\s*)+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"(?:\s*[^\w\s]*\bthe[^\w\s]*)+$", "", s, flags=re.IGNORECASE)
    return s.strip()


def sanitize_input(text: str) -> str:
    """Lowercases, cleans trailing punctuation, and strips hallucinated 'the' from transcribed audio."""
    cleaned = text.lower().strip()
    cleaned = re.sub(r"[^\w\s]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return strip_hallucinated_the(cleaned)


def parse_intent(text: str) -> Dict[str, Any]:
    """Parses transcribed voice command into a structured intent payload.
    
    Returns one of:
      {"intent": "SWITCH_APP", "app": str, "raw": str}
      {"intent": "POSTURE", "action": str, "raw": str}
      {"intent": "EXIT", "raw": str}
      {"intent": "UNKNOWN", "raw": str}
    """
    raw_clean = sanitize_input(text)
    if not raw_clean:
        return {"intent": "UNKNOWN", "raw": ""}

    # 1. Exit / Cancel
    if raw_clean in ("exit", "quit", "cancel", "stop listening", "stop", "abort"):
        return {"intent": "EXIT", "raw": raw_clean}

    # 2. App Switch Intents (e.g. "start joycon", "open rover", "switch to preset")
    app_match = re.match(r"^(?:start|launch|open|switch to|run)\s+(.+)$", raw_clean)
    if app_match:
        target = app_match.group(1).strip()
        if target in APP_ALIAS_MAP:
            return {"intent": "SWITCH_APP", "app": APP_ALIAS_MAP[target], "raw": raw_clean}
        for alias, canonical in APP_ALIAS_MAP.items():
            if alias in target:
                return {"intent": "SWITCH_APP", "app": canonical, "raw": raw_clean}

    # 3. Exact and Phrase-Contained Physical Posture Commands
    if raw_clean in POSTURE_COMMANDS:
        return {"intent": "POSTURE", "action": POSTURE_COMMANDS[raw_clean], "raw": raw_clean}

    for pattern, action in POSTURE_PATTERNS:
        if pattern.search(raw_clean):
            return {"intent": "POSTURE", "action": action, "raw": raw_clean}

    return {"intent": "UNKNOWN", "raw": raw_clean}
