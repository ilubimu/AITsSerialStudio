#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""theme.py —— 深色/浅色主题、字体与程序图标。"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QIcon, QLinearGradient, QPainter, QPalette,
                           QPen, QPixmap)

DARK = {
    "background": "#0A0E14",
    "header1": "#101823",
    "header2": "#0B1118",
    "panel": "#0D131B",
    "card": "#131B25",
    "card_hover": "#17212D",
    "input": "#0A1017",
    "log": "#080C11",
    "border": "#233043",
    "border_strong": "#324258",
    "text": "#E8EEF6",
    "text_secondary": "#A9B7C9",
    "muted": "#6E8098",
    "accent": "#2DD4BF",
    "accent2": "#0EA5A0",
    "accent_soft": "rgba(45, 212, 191, 0.12)",
    "accent_text": "#04211D",
    "blue": "#7DD3FC",
    "amber": "#FBBF24",
    "red": "#F87171",
    "green": "#34D399",
    "scroll": "#2A374A",
    "scroll_hover": "#3B4D65",
    "hover": "#1A2532",
    "selection": "#1D4B48",
}

LIGHT = {
    "background": "#EDF1F6",
    "header1": "#FFFFFF",
    "header2": "#F7FAFC",
    "panel": "#EDF1F6",
    "card": "#FFFFFF",
    "card_hover": "#F6F9FC",
    "input": "#F3F6FA",
    "log": "#FFFFFF",
    "border": "#DFE7F0",
    "border_strong": "#C7D3E1",
    "text": "#0F1B2D",
    "text_secondary": "#445168",
    "muted": "#6B7C92",
    "accent": "#0F9D8F",
    "accent2": "#0B7A70",
    "accent_soft": "rgba(15, 157, 143, 0.10)",
    "accent_text": "#FFFFFF",
    "blue": "#0369A1",
    "amber": "#B45309",
    "red": "#DC2626",
    "green": "#059669",
    "scroll": "#C9D5E3",
    "scroll_hover": "#A9BACC",
    "hover": "#E8EFF7",
    "selection": "#CCF3EC",
}

PALETTES = {"dark": DARK, "light": LIGHT}

# 供自绘控件（开关、指示灯等）读取当前配色
CURRENT = {"name": "dark", "palette": DARK}


LOG_COLORS = {
    "dark": {
        "ts": "#5E718A", "rx": "#2DD4BF", "tx": "#7DD3FC",
        "seq": "#5E718A", "len": "#8395AC", "data": "#DCE6F2",
        "ok": "#34D399", "bad": "#F87171", "none": "#445469",
        "system": "#8AA0BA", "warn": "#FBBF24", "error": "#F87171",
        "info": "#7FB4D9",
    },
    "light": {
        "ts": "#7C8DA3", "rx": "#0F766E", "tx": "#0369A1",
        "seq": "#8394A8", "len": "#6B7C92", "data": "#1E293B",
        "ok": "#047857", "bad": "#DC2626", "none": "#B6C2D1",
        "system": "#5B7188", "warn": "#B45309", "error": "#DC2626",
        "info": "#2563EB",
    },
}


def log_colors(theme: str) -> dict:
    return LOG_COLORS.get(theme, LOG_COLORS["dark"])


