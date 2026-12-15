"""Modern Qt stylesheet and programmatic application icon for ConvertKit."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPixmap

APP_STYLESHEET = """
QWidget {
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
    color: #1E293B;
    background-color: #F8FAFC;
}

QMainWindow {
    background-color: #F8FAFC;
}

QLabel#AppTitle {
    font-size: 20px;
    font-weight: 700;
    color: #0F172A;
    background: transparent;
}

QLabel#AppSubtitle {
    font-size: 12px;
    color: #64748B;
    background: transparent;
}

QLabel#SectionHeader {
    font-size: 13px;
    font-weight: 600;
    color: #334155;
    padding: 2px 0;
    background: transparent;
}

QFrame#Card {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
}

QListWidget {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}

QListWidget[dragActive="true"] {
    border: 2px dashed #2563EB;
    background-color: #EFF6FF;
}

QListWidget::item {
    padding: 8px 10px;
    border-radius: 6px;
    margin: 2px 0;
}

QListWidget::item:hover {
    background-color: #F1F5F9;
}

QListWidget::item:selected {
    background-color: #DBEAFE;
    color: #1D4ED8;
}

QPushButton {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
}

QPushButton:pressed {
    background-color: #E2E8F0;
}

QPushButton:disabled {
    background-color: #F1F5F9;
    color: #94A3B8;
    border-color: #E2E8F0;
}

QPushButton#PrimaryButton {
    background-color: #2563EB;
    color: #FFFFFF;
    border: 1px solid #2563EB;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #1D4ED8;
    border-color: #1D4ED8;
}

QPushButton#PrimaryButton:pressed {
    background-color: #1E40AF;
}

QPushButton#PrimaryButton:disabled {
    background-color: #93C5FD;
    border-color: #93C5FD;
    color: #FFFFFF;
}

QPushButton#DangerButton {
    color: #B91C1C;
    border-color: #FECACA;
    background-color: #FEF2F2;
}

QPushButton#DangerButton:hover {
    background-color: #FEE2E2;
    border-color: #FCA5A5;
}

QPushButton#ActionButton {
    text-align: left;
    padding: 10px 12px;
    border-radius: 8px;
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
}

QPushButton#ActionButton:hover {
    background-color: #EFF6FF;
    border-color: #93C5FD;
    color: #1D4ED8;
}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 6px 8px;
    min-height: 18px;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #2563EB;
}

QProgressBar {
    background-color: #E2E8F0;
    border: none;
    border-radius: 5px;
    height: 10px;
    text-align: center;
    font-size: 11px;
    color: transparent;
}

QProgressBar::chunk {
    background-color: #2563EB;
    border-radius: 5px;
}

QTabWidget::pane {
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    background-color: #FFFFFF;
    padding: 8px;
}

QTabBar::tab {
    background-color: #E2E8F0;
    color: #475569;
    padding: 7px 14px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
    font-weight: 500;
}

QTabBar::tab:selected {
    background-color: #FFFFFF;
    color: #0F172A;
    border: 1px solid #E2E8F0;
    border-bottom: none;
}

QGroupBox {
    font-weight: 600;
    color: #334155;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    margin-top: 10px;
    padding: 12px 10px 10px 10px;
    background-color: #FFFFFF;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    background-color: #FFFFFF;
}
"""


def create_app_icon() -> QIcon:
    """Return a clean application icon, preferring a bundled .ico if present."""
    ico_candidate = Path(__file__).resolve().parent.parent / "assets" / "convertkit.ico"
    if ico_candidate.exists():
        return QIcon(str(ico_candidate))

    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#2563EB"))
    grad.setColorAt(1.0, QColor("#1D4ED8"))
    painter.setBrush(grad)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, size - 8, size - 8, 14, 14)

    painter.setPen(QColor("#FFFFFF"))
    font = QFont("Segoe UI", 24, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "CK")
    painter.end()

    return QIcon(pixmap)
