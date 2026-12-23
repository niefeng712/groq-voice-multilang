"""Global hotkey listener using native Win32 RegisterHotKey (swallows Alt+Space from browsers)
with a reliable pynput fallback for hold mode or non-Windows platforms.
"""

from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes
from typing import Callable

try:
    from pynput import keyboard
except Exception:  # pragma: no cover
    keyboard = None  # type: ignore[assignment]

IS_WINDOWS = sys.platform == "win32"

# Win32 RegisterHotKey constants
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012
_HOTKEY_ID = 0x544D  # "TM"

_VK_SPECIAL: dict[str, int] = {
    "space": 0x20,
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "backspace": 0x08,
    "caps_lock": 0x14,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "page_up": 0x21,
    "page_down": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
}
for _i in range(1, 13):
    _VK_SPECIAL[f"f{_i}"] = 0x6F + _i  # VK_F1 = 0x70

_VK_PUNCT: dict[str, int] = {
    "`": 0xC0,
    "~": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
}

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

PRESET_HOTKEYS: list[str] = [
    "Alt+Space",
    "Alt+Q",
    "Ctrl+Shift+Space",
    "Ctrl+Alt+T",
    "Ctrl+Shift+Q",
    "F9",
    "F8",
    "F7",
]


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
        raise ValueError("快捷键需要包含一个主键（例如 Space、Q、F9）。")

    trigger = trigger_keys[0]
    solo_allowed = (
        (trigger.startswith("f") and trigger[1:].isdigit() and 1 <= int(trigger[1:]) <= 12)
        or trigger in {"insert", "home", "end", "page_up", "page_down"}
    )
    if not modifiers and not solo_allowed:
        raise ValueError(
            f"单个按键「{trigger.upper()}」不能作为全局快捷键（会影响正常打字），请搭配 Alt / Ctrl / Shift / Win（例如 Alt+Q）或使用 F1–F12。"
        )

    return frozenset(modifiers), trigger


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


def hotkey_to_win32(hotkey_str: str) -> tuple[int, int]:
    """Convert a hotkey string to (win32_mod_flags, vk_code). Raises ValueError if unmappable."""
    modifiers, trigger = parse_hotkey(hotkey_str)
    mod_flags = _MOD_NOREPEAT
    if "alt" in modifiers:
        mod_flags |= _MOD_ALT
    if "ctrl" in modifiers:
        mod_flags |= _MOD_CONTROL
    if "shift" in modifiers:
        mod_flags |= _MOD_SHIFT
    if "cmd" in modifiers:
        mod_flags |= _MOD_WIN

    if trigger in _VK_SPECIAL:
        return mod_flags, _VK_SPECIAL[trigger]
    if len(trigger) == 1 and "a" <= trigger <= "z":
        return mod_flags, ord(trigger.upper())
    if len(trigger) == 1 and "0" <= trigger <= "9":
        return mod_flags, ord(trigger)
    if trigger in _VK_PUNCT:
        return mod_flags, _VK_PUNCT[trigger]
    raise ValueError(f"暂不支持该主键的全局注册：{trigger}")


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
        vk = getattr(key, "vk", None)
        if vk == 32:
            return "space"
        if vk is not None and 65 <= vk <= 90:
            return chr(vk).lower()
        if vk is not None and 48 <= vk <= 57:
            return chr(vk)
    return None


def _win32_mod_is_down(mod: str) -> bool:
    if not IS_WINDOWS:
        return False
    user32 = ctypes.windll.user32
    vks: tuple[int, ...] = ()
    if mod == "alt":
        vks = (0x12, 0xA4, 0xA5)
    elif mod == "ctrl":
        vks = (0x11, 0xA2, 0xA3)
    elif mod == "shift":
        vks = (0x10, 0xA0, 0xA1)
    elif mod == "cmd":
        vks = (0x5B, 0x5C)
    return any(bool(user32.GetAsyncKeyState(vk) & 0x8000) for vk in vks)


