"""Windows foreground HWND tracking and clipboard-based Ctrl+V injection.

On non-Windows platforms, operations gracefully degrade to clipboard copy so
the rest of the codebase stays importable and testable anywhere.
"""

from __future__ import annotations

import os
import sys
import threading
import time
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

    def capture_foreground_window(self) -> int:
        """Record current foreground window handle if it does not belong to this app."""
        if not IS_WINDOWS or win32gui is None:
            return 0
        try:
            hwnd = int(win32gui.GetForegroundWindow() or 0)
            if not hwnd or not win32gui.IsWindow(hwnd):
                return 0
            if win32process is not None:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid == self._self_pid:
                    return self.target_hwnd
            title = str(win32gui.GetWindowText(hwnd) or "").strip()
            with self._lock:
                self._target_hwnd = hwnd
                self._target_title = title
            return hwnd
        except Exception:
            return 0

    def restore_focus(self, hwnd: int | None = None) -> bool:
        """Restore focus to the previously recorded HWND using AttachThreadInput."""
        if not IS_WINDOWS or win32gui is None or win32con is None:
            return False
        target = hwnd if hwnd is not None else self.target_hwnd
        if not target or not win32gui.IsWindow(target):
            return False

        try:
            if win32gui.IsIconic(target):
                win32gui.ShowWindow(target, win32con.SW_RESTORE)

            fg_hwnd = win32gui.GetForegroundWindow()
            if fg_hwnd == target:
                return True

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
            return True
        except Exception:
            try:
                win32gui.SetForegroundWindow(target)
                return True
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
            for _ in range(5):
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
        for vk in vk_list:
            try:
                if win32api.GetAsyncKeyState(vk) & 0x8000:
                    win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)
            except Exception:
                pass

    def _send_ctrl_v(self) -> None:
        if not IS_WINDOWS or win32api is None or win32con is None:
            return
        vk_ctrl = win32con.VK_CONTROL
        vk_v = ord("V")
        win32api.keybd_event(vk_ctrl, 0, 0, 0)
        time.sleep(0.015)
        win32api.keybd_event(vk_v, 0, 0, 0)
        time.sleep(0.02)
        win32api.keybd_event(vk_v, 0, win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(0.015)
        win32api.keybd_event(vk_ctrl, 0, win32con.KEYEVENTF_KEYUP, 0)

    def _send_enter(self) -> None:
        if not IS_WINDOWS or win32api is None or win32con is None:
            return
        vk_enter = win32con.VK_RETURN
        win32api.keybd_event(vk_enter, 0, 0, 0)
        time.sleep(0.015)
        win32api.keybd_event(vk_enter, 0, win32con.KEYEVENTF_KEYUP, 0)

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
            # Avoid overwriting if the user copied something else meanwhile.
            has_now, current = self._read_clipboard_text()
            if has_now and current == injected_text:
                try:
                    self._write_clipboard_text(original_text)
                except Exception:
                    pass

        timer = threading.Timer(max(0.05, delay_ms / 1000.0), _restore)
        timer.daemon = True
        with self._lock:
            self._restore_timer = timer
        timer.start()

    def inject_text(
        self,
        text: str,
        auto_enter: bool = False,
        restore_clipboard: bool = True,
        restore_delay_ms: int = 300,
    ) -> tuple[bool, str]:
        """Restore previous window focus, paste text via Ctrl+V, and optionally restore clipboard.

        Returns (success, detail_message).
        """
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
        focused = self.restore_focus(hwnd)
        # Allow target app's message loop (especially Chromium/Electron) to reclaim focus.
        time.sleep(0.09)
        self._release_modifier_keys()
        time.sleep(0.02)

        try:
            self._send_ctrl_v()
            if auto_enter:
                time.sleep(0.08)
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
            return True, "已复制到剪贴板并尝试粘贴（原窗口可能已关闭）。"
        return True, "已填入当前窗口。"

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"hwnd": self._target_hwnd, "title": self._target_title}
