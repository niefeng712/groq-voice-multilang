"""Programmatic tray and window icons rendered via QPainter (no external asset dependency)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap


def create_app_icon(recording: bool = False) -> QIcon:
    """Render a crisp app icon; turns crimson while actively recording."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        bg = QColor("#be123c") if recording else QColor("#0f766e")
        border = QColor("#fb7185") if recording else QColor("#2dd4bf")

        margin = max(1.0, size * 0.06)
        rect = QRectF(margin, margin, size - margin * 2, size - margin * 2)
        radius = size * 0.24

        painter.setBrush(bg)
        painter.setPen(QPen(border, max(1.0, size * 0.04)))
        painter.drawRoundedRect(rect, radius, radius)

        # Stylized three-bar voice waveform glyph.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#f8fafc"))

        bar_w = max(1.5, size * 0.11)
        gap = size * 0.11
        cx = size / 2.0
        cy = size / 2.0
        heights = (size * 0.28, size * 0.50, size * 0.28)
        offsets = (-(bar_w + gap), 0.0, bar_w + gap)
        for ox, bh in zip(offsets, heights):
            bar_rect = QRectF(cx + ox - bar_w / 2.0, cy - bh / 2.0, bar_w, bh)
            painter.drawRoundedRect(bar_rect, bar_w / 2.0, bar_w / 2.0)

        painter.end()
        icon.addPixmap(pixmap)
    return icon