class GlobalHotkeyManager:
    """Global hotkey manager.

    On Windows toggle mode, uses native RegisterHotKey so shortcuts like Alt+Space
    are cleanly intercepted and never trigger the browser's system menu.
    Falls back to pynput for hold mode or if RegisterHotKey is unavailable.
    """

    def __init__(
        self,
        on_activate: Callable[[], None],
        on_release: Callable[[], None] | None = None,
    ) -> None:
        self._on_activate = on_activate
        self._on_release = on_release
        self._lock = threading.Lock()
        self._listener = None
        self._win_thread: threading.Thread | None = None
        self._win_thread_id: int = 0
        self._pressed_keys: set[str] = set()
        self._active = False
        self._modifiers: frozenset[str] = frozenset({"alt"})
        self._trigger: str = "space"
        self._hotkey_str: str = "Alt+Space"
        self._backend: str = "none"

    @property
    def current_hotkey(self) -> str:
        return self._hotkey_str

    @property
    def backend(self) -> str:
        return self._backend

    def start(self, hotkey_str: str, mode: str = "toggle") -> None:
        modifiers, trigger = parse_hotkey(hotkey_str)
        display = format_hotkey_display(hotkey_str)
        self.stop()

        with self._lock:
            self._modifiers = modifiers
            self._trigger = trigger
            self._hotkey_str = display
            self._pressed_keys.clear()
            self._active = False

        # Prefer native Win32 RegisterHotKey in toggle mode so Alt+Space is swallowed
        # before Chrome/Windows can open the window system menu.
        if IS_WINDOWS and mode != "hold":
            ok, err = self._start_win32_hotkey(display)
            if ok:
                self._backend = "win32"
                return
            # Fall back to pynput only if RegisterHotKey failed; warn caller if requested.
            if keyboard is not None:
                self._start_pynput()
                self._backend = "pynput_fallback"
                raise RuntimeError(
                    f"「{display}」被其他程序占用（已尝试备用监听模式，仍可能冲突）。建议改为 Alt+Q、Ctrl+Shift+Space 或 F9。（系统错误：{err}）"
                )
            raise RuntimeError(f"无法注册快捷键「{display}」：{err}")

        if keyboard is None:
            raise RuntimeError("未检测到 pynput 模块，无法监听全局快捷键。")
        self._start_pynput()
        self._backend = "pynput"

    def _start_win32_hotkey(self, hotkey_str: str) -> tuple[bool, str]:
        try:
            mod_flags, vk_code = hotkey_to_win32(hotkey_str)
        except ValueError as exc:
            return False, str(exc)

        ready = threading.Event()
        result: dict[str, object] = {"ok": False, "err": ""}

        def _msg_loop() -> None:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            tid = int(kernel32.GetCurrentThreadId())
            # Force message queue creation before signaling ready.
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

            registered = bool(user32.RegisterHotKey(None, _HOTKEY_ID, mod_flags, vk_code))
            if not registered:
                # Retry without MOD_NOREPEAT for older environments just in case.
                registered = bool(user32.RegisterHotKey(None, _HOTKEY_ID, mod_flags & ~_MOD_NOREPEAT, vk_code))

            if not registered:
                code = int(kernel32.GetLastError())
                result["ok"] = False
                result["err"] = f"WinError {code}"
                ready.set()
                return

            with self._lock:
                self._win_thread_id = tid
            result["ok"] = True
            ready.set()

            try:
                while True:
                    ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if ret <= 0:
                        break
                    if msg.message == _WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                        try:
                            self._on_activate()
                        except Exception:
                            pass
                    if msg.message == _WM_QUIT:
                        break
            finally:
                try:
                    user32.UnregisterHotKey(None, _HOTKEY_ID)
                except Exception:
                    pass
                with self._lock:
                    if self._win_thread_id == tid:
                        self._win_thread_id = 0

        t = threading.Thread(target=_msg_loop, name="Win32HotkeyThread", daemon=True)
        t.start()
        ready.wait(timeout=2.0)
        if result.get("ok"):
            with self._lock:
                self._win_thread = t
            return True, ""
        return False, str(result.get("err") or "RegisterHotKey failed")

    def _start_pynput(self) -> None:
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
            win_thread = self._win_thread
            win_tid = self._win_thread_id
            self._win_thread = None
            self._win_thread_id = 0
            self._pressed_keys.clear()
            self._active = False
            self._backend = "none"

        if win_tid and IS_WINDOWS:
            try:
                ctypes.windll.user32.PostThreadMessageW(win_tid, _WM_QUIT, 0, 0)
            except Exception:
                pass
        if win_thread is not None and win_thread.is_alive():
            win_thread.join(timeout=0.5)

        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass

    def _matches(self, pressed: set[str], trigger_token: str | None = None) -> bool:
        if trigger_token is not None:
            if trigger_token != self._trigger:
                return False
        elif self._trigger not in pressed:
            return False

        for mod in self._modifiers:
            if mod not in pressed and not _win32_mod_is_down(mod):
                return False
        return True

    def _handle_press(self, key) -> None:  # type: ignore[no-untyped-def]
        token = _normalize_pynput_key(key)
        if not token:
            return
        should_fire = False
        with self._lock:
            self._pressed_keys.add(token)
            # Re-check actual Windows modifier state so missed key-up events never lock up the listener.
            if token == self._trigger and self._matches(self._pressed_keys, trigger_token=token):
                if not self._active:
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
            if self._active and (token == self._trigger or not self._matches(self._pressed_keys)):
                self._active = False
                should_release = True
        if should_release and self._on_release is not None:
            self._on_release()