_QSS = """
* {
    outline: none;
}
QWidget {
    color: ${text};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog {
    background: ${background};
}
QToolTip {
    background: ${card_hover};
    color: ${text};
    border: 1px solid ${border_strong};
    padding: 6px 8px;
    border-radius: 6px;
}
QFrame#Header {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 ${header1}, stop:1 ${header2});
    border-bottom: 1px solid ${border};
}
QLabel#BrandTitle {
    font-size: 18px;
    font-weight: 700;
    color: ${text};
}
QLabel#BrandSub {
    font-size: 11px;
    color: ${muted};
}
QLabel#SectionTitle {
    font-size: 13px;
    font-weight: 600;
    color: ${text};
}
QLabel#Caption {
    font-size: 11px;
    color: ${muted};
}
QLabel#FieldLabel {
    font-size: 11px;
    color: ${muted};
}
QLabel#AccentCaption {
    font-size: 11px;
    color: ${accent};
}
QLabel#SwitchLabel {
    font-size: 12px;
    color: ${text_secondary};
}
QLabel#SwitchLabel:disabled {
    color: ${muted};
}
QLabel#DropIcon {
    font-size: 22px;
    color: ${accent};
    background: transparent;
}
QLabel#Hint {
    font-size: 11px;
    color: ${muted};
}
QLabel#ErrorText {
    font-size: 11px;
    color: ${red};
}
QLabel#OkText {
    font-size: 11px;
    color: ${green};
}
QLabel#StatusPill {
    background: ${card};
    border: 1px solid ${border};
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    color: ${muted};
}
QLabel#StatusPill[state="on"] {
    background: ${accent_soft};
    border: 1px solid ${accent2};
    color: ${accent};
}
QLabel#StatusPill[state="demo"] {
    background: rgba(125, 211, 252, 0.12);
    border: 1px solid ${blue};
    color: ${blue};
}
QLabel#StatusPill[state="error"] {
    background: rgba(248, 113, 113, 0.12);
    border: 1px solid ${red};
    color: ${red};
}
QLabel#Badge {
    background: ${accent_soft};
    color: ${accent};
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 10px;
}
QFrame#Card {
    background: ${card};
    border: 1px solid ${border};
    border-radius: 12px;
}
QFrame#StatCard {
    background: ${card};
    border: 1px solid ${border};
    border-radius: 12px;
}
QFrame#StatCard:hover {
    border: 1px solid ${border_strong};
    background: ${card_hover};
}
QFrame#Preview {
    background: ${input};
    border: 1px solid ${border};
    border-radius: 8px;
}
QFrame#Divider {
    background: ${border};
    max-height: 1px;
    min-height: 1px;
}
QFrame#Segment {
    background: ${input};
    border: 1px solid ${border};
    border-radius: 9px;
}
QFrame#Segment QPushButton {
    background: transparent;
    border: none;
    color: ${muted};
    padding: 4px 6px;
    min-height: 18px;
    border-radius: 6px;
    font-size: 12px;
}
QFrame#Segment QPushButton:hover {
    color: ${text};
    background: ${hover};
}
QFrame#Segment QPushButton:checked {
    color: ${accent};
    background: ${accent_soft};
    font-weight: 600;
}
QFrame#DropZone {
    background: ${input};
    border: 1px dashed ${border_strong};
    border-radius: 10px;
}
QFrame#DropZone[drag="true"] {
    border: 1px dashed ${accent};
    background: ${accent_soft};
}
QFrame#DropZone:hover {
    border: 1px dashed ${accent2};
}
QFrame#Panel {
    background: ${panel};
}
QPushButton {
    background: ${card_hover};
    border: 1px solid ${border};
    border-radius: 8px;
    padding: 6px 13px;
    min-height: 20px;
    color: ${text_secondary};
    font-size: 12px;
}
QPushButton:hover {
    background: ${hover};
    border-color: ${border_strong};
    color: ${text};
}
QPushButton:pressed {
    background: ${border};
}
QPushButton:checked {
    background: ${accent_soft};
    border-color: ${accent2};
    color: ${accent};
}
QPushButton:disabled {
    color: ${muted};
    background: ${card};
    border-color: ${border};
}
QPushButton[kind="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 ${accent}, stop:1 ${accent2});
    border: none;
    color: ${accent_text};
    font-weight: 600;
    padding: 7px 14px;
}
QPushButton[kind="primary"]:hover {
    background: ${accent};
}
QPushButton[kind="primary"]:pressed {
    background: ${accent2};
}
QPushButton[kind="primary"]:disabled {
    background: ${border};
    color: ${muted};
}
QPushButton[kind="danger"] {
    background: rgba(248, 113, 113, 0.10);
    border: 1px solid rgba(248, 113, 113, 0.35);
    color: ${red};
}
QPushButton[kind="danger"]:hover {
    background: rgba(248, 113, 113, 0.18);
}
QPushButton[kind="ghost"] {
    background: transparent;
    border: 1px solid transparent;
    color: ${muted};
}
QPushButton[kind="ghost"]:hover {
    background: ${hover};
    color: ${text};
    border-color: ${border};
}
QPushButton[kind="send"] {
    min-height: 28px;
    font-size: 14px;
    font-weight: 600;
}
QToolButton {
    background: transparent;
    border: none;
    border-radius: 7px;
    color: ${muted};
    padding: 4px;
    font-size: 14px;
}
QToolButton:hover {
    background: ${hover};
    color: ${text};
}
QToolButton:pressed {
    background: ${border};
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: ${input};
    border: 1px solid ${border};
    border-radius: 8px;
    padding: 5px 9px;
    min-height: 19px;
    color: ${text};
    selection-background-color: ${accent2};
    selection-color: ${accent_text};
}
QComboBox {
    padding-right: 25px;
}
QComboBox QLineEdit {
    background: transparent;
    border: none;
    padding-right: 21px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 24px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url(${arrow_down});
    width: 15px;
    height: 9px;
}
QSpinBox, QDoubleSpinBox {
    padding-right: 22px;
}
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 19px;
    border: none;
    background: transparent;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 19px;
    border: none;
    background: transparent;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background: ${hover};
    border-radius: 4px;
}
QSpinBox::up-arrow {
    image: url(${arrow_up});
    width: 12px;
    height: 8px;
}
QSpinBox::down-arrow {
    image: url(${arrow_down});
    width: 12px;
    height: 8px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid ${accent2};
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    color: ${muted};
    background: ${card};
}
QLineEdit[readOnly="true"] {
    background: ${card};
}
QComboBox QAbstractItemView {
    background: ${card};
    border: 1px solid ${border_strong};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: ${accent_soft};
    selection-color: ${accent};
    outline: none;
}
QComboBox QAbstractItemView::item {
    min-height: 24px;
    padding: 2px 8px;
    border-radius: 5px;
}
QPlainTextEdit, QTextEdit {
    background: ${log};
    border: 1px solid ${border};
    border-radius: 10px;
    padding: 8px;
    color: ${text};
    selection-background-color: ${accent2};
    selection-color: ${accent_text};
}
QPlainTextEdit#SendEditor {
    background: ${input};
    border-radius: 10px;
}
QTabWidget::pane {
    border: none;
    background: transparent;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: ${muted};
    padding: 6px 12px;
    margin-right: 4px;
    border-radius: 7px;
    min-height: 18px;
}
QTabBar::tab:hover {
    color: ${text};
    background: ${hover};
}
QTabBar::tab:selected {
    color: ${accent};
    background: ${accent_soft};
    font-weight: 600;
}
QTableWidget {
    background: ${input};
    alternate-background-color: ${card};
    border: 1px solid ${border};
    border-radius: 9px;
    gridline-color: transparent;
    selection-background-color: ${accent_soft};
    selection-color: ${text};
}
QTableWidget::item {
    padding: 4px 6px;
    border: none;
}
QTableWidget::item:selected {
    background: ${accent_soft};
    color: ${text};
}
QHeaderView::section {
    background: ${card};
    color: ${muted};
    border: none;
    border-bottom: 1px solid ${border};
    padding: 5px 6px;
    font-size: 11px;
}
QTableCornerButton::section {
    background: ${card};
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 9px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: ${scroll};
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: ${scroll_hover};
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: transparent;
    height: 9px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: ${scroll};
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: ${scroll_hover};
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
}
QSplitter::handle {
    background: transparent;
}
QSplitter::handle:hover {
    background: ${accent_soft};
    border-radius: 3px;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QStatusBar {
    background: ${header2};
    border-top: 1px solid ${border};
    color: ${muted};
    font-size: 11px;
}
QStatusBar::item {
    border: none;
}
QProgressBar {
    background: ${input};
    border: none;
    border-radius: 3px;
    max-height: 6px;
    min-height: 6px;
    text-align: center;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 ${accent2}, stop:1 ${accent});
    border-radius: 3px;
}
QLabel#Toast {
    background: ${card_hover};
    color: ${text};
    border: 1px solid ${border_strong};
    border-radius: 9px;
    padding: 8px 16px;
    font-size: 12px;
}
QLabel#Toast[kind="success"] {
    border: 1px solid ${accent2};
    color: ${accent};
}
QLabel#Toast[kind="warn"] {
    border: 1px solid ${amber};
    color: ${amber};
}
QLabel#Toast[kind="error"] {
    border: 1px solid ${red};
    color: ${red};
}
QMenu {
    background: ${card};
    border: 1px solid ${border_strong};
    border-radius: 8px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 5px;
    color: ${text_secondary};
}
QMenu::item:selected {
    background: ${accent_soft};
    color: ${accent};
}
QMenu::separator {
    height: 1px;
    background: ${border};
    margin: 4px 6px;
}
"""


