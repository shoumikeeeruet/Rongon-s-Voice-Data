"""Paths and settings. All user data lives in %LOCALAPPDATA%, never in the install folder,
so installing a new version over an old one keeps everything."""
import json
import logging
import os
import shutil
import threading
from pathlib import Path

from . import APP_ID, VERSION

DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / APP_ID
MODELS = DATA / "models"
VOICE_DIR = MODELS / "voice"
LLM_DIR = MODELS / "llm"
WHISPER_DIR = MODELS / "whisper"
LOG_DIR = DATA / "logs"
BACKUP_DIR = DATA / "backups"
SETTINGS_FILE = DATA / "settings.json"
MEMORY_FILE = DATA / "memory.json"

for d in (DATA, VOICE_DIR, LLM_DIR, WHISPER_DIR, LOG_DIR, BACKUP_DIR):
    d.mkdir(parents=True, exist_ok=True)

SCHEMA = 1
DEFAULTS = {
    "schema": SCHEMA,
    "last_version": VERSION,
    "user_title": "Boss",
    "jarvis_style": "tumi",          # apni / tumi / tui
    "reply_language": "bn",          # bn / en
    "greet_on_start": True,
    "start_with_windows": True,
    "claude_opens": "app",           # app / browser
    "hotkey_command": "ctrl+alt+j",
    "hotkey_dictate": "ctrl+alt+d",
    "whisper_model": "small",        # tiny / base / small / medium
    "llm_variant": "int4",           # int4 / int8
    "llm_device": "AUTO",            # AUTO / NPU / GPU / CPU
    "confirm_timeout": 30,
    "voice_confirm": True,
    "monitor_enabled": True,
    "monitor_cpu": 20,
    "monitor_gpu": 20,
    "monitor_npu": 20,
    "monitor_ram_mb": 1024,
    "phone_enabled": True,
    "gemini_key": "",                # encrypted with Windows DPAPI
    "gemini_model": "gemini-flash-lite-latest",
    "gemini_chat": "",
    "gemini_extra_rules": "",
    "gemini_agent_model": "",        # empty = best Flash model found by Test
    "agent_step_limit": 15,
    "jervis_background": True,        # website-only tasks run in Jervis's own Chrome window
    "wake_enabled": True,
    "response_mode": "both",          # popup | voice | both             # listen for "Jarvis" when the phone streams its mic
    "hotkey_stop": "ctrl+alt+x",
    "phone_tokens": {},
}


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8"), logging.StreamHandler()],
    )


class Settings:
    def __init__(self):
        self._lock = threading.Lock()
        self.data = dict(DEFAULTS)
        if SETTINGS_FILE.exists():
            try:
                saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                self.data.update(saved)  # new keys keep their defaults, old choices are kept
            except Exception:
                logging.exception("settings.json unreadable, using defaults")
        if self.data.get("last_version") != VERSION:
            self._backup()
            self.data["last_version"] = VERSION
        self.data["schema"] = SCHEMA
        self.save()

    def _backup(self):
        for f in (SETTINGS_FILE, MEMORY_FILE):
            if f.exists():
                shutil.copy2(f, BACKUP_DIR / f"{f.stem}-before-{VERSION}{f.suffix}")

    def get(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def set(self, key, value):
        with self._lock:
            self.data[key] = value
        self.save()

    def save(self):
        with self._lock:
            tmp = SETTINGS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(SETTINGS_FILE)
