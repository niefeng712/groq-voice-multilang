"""Cohesive dark slate QSS theme for PySide6 floating selector and settings dialog."""

FLOATING_WINDOW_QSS = """
QWidget#FloatingRoot {
    background-color: #11161f;
    border: 1px solid #283244;
    border-radius: 14px;
}

QWidget#HeaderBar {
    background-color: #151b26;
    border-top-left-radius: 13px;
    border-top-right-radius: 13px;
    border-bottom: 1px solid #222b3a;
}

QLabel#AppTitle {
    color: #f1f5f9;
    font-size: 13px;
    font-weight: 600;
}

QLabel#TargetHint {
    color: #8b9bb4;
    font-size: 11px;
}

QPushButton#HeaderIconBtn {
    background-color: transparent;
    color: #94a3b8;
    border: none;
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
}
QPushButton#HeaderIconBtn:hover {
    background-color: #232d3f;
    color: #f1f5f9;
}

QFrame#RecordBar {
    background-color: #1c2433;
    border: 1px solid #2d3b52;
    border-radius: 10px;
}
QFrame#RecordBar[recording="true"] {
    background-color: #241920;
    border: 1px solid #7f2d3e;
}

QLabel#RecordStatus {
    color: #f1f5f9;
    font-size: 12px;
    font-weight: 600;
}

QLabel#RecordTimer {
    color: #cbd5e1;
    font-size: 12px;
    font-family: "Consolas", "Cascadia Mono", monospace;
}

QProgressBar#LevelMeter {
    background-color: #0f141c;
    border: none;
    border-radius: 3px;
    height: 6px;
}
QProgressBar#LevelMeter::chunk {
    background-color: #2dd4bf;
    border-radius: 3px;
}

QPushButton#PrimaryBtn {
    background-color: #0f766e;
    color: #f8fafc;
    border: 1px solid #14b8a6;
    border-radius: 7px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #0d9488;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #1e293b;
    border-color: #334155;
    color: #64748b;
}

QPushButton#RecordBtn {
    background-color: #be123c;
    color: #fff1f2;
    border: 1px solid #f43f5e;
    border-radius: 7px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#RecordBtn:hover {
    background-color: #e11d48;
}

QPushButton#SecondaryBtn {
    background-color: #1f2937;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 12px;
}
QPushButton#SecondaryBtn:hover {
    background-color: #2b384b;
    border-color: #475569;
}

QComboBox#ProviderCombo {
    background-color: #0c1017;
    color: #e2e8f0;
    border: 1px solid #2b384b;
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    min-width: 96px;
}
QComboBox#ProviderCombo:focus, QComboBox#ProviderCombo:hover {
    border-color: #14b8a6;
}
QComboBox#ProviderCombo QAbstractItemView {
    background-color: #151b26;
    color: #f1f5f9;
    selection-background-color: #0f766e;
    border: 1px solid #2b384b;
    font-size: 11px;
}

QPlainTextEdit#SourceEditor {
    background-color: #0c1017;
    color: #f1f5f9;
    border: 1px solid #263142;
    border-radius: 9px;
    padding: 8px 10px;
    font-size: 13px;
    selection-background-color: #0f766e;
}
QPlainTextEdit#SourceEditor:focus {
    border-color: #14b8a6;
}

QFrame#BannerBox {
    background-color: #182230;
    border: 1px solid #2a3a52;
    border-radius: 8px;
}
QFrame#BannerBox[kind="error"] {
    background-color: #2a161b;
    border: 1px solid #7f2936;
}
QFrame#BannerBox[kind="info"] {
    background-color: #132528;
    border: 1px solid #1d575c;
}
QLabel#BannerLabel {
    color: #e2e8f0;
    font-size: 12px;
}

QScrollArea#CardsScroll {
    background-color: transparent;
    border: none;
}
QWidget#CardsContainer {
    background-color: transparent;
}

QFrame#LangCard {
    background-color: #171e2b;
    border: 1px solid #253042;
    border-radius: 9px;
}
QFrame#LangCard:hover {
    background-color: #1e2838;
    border-color: #14b8a6;
}
QFrame#LangCard[original="true"] {
    background-color: #151c27;
    border: 1px solid #303b4e;
}
QFrame#LangCard[original="true"]:hover {
    background-color: #1d2636;
    border-color: #60a5fa;
}

QLabel#KeyBadge {
    background-color: #0d121a;
    color: #5eead4;
    border: 1px solid #263547;
    border-radius: 5px;
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 11px;
    font-weight: 700;
}
QLabel#KeyBadge[original="true"] {
    color: #93c5fd;
}

QLabel#LangName {
    color: #94a3b8;
    font-size: 11px;
    font-weight: 600;
}

QLabel#LangCode {
    color: #64748b;
    font-size: 10px;
    font-family: "Consolas", monospace;
}

QLabel#LangText {
    color: #f8fafc;
    font-size: 13px;
}

QWidget#FooterBar {
    background-color: #151b26;
    border-bottom-left-radius: 13px;
    border-bottom-right-radius: 13px;
    border-top: 1px solid #222b3a;
}

QCheckBox {
    color: #cbd5e1;
    font-size: 12px;
    spacing: 6px;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #475569;
    background-color: #0f141c;
}
QCheckBox::indicator:checked {
    background-color: #0d9488;
    border-color: #2dd4bf;
}

QLabel#FooterHint {
    color: #64748b;
    font-size: 11px;
}

QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #2f3b50;
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #475569;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""

SETTINGS_DIALOG_QSS = """
QDialog {
    background-color: #11161f;
    color: #e2e8f0;
    font-size: 12px;
}
QTabWidget::pane {
    border: 1px solid #263142;
    border-radius: 8px;
    background-color: #151b26;
    top: -1px;
}
QTabBar::tab {
    background-color: #11161f;
    color: #94a3b8;
    border: 1px solid transparent;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background-color: #151b26;
    color: #f1f5f9;
    border-color: #263142;
    border-bottom-color: #151b26;
}
QLabel {
    color: #cbd5e1;
}
QLabel#SectionNote {
    color: #8b9bb4;
    font-size: 11px;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: #0c1017;
    color: #f1f5f9;
    border: 1px solid #2b384b;
    border-radius: 6px;
    padding: 6px 8px;
    min-height: 20px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #14b8a6;
}
QComboBox QAbstractItemView {
    background-color: #151b26;
    color: #f1f5f9;
    selection-background-color: #0f766e;
    border: 1px solid #2b384b;
}
QTableWidget {
    background-color: #0c1017;
    color: #f1f5f9;
    border: 1px solid #263142;
    border-radius: 6px;
    gridline-color: #1e2838;
}
QHeaderView::section {
    background-color: #1a2230;
    color: #cbd5e1;
    border: none;
    border-bottom: 1px solid #263142;
    padding: 5px 8px;
    font-weight: 600;
}
QTableWidget::item:selected {
    background-color: #134e4a;
    color: #f8fafc;
}
QPushButton {
    background-color: #1f2937;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 12px;
}
QPushButton:hover {
    background-color: #2b384b;
}
QPushButton#SaveBtn {
    background-color: #0f766e;
    border-color: #14b8a6;
    color: #f8fafc;
    font-weight: 600;
}
QPushButton#SaveBtn:hover {
    background-color: #0d9488;
}
QPushButton#DangerBtn {
    background-color: #3f1820;
    border-color: #7f2936;
    color: #fecdd3;
}
QPushButton#DangerBtn:hover {
    background-color: #5b1d2b;
}
"""