def asset_dir() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "assets"
    return Path(__file__).resolve().parent / "assets"


def build_qss(palette: dict, arrows: dict | None = None) -> str:
    qss = _QSS
    for key in sorted(palette, key=len, reverse=True):
        qss = qss.replace("${%s}" % key, palette[key])
    for key, path in (arrows or {}).items():
        qss = qss.replace("${%s}" % key, path)
    return qss


def build_palette(palette: dict) -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(palette["background"]))
    pal.setColor(QPalette.WindowText, QColor(palette["text"]))
    pal.setColor(QPalette.Base, QColor(palette["input"]))
    pal.setColor(QPalette.AlternateBase, QColor(palette["card"]))
    pal.setColor(QPalette.Text, QColor(palette["text"]))
    pal.setColor(QPalette.Button, QColor(palette["card"]))
    pal.setColor(QPalette.ButtonText, QColor(palette["text"]))
    pal.setColor(QPalette.ToolTipBase, QColor(palette["card_hover"]))
    pal.setColor(QPalette.ToolTipText, QColor(palette["text"]))
    pal.setColor(QPalette.Highlight, QColor(palette["accent2"]))
    pal.setColor(QPalette.HighlightedText, QColor(palette["accent_text"]))
    pal.setColor(QPalette.PlaceholderText, QColor(palette["muted"]))
    pal.setColor(QPalette.Light, QColor(palette["border_strong"]))
    pal.setColor(QPalette.Mid, QColor(palette["border"]))
    pal.setColor(QPalette.Dark, QColor(palette["scroll"]))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(palette["muted"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText,
                 QColor(palette["muted"]))
    return pal


def apply_theme(app, name: str) -> dict:
    palette = PALETTES.get(name, DARK)
    theme_name = name if name in PALETTES else "dark"
    CURRENT["name"] = theme_name
    CURRENT["palette"] = palette
    folder = asset_dir()
    arrows = {
        "arrow_down": (folder / ("arrow-down-%s.png" % theme_name)).as_posix(),
        "arrow_up": (folder / ("arrow-up-%s.png" % theme_name)).as_posix(),
    }
    app.setStyle("Fusion")
    app.setPalette(build_palette(palette))
    app.setStyleSheet(build_qss(palette, arrows))
    return palette


def make_app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_draw_logo(size))
    return icon


