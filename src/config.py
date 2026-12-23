"""Configuration storage and schema helpers for groq-voice-multilang.

Secrets are never hardcoded or committed. Runtime configuration lives in:
- Windows: %APPDATA%/groq-voice-multilang/config.json
- Other OS: ~/.config/groq-voice-multilang/config.json
"""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_DIR_NAME = "groq-voice-multilang"

AVAILABLE_WHISPER_MODELS: list[str] = [
    "whisper-large-v3-turbo",
    "whisper-large-v3",
]

AVAILABLE_TRANSLATION_MODELS: list[str] = [
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
]

AVAILABLE_GEMINI_MODELS: list[str] = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
]

DEFAULT_LANGUAGES: list[dict[str, Any]] = [
    {"code": "en", "name": "英语", "native_name": "English", "enabled": True},
    {"code": "ja", "name": "日语", "native_name": "日本語", "enabled": True},
    {"code": "ko", "name": "韩语", "native_name": "한국어", "enabled": True},
    {"code": "fr", "name": "法语", "native_name": "Français", "enabled": True},
    {"code": "de", "name": "德语", "native_name": "Deutsch", "enabled": True},
    {"code": "es", "name": "西班牙语", "native_name": "Español", "enabled": True},
    {"code": "pt", "name": "葡萄牙语", "native_name": "Português", "enabled": True},
    {"code": "ru", "name": "俄语", "native_name": "Русский", "enabled": True},
    {"code": "ar", "name": "阿拉伯语", "native_name": "العربية", "enabled": True},
    {"code": "it", "name": "意大利语", "native_name": "Italiano", "enabled": True},
    {"code": "th", "name": "泰语", "native_name": "ไทย", "enabled": True},
    {"code": "vi", "name": "越南语", "native_name": "Tiếng Việt", "enabled": True},
]

DEFAULT_CONFIG: dict[str, Any] = {
    "translation_provider": "google_free",  # "google_free" | "microsoft_free" | "gemini" | "groq"
    "gemini_api_key": "",
    "gemini_model": "gemini-2.5-flash",
    "groq_api_key": "",
    "asr_provider": "auto",  # "auto" | "local" | "groq"
    "local_model_dir": "",  # Empty means <exe_dir>/models
    "local_model_name": "",  # Empty means auto-pick best supported model
    "whisper_model": "whisper-large-v3-turbo",
    "whisper_language": "zh",
    "translation_model": "openai/gpt-oss-20b",
    "hotkey": "Alt+Space",
    "hotkey_mode": "toggle",  # "toggle" | "hold"
    "hotkey_auto_record": False,  # Default OFF: hotkey opens panel without turning on mic
    "hotkey_auto_capture": True,  # Default ON: hotkey grabs Chinese text from active input box & translates
    "popup_near_cursor": True,  # Default ON: popover opens near cursor like a Tampermonkey bubble
    "include_original": True,
    "auto_enter": False,
    "restore_clipboard": True,
    "restore_clipboard_delay_ms": 600,
    "audio_device": None,
    "audio_sample_rate": 16000,
    "max_record_seconds": 120,
    "request_timeout": 30,
    "languages": DEFAULT_LANGUAGES,
}


def _get_fallback_appdata_dir() -> Path:
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg) if xdg else Path.home() / ".config"
    return base / APP_DIR_NAME


