"""PySide6 settings dialog for multi-provider translation APIs, hotkeys, languages, and inline updates."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src import __version__
from src.config import (
    AVAILABLE_GEMINI_MODELS,
    AVAILABLE_TRANSLATION_MODELS,
    AVAILABLE_WHISPER_MODELS,
    DEFAULT_LANGUAGES,
    AppConfig,
    LanguageItem,
    get_config_dir,
    get_config_path,
)
from src.hotkey import PRESET_HOTKEYS, format_hotkey_display, parse_hotkey
from src.local_asr import ASR_PROVIDER_LABELS, ASR_PROVIDER_ORDER, discover_local_models
from src.recorder import list_input_devices
from src.translator import PROVIDER_LABELS, PROVIDER_ORDER, MultiTranslatorClient, TranslationError
from src.ui.icon import create_app_icon
from src.ui.styles import SETTINGS_DIALOG_QSS


def _show_top_dialog(
    parent: QWidget | None,
    icon: QMessageBox.Icon,
    title: str,
    text: str,
) -> None:
    """Display a modal QMessageBox owned by parent so it stays in front of this app without covering other desktop apps."""
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(text)
    box.setWindowModality(Qt.WindowModality.WindowModal if parent is not None else Qt.WindowModality.ApplicationModal)
    box.raise_()
    box.activateWindow()
    box.exec()


class _HotkeyEdit(QLineEdit):
    """Read-only shortcut box that captures key combinations cleanly without turning Alt+Q into bare 'q'."""

    hint_changed = Signal(str, bool)  # (message, is_error)

    def __init__(self, initial: str = "Alt+Space", parent: QWidget | None = None) -> None:
        super().__init__(initial, parent)
        self._capturing = False
        self.setReadOnly(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击此框或右侧「按键录制」，直接按下组合键（如 Alt+Q、Ctrl+Shift+Space、F9）")
        self.setPlaceholderText("点击此处后按下组合键，如 Alt+Q、F9")

    def mousePressEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        super().mousePressEvent(event)
        self.set_capturing(True)

    def focusOutEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._capturing:
            self.set_capturing(False)
        super().focusOutEvent(event)

    def set_capturing(self, enabled: bool) -> None:
        self._capturing = enabled
        if enabled:
            self.setFocus()
            self.setStyleSheet("border: 1px solid #2dd4bf; background-color: #102427; color: #ccfbf1;")
            self.hint_changed.emit("正在录制：请直接按下组合键（如 Alt+Q、Ctrl+Shift+Space、F9），按 Esc 取消。", False)
        else:
            self.setStyleSheet("")
            self.hint_changed.emit("", False)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._capturing:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                self.set_capturing(True)
            event.accept()
            return

        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.set_capturing(False)
            event.accept()
            return

        if key in (
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
            Qt.Key.Key_AltGr,
        ):
            event.accept()
            return

        mods = event.modifiers()
        parts: list[str] = []
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("Ctrl")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("Alt")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("Shift")
        if mods & Qt.KeyboardModifier.MetaModifier:
            parts.append("Win")

        trigger = ""
        if key == Qt.Key.Key_Space:
            trigger = "Space"
        elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
            trigger = f"F{key - Qt.Key.Key_F1 + 1}"
        elif Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            trigger = chr(key)
        elif Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            trigger = chr(key)
        else:
            name = event.text().strip().upper()
            if len(name) == 1 and name.isprintable():
                trigger = name

        if trigger:
            candidate = "+".join(parts + [trigger])
            try:
                parse_hotkey(candidate)
                formatted = format_hotkey_display(candidate)
            except ValueError as exc:
                self.hint_changed.emit(str(exc), True)
                event.accept()
                return
            self.setText(formatted)
            self.set_capturing(False)
            self.hint_changed.emit(f"已录制快捷键：{formatted}（点底部「保存设置」生效）", False)
        event.accept()


class SettingsDialog(QDialog):
    """Modal settings dialog persisted via ConfigManager, with inline update controls."""

    _test_result = Signal(bool, str)
    update_check_requested = Signal()
    download_update_requested = Signal(object)  # ReleaseInfo

    def __init__(
        self,
        config: AppConfig,
        first_run: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置 · 文本语音多语言")
        self.setWindowIcon(create_app_icon(False))
        self.setWindowFlags(
            (self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)
            | Qt.WindowType.Dialog
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.resize(640, 680)
        self.setStyleSheet(SETTINGS_DIALOG_QSS)

        self._config = config
        self._result_config: AppConfig | None = None
        self._translator = MultiTranslatorClient()
        self._pending_release: object | None = None
        self._test_result.connect(self._on_test_result)

        self._build_ui(first_run)
        self._load_values(config)

    @property
    def result_config(self) -> AppConfig | None:
        return self._result_config

    def showEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        super().showEvent(event)
        self.raise_()
        self.activateWindow()

    def _build_ui(self, first_run: bool) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(10)

        if first_run:
            welcome = QLabel(
                "已默认启用 Google 免费翻译（免 Key 直接可用）。如需使用 Gemini / Groq 翻译或语音识别，可在此填写对应 API Key。"
            )
            welcome.setWordWrap(True)
            welcome.setStyleSheet(
                "background-color:#132528; border:1px solid #1d575c; border-radius:8px; padding:9px 12px; color:#ccfbf1;"
            )
            root.addWidget(welcome)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_api_tab(), "翻译服务与模型")
        self.tabs.addTab(self._build_hotkey_tab(), "快捷键与回填")
        self.tabs.addTab(self._build_languages_tab(), "目标语言")
        root.addWidget(self.tabs, 1)

        path_note = QLabel(f"便携配置文件（位于 EXE 同目录，可随文件夹打包携带）：{get_config_path()}")
        path_note.setObjectName("SectionNote")
        path_note.setWordWrap(True)
        root.addWidget(path_note)

        # Inline update status bar — avoids any modal popup trapped behind Settings.
        self.update_box = QFrame()
        self.update_box.setStyleSheet(
            "QFrame { background-color:#151b26; border:1px solid #263142; border-radius:8px; }"
        )
        upd_layout = QHBoxLayout(self.update_box)
        upd_layout.setContentsMargins(10, 7, 10, 7)
        upd_layout.setSpacing(8)

        self.update_status_lbl = QLabel(f"当前版本：v{__version__}（点击右侧检查更新，结果直接显示在这里）")
        self.update_status_lbl.setObjectName("SectionNote")
        self.update_status_lbl.setWordWrap(True)
        upd_layout.addWidget(self.update_status_lbl, 1)

        self.btn_install_update = QPushButton("立即下载更新")
        self.btn_install_update.setObjectName("SaveBtn")
        self.btn_install_update.setVisible(False)
        self.btn_install_update.clicked.connect(self._on_download_clicked)
        upd_layout.addWidget(self.btn_install_update)

        self.btn_check_update = QPushButton("检查更新")
        self.btn_check_update.clicked.connect(self.update_check_requested.emit)
        upd_layout.addWidget(self.btn_check_update)
        root.addWidget(self.update_box)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("取消")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_save = QPushButton("保存设置")
        btn_save.setObjectName("SaveBtn")
        btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(btn_save)
        root.addLayout(btn_row)

    def _build_api_tab(self) -> QWidget:
        page = QWidget()
        layout = QFormLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(11)

        # Translation provider selector
        prov_row = QHBoxLayout()
        self.provider_combo = QComboBox()
        for key in PROVIDER_ORDER:
            self.provider_combo.addItem(PROVIDER_LABELS.get(key, key), key)
        self.provider_combo.currentIndexChanged.connect(self._update_provider_hint)
        prov_row.addWidget(self.provider_combo, 1)

        self.btn_test_provider = QPushButton("测试当前服务")
        self.btn_test_provider.clicked.connect(self._on_test_provider)
        prov_row.addWidget(self.btn_test_provider)
        layout.addRow("翻译服务商：", prov_row)

        self.test_status_lbl = QLabel("")
        self.test_status_lbl.setObjectName("SectionNote")
        self.test_status_lbl.setWordWrap(True)
        layout.addRow("", self.test_status_lbl)

        # Gemini API key + model
        gkey_row = QHBoxLayout()
        self.gemini_key_edit = QLineEdit()
        self.gemini_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key_edit.setPlaceholderText("可选：仅使用 Gemini 翻译时需要填写")
        gkey_row.addWidget(self.gemini_key_edit, 1)

        self.btn_toggle_gemini_key = QPushButton("显示")
        self.btn_toggle_gemini_key.setFixedWidth(56)
        self.btn_toggle_gemini_key.clicked.connect(
            lambda: self._toggle_echo(self.gemini_key_edit, self.btn_toggle_gemini_key)
        )
        gkey_row.addWidget(self.btn_toggle_gemini_key)
        layout.addRow("Gemini API Key：", gkey_row)

        self.gemini_model_combo = QComboBox()
        self.gemini_model_combo.setEditable(True)
        self.gemini_model_combo.addItems(AVAILABLE_GEMINI_MODELS)
        layout.addRow("Gemini 模型：", self.gemini_model_combo)

        # Groq API key + models (also powers Whisper voice transcription)
        key_row = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("gsk_...（仅使用 Groq 翻译或语音转写时需要）")
        key_row.addWidget(self.key_edit, 1)

        self.btn_toggle_key = QPushButton("显示")
        self.btn_toggle_key.setFixedWidth(56)
        self.btn_toggle_key.clicked.connect(
            lambda: self._toggle_echo(self.key_edit, self.btn_toggle_key)
        )
        key_row.addWidget(self.btn_toggle_key)
        layout.addRow("Groq API Key：", key_row)

        self.translation_combo = QComboBox()
        self.translation_combo.setEditable(True)
        self.translation_combo.addItems(AVAILABLE_TRANSLATION_MODELS)
        layout.addRow("Groq 翻译模型：", self.translation_combo)

        self.whisper_combo = QComboBox()
        self.whisper_combo.setEditable(True)
        self.whisper_combo.addItems(AVAILABLE_WHISPER_MODELS)
        layout.addRow("云端 Whisper 模型：", self.whisper_combo)

        # Local offline ASR controls
        self.asr_provider_combo = QComboBox()
        for key in ASR_PROVIDER_ORDER:
            self.asr_provider_combo.addItem(ASR_PROVIDER_LABELS.get(key, key), key)
        layout.addRow("语音识别方式：", self.asr_provider_combo)

        model_dir_row = QHBoxLayout()
        self.local_model_dir_edit = QLineEdit()
        self.local_model_dir_edit.setPlaceholderText("留空默认使用 EXE 同目录 models 文件夹")
        model_dir_row.addWidget(self.local_model_dir_edit, 1)

        btn_browse_models = QPushButton("浏览…")
        btn_browse_models.clicked.connect(self._browse_local_models_dir)
        model_dir_row.addWidget(btn_browse_models)

        btn_refresh_models = QPushButton("刷新模型")
        btn_refresh_models.clicked.connect(lambda: self._refresh_local_models())
        model_dir_row.addWidget(btn_refresh_models)
        layout.addRow("本地模型目录：", model_dir_row)

        self.local_model_combo = QComboBox()
        layout.addRow("本地识别模型：", self.local_model_combo)

        self.local_model_status_lbl = QLabel("")
        self.local_model_status_lbl.setObjectName("SectionNote")
        self.local_model_status_lbl.setWordWrap(True)
        layout.addRow("", self.local_model_status_lbl)

        # Microphone device
        mic_row = QHBoxLayout()
        self.mic_combo = QComboBox()
        mic_row.addWidget(self.mic_combo, 1)
        btn_refresh_mic = QPushButton("刷新")
        btn_refresh_mic.clicked.connect(self._refresh_mics)
        mic_row.addWidget(btn_refresh_mic)
        layout.addRow("麦克风设备：", mic_row)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 120)
        self.timeout_spin.setSuffix(" 秒")
        layout.addRow("请求超时：", self.timeout_spin)

        return page

    def _build_hotkey_tab(self) -> QWidget:
        page = QWidget()
        layout = QFormLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        hk_row = QHBoxLayout()
        self.hotkey_edit = _HotkeyEdit()
        hk_row.addWidget(self.hotkey_edit, 1)
        self.btn_capture_hk = QPushButton("按键录制")
        self.btn_capture_hk.clicked.connect(lambda: self.hotkey_edit.set_capturing(True))
        hk_row.addWidget(self.btn_capture_hk)
        layout.addRow("全局快捷键：", hk_row)

        self.hotkey_hint_lbl = QLabel("")
        self.hotkey_hint_lbl.setObjectName("SectionNote")
        self.hotkey_hint_lbl.setWordWrap(True)
        self.hotkey_edit.hint_changed.connect(self._on_hotkey_hint)
        layout.addRow("", self.hotkey_hint_lbl)

        preset_row = QHBoxLayout()
        self.hotkey_preset_combo = QComboBox()
        self.hotkey_preset_combo.addItem("自定义（点击上方输入框直接按组合键）", "__custom__")
        for p in PRESET_HOTKEYS:
            suffix = "（推荐，不冲突）" if p == "Alt+Q" else ""
            self.hotkey_preset_combo.addItem(f"{p}{suffix}", p)
        self.hotkey_preset_combo.currentIndexChanged.connect(self._apply_preset_hotkey)
        preset_row.addWidget(self.hotkey_preset_combo, 1)
        layout.addRow("快捷预设：", preset_row)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("按一下开始录音，再按一下结束（推荐）", "toggle")
        self.mode_combo.addItem("按住说话，松开结束录音", "hold")
        layout.addRow("录音触发模式：", self.mode_combo)

        self.popup_near_cursor_cb = QCheckBox("弹窗贴近鼠标光标位置弹出（类似油猴气泡，推荐开启）")
        layout.addRow("", self.popup_near_cursor_cb)

        self.hotkey_auto_capture_cb = QCheckBox("按快捷键时自动抓取当前输入框中文并立即翻译（推荐开启）")
        layout.addRow("", self.hotkey_auto_capture_cb)

        self.hotkey_auto_record_cb = QCheckBox("按快捷键时自动开启麦克风录音（默认关闭，仅打开面板）")
        layout.addRow("", self.hotkey_auto_record_cb)

        self.include_orig_cb = QCheckBox("在翻译列表中保留「填入原中文」选项（快捷键 0）")
        layout.addRow("", self.include_orig_cb)

        self.auto_enter_cb = QCheckBox("选中译文回填后自动按回车发送（默认关闭）")
        layout.addRow("", self.auto_enter_cb)

        self.restore_clip_cb = QCheckBox("粘贴完成后自动恢复用户原本的剪贴板文本")
        layout.addRow("", self.restore_clip_cb)

        self.restore_delay_spin = QSpinBox()
        self.restore_delay_spin.setRange(50, 5000)
        self.restore_delay_spin.setSingleStep(50)
        self.restore_delay_spin.setSuffix(" ms")
        layout.addRow("剪贴板恢复延时：", self.restore_delay_spin)

        self.max_rec_spin = QSpinBox()
        self.max_rec_spin.setRange(5, 600)
        self.max_rec_spin.setSuffix(" 秒")
        layout.addRow("单次最长录音：", self.max_rec_spin)

        note = QLabel(
            "使用方式：在网页/聊天软件输入中文 → 按全局快捷键（已原生拦截 Alt+Space，不会再弹出浏览器菜单）→ 按 1–9 / F1–F12 直接替换原输入框。若 Alt+Space 被 PowerToys 等软件占用，可在上方「快捷预设」一键切换 Alt+Q 或 F9。"
        )
        note.setObjectName("SectionNote")
        note.setWordWrap(True)
        layout.addRow("", note)

        return page

    def _on_hotkey_hint(self, message: str, is_error: bool) -> None:
        if not message:
            return
        self.hotkey_hint_lbl.setText(message)
        color = "#fda4af" if is_error else "#5eead4"
        self.hotkey_hint_lbl.setStyleSheet(f"color:{color}; font-size:11px;")

    def _apply_preset_hotkey(self) -> None:
        preset = str(self.hotkey_preset_combo.currentData() or "").strip()
        if preset == "__custom__":
            self.hotkey_edit.set_capturing(True)
            return
        if preset:
            self.hotkey_edit.set_capturing(False)
            self.hotkey_edit.setText(preset)
            self._on_hotkey_hint(f"已选预设：{preset}（点底部「保存设置」生效）", False)

    def _build_languages_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.lang_table = QTableWidget(0, 4)
        self.lang_table.setHorizontalHeaderLabels(["启用", "语言代码", "中文名称", "母语名称"])
        self.lang_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.lang_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.lang_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.lang_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.lang_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.lang_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        layout.addWidget(self.lang_table, 1)

        add_row = QHBoxLayout()
        self.new_code_edit = QLineEdit()
        self.new_code_edit.setPlaceholderText("代码 (如 nl)")
        self.new_code_edit.setMaximumWidth(95)
        add_row.addWidget(self.new_code_edit)

        self.new_name_edit = QLineEdit()
        self.new_name_edit.setPlaceholderText("中文名 (如 荷兰语)")
        add_row.addWidget(self.new_name_edit, 1)

        self.new_native_edit = QLineEdit()
        self.new_native_edit.setPlaceholderText("母语名 (如 Nederlands)")
        add_row.addWidget(self.new_native_edit, 1)

        btn_add = QPushButton("添加语言")
        btn_add.clicked.connect(self._add_language)
        add_row.addWidget(btn_add)
        layout.addLayout(add_row)

        ops_row = QHBoxLayout()
        btn_up = QPushButton("上移")
        btn_up.clicked.connect(lambda: self._move_language(-1))
        ops_row.addWidget(btn_up)

        btn_down = QPushButton("下移")
        btn_down.clicked.connect(lambda: self._move_language(1))
        ops_row.addWidget(btn_down)

        btn_del = QPushButton("删除选中")
        btn_del.setObjectName("DangerBtn")
        btn_del.clicked.connect(self._remove_language)
        ops_row.addWidget(btn_del)

        ops_row.addStretch(1)

        btn_reset = QPushButton("恢复默认 12 语种")
        btn_reset.clicked.connect(self._reset_languages)
        ops_row.addWidget(btn_reset)
        layout.addLayout(ops_row)

        return page

    def set_update_status(
        self,
        message: str,
        *,
        kind: str = "info",
        release_info: object | None = None,
        busy: bool = False,
    ) -> None:
        """Render update check/download status inline inside Settings (never hidden behind it)."""
        self.update_status_lbl.setText(message)
        color = "#8b9bb4"
        if kind == "ok":
            color = "#5eead4"
        elif kind == "error":
            color = "#fda4af"
        elif kind == "accent":
            color = "#99f6e4"
        self.update_status_lbl.setStyleSheet(f"color:{color}; font-size:11px;")
        self._pending_release = release_info
        self.btn_install_update.setVisible(release_info is not None and not busy)
        self.btn_install_update.setEnabled(not busy)
        self.btn_check_update.setEnabled(not busy)

    def _on_download_clicked(self) -> None:
        if self._pending_release is not None:
            self.download_update_requested.emit(self._pending_release)

    def _load_values(self, cfg: AppConfig) -> None:
        pidx = self.provider_combo.findData(cfg.translation_provider)
        self.provider_combo.setCurrentIndex(pidx if pidx >= 0 else 0)
        self.gemini_key_edit.setText(cfg.gemini_api_key)
        self.gemini_model_combo.setCurrentText(cfg.gemini_model)
        self.key_edit.setText(cfg.groq_api_key)
        self.whisper_combo.setCurrentText(cfg.whisper_model)
        self.translation_combo.setCurrentText(cfg.translation_model)
        self.timeout_spin.setValue(cfg.request_timeout)
        self._update_provider_hint()

        asr_idx = self.asr_provider_combo.findData(cfg.asr_provider)
        self.asr_provider_combo.setCurrentIndex(asr_idx if asr_idx >= 0 else 0)
        self.local_model_dir_edit.setText(cfg.local_model_dir)
        self._refresh_local_models(selected=cfg.local_model_name)

        self._refresh_mics(selected=cfg.audio_device)

        self.hotkey_edit.setText(cfg.hotkey)
        p_idx = self.hotkey_preset_combo.findData(cfg.hotkey)
        self.hotkey_preset_combo.blockSignals(True)
        self.hotkey_preset_combo.setCurrentIndex(p_idx if p_idx >= 0 else 0)
        self.hotkey_preset_combo.blockSignals(False)
        idx = self.mode_combo.findData(cfg.hotkey_mode)
        self.mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.popup_near_cursor_cb.setChecked(cfg.popup_near_cursor)
        self.hotkey_auto_capture_cb.setChecked(cfg.hotkey_auto_capture)
        self.hotkey_auto_record_cb.setChecked(cfg.hotkey_auto_record)
        self.include_orig_cb.setChecked(cfg.include_original)
        self.auto_enter_cb.setChecked(cfg.auto_enter)
        self.restore_clip_cb.setChecked(cfg.restore_clipboard)
        self.restore_delay_spin.setValue(cfg.restore_clipboard_delay_ms)
        self.max_rec_spin.setValue(cfg.max_record_seconds)

        self._populate_language_table(cfg.languages)

    def _update_provider_hint(self) -> None:
        provider = str(self.provider_combo.currentData() or "google_free")
        if provider in ("google_free", "microsoft_free"):
            self.test_status_lbl.setText("该服务免 API Key，可直接使用或点右侧「测试当前服务」验证网络。")
            self.test_status_lbl.setStyleSheet("color:#8b9bb4;")
        elif provider == "gemini":
            self.test_status_lbl.setText("使用 Gemini API 一次 JSON 批量翻译，请在下方填写 Gemini API Key。")
            self.test_status_lbl.setStyleSheet("color:#8b9bb4;")
        else:
            self.test_status_lbl.setText("使用 Groq API 一次 JSON 批量翻译，请在下方填写 Groq API Key。")
            self.test_status_lbl.setStyleSheet("color:#8b9bb4;")

    def _browse_local_models_dir(self) -> None:
        start_dir = self.local_model_dir_edit.text().strip() or str(get_config_dir())
        picked = QFileDialog.getExistingDirectory(self, "选择本地语音模型目录", start_dir)
        if picked:
            self.local_model_dir_edit.setText(picked)
            self._refresh_local_models()

    def _refresh_local_models(self, selected: str | None = None) -> None:
        current = selected if selected is not None else str(self.local_model_combo.currentData() or "")
        custom_dir = self.local_model_dir_edit.text().strip()
        scan_dir = custom_dir if custom_dir else str(get_config_dir() / "models")
        models = discover_local_models(scan_dir)

        self.local_model_combo.clear()
        self.local_model_combo.addItem("自动选择最佳模型（优先 SenseVoice）", "")

        supported_count = 0
        for model in models:
            if model.supported:
                supported_count += 1
                self.local_model_combo.addItem(model.display_label(), model.name)
            else:
                self.local_model_combo.addItem(f"{model.name} [暂不支持]", model.name)

        if current:
            idx = self.local_model_combo.findData(current)
            if idx >= 0:
                self.local_model_combo.setCurrentIndex(idx)

        if supported_count > 0:
            names = "、".join(m.name for m in models if m.supported)
            self.local_model_status_lbl.setText(f"已在 {scan_dir} 检测到 {supported_count} 个可用本地模型：{names}")
            self.local_model_status_lbl.setStyleSheet("color:#5eead4; font-size:11px;")
        elif models:
            self.local_model_status_lbl.setText(f"目录 {scan_dir} 中有文件夹，但未识别出 ONNX 或 model.bin 模型文件。")
            self.local_model_status_lbl.setStyleSheet("color:#fda4af; font-size:11px;")
        else:
            self.local_model_status_lbl.setText(
                f"未在 {scan_dir} 检测到模型（可将 sensevoice / whisper-base / whisper-small 放入该目录，或点「浏览…」选择原目录）。"
            )
            self.local_model_status_lbl.setStyleSheet("color:#8b9bb4; font-size:11px;")

    def _refresh_mics(self, selected: str | None = None) -> None:
        current = selected if selected is not None else self.mic_combo.currentData()
        self.mic_combo.clear()
        self.mic_combo.addItem("系统默认麦克风", None)
        for name in list_input_devices():
            self.mic_combo.addItem(name, name)
        if current:
            idx = self.mic_combo.findData(current)
            if idx >= 0:
                self.mic_combo.setCurrentIndex(idx)

    @staticmethod
    def _toggle_echo(edit: QLineEdit, btn: QPushButton) -> None:
        if edit.echoMode() == QLineEdit.EchoMode.Password:
            edit.setEchoMode(QLineEdit.EchoMode.Normal)
            btn.setText("隐藏")
        else:
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            btn.setText("显示")

    def _on_test_provider(self) -> None:
        provider = str(self.provider_combo.currentData() or "google_free")
        gemini_key = self.gemini_key_edit.text().strip()
        gemini_model = self.gemini_model_combo.currentText().strip() or "gemini-2.5-flash"
        groq_key = self.key_edit.text().strip()
        groq_model = self.translation_combo.currentText().strip() or "openai/gpt-oss-20b"

        self.btn_test_provider.setEnabled(False)
        self.test_status_lbl.setText(f"正在测试 {PROVIDER_LABELS.get(provider, provider)}…")
        self.test_status_lbl.setStyleSheet("color:#cbd5e1;")

        def _worker() -> None:
            try:
                msg = self._translator.test_provider(
                    provider,
                    gemini_api_key=gemini_key,
                    gemini_model=gemini_model,
                    groq_api_key=groq_key,
                    groq_model=groq_model,
                    timeout=15,
                )
                self._test_result.emit(True, msg)
            except TranslationError as exc:
                self._test_result.emit(False, exc.message)
            except Exception as exc:
                self._test_result.emit(False, f"测试失败：{exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_test_result(self, ok: bool, message: str) -> None:
        self.btn_test_provider.setEnabled(True)
        self.test_status_lbl.setText(message)
        self.test_status_lbl.setStyleSheet("color:#5eead4;" if ok else "color:#fda4af;")

    def _populate_language_table(self, languages: list[LanguageItem]) -> None:
        self.lang_table.setRowCount(0)
        for lang in languages:
            self._append_language_row(lang)

    def _append_language_row(self, lang: LanguageItem) -> None:
        row = self.lang_table.rowCount()
        self.lang_table.insertRow(row)

        chk_item = QTableWidgetItem()
        chk_item.setFlags(
            Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        )
        chk_item.setCheckState(Qt.CheckState.Checked if lang.enabled else Qt.CheckState.Unchecked)
        self.lang_table.setItem(row, 0, chk_item)

        code_item = QTableWidgetItem(lang.code)
        code_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lang_table.setItem(row, 1, code_item)

        self.lang_table.setItem(row, 2, QTableWidgetItem(lang.name))
        self.lang_table.setItem(row, 3, QTableWidgetItem(lang.native_name))

    def _collect_languages(self) -> list[LanguageItem]:
        items: list[LanguageItem] = []
        seen: set[str] = set()
        for row in range(self.lang_table.rowCount()):
            chk = self.lang_table.item(row, 0)
            code_item = self.lang_table.item(row, 1)
            name_item = self.lang_table.item(row, 2)
            native_item = self.lang_table.item(row, 3)

            code = (code_item.text() if code_item else "").strip().lower()
            if not code or code in seen:
                continue
            seen.add(code)
            name = (name_item.text() if name_item else code).strip() or code
            native = (native_item.text() if native_item else name).strip() or name
            enabled = chk.checkState() == Qt.CheckState.Checked if chk else True
            items.append(LanguageItem(code=code, name=name, native_name=native, enabled=enabled))
        return items

    def _add_language(self) -> None:
        code = self.new_code_edit.text().strip().lower()
        name = self.new_name_edit.text().strip()
        native = self.new_native_edit.text().strip() or name
        if not code or not name:
            _show_top_dialog(
                self,
                QMessageBox.Icon.Warning,
                "信息不完整",
                "请填写语言代码（如 nl）和中文名称（如 荷兰语）。",
            )
            return
        existing = {lang.code for lang in self._collect_languages()}
        if code in existing:
            _show_top_dialog(
                self,
                QMessageBox.Icon.Warning,
                "语言已存在",
                f"语言代码 {code} 已在列表中。",
            )
            return
        self._append_language_row(LanguageItem(code=code, name=name, native_name=native, enabled=True))
        self.new_code_edit.clear()
        self.new_name_edit.clear()
        self.new_native_edit.clear()

    def _remove_language(self) -> None:
        row = self.lang_table.currentRow()
        if row >= 0:
            self.lang_table.removeRow(row)

    def _move_language(self, delta: int) -> None:
        row = self.lang_table.currentRow()
        if row < 0:
            return
        target = row + delta
        if target < 0 or target >= self.lang_table.rowCount():
            return
        langs = self._collect_languages()
        langs[row], langs[target] = langs[target], langs[row]
        self._populate_language_table(langs)
        self.lang_table.selectRow(target)

    def _reset_languages(self) -> None:
        self._populate_language_table([LanguageItem(**item) for item in DEFAULT_LANGUAGES])

    def _on_save(self) -> None:
        hotkey_raw = self.hotkey_edit.text().strip()
        try:
            parse_hotkey(hotkey_raw)
            hotkey_clean = format_hotkey_display(hotkey_raw)
        except ValueError as exc:
            self.tabs.setCurrentIndex(1)
            _show_top_dialog(self, QMessageBox.Icon.Warning, "快捷键无效", str(exc))
            return

        languages = self._collect_languages()
        if not any(lang.enabled for lang in languages):
            self.tabs.setCurrentIndex(2)
            _show_top_dialog(self, QMessageBox.Icon.Warning, "目标语言为空", "请至少启用一种目标语言。")
            return

        self._result_config = AppConfig(
            translation_provider=str(self.provider_combo.currentData() or "google_free"),
            gemini_api_key=self.gemini_key_edit.text().strip(),
            gemini_model=self.gemini_model_combo.currentText().strip() or "gemini-2.5-flash",
            groq_api_key=self.key_edit.text().strip(),
            asr_provider=str(self.asr_provider_combo.currentData() or "auto"),
            local_model_dir=self.local_model_dir_edit.text().strip(),
            local_model_name=str(self.local_model_combo.currentData() or ""),
            whisper_model=self.whisper_combo.currentText().strip() or "whisper-large-v3-turbo",
            whisper_language=self._config.whisper_language or "zh",
            translation_model=self.translation_combo.currentText().strip() or "openai/gpt-oss-20b",
            hotkey=hotkey_clean,
            hotkey_mode=str(self.mode_combo.currentData() or "toggle"),
            hotkey_auto_record=self.hotkey_auto_record_cb.isChecked(),
            hotkey_auto_capture=self.hotkey_auto_capture_cb.isChecked(),
            popup_near_cursor=self.popup_near_cursor_cb.isChecked(),
            include_original=self.include_orig_cb.isChecked(),
            auto_enter=self.auto_enter_cb.isChecked(),
            restore_clipboard=self.restore_clip_cb.isChecked(),
            restore_clipboard_delay_ms=self.restore_delay_spin.value(),
            audio_device=self.mic_combo.currentData(),
            audio_sample_rate=self._config.audio_sample_rate,
            max_record_seconds=self.max_rec_spin.value(),
            request_timeout=self.timeout_spin.value(),
            languages=languages,
        )
        self.accept()
