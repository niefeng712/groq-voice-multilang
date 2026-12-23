"""Main entry point for 文本语音多语言 Windows desktop tool.

Runs quietly in the system tray (zero bottom-right toast popups), listens for the
global hotkey, optionally captures text from the active input box, translates via
Google Free / Microsoft Free / Gemini / Groq (plus local offline ASR models or
Groq Whisper for voice), and replaces the selected language back into the
previously active window.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import traceback
from pathlib import Path

# Ensure workspace root is importable when launched via `python src/main.py`.
if __package__ in (None, ""):
    ROOT_DIR = Path(__file__).resolve().parent.parent
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from src import __version__
from src.config import ConfigManager, get_log_path
from src.groq_client import GroqAPIError, GroqClient
from src.hotkey import GlobalHotkeyManager
from src.injector import WindowInjector
from src.local_asr import (
    LocalASRError,
    LocalASRManager,
    LocalModelInfo,
    discover_local_models,
    pick_preferred_model,
)
from src.recorder import AudioRecorder, RecorderError
from src.translator import PROVIDER_LABELS, MultiTranslatorClient, TranslationError
from src.ui.floating_window import FloatingWindow
from src.ui.icon import create_app_icon
from src.ui.settings_dialog import SettingsDialog
from src.updater import ReleaseInfo, UpdateError, WindowsUpdater

APP_DISPLAY_NAME = "文本语音多语言"
SINGLE_INSTANCE_KEY = "groq-voice-multilang-single-instance-v1"


def _setup_logging() -> None:
    log_path = get_log_path()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
    )


def _show_top_msg(
    parent,
    icon: QMessageBox.Icon,
    title: str,
    text: str,
    buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    default_button: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
) -> QMessageBox.StandardButton:
    """Show a modal dialog owned by parent (stays in front of this app, never over other desktop apps)."""
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(buttons)
    box.setDefaultButton(default_button)
    box.setWindowModality(Qt.WindowModality.WindowModal if parent is not None else Qt.WindowModality.ApplicationModal)
    box.raise_()
    box.activateWindow()
    return QMessageBox.StandardButton(box.exec())


class _SignalBridge(QObject):
    """Marshals background thread events safely onto the Qt main thread."""

    hotkey_pressed = Signal()
    hotkey_released = Signal()
    audio_level = Signal(float)
    max_duration_reached = Signal()
    transcribe_ok = Signal(str)
    transcribe_error = Signal(str, bool)
    translate_ok = Signal(str, dict)
    translate_error = Signal(str, bool)
    inject_done = Signal(bool, str)
    capture_done = Signal(str, bool)  # (captured_text, replace_all)
    update_checked = Signal(object, str)  # (ReleaseInfo | None, error_msg)
    update_downloaded = Signal(str, str)  # (exe_path, error_msg)


class VoiceTranslatorApp:
    """Coordinates tray icon, hotkey listener, recorder, multi-provider translator, and UI."""

    def __init__(self, qt_app: QApplication, just_updated: bool = False) -> None:
        self._qt_app = qt_app
        self._qt_app.setQuitOnLastWindowClosed(False)
        self._logger = logging.getLogger("VoiceTranslatorApp")

        self._config_mgr = ConfigManager()
        self._groq = GroqClient()
        self._local_asr = LocalASRManager()
        self._translator = MultiTranslatorClient()
        self._injector = WindowInjector()
        self._updater = WindowsUpdater()
        self._bridge = _SignalBridge()
        self._settings_open = False
        self._active_settings_dialog: SettingsDialog | None = None
        self._update_busy = False
        self._replace_all_on_inject = False
        self._request_seq = 0
        self._seq_lock = threading.Lock()

        self._icon_idle = create_app_icon(False)
        self._icon_recording = create_app_icon(True)
        self._qt_app.setWindowIcon(self._icon_idle)

        self._recorder = AudioRecorder(
            on_level=self._bridge.audio_level.emit,
            on_max_duration=self._bridge.max_duration_reached.emit,
        )
        self._hotkey_mgr = GlobalHotkeyManager(
            on_activate=self._bridge.hotkey_pressed.emit,
            on_release=self._bridge.hotkey_released.emit,
        )
        cfg = self._config_mgr.config
        self._window = FloatingWindow(
            auto_enter=cfg.auto_enter,
            include_original=cfg.include_original,
            provider=cfg.translation_provider,
        )

        self._tray = QSystemTrayIcon(self._icon_idle, self._qt_app)
        self._build_tray_menu()
        self._connect_signals()

        self._register_hotkey()
        self._tray.show()

        # Track the last real external window so even clicking the tray icon pastes back accurately.
        self._fg_timer = QTimer(self._qt_app)
        self._fg_timer.setInterval(250)
        self._fg_timer.timeout.connect(self._poll_foreground_window)
        self._fg_timer.start()

        if just_updated:
            QTimer.singleShot(250, self._show_updated_welcome)

    def _show_updated_welcome(self) -> None:
        self.open_panel()
        self._window.show_banner(
            f"已自动更新至最新版本 v{__version__}！",
            kind="info",
        )
        self._window.raise_()
        self._window.activateWindow()

    def _build_tray_menu(self) -> None:
        menu = QMenu()
        act_open = menu.addAction("打开面板")
        act_open.triggered.connect(self.open_panel)

        act_rec = menu.addAction("开始 / 结束录音")
        act_rec.triggered.connect(self.toggle_recording)

        menu.addSeparator()
        act_update = menu.addAction(f"检查更新 (v{__version__})")
        act_update.triggered.connect(self.check_for_updates)

        act_settings = menu.addAction("设置")
        act_settings.triggered.connect(lambda: self.open_settings(first_run=False))

        menu.addSeparator()
        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self.quit)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._update_tray_tooltip()

    def _update_tray_tooltip(self) -> None:
        cfg = self._config_mgr.config
        if self._recorder.is_recording:
            self._tray.setToolTip(f"{APP_DISPLAY_NAME}（正在录音…）")
        else:
            self._tray.setToolTip(f"{APP_DISPLAY_NAME} · 快捷键 {cfg.hotkey}")

    def _connect_signals(self) -> None:
        self._bridge.hotkey_pressed.connect(self._on_hotkey_pressed)
        self._bridge.hotkey_released.connect(self._on_hotkey_released)
        self._bridge.audio_level.connect(self._window.set_audio_level)
        self._bridge.max_duration_reached.connect(self._stop_recording_and_process)

        self._bridge.transcribe_ok.connect(self._on_transcribe_ok)
        self._bridge.transcribe_error.connect(self._on_api_error)
        self._bridge.translate_ok.connect(self._on_translate_ok)
        self._bridge.translate_error.connect(self._on_api_error)
        self._bridge.inject_done.connect(self._on_inject_done)
        self._bridge.capture_done.connect(self._on_capture_done)
        self._bridge.update_checked.connect(self._on_update_checked)
        self._bridge.update_downloaded.connect(self._on_update_downloaded)

        self._window.record_toggle_requested.connect(self.toggle_recording)
        self._window.cancel_record_requested.connect(self.cancel_recording)
        self._window.translate_requested.connect(self._start_translation)
        self._window.provider_changed.connect(self._on_provider_changed)
        self._window.text_selected.connect(self._on_text_selected)
        self._window.auto_enter_toggled.connect(self._on_auto_enter_toggled)
        self._window.settings_requested.connect(lambda: self.open_settings(first_run=False))
        self._window.dismissed.connect(self._on_window_dismissed)

    def _next_request_id(self) -> int:
        with self._seq_lock:
            self._request_seq += 1
            return self._request_seq

    def _is_latest_request(self, req_id: int) -> bool:
        with self._seq_lock:
            return req_id == self._request_seq

    def _register_hotkey(self) -> None:
        cfg = self._config_mgr.config
        try:
            self._hotkey_mgr.start(cfg.hotkey, mode=cfg.hotkey_mode if cfg.hotkey_auto_record else "toggle")
            self._update_tray_tooltip()
        except Exception as exc:
            self._logger.warning("Global hotkey registration warning: %s", exc)
            self._window.show_banner(str(exc), kind="error", show_settings_btn=True)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.open_panel()

    def _poll_foreground_window(self) -> None:
        # Always track external foreground windows even when our panel is visible side-by-side,
        # so clicking Google Chrome updates target immediately instead of staying stuck on an old folder.
        if self._settings_open:
            return
        prev_hwnd = self._injector.target_hwnd
        prev_title = self._injector.target_title
        hwnd = self._injector.capture_foreground_window()
        title = self._injector.target_title
        if self._window.isVisible() and (hwnd != prev_hwnd or title != prev_title):
            self._window.update_target_hint(title)

    def _capture_target_if_needed(self) -> None:
        self._injector.capture_foreground_window()

    def _show_window(self) -> None:
        cfg = self._config_mgr.config
        if cfg.popup_near_cursor:
            self._window.show_near_cursor(self._injector.target_title)
        else:
            self._window.show_centered(self._injector.target_title)

    def open_panel(self) -> None:
        self._capture_target_if_needed()
        cfg = self._config_mgr.config
        self._window.set_config_flags(cfg.auto_enter, cfg.include_original, cfg.translation_provider)
        self._show_window()
        if not self._recorder.is_recording:
            self._window.source_editor.setFocus()
        if cfg.active_provider_needs_key():
            label = PROVIDER_LABELS.get(cfg.translation_provider, cfg.translation_provider)
            self._window.show_banner(
                f"当前选择的「{label}」需要填写 API Key，也可在上方下拉框切换「Google 免费 / 微软免费」直接免 Key 使用。",
                kind="error",
                show_settings_btn=True,
            )

    def _on_provider_changed(self, provider: str) -> None:
        cfg = self._config_mgr.config
        if provider == cfg.translation_provider:
            return
        cfg.translation_provider = provider
        try:
            self._config_mgr.save()
        except Exception:
            self._logger.exception("Failed saving translation_provider")
        current = self._window.source_editor.toPlainText().strip()
        if current:
            self._start_translation(current)
        else:
            label = PROVIDER_LABELS.get(provider, provider)
            self._window.show_banner(f"已切换翻译服务：{label}", kind="info")

    def _on_hotkey_pressed(self) -> None:
        if self._settings_open:
            return
        cfg = self._config_mgr.config
        if not cfg.hotkey_auto_record:
            if self._recorder.is_recording:
                self._stop_recording_and_process()
                return
            # Capture from whatever external app (e.g. Google Chrome) is actively focused right now,
            # EVEN if our floating panel is already visible side-by-side on screen!
            active_ext_hwnd = self._injector.get_active_external_hwnd()
            if cfg.hotkey_auto_capture and active_ext_hwnd:
                def _capture_worker() -> None:
                    text, replace_all = "", False
                    try:
                        text, replace_all = self._injector.capture_input_text(active_ext_hwnd)
                    except Exception:
                        self._logger.exception("Auto-capture failed; opening panel anyway")
                    finally:
                        self._bridge.capture_done.emit(text, replace_all)

                threading.Thread(target=_capture_worker, daemon=True).start()
                return
            self._replace_all_on_inject = False
            self.open_panel()
            return
        if cfg.hotkey_mode == "hold":
            if not self._recorder.is_recording:
                self._start_recording()
        else:
            self.toggle_recording()

    def _on_capture_done(self, text: str, replace_all: bool) -> None:
        self._replace_all_on_inject = bool(text) and bool(replace_all)
        self.open_panel()
        if text:
            self._window.set_source_text(text)
            if not self._config_mgr.config.active_provider_needs_key():
                self._start_translation(text)
        else:
            self._window.show_banner(
                "未抓取到输入框文字：请先点进输入框（或选中文字）后再按快捷键，也可以直接在此输入。",
                kind="info",
            )

    def _on_hotkey_released(self) -> None:
        if self._settings_open:
            return
        cfg = self._config_mgr.config
        if cfg.hotkey_auto_record and cfg.hotkey_mode == "hold" and self._recorder.is_recording:
            self._stop_recording_and_process()

    def toggle_recording(self) -> None:
        if self._recorder.is_recording:
            self._stop_recording_and_process()
        else:
            self._start_recording()

    def _resolve_local_model(self) -> LocalModelInfo | None:
        cfg = self._config_mgr.config
        if cfg.asr_provider == "groq":
            return None
        models = discover_local_models(cfg.effective_models_dir())
        return pick_preferred_model(models, cfg.local_model_name)

    def _start_recording(self) -> None:
        self._capture_target_if_needed()
        cfg = self._config_mgr.config
        self._window.set_config_flags(cfg.auto_enter, cfg.include_original, cfg.translation_provider)
        self._show_window()

        local_model = self._resolve_local_model()
        if cfg.asr_provider == "local" and local_model is None:
            self._window.show_banner(
                f"未检测到可用本地模型（当前目录：{cfg.effective_models_dir()}）。请放入 sensevoice / whisper-base / whisper-small 或在设置中选择模型目录。",
                kind="error",
                show_settings_btn=True,
            )
            return
        if local_model is None and not cfg.has_groq_key():
            self._window.show_banner(
                f"未检测到本地语音模型（{cfg.effective_models_dir()}），且未填写 Groq API Key。可放入本地模型免 Key 离线识别，或点击设置填写 Groq Key。",
                kind="error",
                show_settings_btn=True,
            )
            return

        try:
            self._recorder.start(
                sample_rate=cfg.audio_sample_rate,
                device_name=cfg.audio_device,
                max_seconds=cfg.max_record_seconds,
            )
        except RecorderError as exc:
            self._logger.warning("Recorder error: %s", exc)
            self._window.show_banner(str(exc), kind="error", show_settings_btn=True)
            return

        self._window.set_recording_state(True)
        self._tray.setIcon(self._icon_recording)
        self._update_tray_tooltip()
        if local_model is not None:
            self._window.show_banner(f"正在录音 · 将使用本地离线模型识别：{local_model.name}", kind="info")

    def cancel_recording(self) -> None:
        if self._recorder.is_recording:
            self._recorder.cancel()
        self._window.set_recording_state(False)
        self._tray.setIcon(self._icon_idle)
        self._update_tray_tooltip()
        self._window.show_banner("已取消本次录音。", kind="info")

    def _stop_recording_and_process(self) -> None:
        if not self._recorder.is_recording:
            return
        wav_bytes, duration = self._recorder.stop()
        self._window.set_recording_state(False)
        self._tray.setIcon(self._icon_idle)
        self._update_tray_tooltip()

        if duration < 0.25 or not wav_bytes:
            self._window.show_banner("录音时间过短，请再试一次或直接输入中文。", kind="info")
            return

        cfg = self._config_mgr.config
        local_model = self._resolve_local_model()

        if local_model is not None:
            req_id = self._next_request_id()
            self._window.hide_banner()
            self._window.set_busy_status(f"正在使用本地模型识别：{local_model.name}…")

            def _local_worker() -> None:
                try:
                    text = self._local_asr.transcribe_wav_bytes(
                        wav_bytes=wav_bytes,
                        model_info=local_model,
                        language=cfg.whisper_language,
                    )
                    if self._is_latest_request(req_id):
                        self._bridge.transcribe_ok.emit(text)
                except LocalASRError as exc:
                    if self._is_latest_request(req_id):
                        self._bridge.transcribe_error.emit(str(exc), True)
                except Exception as exc:
                    self._logger.exception("Unexpected local transcription error")
                    if self._is_latest_request(req_id):
                        self._bridge.transcribe_error.emit(f"本地语音识别异常：{exc}", True)

            threading.Thread(target=_local_worker, daemon=True).start()
            return

        if cfg.asr_provider == "local":
            self._window.show_banner(
                f"未检测到可用本地模型（{cfg.effective_models_dir()}），请检查模型目录设置。",
                kind="error",
                show_settings_btn=True,
            )
            return

        api_key = cfg.effective_api_key()
        if not api_key:
            self._window.show_banner(
                "未检测到本地语音模型且未填写 Groq API Key，请点击设置配置。",
                kind="error",
                show_settings_btn=True,
            )
            return

        req_id = self._next_request_id()
        self._window.hide_banner()
        self._window.set_busy_status("正在识别中文语音…")

        def _worker() -> None:
            try:
                text = self._groq.transcribe_audio(
                    wav_bytes=wav_bytes,
                    api_key=api_key,
                    model=cfg.whisper_model,
                    language=cfg.whisper_language,
                    timeout=cfg.request_timeout,
                )
                if self._is_latest_request(req_id):
                    self._bridge.transcribe_ok.emit(text)
            except GroqAPIError as exc:
                if self._is_latest_request(req_id):
                    self._bridge.transcribe_error.emit(
                        exc.message, exc.status_code in (401, 403, 404)
                    )
            except Exception as exc:
                self._logger.exception("Unexpected transcription error")
                if self._is_latest_request(req_id):
                    self._bridge.transcribe_error.emit(f"语音识别出现异常：{exc}", False)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_transcribe_ok(self, text: str) -> None:
        self._window.set_source_text(text)
        self._start_translation(text)

    def _start_translation(self, text: str) -> None:
        source = text.strip()
        if not source:
            return
        cfg = self._config_mgr.config
        enabled_langs = cfg.enabled_languages()
        if not enabled_langs:
            self._window.set_busy_status(None)
            self._window.show_banner(
                "当前未启用任何目标语言，请在设置中勾选。",
                kind="error",
                show_settings_btn=True,
            )
            return

        provider = cfg.translation_provider
        provider_label = PROVIDER_LABELS.get(provider, provider)
        gemini_key = cfg.effective_gemini_api_key()
        gemini_model = cfg.gemini_model
        groq_key = cfg.effective_api_key()
        groq_model = cfg.translation_model

        req_id = self._next_request_id()
        self._window.hide_banner()
        self._window.set_busy_status(f"正在通过 {provider_label} 翻译…")

        def _worker() -> None:
            try:
                translations = self._translator.translate_batch(
                    provider=provider,
                    text=source,
                    languages=enabled_langs,
                    gemini_api_key=gemini_key,
                    gemini_model=gemini_model,
                    groq_api_key=groq_key,
                    groq_model=groq_model,
                    timeout=cfg.request_timeout,
                )
                if self._is_latest_request(req_id):
                    self._bridge.translate_ok.emit(source, translations)
            except TranslationError as exc:
                if self._is_latest_request(req_id):
                    self._bridge.translate_error.emit(exc.message, exc.open_settings)
            except Exception as exc:
                self._logger.exception("Unexpected translation error")
                if self._is_latest_request(req_id):
                    self._bridge.translate_error.emit(f"翻译出现异常：{exc}", False)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_translate_ok(self, source: str, translations: dict) -> None:
        self._window.set_busy_status(None)
        cfg = self._config_mgr.config
        self._window.set_config_flags(cfg.auto_enter, cfg.include_original, cfg.translation_provider)
        self._window.populate_translations(source, cfg.languages, translations)
        target = self._injector.target_title or "上一个窗口"
        short_target = target if len(target) <= 18 else target[:17] + "…"
        after_hint = "并自动按回车" if cfg.auto_enter else "然后直接按回车发送"
        action_word = "替换" if self._replace_all_on_inject else "填入"
        self._window.show_banner(
            f"翻译完成！按 1–9 / F1–F12 或点卡片{action_word}「{short_target}」{after_hint}（0 原中文）",
            kind="info",
        )

    def _on_api_error(self, message: str, show_settings: bool) -> None:
        self._window.set_busy_status(None)
        self._window.show_banner(message, kind="error", show_settings_btn=show_settings)

    def _on_text_selected(self, lang_code: str, text: str) -> None:
        del lang_code
        cfg = self._config_mgr.config
        replace_all = self._replace_all_on_inject
        self._replace_all_on_inject = False
        # Hide floating window BEFORE restoring focus to target HWND.
        self._window.hide()
        QApplication.processEvents()

        def _inject_worker() -> None:
            ok, msg = self._injector.inject_text(
                text=text,
                auto_enter=cfg.auto_enter,
                restore_clipboard=cfg.restore_clipboard,
                restore_delay_ms=cfg.restore_clipboard_delay_ms,
                replace_all=replace_all,
            )
            self._bridge.inject_done.emit(ok, msg)

        threading.Thread(target=_inject_worker, daemon=True).start()

    def _on_inject_done(self, ok: bool, message: str) -> None:
        if not ok:
            self._logger.warning("Inject failed: %s", message)
            # Show inline inside the panel rather than firing bottom-right tray popups.
            self._show_window()
            self._window.show_banner(f"回填未完成：{message}", kind="error")

    def _on_window_dismissed(self) -> None:
        if self._recorder.is_recording:
            self.cancel_recording()
        if self._injector.target_hwnd:
            self._injector.restore_focus()

    def _on_auto_enter_toggled(self, enabled: bool) -> None:
        self._config_mgr.config.auto_enter = enabled
        try:
            self._config_mgr.save()
        except Exception:
            self._logger.exception("Failed saving auto_enter preference")
        if enabled:
            self._window.show_banner("已开启：选中语种填入原窗口后会自动按回车发送。", kind="info")
        else:
            self._window.show_banner("已关闭：选中语种仅填入原窗口，由你手动按回车发送。", kind="info")

    def open_settings(self, first_run: bool = False) -> None:
        if self._settings_open:
            if self._active_settings_dialog is not None:
                self._active_settings_dialog.raise_()
                self._active_settings_dialog.activateWindow()
            return
        self._settings_open = True
        was_visible = self._window.isVisible()
        try:
            if self._recorder.is_recording:
                self.cancel_recording()
            dialog = SettingsDialog(
                self._config_mgr.config,
                first_run=first_run,
                parent=self._window if was_visible else None,
            )
            self._active_settings_dialog = dialog
            dialog.update_check_requested.connect(self.check_for_updates)
            dialog.download_update_requested.connect(self._start_update_download)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            if dialog.exec() == SettingsDialog.DialogCode.Accepted and dialog.result_config is not None:
                self._config_mgr.save(dialog.result_config)
                cfg = self._config_mgr.config
                self._window.set_config_flags(cfg.auto_enter, cfg.include_original, cfg.translation_provider)
                label = PROVIDER_LABELS.get(cfg.translation_provider, cfg.translation_provider)
                self._window.show_banner(f"设置已保存 · 快捷键 {cfg.hotkey} · 服务：{label}", kind="info")
                self._register_hotkey()
        finally:
            self._active_settings_dialog = None
            self._settings_open = False
            if was_visible:
                self._window.raise_()
                self._window.activateWindow()

    def check_for_updates(self) -> None:
        if self._update_busy:
            return
        self._update_busy = True
        if self._active_settings_dialog is not None:
            self._active_settings_dialog.set_update_status(
                f"当前 v{__version__}，正在查询 GitHub Release…",
                kind="info",
                busy=True,
            )

        def _worker() -> None:
            try:
                info = self._updater.check_for_update(__version__)
                self._bridge.update_checked.emit(info, "")
            except UpdateError as exc:
                self._bridge.update_checked.emit(None, str(exc))
            except Exception as exc:
                self._bridge.update_checked.emit(None, f"检查更新异常：{exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_checked(self, info: object, error_msg: str) -> None:
        self._update_busy = False
        dlg = self._active_settings_dialog

        if error_msg:
            if dlg is not None:
                dlg.set_update_status(f"检查更新失败：{error_msg}", kind="error")
            else:
                _show_top_msg(self._window if self._window.isVisible() else None, QMessageBox.Icon.Warning, "检查更新失败", error_msg)
            return

        if info is None or not isinstance(info, ReleaseInfo):
            msg = f"当前版本 v{__version__} 已是最新。"
            if dlg is not None:
                dlg.set_update_status(msg, kind="ok")
            else:
                _show_top_msg(self._window if self._window.isVisible() else None, QMessageBox.Icon.Information, "已是最新版本", msg)
            return

        if dlg is not None:
            dlg.set_update_status(
                f"发现新版本 v{info.version}（当前 v{__version__}）：{info.asset_name}",
                kind="accent",
                release_info=info,
            )
            return

        answer = _show_top_msg(
            self._window if self._window.isVisible() else None,
            QMessageBox.Icon.Question,
            "发现新版本",
            f"检测到新版本：v{info.version}（当前 v{__version__}）\n"
            f"文件：{info.asset_name}\n\n"
            "是否立即下载并自动更新重启？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._start_update_download(info)

    def _start_update_download(self, info: object) -> None:
        if not isinstance(info, ReleaseInfo) or self._update_busy:
            return
        self._update_busy = True
        if self._active_settings_dialog is not None:
            self._active_settings_dialog.set_update_status(
                f"正在下载 v{info.version}，完成后将自动重启…",
                kind="info",
                busy=True,
            )

        def _download_worker() -> None:
            try:
                path = self._updater.download_update(info)
                self._bridge.update_downloaded.emit(str(path), "")
            except UpdateError as exc:
                self._bridge.update_downloaded.emit("", str(exc))
            except Exception as exc:
                self._bridge.update_downloaded.emit("", f"下载更新失败：{exc}")

        threading.Thread(target=_download_worker, daemon=True).start()

    def _on_update_downloaded(self, exe_path_str: str, error_msg: str) -> None:
        self._update_busy = False
        dlg = self._active_settings_dialog
        parent = dlg if dlg is not None else (self._window if self._window.isVisible() else None)
        if error_msg or not exe_path_str:
            msg = error_msg or "未下载到更新文件。"
            if dlg is not None:
                dlg.set_update_status(f"更新失败：{msg}", kind="error")
            else:
                _show_top_msg(parent, QMessageBox.Icon.Warning, "更新失败", msg)
            return
        try:
            self._updater.apply_exe_update(Path(exe_path_str))
            if dlg is not None:
                dlg.set_update_status("正在静默替换并重启新版本…", kind="ok", busy=True)
            self.quit()
            # Guarantee PyInstaller process terminates and drops its EXE file lock promptly.
            QTimer.singleShot(600, lambda: os._exit(0))
        except UpdateError as exc:
            _show_top_msg(
                parent,
                QMessageBox.Icon.Information,
                "已下载更新文件",
                f"{exc}\n\n新版本已下载至：\n{exe_path_str}",
            )

    def quit(self) -> None:
        try:
            self._hotkey_mgr.stop()
        except Exception:
            pass
        try:
            if self._recorder.is_recording:
                self._recorder.cancel()
        except Exception:
            pass
        self._tray.hide()
        self._qt_app.quit()


def _install_excepthook() -> None:
    def _handle_exception(exc_type, exc_value, exc_tb) -> None:  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        tb = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        logging.critical("Unhandled exception:\n%s", tb)
        try:
            _show_top_msg(
                None,
                QMessageBox.Icon.Critical,
                "程序发生未预期错误",
                f"{exc_value}\n\n详情已写入：{get_log_path()}",
            )
        except Exception:
            pass

    sys.excepthook = _handle_exception


def main() -> int:
    _setup_logging()
    _install_excepthook()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_DISPLAY_NAME)

    probe = QLocalSocket()
    probe.connectToServer(SINGLE_INSTANCE_KEY)
    if probe.waitForConnected(200):
        probe.write(b"SHOW")
        probe.flush()
        probe.waitForBytesWritten(200)
        probe.disconnectFromServer()
        return 0

    QLocalServer.removeServer(SINGLE_INSTANCE_KEY)
    server = QLocalServer()
    server.listen(SINGLE_INSTANCE_KEY)

    just_updated = "--updated" in sys.argv[1:]
    controller = VoiceTranslatorApp(app, just_updated=just_updated)

    def _on_new_instance() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.readyRead.connect(lambda: conn.readAll())
            conn.deleteLater()
        controller.open_panel()

    server.newConnection.connect(_on_new_instance)

    try:
        return app.exec()
    finally:
        server.close()


if __name__ == "__main__":
    raise SystemExit(main())