def _is_dir_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".write_probe.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_config_dir() -> Path:
    """Return portable config directory (next to EXE when frozen), with %APPDATA% fallback."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if _is_dir_writable(exe_dir):
            return exe_dir
    else:
        repo_dir = Path(__file__).resolve().parent.parent
        if _is_dir_writable(repo_dir):
            return repo_dir

    fallback = _get_fallback_appdata_dir()
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


def get_legacy_config_path() -> Path:
    return _get_fallback_appdata_dir() / "config.json"


def get_log_path() -> Path:
    return get_config_dir() / "app.log"


@dataclass
class LanguageItem:
    code: str
    name: str
    native_name: str = ""
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.strip().lower(),
            "name": self.name.strip() or self.code.strip(),
            "native_name": self.native_name.strip() or self.name.strip() or self.code.strip(),
            "enabled": bool(self.enabled),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "LanguageItem | None":
        code = str(raw.get("code", "")).strip().lower()
        if not code:
            return None
        name = str(raw.get("name", code)).strip() or code
        native_name = str(raw.get("native_name", name)).strip() or name
        enabled = bool(raw.get("enabled", True))
        return cls(code=code, name=name, native_name=native_name, enabled=enabled)


@dataclass
class AppConfig:
    translation_provider: str = "google_free"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: str = ""
    asr_provider: str = "auto"
    local_model_dir: str = ""
    local_model_name: str = ""
    whisper_model: str = "whisper-large-v3-turbo"
    whisper_language: str = "zh"
    translation_model: str = "openai/gpt-oss-20b"
    hotkey: str = "Alt+Space"
    hotkey_mode: str = "toggle"
    hotkey_auto_record: bool = False
    hotkey_auto_capture: bool = True
    popup_near_cursor: bool = True
    include_original: bool = True
    auto_enter: bool = False
    restore_clipboard: bool = True
    restore_clipboard_delay_ms: int = 600
    audio_device: str | None = None
    audio_sample_rate: int = 16000
    max_record_seconds: int = 120
    request_timeout: int = 30
    languages: list[LanguageItem] = field(
        default_factory=lambda: [LanguageItem(**item) for item in DEFAULT_LANGUAGES]
    )

    def effective_api_key(self) -> str:
        """Return configured Groq key, falling back to GROQ_API_KEY env var."""
        key = self.groq_api_key.strip()
        if key:
            return key
        return os.environ.get("GROQ_API_KEY", "").strip()

    def effective_gemini_api_key(self) -> str:
        """Return configured Gemini key, falling back to GEMINI_API_KEY env var."""
        key = self.gemini_api_key.strip()
        if key:
            return key
        return os.environ.get("GEMINI_API_KEY", "").strip()

    def has_api_key(self) -> bool:
        return bool(self.effective_api_key())

    def has_groq_key(self) -> bool:
        return bool(self.effective_api_key())

    def has_gemini_key(self) -> bool:
        return bool(self.effective_gemini_api_key())

    def active_provider_needs_key(self) -> bool:
        p = (self.translation_provider or "google_free").strip().lower()
        if p == "gemini":
            return not self.has_gemini_key()
        if p == "groq":
            return not self.has_groq_key()
        return False

    def enabled_languages(self) -> list[LanguageItem]:
        return [lang for lang in self.languages if lang.enabled and lang.code]

    def effective_models_dir(self) -> Path:
        raw = (self.local_model_dir or "").strip()
        if raw:
            return Path(raw).expanduser()
        return get_config_dir() / "models"

    def to_dict(self) -> dict[str, Any]:
        provider = (self.translation_provider or "google_free").strip().lower()
        if provider not in ("google_free", "microsoft_free", "gemini", "groq"):
            provider = "google_free"
        asr_provider = (self.asr_provider or "auto").strip().lower()
        if asr_provider not in ("auto", "local", "groq"):
            asr_provider = "auto"
        return {
            "translation_provider": provider,
            "gemini_api_key": self.gemini_api_key.strip(),
            "gemini_model": self.gemini_model.strip() or "gemini-2.5-flash",
            "groq_api_key": self.groq_api_key.strip(),
            "asr_provider": asr_provider,
            "local_model_dir": self.local_model_dir.strip(),
            "local_model_name": self.local_model_name.strip(),
            "whisper_model": self.whisper_model.strip() or "whisper-large-v3-turbo",
            "whisper_language": self.whisper_language.strip() or "zh",
            "translation_model": self.translation_model.strip() or "openai/gpt-oss-20b",
            "hotkey": self.hotkey.strip() or "Alt+Space",
            "hotkey_mode": self.hotkey_mode if self.hotkey_mode in ("toggle", "hold") else "toggle",
            "hotkey_auto_record": bool(self.hotkey_auto_record),
            "hotkey_auto_capture": bool(self.hotkey_auto_capture),
            "popup_near_cursor": bool(self.popup_near_cursor),
            "include_original": bool(self.include_original),
            "auto_enter": bool(self.auto_enter),
            "restore_clipboard": bool(self.restore_clipboard),
            "restore_clipboard_delay_ms": max(0, min(5000, int(self.restore_clipboard_delay_ms))),
            "audio_device": self.audio_device or None,
            "audio_sample_rate": int(self.audio_sample_rate) if int(self.audio_sample_rate) in (8000, 16000, 22050, 44100, 48000) else 16000,
            "max_record_seconds": max(5, min(600, int(self.max_record_seconds))),
            "request_timeout": max(5, min(120, int(self.request_timeout))),
            "languages": [lang.to_dict() for lang in self.languages if lang.code],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "AppConfig":
        data = copy.deepcopy(DEFAULT_CONFIG)
        if isinstance(raw, dict):
            data.update({k: v for k, v in raw.items() if k != "languages"})
            if isinstance(raw.get("languages"), list) and len(raw["languages"]) > 0:
                data["languages"] = raw["languages"]

        languages: list[LanguageItem] = []
        seen_codes: set[str] = set()
        for entry in data.get("languages", []):
            if not isinstance(entry, dict):
                continue
            item = LanguageItem.from_dict(entry)
            if item and item.code not in seen_codes:
                seen_codes.add(item.code)
                languages.append(item)

        if not languages:
            languages = [LanguageItem(**item) for item in DEFAULT_LANGUAGES]

        try:
            delay_ms = max(0, min(5000, int(data.get("restore_clipboard_delay_ms", 600))))
        except (TypeError, ValueError):
            delay_ms = 600

        try:
            sample_rate = int(data.get("audio_sample_rate", 16000))
        except (TypeError, ValueError):
            sample_rate = 16000

        try:
            max_seconds = max(5, min(600, int(data.get("max_record_seconds", 120))))
        except (TypeError, ValueError):
            max_seconds = 120

        try:
            timeout = max(5, min(120, int(data.get("request_timeout", 30))))
        except (TypeError, ValueError):
            timeout = 30

        mode = str(data.get("hotkey_mode", "toggle")).strip().lower()
        if mode not in ("toggle", "hold"):
            mode = "toggle"

        provider = str(data.get("translation_provider", "google_free")).strip().lower()
        if provider not in ("google_free", "microsoft_free", "gemini", "groq"):
            provider = "google_free"

        asr_provider = str(data.get("asr_provider", "auto")).strip().lower()
        if asr_provider not in ("auto", "local", "groq"):
            asr_provider = "auto"

        device = data.get("audio_device")
        device_str = str(device).strip() if device not in (None, "") else None

        return cls(
            translation_provider=provider,
            gemini_api_key=str(data.get("gemini_api_key", "")).strip(),
            gemini_model=str(data.get("gemini_model", "gemini-2.5-flash")).strip() or "gemini-2.5-flash",
            groq_api_key=str(data.get("groq_api_key", "")).strip(),
            asr_provider=asr_provider,
            local_model_dir=str(data.get("local_model_dir", "")).strip(),
            local_model_name=str(data.get("local_model_name", "")).strip(),
            whisper_model=str(data.get("whisper_model", "whisper-large-v3-turbo")).strip() or "whisper-large-v3-turbo",
            whisper_language=str(data.get("whisper_language", "zh")).strip() or "zh",
            translation_model=str(data.get("translation_model", "openai/gpt-oss-20b")).strip() or "openai/gpt-oss-20b",
            hotkey=str(data.get("hotkey", "Alt+Space")).strip() or "Alt+Space",
            hotkey_mode=mode,
            hotkey_auto_record=bool(data.get("hotkey_auto_record", False)),
            hotkey_auto_capture=bool(data.get("hotkey_auto_capture", True)),
            popup_near_cursor=bool(data.get("popup_near_cursor", True)),
            include_original=bool(data.get("include_original", True)),
            auto_enter=bool(data.get("auto_enter", False)),
            restore_clipboard=bool(data.get("restore_clipboard", True)),
            restore_clipboard_delay_ms=delay_ms,
            audio_device=device_str,
            audio_sample_rate=sample_rate if sample_rate in (8000, 16000, 22050, 44100, 48000) else 16000,
            max_record_seconds=max_seconds,
            request_timeout=timeout,
            languages=languages,
        )


class ConfigManager:
    """Thread-safe loader and atomic saver for AppConfig."""

    def __init__(self, path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._using_custom_path = path is not None
        self.path = path or get_config_path()
        self.config = self.load()

    def load(self) -> AppConfig:
        with self._lock:
            target = self.path
            if not target.exists():
                # One-time migration fallback from legacy %APPDATA% path when using default portable path.
                if not self._using_custom_path:
                    legacy = get_legacy_config_path()
                    if legacy != target and legacy.exists():
                        target = legacy
                if not target.exists():
                    self.config = AppConfig.from_dict(None)
                    return self.config
            try:
                content = target.read_text(encoding="utf-8")
                raw = json.loads(content)
                self.config = AppConfig.from_dict(raw)
            except (OSError, json.JSONDecodeError):
                # Keep app usable even if user accidentally broke config.json.
                self.config = AppConfig.from_dict(None)
            return self.config

    def save(self, config: AppConfig | None = None) -> AppConfig:
        with self._lock:
            if config is not None:
                self.config = config
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(self.config.to_dict(), ensure_ascii=False, indent=2) + "\n"

            fd, tmp_name = tempfile.mkstemp(
                prefix=".config_",
                suffix=".tmp",
                dir=str(self.path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                    tmp_file.write(payload)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                os.replace(tmp_name, self.path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
            return self.config

    def reset_languages(self) -> list[LanguageItem]:
        return [LanguageItem(**item) for item in DEFAULT_LANGUAGES]
