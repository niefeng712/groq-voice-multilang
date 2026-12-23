"""PySide6 settings dialog for API keys, models, hotkey mode, and target languages."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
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
    AVAILABLE_TRANSLATION_MODELS,
    AVAILABLE_WHISPER_MODELS,
    DEFAULT_LANGUAGES,
    AppConfig,
    LanguageItem,
    get_config_path,
)
from src.groq_client import GroqAPIError, GroqClient
from src.hotkey import format_hotkey_display, parse_hotkey
from src.recorder import list_input_devices
from src.ui.icon import create_app_icon
from src.ui.styles import SETTINGS_DIALOG_QSS


class _HotkeyEdit(QLineEdit):
    """LineEdit that captures keyboard shortcuts directly when focused in capture mode."""

    def __init__(self, initial: str = "Alt+Space", parent: QWidget | None = None) -> None:
        super().__init__(initial, parent)
        self._capturing = False
        self.setPlaceholderText("例如：Alt+Space、Ctrl+Shift+V、F9")

    def set_capturing(self, enabled: bool) -> None:
        self._capturing = enabled
        if enabled:
            self.setFocus()
            self.setPlaceholderText("请按下你想设置的快捷键组合…（Esc 取消）")
        else:
            self.setPlaceholderText("例如：Alt+Space、Ctrl+Shift+V、F9")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._capturing:
            super().keyPressEvent(event)
            return

        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.set_capturing(False)
            return

        # Ignore lone modifier presses.
        if key in (
            Qt.Key.Key_Control,
            Qt.Key.Key_Shift,
            Qt.Key.Key_Alt,
            Qt.Key.Key_Meta,
            Qt.Key.Key_AltGr,
        ):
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
            parts.append(trigger)
            self.setText("+".join(parts))
            self.set_capturing(False)


class SettingsDialog(QDialog):
    """Modal settings dialog persisted via ConfigManager."""

    _test_result = Signal(bool, str)
    update_check_requested = Signal()

    def __init__(
        self,
        config: AppConfig,
        first_run: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置 · Groq 语音多语言")
        self.setWindowIcon(create_app_icon(False))
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Dialog
        )
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.resize(580, 540)
        self.setStyleSheet(SETTINGS_DIALOG_QSS)

        self._config = config
        self._result_config: AppConfig | None = None
        self._groq_client = GroqClient()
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
        root.setSpacing(12)

        if first_run:
            welcome = QLabel(
                "首次启动：请填入你的 Groq API Key（以 gsk_ 开头）。配置仅保存在本机，不会上传到代码仓库。"
            )
            welcome.setWordWrap(True)
            welcome.setStyleSheet(
                "background-color:#132528; border:1px solid #1d575c; border-radius:8px; padding:9px 12px; color:#ccfbf1;"
            )
            root.addWidget(welcome)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_api_tab(), "API 与模型")
        self.tabs.addTab(self._build_hotkey_tab(), "快捷键与回填")
        self.tabs.addTab(self._build_languages_tab(), "目标语言")
        root.addWidget(self.tabs, 1)

        path_note = QLabel(f"便携配置文件（位于 EXE 同目录，可随文件夹打包携带）：{get_config_path()}")
        path_note.setObjectName("SectionNote")
        path_note.setWordWrap(True)
        root.addWidget(path_note)

        btn_row = QHBoxLayout()
        ver_lbl = QLabel(f"当前版本：v{__version__}")
        ver_lbl.setObjectName("SectionNote")
        btn_row.addWidget(ver_lbl)

        btn_check_update = QPushButton("检查更新")
        btn_check_update.clicked.connect(self.update_check_requested.emit)
        btn_row.addWidget(btn_check_update)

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
        layout.setSpacing(12)

        # API Key row
        key_row = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("gsk_...")
        key_row.addWidget(self.key_edit, 1)

        self.btn_toggle_key = QPushButton("显示")
        self.btn_toggle_key.setFixedWidth(56)
        self.btn_toggle_key.clicked.connect(self._toggle_key_visibility)
        key_row.addWidget(self.btn_toggle_key)

        self.btn_test_key = QPushButton("测试连接")
        self.btn_test_key.clicked.connect(self._on_test_key)
        key_row.addWidget(self.btn_test_key)
        layout.addRow("Groq API Key：", key_row)

        self.test_status_lbl = QLabel("")
        self.test_status_lbl.setObjectName("SectionNote")
        self.test_status_lbl.setWordWrap(True)
        layout.addRow("", self.test_status_lbl)

        # Whisper model
        self.whisper_combo = QComboBox()
        self.whisper_combo.setEditable(True)
        self.whisper_combo.addItems(AVAILABLE_WHISPER_MODELS)
        layout.addRow("语音识别模型：", self.whisper_combo)

        # Translation model
        self.translation_combo = QComboBox()
        self.translation_combo.setEditable(True)
        self.translation_combo.addItems(AVAILABLE_TRANSLATION_MODELS)
        layout.addRow("翻译 LLM 模型：", self.translation_combo)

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

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("按一下开始录音，再按一下结束（推荐）", "toggle")
        self.mode_combo.addItem("按住说话，松开结束录音", "hold")
        layout.addRow("触发模式：", self.mode_combo)

        self.hotkey_auto_capture_cb = QCheckBox("按下全局快捷键时自动抓取当前输入框中文并立即翻译（推荐开启）")
        layout.addRow("", self.hotkey_auto_capture_cb)

        self.hotkey_auto_record_cb = QCheckBox("按下全局快捷键时自动开启麦克风录音（默认关闭，仅打开面板）")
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
            "提示：Alt+Space 若与某些系统菜单冲突，可改为 Ctrl+Shift+Space 或 F9。"
        )
        note.setObjectName("SectionNote")
        note.setWordWrap(True)
        layout.addRow("", note)

        return page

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

    def _load_values(self, cfg: AppConfig) -> None:
        self.key_edit.setText(cfg.groq_api_key)
        self.whisper_combo.setCurrentText(cfg.whisper_model)
        self.translation_combo.setCurrentText(cfg.translation_model)
        self.timeout_spin.setValue(cfg.request_timeout)

        self._refresh_mics(selected=cfg.audio_device)

        self.hotkey_edit.setText(cfg.hotkey)
        idx = self.mode_combo.findData(cfg.hotkey_mode)
        self.mode_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.hotkey_auto_capture_cb.setChecked(cfg.hotkey_auto_capture)
        self.hotkey_auto_record_cb.setChecked(cfg.hotkey_auto_record)
        self.include_orig_cb.setChecked(cfg.include_original)
        self.auto_enter_cb.setChecked(cfg.auto_enter)
        self.restore_clip_cb.setChecked(cfg.restore_clipboard)
        self.restore_delay_spin.setValue(cfg.restore_clipboard_delay_ms)
        self.max_rec_spin.setValue(cfg.max_record_seconds)

        self._populate_language_table(cfg.languages)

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

    def _toggle_key_visibility(self) -> None:
        if self.key_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_toggle_key.setText("隐藏")
        else:
            self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_toggle_key.setText("显示")

    def _on_test_key(self) -> None:
        key = self.key_edit.text().strip()
        if not key:
            self.test_status_lbl.setText("请先填入 Groq API Key。")
            self.test_status_lbl.setStyleSheet("color:#fda4af;")
            return

        self.btn_test_key.setEnabled(False)
        self.test_status_lbl.setText("正在验证 Groq 连接…")
        self.test_status_lbl.setStyleSheet("color:#cbd5e1;")

        def _worker() -> None:
            try:
                models = self._groq_client.test_api_key(key, timeout=15)
                msg = f"连接成功！可用模型数：{len(models)}"
                self._test_result.emit(True, msg)
            except GroqAPIError as exc:
                self._test_result.emit(False, exc.message)
            except Exception as exc:
                self._test_result.emit(False, f"测试失败：{exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_test_result(self, ok: bool, message: str) -> None:
        self.btn_test_key.setEnabled(True)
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
            QMessageBox.warning(self, "信息不完整", "请填写语言代码（如 nl）和中文名称（如 荷兰语）。")
            return
        existing = {lang.code for lang in self._collect_languages()}
        if code in existing:
            QMessageBox.warning(self, "语言已存在", f"语言代码 {code} 已在列表中。")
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
            QMessageBox.warning(self, "快捷键无效", str(exc))
            return

        languages = self._collect_languages()
        if not any(lang.enabled for lang in languages):
            self.tabs.setCurrentIndex(2)
            QMessageBox.warning(self, "目标语言为空", "请至少启用一种目标语言。")
            return

        self._result_config = AppConfig(
            groq_api_key=self.key_edit.text().strip(),
            whisper_model=self.whisper_combo.currentText().strip() or "whisper-large-v3-turbo",
            whisper_language=self._config.whisper_language or "zh",
            translation_model=self.translation_combo.currentText().strip() or "openai/gpt-oss-20b",
            hotkey=hotkey_clean,
            hotkey_mode=str(self.mode_combo.currentData() or "toggle"),
            hotkey_auto_record=self.hotkey_auto_record_cb.isChecked(),
            hotkey_auto_capture=self.hotkey_auto_capture_cb.isChecked(),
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