def _draw_logo(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    margin = max(1.0, size * 0.035)
    rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    radius = size * 0.24
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0.0, QColor("#2DD4BF"))
    grad.setColorAt(0.55, QColor("#14B8A6"))
    grad.setColorAt(1.0, QColor("#3B82F6"))
    painter.setPen(Qt.NoPen)
    painter.setBrush(grad)
    painter.drawRoundedRect(rect, radius, radius)

    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(255, 255, 255, 32),
                        max(1.0, size * 0.012)))
    painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)

    wave = [(0.16, 0.60), (0.31, 0.60), (0.31, 0.36), (0.45, 0.36),
            (0.45, 0.65), (0.59, 0.65), (0.59, 0.45), (0.84, 0.45)]
    pen = QPen(QColor("#F8FAFC"), max(1.4, size * 0.055))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    points = [QPointF(x * size, y * size) for x, y in wave]
    for start, end in zip(points, points[1:]):
        painter.drawLine(start, end)

    dot_r = max(1.2, size * 0.032)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#F8FAFC"))
    painter.drawEllipse(points[0], dot_r, dot_r)
    painter.drawEllipse(points[-1], dot_r, dot_r)
    painter.end()
    return pixmap


def ui_font(point_size: float = 9.5):
    from PySide6.QtGui import QFont
    font = QFont("Microsoft YaHei UI")
    font.setPointSizeF(point_size)
    return font


def mono_font(pixel_size: int = 14, bold: bool = False):
    from PySide6.QtGui import QFont
    font = QFont("Cascadia Mono")
    font.setStyleHint(QFont.Monospace)
    font.setPixelSize(max(8, int(pixel_size)))
    font.setBold(bold)
    return font
