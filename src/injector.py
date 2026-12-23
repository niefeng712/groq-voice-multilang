"""Windows foreground HWND tracking and SendInput Ctrl+V injection.

Uses Win32 SendInput (with exact 64-bit/32-bit struct alignment and scan codes)
instead of legacy keybd_event so pasting and optional Enter work reliably inside
Chrome, Edge, search bars, Electron apps, WeChat, Discord, VS Code, and Office.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes
from typing import Any

import pyperclip

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    try:
        import win32api
        import win32clipboard
        import win32con
        import win32gui
        import win32process
    except ImportError:  # pragma: no cover
        win32api = None  # type: ignore[assignment]
        win32clipboard = None  # type: ignore[assignment]
        win32con = None  # type: ignore[assignment]
        win32gui = None  # type: ignore[assignment]
        win32process = None  # type: ignore[assignment]
else:
    win32api = None  # type: ignore[assignment]
    win32clipboard = None  # type: ignore[assignment]
    win32con = None  # type: ignore[assignment]
    win32gui = None  # type: ignore[assignment]
    win32process = None  # type: ignore[assignment]

# Windows shell/taskbar/popup classes that must never overwrite the user's real target window.
_IGNORED_WINDOW_CLASSES = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland",
        "Windows.UI.Core.CoreWindow",
        "Progman",
        "WorkerW",
        "TaskListThumbnailWnd",
        "MultitaskingViewFrame",
        "tooltips_class32",
        "ComboLBox",
        "#32768",
    }
)

# --- Win32 SendInput ctypes structures (exact sizeof on x64 and x86) ---
_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_VK_CONTROL = 0x11
_VK_RETURN = 0x0D
_VK_A = 0x41
_VK_C = 0x43
_VK_V = 0x56

if IS_WINDOWS:
    ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", _MOUSEINPUT),
            ("ki", _KEYBDINPUT),
            ("hi", _HARDWAREINPUT),
        ]

    class _INPUT(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("union", _INPUT_UNION),
        ]

    _user32 = ctypes.windll.user32
    _user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int)
    _user32.SendInput.restype = wintypes.UINT
    _user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
    _user32.MapVirtualKeyW.restype = wintypes.UINT

    def _make_key_input(vk: int, key_up: bool = False) -> _INPUT:
        scan = _user32.MapVirtualKeyW(vk, 0) & 0xFFFF
        flags = _KEYEVENTF_KEYUP if key_up else 0
        inp = _INPUT()
        inp.type = _INPUT_KEYBOARD
        inp.union.ki = _KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        return inp

    def _send_key_sequence(events: list[tuple[int, bool]]) -> bool:
        arr = (_INPUT * len(events))()
        for idx, (vk, key_up) in enumerate(events):
            arr[idx] = _make_key_input(vk, key_up=key_up)
        sent = _user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
        return sent == len(events)
else:
    def _send_key_sequence(events: list[tuple[int, bool]]) -> bool:
        del events
        return False


def _wait_and_send(delay_s: float, events: list[tuple[int, bool]]) -> bool:
    if delay_s > 0:
        time.sleep(delay_s)
    return _send_key_sequence(events)


class WindowInjector:
    """Captures the active Windows HWND and pastes translated text back into it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._target_hwnd: int = 0
        self._target_title: str = ""
        self._self_pid = os.getpid()
        self._restore_timer: threading.Timer | None = None

    @property
    def target_title(self) -> str:
        with self._lock:
            return self._target_title

    @property
    def target_hwnd(self) -> int:
        with self._lock:
            return self._target_hwnd

    def _is_valid_target_hwnd(self, hwnd: int) -> bool:
        if not IS_WINDOWS or win32gui is None:
            return False
        if not hwnd or not win32gui.IsWindow(hwnd):
            return False
        if not win32gui.IsWindowVisible(hwnd):
            return False
        if win32process is not None:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == self._self_pid:
                return False
        try:
            cls_name = str(win32gui.GetClassName(hwnd) or "")
            if cls_name in _IGNORED_WINDOW_CLASSES:
                return False
        except Exception:
            pass
        return True

    def capture_foreground_window(self) -> int:
        """Record current foreground window handle if it is a real external app window."""
        if not IS_WINDOWS or win32gui is None:
            return 0
        try:
            hwnd = int(win32gui.GetForegroundWindow() or 0)
            if not self._is_valid_target_hwnd(hwnd):
                return self.target_hwnd
            title = str(win32gui.GetWindowText(hwnd) or "").strip()
            with self._lock:
                self._target_hwnd = hwnd
                self._target_title = title
            return hwnd
        except Exception:
            return self.target_hwnd

    def get_active_external_hwnd(self) -> int:
        """Return foreground HWND only if an external app window is ACTIVELY focused right now."""
        if not IS_WINDOWS or win32gui is None:
            return 0
        try:
            hwnd = int(win32gui.GetForegroundWindow() or 0)
            if not self._is_valid_target_hwnd(hwnd):
                return 0
            title = str(win32gui.GetWindowText(hwnd) or "").strip()
            with self._lock:
                self._target_hwnd = hwnd
                self._target_title = title
            return hwnd
        except Exception:
            return 0

    def restore_focus(self, hwnd: int | None = None, wait_timeout: float = 0.45) -> bool:
        """Restore focus to the recorded HWND and actively wait until Windows confirms it."""
        if not IS_WINDOWS or win32gui is None or win32con is None:
            return False
        target = hwnd if hwnd is not None else self.target_hwnd
        if not target or not win32gui.IsWindow(target):
            return False

        try:
            if win32gui.IsIconic(target):
                win32gui.ShowWindow(target, win32con.SW_RESTORE)

            fg_hwnd = win32gui.GetForegroundWindow()
            if fg_hwnd != target:
                # Pulse an Alt-tap or AttachThreadInput so Windows permits SetForegroundWindow.
                if win32process is not None and win32api is not None:
                    cur_thread = win32api.GetCurrentThreadId()
                    target_thread, _ = win32process.GetWindowThreadProcessId(target)
                    fg_thread, _ = win32process.GetWindowThreadProcessId(fg_hwnd) if fg_hwnd else (0, 0)

                    attached_fg = False
                    attached_target = False
                    try:
                        if fg_thread and fg_thread != cur_thread:
                            win32process.AttachThreadInput(cur_thread, fg_thread, True)
                            attached_fg = True
                        if target_thread and target_thread != cur_thread:
                            win32process.AttachThreadInput(cur_thread, target_thread, True)
                            attached_target = True
                        win32gui.BringWindowToTop(target)
                        win32gui.SetForegroundWindow(target)
                    finally:
                        if attached_target:
                            try:
                                win32process.AttachThreadInput(cur_thread, target_thread, False)
                            except Exception:
                                pass
                        if attached_fg:
                            try:
                                win32process.AttachThreadInput(cur_thread, fg_thread, False)
                            except Exception:
                                pass
                else:
                    win32gui.SetForegroundWindow(target)

            deadline = time.monotonic() + max(0.05, wait_timeout)
            while time.monotonic() < deadline:
                if win32gui.GetForegroundWindow() == target:
                    return True
                time.sleep(0.02)
            return win32gui.GetForegroundWindow() == target
        except Exception:
            try:
                win32gui.SetForegroundWindow(target)
                time.sleep(0.08)
                return win32gui.GetForegroundWindow() == target
            except Exception:
                return False

    def _read_clipboard_text(self) -> tuple[bool, str]:
        """Return (had_text, text). Fails gracefully for non-text clipboard contents."""
        try:
            if IS_WINDOWS and win32clipboard is not None and win32con is not None:
                win32clipboard.OpenClipboard()
                try:
                    if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                        data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                        return True, str(data) if data is not None else ""
                    return False, ""
                finally:
                    win32clipboard.CloseClipboard()
            text = pyperclip.paste()
            return True, str(text) if text is not None else ""
        except Exception:
            return False, ""

    def _write_clipboard_text(self, text: str) -> None:
        if IS_WINDOWS and win32clipboard is not None and win32con is not None:
            for _ in range(6):
                try:
                    win32clipboard.OpenClipboard()
                    try:
                        win32clipboard.EmptyClipboard()
                        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
                        return
                    finally:
                        win32clipboard.CloseClipboard()
                except Exception:
                    time.sleep(0.025)
        pyperclip.copy(text)

    def _release_modifier_keys(self) -> None:
        """Ensure Alt/Ctrl/Shift/Win aren't stuck down before sending Ctrl+V."""
        if not IS_WINDOWS or win32api is None or win32con is None:
            return
        vk_list = [
            win32con.VK_MENU,
            win32con.VK_LMENU,
            win32con.VK_RMENU,
            win32con.VK_CONTROL,
            win32con.VK_LCONTROL,
            win32con.VK_RCONTROL,
            win32con.VK_SHIFT,
            win32con.VK_LSHIFT,
            win32con.VK_RSHIFT,
            win32con.VK_LWIN,
            win32con.VK_RWIN,
        ]
        releases: list[tuple[int, bool]] = []
        for vk in vk_list:
            try:
                if win32api.GetAsyncKeyState(vk) & 0x8000:
                    releases.append((int(vk), True))
            except Exception:
                pass
        if releases:
            _send_key_sequence(releases)
            time.sleep(0.025)

    def _wait_modifiers_released(self, timeout: float = 0.30) -> None:
        """Wait briefly for user's physical hotkey modifiers (e.g. Alt in Alt+Q) to lift."""
        if not IS_WINDOWS or win32api is None or win32con is None:
            return
        vks = (
            win32con.VK_MENU,
            win32con.VK_LMENU,
            win32con.VK_RMENU,
            win32con.VK_CONTROL,
            win32con.VK_LCONTROL,
            win32con.VK_RCONTROL,
            win32con.VK_SHIFT,
            win32con.VK_LSHIFT,
            win32con.VK_RSHIFT,
            win32con.VK_LWIN,
            win32con.VK_RWIN,
        )
        deadline = time.monotonic() + max(0.05, timeout)
        while time.monotonic() < deadline:
            any_down = False
            for vk in vks:
                try:
                    if win32api.GetAsyncKeyState(vk) & 0x8000:
                        any_down = True
                        break
                except Exception:
                    pass
            if not any_down:
                return
            time.sleep(0.015)

    def _send_ctrl_combo(self, vk: int) -> None:
        if not IS_WINDOWS:
            return
        # Send each phase separately with short sleeps so Chromium/Electron/IME
        # reliably register Ctrl+A / Ctrl+C / Ctrl+V instead of dropping a batched event.
        ok = (
            _send_key_sequence([(_VK_CONTROL, False)])
            and _wait_and_send(0.018, [(vk, False)])
            and _wait_and_send(0.028, [(vk, True)])
            and _wait_and_send(0.018, [(_VK_CONTROL, True)])
        )
        if not ok and win32api is not None and win32con is not None:
            win32api.keybd_event(_VK_CONTROL, 0, 0, 0)
            time.sleep(0.02)
            win32api.keybd_event(vk, 0, 0, 0)
            time.sleep(0.03)
            win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
            time.sleep(0.02)
            win32api.keybd_event(_VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)

    def _send_ctrl_v(self) -> None:
        self._send_ctrl_combo(_VK_V)

    def _clipboard_seq(self) -> int:
        if not IS_WINDOWS:
            return 0
        try:
            return int(_user32.GetClipboardSequenceNumber())
        except Exception:
            return 0

    def _wait_clipboard_change(self, before_seq: int, timeout: float = 0.16) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._clipboard_seq() != before_seq:
                return True
            time.sleep(0.015)
        return self._clipboard_seq() != before_seq

    def capture_input_text(self, hwnd: int | None = None) -> tuple[str, bool]:
        """Auto-grab selected text or entire input box text from the active window.

        Returns (captured_text, replace_all). Restores the user's original clipboard right away.
        """
        if not IS_WINDOWS or win32gui is None:
            return "", False
        target = hwnd if hwnd is not None else self.target_hwnd
        if not self._is_valid_target_hwnd(target):
            return "", False

        had_orig, orig_text = self._read_clipboard_text()
        # Wait for the user's physical hotkey modifiers (e.g. Alt in Alt+Q / Alt+Space)
        # to lift so Chrome receives clean Ctrl+C / Ctrl+A instead of Alt+Ctrl+C.
        self._wait_modifiers_released(timeout=0.32)
        self._release_modifier_keys()
        if win32gui.GetForegroundWindow() != target:
            self.restore_focus(target, wait_timeout=0.25)
        time.sleep(0.04)

        captured = ""
        replace_all = False

        # Step 1: Try copying highlighted selection first (leaves cursor intact if nothing selected).
        seq_before = self._clipboard_seq()
        self._send_ctrl_combo(_VK_C)
        if self._wait_clipboard_change(seq_before, timeout=0.22):
            has_text, text = self._read_clipboard_text()
            if has_text and text.strip():
                captured = text.strip()
                replace_all = False

        # Step 2: If nothing was selected, select all (Ctrl+A) and copy entire input box.
        if not captured:
            self._release_modifier_keys()
            seq_before = self._clipboard_seq()
            self._send_ctrl_combo(_VK_A)
            time.sleep(0.09)
            self._send_ctrl_combo(_VK_C)
            if self._wait_clipboard_change(seq_before, timeout=0.38):
                has_text, text = self._read_clipboard_text()
                if has_text and text.strip():
                    captured = text.strip()
                    replace_all = True

        # Restore original clipboard immediately so user's copied data isn't lost.
        if had_orig:
            try:
                self._write_clipboard_text(orig_text)
            except Exception:
                pass

        return captured, replace_all

    def _send_enter(self) -> None:
        if not IS_WINDOWS:
            return
        ok = _send_key_sequence([(_VK_RETURN, False), (_VK_RETURN, True)])
        if not ok and win32api is not None and win32con is not None:
            win32api.keybd_event(_VK_RETURN, 0, 0, 0)
            time.sleep(0.02)
            win32api.keybd_event(_VK_RETURN, 0, win32con.KEYEVENTF_KEYUP, 0)

    def _schedule_clipboard_restore(
        self,
        original_had_text: bool,
        original_text: str,
        injected_text: str,
        delay_ms: int,
    ) -> None:
        if not original_had_text:
            return
        with self._lock:
            if self._restore_timer is not None:
                self._restore_timer.cancel()

        def _restore() -> None:
            has_now, current = self._read_clipboard_text()
            if has_now and current == injected_text:
                try:
                    self._write_clipboard_text(original_text)
                except Exception:
                    pass

        timer = threading.Timer(max(0.15, delay_ms / 1000.0), _restore)
        timer.daemon = True
        with self._lock:
            self._restore_timer = timer
        timer.start()

    def inject_text(
        self,
        text: str,
        auto_enter: bool = False,
        restore_clipboard: bool = True,
        restore_delay_ms: int = 600,
        replace_all: bool = False,
    ) -> tuple[bool, str]:
        """Restore target window focus, optionally select all, paste text via SendInput Ctrl+V, and optionally press Enter."""
        if not text:
            return False, "待回填文本为空。"

        had_original, original_text = (False, "")
        if restore_clipboard:
            had_original, original_text = self._read_clipboard_text()

        try:
            self._write_clipboard_text(text)
        except Exception as exc:
            return False, f"写入剪贴板失败：{exc}"

        if not IS_WINDOWS:
            return True, "已复制到剪贴板（非 Windows 环境跳过自动粘贴）。"

        hwnd = self.target_hwnd
        focused = self.restore_focus(hwnd, wait_timeout=0.45)
        # Allow Chromium/Electron/WeChat input box to settle focus before pasting.
        time.sleep(0.12)
        self._release_modifier_keys()

        try:
            if replace_all:
                self._send_ctrl_combo(_VK_A)
                time.sleep(0.06)
            self._send_ctrl_v()
            if auto_enter:
                # Wait for web search bars / chat editors to finish ingesting pasted text.
                time.sleep(0.22)
                self._send_enter()
        except Exception as exc:
            return False, f"模拟粘贴失败（内容已复制到剪贴板）：{exc}"

        if restore_clipboard and had_original:
            self._schedule_clipboard_restore(
                original_had_text=had_original,
                original_text=original_text,
                injected_text=text,
                delay_ms=restore_delay_ms,
            )

        if not focused:
            return True, "已复制到剪贴板并尝试粘贴；若目标框未出现文字，请先点一下输入框后按 Ctrl+V。"
        return True, "已填入当前窗口。"

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"hwnd": self._target_hwnd, "title": self._target_title}
