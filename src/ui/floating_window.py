"""PySide6 floating popover for voice/text input and multilingual selection."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.config import LanguageItem
from src.translator import PROVIDER_ORDER
from src.ui.icon import create_app_icon
from src.ui.styles import FLOATING_WINDOW_QSS

_QUICK_PROVIDER_LABELS: dict[str, str] = {
    "google_free": "Google 免费",
    "microsoft_free": "微软免费",
    "gemini": "Gemini API",
    "groq": "Groq API",
}


class _TranslationCard(QFrame):
    """Clickable card representing one language option or the original Chinese text."""

    clicked = Signal(str, str)  # (lang_code, text)

    def __init__(
        self,
        index_label: str,
        lang_code: str,
        lang_name: str,
        native_name: str,
        text: str,
        is_original: bool = False,
        key_hint: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("LangCard")
        self.setProperty("original", "true" if is_original else "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lang_code = lang_code
        self._text = text

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)

        badge = QLabel(index_label)
        badge.setObjectName("KeyBadge")
        badge.setProperty("original", "true" if is_original else "false")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(28, 22)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)

        body = QVBoxLayout()
        body.setSpacing(3)

        meta = QHBoxLayout()
        meta.setSpacing(6)
        name_lbl = QLabel(lang_name)
        name_lbl.setObjectName("LangName")
        meta.addWidget(name_lbl)
        if native_name and native_name != lang_name:
            native_lbl = QLabel(f"· {native_name}")
            native_lbl.setObjectName("LangCode")
            meta.addWidget(native_lbl)
        elif not is_original:
            code_lbl = QLabel(lang_code.upper())
            code_lbl.setObjectName("LangCode")
            meta.addWidget(code_lbl)
        meta.addStretch(1)
        if key_hint:
            hint_lbl = QLabel(key_hint)
            hint_lbl.setObjectName("LangCode")
            meta.addWidget(hint_lbl)
        body.addLayout(meta)

        text_lbl = QLabel(text)
        text_lbl.setObjectName("LangText")
        text_lbl.setWordWrap(True)
        text_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        if lang_code == "ar":
            text_lbl.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            text_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        body.addWidget(text_lbl)

        layout.addLayout(body, 1)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._lang_code, self._text)
        super().mousePressEvent(event)


class FloatingWindow(QWidget):
    """Frameless selector popover (normal desktop stacking; never covers other apps)."""

    record_toggle_requested = Signal()
    cancel_record_requested = Signal()
    translate_requested = Signal(str)
    provider_changed = Signal(str)
    text_selected = Signal(str, str)  # (lang_code, text)
    auto_enter_toggled = Signal(bool)
    settings_requested = Signal()
    dismissed = Signal()

    def __init__(
        self,
        auto_enter: bool = False,
        include_original: bool = True,
        provider: str = "google_free",
    ) -> None:
        super().__init__(None)
        self.setWindowTitle("文本语音多语言")
        self.setWindowIcon(create_app_icon(False))
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.resize(480, 560)
        self.setMinimumWidth(420)
        self.setMaximumWidth(640)

        self._drag_offset: QPoint | None = None
        self._include_original = include_original
        self._current_source_text = ""
        self._quick_picks: dict[str, tuple[str, str]] = {}  # "1".."9" / "F1".."F12" / "0" -> (code, text)
        self._is_recording = False
        self._record_seconds = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._tick_timer)

        self._build_ui(auto_enter, provider)
        self.setStyleSheet(FLOATING_WINDOW_QSS)

    def _build_ui(self, auto_enter: bool, provider: str) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.root = QWidget(self)
        self.root.setObjectName("FloatingRoot")
        outer.addWidget(self.root)

        main_layout = QVBoxLayout(self.root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header bar (draggable)
        self.header = QWidget()
        self.header.setObjectName("HeaderBar")
        self.header.setFixedHeight(44)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(14, 0, 10, 0)
        header_layout.setSpacing(8)

        title = QLabel("文本语音多语言")
        title.setObjectName("AppTitle")
        header_layout.addWidget(title)

        self.target_hint = QLabel("")
        self.target_hint.setObjectName("TargetHint")
        self.target_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        header_layout.addWidget(self.target_hint, 1)

        btn_settings = QPushButton("设置")
        btn_settings.setObjectName("HeaderIconBtn")
        btn_settings.clicked.connect(self.settings_requested.emit)
        header_layout.addWidget(btn_settings)

        btn_close = QPushButton("×")
        btn_close.setObjectName("HeaderIconBtn")
        btn_close.setFixedWidth(28)
        btn_close.setToolTip("隐藏 (Esc)")
        btn_close.clicked.connect(self.hide_and_dismiss)
        header_layout.addWidget(btn_close)

        main_layout.addWidget(self.header)

        # Content body
        body = QVBoxLayout()
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(10)

        # Recording / action strip
        self.record_bar = QFrame()
        self.record_bar.setObjectName("RecordBar")
        self.record_bar.setProperty("recording", "false")
        rec_layout = QHBoxLayout(self.record_bar)
        rec_layout.setContentsMargins(10, 8, 10, 8)
        rec_layout.setSpacing(8)

        self.record_status = QLabel("待机（需要语音时再点「开始录音」）")
        self.record_status.setObjectName("RecordStatus")
        rec_layout.addWidget(self.record_status)

        self.level_meter = QProgressBar()
        self.level_meter.setObjectName("LevelMeter")
        self.level_meter.setRange(0, 100)
        self.level_meter.setValue(0)
        self.level_meter.setTextVisible(False)
        self.level_meter.setFixedWidth(74)
        rec_layout.addWidget(self.level_meter)

        self.record_timer = QLabel("00:00")
        self.record_timer.setObjectName("RecordTimer")
        rec_layout.addWidget(self.record_timer)

        rec_layout.addStretch(1)

        self.btn_cancel_rec = QPushButton("取消")
        self.btn_cancel_rec.setObjectName("SecondaryBtn")
        self.btn_cancel_rec.setVisible(False)
        self.btn_cancel_rec.clicked.connect(self.cancel_record_requested.emit)
        rec_layout.addWidget(self.btn_cancel_rec)

        self.btn_record = QPushButton("开始录音")
        self.btn_record.setObjectName("PrimaryBtn")
        self.btn_record.clicked.connect(self.record_toggle_requested.emit)
        rec_layout.addWidget(self.btn_record)

        body.addWidget(self.record_bar)

        # Editable Chinese text input
        editor_row = QVBoxLayout()
        editor_row.setSpacing(6)

        self.source_editor = QPlainTextEdit()
        self.source_editor.setObjectName("SourceEditor")
        self.source_editor.setPlaceholderText(
            "在此输入中文，或在任意网站输入框打完字后按 Alt+Space 自动抓取并翻译（Ctrl+Enter 重译）"
        )
        self.source_editor.setFixedHeight(78)
        self.source_editor.installEventFilter(self)
        editor_row.addWidget(self.source_editor)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)

        self.provider_combo = QComboBox()
        self.provider_combo.setObjectName("ProviderCombo")
        self.provider_combo.setToolTip("快速切换翻译服务（Google / 微软免费免 Key）")
        for key in PROVIDER_ORDER:
            self.provider_combo.addItem(_QUICK_PROVIDER_LABELS.get(key, key), key)
        self.set_provider(provider)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_combo_changed)
        action_row.addWidget(self.provider_combo)

        action_row.addStretch(1)

        self.btn_clear = QPushButton("清空")
        self.btn_clear.setObjectName("SecondaryBtn")
        self.btn_clear.clicked.connect(self._clear_all)
        action_row.addWidget(self.btn_clear)

        self.btn_translate = QPushButton("翻译 (Ctrl+Enter)")
        self.btn_translate.setObjectName("PrimaryBtn")
        self.btn_translate.clicked.connect(self._emit_translate)
        action_row.addWidget(self.btn_translate)
        editor_row.addLayout(action_row)

        body.addLayout(editor_row)

        # Inline status / error banner
        self.banner = QFrame()
        self.banner.setObjectName("BannerBox")
        self.banner.setProperty("kind", "info")
        self.banner.setVisible(False)
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(10, 7, 10, 7)
        banner_layout.setSpacing(8)

        self.banner_label = QLabel("")
        self.banner_label.setObjectName("BannerLabel")
        self.banner_label.setWordWrap(True)
        banner_layout.addWidget(self.banner_label, 1)

        self.banner_action_btn = QPushButton("打开设置")
        self.banner_action_btn.setObjectName("SecondaryBtn")
        self.banner_action_btn.setVisible(False)
        self.banner_action_btn.clicked.connect(self.settings_requested.emit)
        banner_layout.addWidget(self.banner_action_btn)

        body.addWidget(self.banner)

        # Scrollable translation cards
        self.scroll = QScrollArea()
        self.scroll.setObjectName("CardsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.cards_container = QWidget()
        self.cards_container.setObjectName("CardsContainer")
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 2, 0)
        self.cards_layout.setSpacing(7)
        self.cards_layout.addStretch(1)

        self.scroll.setWidget(self.cards_container)
        body.addWidget(self.scroll, 1)

        main_layout.addLayout(body, 1)

        # Footer bar
        footer = QWidget()
        footer.setObjectName("FooterBar")
        footer.setFixedHeight(40)
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(14, 0, 14, 0)

        self.auto_enter_checkbox = QCheckBox("填入后自动按回车发送")
        self.auto_enter_checkbox.setChecked(auto_enter)
        self.auto_enter_checkbox.toggled.connect(self.auto_enter_toggled.emit)
        footer_layout.addWidget(self.auto_enter_checkbox)

        footer_layout.addStretch(1)

        footer_hint = QLabel("1-9 / F1-F12 快选 · 0 原文 · Esc 关闭")
        footer_hint.setObjectName("FooterHint")
        footer_layout.addWidget(footer_hint)

        main_layout.addWidget(footer)

    def _on_provider_combo_changed(self) -> None:
        key = str(self.provider_combo.currentData() or "google_free")
        self.provider_changed.emit(key)

    def set_provider(self, provider: str) -> None:
        target = (provider or "google_free").strip().lower()
        idx = self.provider_combo.findData(target)
        if idx < 0:
            idx = 0
        self.provider_combo.blockSignals(True)
        self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.blockSignals(False)

    def _clear_all(self) -> None:
        self.source_editor.clear()
        self._current_source_text = ""
        self.clear_cards()
        self.hide_banner()
        self.source_editor.setFocus()

    def _emit_translate(self) -> None:
        text = self.source_editor.toPlainText().strip()
        if not text:
            self.show_banner("请先输入或录制中文内容。", kind="info")
            self.source_editor.setFocus()
            return
        self.translate_requested.emit(text)

    def _tick_timer(self) -> None:
        self._record_seconds += 0.2
        mins = int(self._record_seconds) // 60
        secs = int(self._record_seconds) % 60
        self.record_timer.setText(f"{mins:02d}:{secs:02d}")

    def _apply_target_hint(self, target_title: str) -> None:
        if target_title:
            trimmed = target_title if len(target_title) <= 22 else target_title[:21] + "…"
            self.target_hint.setText(f"目标：{trimmed}")
        else:
            self.target_hint.setText("")

    def update_target_hint(self, target_title: str) -> None:
        """Live-update the target window label in the header without moving/stealing focus."""
        self._apply_target_hint(target_title)

    def show_centered(self, target_title: str = "") -> None:
        """Show window smartly centered on the screen containing the cursor."""
        self._apply_target_hint(target_title)
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = geo.center().x() - self.width() // 2
            y = geo.center().y() - self.height() // 2
            x = max(geo.left() + 12, min(x, geo.right() - self.width() - 12))
            y = max(geo.top() + 12, min(y, geo.bottom() - self.height() - 12))
            self.move(x, y)

        self.show()
        self.raise_()
        self.activateWindow()

    def show_near_cursor(self, target_title: str = "") -> None:
        """Show popover neatly anchored near the mouse cursor like a Tampermonkey bubble."""
        self._apply_target_hint(target_title)
        cursor = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            # Offset slightly right/below cursor, clamp strictly inside screen bounds.
            x = cursor.x() + 18
            y = cursor.y() + 18
            if x + self.width() > geo.right() - 12:
                x = cursor.x() - self.width() - 18
            if y + self.height() > geo.bottom() - 12:
                y = cursor.y() - self.height() - 18
            x = max(geo.left() + 12, min(x, geo.right() - self.width() - 12))
            y = max(geo.top() + 12, min(y, geo.bottom() - self.height() - 12))
            self.move(x, y)

        self.show()
        self.raise_()
        self.activateWindow()

    def hide_and_dismiss(self) -> None:
        self.hide()
        self.dismissed.emit()

    def set_config_flags(
        self,
        auto_enter: bool,
        include_original: bool,
        provider: str | None = None,
    ) -> None:
        self.auto_enter_checkbox.blockSignals(True)
        self.auto_enter_checkbox.setChecked(auto_enter)
        self.auto_enter_checkbox.blockSignals(False)
        self._include_original = include_original
        if provider is not None:
            self.set_provider(provider)

    def set_recording_state(self, recording: bool) -> None:
        self._is_recording = recording
        self.record_bar.setProperty("recording", "true" if recording else "false")
        self.record_bar.style().unpolish(self.record_bar)
        self.record_bar.style().polish(self.record_bar)

        if recording:
            self._record_seconds = 0.0
            self.record_timer.setText("00:00")
            self._timer.start()
            self.record_status.setText("正在录音…")
            self.btn_record.setObjectName("RecordBtn")
            self.btn_record.setText("结束录音")
            self.btn_cancel_rec.setVisible(True)
            self.btn_translate.setEnabled(False)
            self.hide_banner()
        else:
            self._timer.stop()
            self.level_meter.setValue(0)
            self.record_status.setText("待机（需要语音时再点「开始录音」）")
            self.btn_record.setObjectName("PrimaryBtn")
            self.btn_record.setText("开始录音")
            self.btn_cancel_rec.setVisible(False)
            self.btn_translate.setEnabled(True)

        self.btn_record.style().unpolish(self.btn_record)
        self.btn_record.style().polish(self.btn_record)

    def set_audio_level(self, level: float) -> None:
        val = max(0, min(100, int(level * 100)))
        self.level_meter.setValue(val)

    def set_busy_status(self, message: str | None) -> None:
        if message:
            self.record_status.setText(message)
            self.btn_translate.setEnabled(False)
            self.btn_record.setEnabled(False)
            self.provider_combo.setEnabled(False)
        else:
            self.record_status.setText("正在录音…" if self._is_recording else "待机（需要语音时再点「开始录音」）")
            self.btn_translate.setEnabled(not self._is_recording)
            self.btn_record.setEnabled(True)
            self.provider_combo.setEnabled(True)

    def set_source_text(self, text: str) -> None:
        self._current_source_text = text.strip()
        self.source_editor.setPlainText(text)

    def show_banner(self, message: str, kind: str = "info", show_settings_btn: bool = False) -> None:
        self.banner.setProperty("kind", kind)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner_label.setText(message)
        self.banner_action_btn.setVisible(show_settings_btn)
        self.banner.setVisible(True)

    def hide_banner(self) -> None:
        self.banner.setVisible(False)

    def clear_cards(self) -> None:
        self._quick_picks.clear()
        while self.cards_layout.count() > 0:
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.cards_layout.addStretch(1)

    def populate_translations(
        self,
        source_text: str,
        languages: list[LanguageItem],
        translations: dict[str, str],
    ) -> None:
        self._current_source_text = source_text.strip()
        self._quick_picks.clear()

        while self.cards_layout.count() > 0:
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        card_index = 1
        for lang in languages:
            if not lang.enabled:
                continue
            code = lang.code.strip().lower()
            translated = translations.get(code, "").strip()
            if not translated:
                continue

            key_label = str(card_index)
            key_hint = ""
            if 1 <= card_index <= 9:
                self._quick_picks[str(card_index)] = (code, translated)
                self._quick_picks[f"F{card_index}"] = (code, translated)
            elif 10 <= card_index <= 12:
                self._quick_picks[f"F{card_index}"] = (code, translated)
                key_hint = f"F{card_index}"

            card = _TranslationCard(
                index_label=key_label,
                lang_code=code,
                lang_name=lang.name,
                native_name=lang.native_name,
                text=translated,
                is_original=False,
                key_hint=key_hint,
            )
            card.clicked.connect(self.text_selected.emit)
            self.cards_layout.addWidget(card)
            card_index += 1

        if self._include_original and self._current_source_text:
            self._quick_picks["0"] = ("zh", self._current_source_text)
            orig_card = _TranslationCard(
                index_label="0",
                lang_code="zh",
                lang_name="填入原中文",
                native_name="原文",
                text=self._current_source_text,
                is_original=True,
                key_hint="0",
            )
            orig_card.clicked.connect(self.text_selected.emit)
            self.cards_layout.addWidget(orig_card)

        self.cards_layout.addStretch(1)
        # Clear focus from the editor so pressing 1-9 / F1-F12 immediately picks & replaces in target app.
        self.source_editor.clearFocus()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _try_trigger_digit(self, key: int) -> bool:
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            digit = str(key - Qt.Key.Key_0)
            if digit in self._quick_picks:
                code, text = self._quick_picks[digit]
                self.text_selected.emit(code, text)
                return True
        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12:
            fk = f"F{key - Qt.Key.Key_F1 + 1}"
            if fk in self._quick_picks:
                code, text = self._quick_picks[fk]
                self.text_selected.emit(code, text)
                return True
        return False

    def eventFilter(self, watched, event) -> bool:  # type: ignore[no-untyped-def]
        if watched is self.source_editor and event.type() == event.Type.KeyPress:
            key_event: QKeyEvent = event
            mods = key_event.modifiers()
            if key_event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
                mods & Qt.KeyboardModifier.ControlModifier
            ):
                self._emit_translate()
                return True
            if Qt.Key.Key_F1 <= key_event.key() <= Qt.Key.Key_F12 and self._try_trigger_digit(
                key_event.key()
            ):
                return True
            if (mods & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier)) and self._try_trigger_digit(
                key_event.key()
            ):
                return True
            if key_event.key() == Qt.Key.Key_Escape:
                self.hide_and_dismiss()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.hide_and_dismiss()
            return

        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F12 and self._try_trigger_digit(key):
            return

        if not self.source_editor.hasFocus() and self._try_trigger_digit(key):
            return

        if event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier):
            if self._try_trigger_digit(key):
                return

        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.header.geometry().contains(
            event.position().toPoint()
        ):
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)
