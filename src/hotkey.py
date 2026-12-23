"""Global hotkey listener supporting both toggle and hold (push-to-talk) modes."""

from __future__ import annotations

import threading
from typing import Callable

try:
    from pynput import keyboard
except Exception:  # pragma: no cover
    keyboard = None  # type: ignore[assignment]

MODIFIER_ALIASES = {
    "alt": "alt",
    "lalt": "alt",
    "ralt": "alt",
    "option": "alt",
    "ctrl": "ctrl",
    "control": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "shift": "shift",
    "lshift": "shift",
    "rshift": "shift",
    "win": "cmd",
    "cmd": "cmd",
    "super": "cmd",
    "meta": "cmd",
}

SPECIAL_KEY_ALIASES = {
    "space": "space",
    "spacebar": "space",
    "enter": "enter",
    "return": "enter",
    "tab": "tab",
    "esc": "esc",
    "escape": "esc",
    "backspace": "backspace",
    "capslock": "caps_lock",
    "caps_lock": "caps_lock",
    "insert": "insert",
    "delete": "delete",
    "home": "home",
    "end": "end",
    "pageup": "page_up",
    "page_up": "page_up",
    "pagedown": "page_down",
    "page_down": "page_down",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
}

for _fn in range(1, 13):
    SPECIAL_KEY_ALIASES[f"f{_fn}"] = f"f{_fn}"


def parse_hotkey(hotkey_str: str) -> tuple[frozenset[str], str]:
    """Parse a human-readable hotkey like 'Alt+Space' or 'Ctrl+Shift+V'.

    Returns (modifiers_set, trigger_key_token). Raises ValueError on invalid format.
    """
    raw = (hotkey_str or "").strip()
    if not raw:
        raise ValueError("快捷键不能为空。")

    parts = [p.strip().lower() for p in raw.split("+") if p.strip()]
    if not parts:
        raise ValueError("快捷键格式无效。")

    modifiers: set[str] = set()
    trigger_keys: list[str] = []

    for part in parts:
        if part in MODIFIER_ALIASES:
            modifiers.add(MODIFIER_ALIASES[part])
        elif part in SPECIAL_KEY_ALIASES:
            trigger_keys.append(SPECIAL_KEY_ALIASES[part])
        elif len(part) == 1 and part.isprintable():
            trigger_keys.append(part)
        else:
            raise ValueError(f"不支持的按键名称：{part}")

    if len(trigger_keys) != 1:
        raise ValueError("快捷键需要包含一个主键（例如 Space、F9 或字母键）。")

    return frozenset(modifiers), trigger_keys[0]


def format_hotkey_display(hotkey_str: str) -> str:
    """Format hotkey cleanly for UI display, e.g. 'Alt+Space'."""
    modifiers, trigger = parse_hotkey(hotkey_str)
    order = ["ctrl", "alt", "shift", "cmd"]
    labels = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "cmd": "Win"}
    parts = [labels[m] for m in order if m in modifiers]
    if trigger.startswith("f") and trigger[1:].isdigit():
        parts.append(trigger.upper())
    elif len(trigger) == 1:
        parts.append(trigger.upper())
    else:
        parts.append(trigger.replace("_", " ").title().replace(" ", ""))
    return "+".join(parts)


def _normalize_pynput_key(key) -> str | None:  # type: ignore[no-untyped-def]
    if keyboard is None:
        return None
    if key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
        return "alt"
    if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
        return "ctrl"
    if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
        return "shift"
    if key in (keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r):
        return "cmd"

    if isinstance(key, keyboard.Key):
        return key.name.lower() if key.name else None

    if isinstance(key, keyboard.KeyCode):
        if key.char:
            return key.char.lower()
        # Handle Windows Ctrl+letter / Alt+Space virtual key codes cleanly.
        vk = getattr(key, "vk", None)
        if vk == 32:
            return "space"
        if vk is not None and 65 <= vk <= 90:
            return chr(vk).lower()
        if vk is not None and 48 <= vk <= 57:
            return chr(vk)
    return None


class GlobalHotkeyManager:
    """Runs a background pynput Listener emitting on_press and on_release callbacks."""

    def __init__(
        self,
        on_activate: Callable[[], None],
        on_release: Callable[[], None] | None = None,
    ) -> None:
        self._on_activate = on_activate
        self._on_release = on_release
        self._lock = threading.Lock()
        self._listener = None
        self._pressed_keys: set[str] = set()
        self._active = False
        self._modifiers: frozenset[str] = frozenset({"alt"})
        self._trigger: str = "space"
        self._hotkey_str: str = "Alt+Space"

    @property
    def current_hotkey(self) -> str:
        return self._hotkey_str

    def start(self, hotkey_str: str) -> None:
        if keyboard is None:
            raise RuntimeError("未检测到 pynput 模块，无法监听全局快捷键。")
        modifiers, trigger = parse_hotkey(hotkey_str)
        self.stop()
        with self._lock:
            self._modifiers = modifiers
            self._trigger = trigger
            self._hotkey_str = format_hotkey_display(hotkey_str)
            self._pressed_keys.clear()
            self._active = False

        listener = keyboard.Listener(
            on_press=self._handle_press,
            on_release=self._handle_release,
            suppress=False,
        )
        listener.daemon = True
        listener.start()
        with self._lock:
            self._listener = listener

    def stop(self) -> None:
        with self._lock:
            listener = self._listener
            self._listener = None
            self._pressed_keys.clear()
            self._active = False
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass

    def _matches(self, pressed: set[str]) -> bool:
        if self._trigger not in pressed:
            return False
        if not self._modifiers.issubset(pressed):
            return False
        return True

    def _handle_press(self, key) -> None:  # type: ignore[no-untyped-def]
        token = _normalize_pynput_key(key)
        if not token:
            return
        should_fire = False
        with self._lock:
            self._pressed_keys.add(token)
            if not self._active and self._matches(self._pressed_keys):
                self._active = True
                should_fire = True
        if should_fire:
            self._on_activate()

    def _handle_release(self, key) -> None:  # type: ignore[no-untyped-def]
        token = _normalize_pynput_key(key)
        if not token:
            return
        should_release = False
        with self._lock:
            self._pressed_keys.discard(token)
            if self._active and not self._matches(self._pressed_keys):
                self._active = False
                should_release = True
        if should_release and self._on_release is not None:
            self._on_release()
