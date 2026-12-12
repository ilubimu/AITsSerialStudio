#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""widgets.py —— 自绘开关、分段选择、统计卡、帧日志与提示条。"""

from __future__ import annotations

import os
import re

from PySide6.QtCore import (Property, QPoint, QPropertyAnimation, QRectF,
                            QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QAction, QColor, QFont, QFontMetricsF, QPainter,
                           QPen, QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (QAbstractScrollArea, QAbstractButton, QComboBox,
                               QDoubleSpinBox, QFrame, QGraphicsOpacityEffect,
                               QHBoxLayout, QLabel, QMenu, QPlainTextEdit,
                               QSizePolicy, QSpinBox, QToolButton, QVBoxLayout,
                               QWidget, QButtonGroup, QPushButton,
                               QApplication)

import protocol
import theme


# ---------------------------------------------------------------------------
# 数值/下拉控件：禁用滚轮改值，避免在滚动页面时误操作
# ---------------------------------------------------------------------------
def _forward_wheel_to_scroll_area(widget: QWidget, event) -> None:
    """把滚轮事件转给最近的滚动区域，让页面继续滚动而不是改值。"""
    event.ignore()
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QAbstractScrollArea):
        parent = parent.parentWidget()
    if parent is not None:
        QApplication.sendEvent(parent.viewport(), event)
        event.accept()


class NoWheelSpinBox(QSpinBox):
    """不响应滚轮改值；滚轮用于滚动所在页面。"""

    def wheelEvent(self, event) -> None:
        _forward_wheel_to_scroll_area(self, event)


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    def wheelEvent(self, event) -> None:
        _forward_wheel_to_scroll_area(self, event)


class NoWheelComboBox(QComboBox):
    """收起状态下不响应滚轮改值；弹出列表打开时仍可正常滚动。"""

    def wheelEvent(self, event) -> None:
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            _forward_wheel_to_scroll_area(self, event)


# ---------------------------------------------------------------------------
# 自定义开关
# ---------------------------------------------------------------------------
class Switch(QAbstractButton):
    def __init__(self, checked: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(38, 22)
        self._position = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"position", self)
        self._anim.setDuration(130)
        self.toggled.connect(self._on_toggled)

    def sizeHint(self) -> QSize:
        return QSize(38, 22)

    def _on_toggled(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._position)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def _get_position(self) -> float:
        return self._position

    def _set_position(self, value: float) -> None:
        self._position = value
        self.update()

    position = Property(float, _get_position, _set_position)

    def paintEvent(self, event) -> None:
        palette = theme.CURRENT["palette"]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        enabled = self.isEnabled()
        track = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = track.height() / 2.0
        off = QColor(palette["border_strong"])
        on = QColor(palette["accent"])
        if not enabled:
            off.setAlpha(120)
            on.setAlpha(120)
        color = QColor(
            int(on.red() * self._position + off.red() * (1 - self._position)),
            int(on.green() * self._position + off.green() * (1 - self._position)),
            int(on.blue() * self._position + off.blue() * (1 - self._position)))
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(track, radius, radius)
        knob_d = track.height() - 6.0
        knob_x = 3.0 + (track.width() - knob_d - 6.0) * self._position
        knob = QRectF(knob_x, (self.height() - knob_d) / 2.0, knob_d, knob_d)
        painter.setBrush(QColor("#FFFFFF") if enabled else QColor(200, 200, 200))
        painter.drawEllipse(knob)
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(palette["accent"]), 1.2,
                                Qt.DashLine))
            painter.drawRoundedRect(track.adjusted(-1, -1, 1, 1),
                                    radius + 1, radius + 1)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.toggle()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _ClickLabel(QLabel):
    clicked = Signal()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class SwitchRow(QWidget):
    """一行「文字 + 开关」，点击文字也能切换。"""

    toggled = Signal(bool)

    def __init__(self, text: str, checked: bool = False,
                 tooltip: str = "", parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.label = _ClickLabel(text)
        self.label.setObjectName("SwitchLabel")
        self.label.setCursor(Qt.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
            self.label.setToolTip(tooltip)
        self.switch = Switch(checked)
        self.switch.setToolTip(tooltip)
        self.label.clicked.connect(self.switch.toggle)
        layout.addWidget(self.label)
        layout.addStretch(1)
        layout.addWidget(self.switch)
        self.switch.toggled.connect(self.toggled)

    def isChecked(self) -> bool:
        return self.switch.isChecked()

    def setChecked(self, value: bool) -> None:
        self.switch.setChecked(value)


# ---------------------------------------------------------------------------
# 分段选择
# ---------------------------------------------------------------------------
class SegmentedControl(QWidget):
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("Segment")
        layout = QHBoxLayout(self.frame)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self._buttons: dict[str, QPushButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for label, key in options:
            button = QPushButton(label)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setToolTip(label)
            button.clicked.connect(
                lambda checked=False, k=key: self._on_clicked(k))
            self._group.addButton(button)
            self._buttons[key] = button
            layout.addWidget(button, 1)
        outer.addWidget(self.frame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        if current in self._buttons:
            self._buttons[current].setChecked(True)
        elif self._buttons:
            next(iter(self._buttons.values())).setChecked(True)
        self._current = current or next(iter(self._buttons), "")

    def current(self) -> str:
        return self._current

    def set_current(self, key: str, emit: bool = False) -> None:
        button = self._buttons.get(key)
        if button is None:
            return
        self._current = key
        if not button.isChecked():
            button.setChecked(True)
        if emit:
            self.changed.emit(key)

    def _on_clicked(self, key: str) -> None:
        if key == self._current:
            return
        self._current = key
        self.changed.emit(key)


# ---------------------------------------------------------------------------
# 统计卡
# ---------------------------------------------------------------------------
class StatCard(QFrame):
    reset_requested = Signal()

    def __init__(self, title: str, accent: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("StatCard")
        self.setMinimumHeight(92)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 10, 11)
        layout.setSpacing(11)

        bar = QFrame()
        bar.setFixedSize(3, 38)
        bar.setStyleSheet("background:%s;border-radius:1px;" % accent)
        layout.addWidget(bar)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(1)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("FieldLabel")
        column.addWidget(self.title_label)

        value_row = QHBoxLayout()
        value_row.setContentsMargins(0, 0, 0, 0)
        value_row.setSpacing(5)
        self.value_label = QLabel("0")
        self.value_label.setFont(theme.mono_font(23, bold=True))
        self.value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.unit_label = QLabel("")
        self.unit_label.setObjectName("Caption")
        value_row.addWidget(self.value_label)
        value_row.addWidget(self.unit_label, 0, Qt.AlignBottom)
        value_row.addStretch(1)
        column.addLayout(value_row)

        self.sub_label = QLabel("—")
        self.sub_label.setObjectName("Caption")
        column.addWidget(self.sub_label)
        layout.addLayout(column, 1)

        self.reset_button = QToolButton()
        self.reset_button.setText("↺")
        self.reset_button.setToolTip("清零该项")
        self.reset_button.setCursor(Qt.PointingHandCursor)
        self.reset_button.setFixedSize(24, 24)
        self.reset_button.clicked.connect(self.reset_requested)
        layout.addWidget(self.reset_button, 0, Qt.AlignTop)

    def set_value(self, text: str) -> None:
        self.value_label.setText(text)

    def set_unit(self, text: str) -> None:
        self.unit_label.setText(text)

    def set_sub(self, text: str) -> None:
        self.sub_label.setText(text)

    def set_accent(self, color: str) -> None:
        # 第一个子控件是色条
        bar = self.layout().itemAt(0).widget()
        if bar is not None:
            bar.setStyleSheet("background:%s;border-radius:1px;" % color)


# ---------------------------------------------------------------------------
# 帧日志
# ---------------------------------------------------------------------------
_FRAME_RE = re.compile(
    r"^(?:(\d{2}:\d{2}:\d{2}\.\d{3})  )?(RX|TX)  #(\d+)  +(\d+)B  +"
    r"([✓✗·⊕])  +(.*)$")
_SYSTEM_RE = re.compile(r"^(?:(\d{2}:\d{2}:\d{2}\.\d{3})  )?(──|⚠|✖)  +(.*)$")


class LogHighlighter:
    """轻量语法着色器；按行解析，20k 行也能流畅重绘。"""

    def __init__(self, document, colors: dict) -> None:
        from PySide6.QtGui import QSyntaxHighlighter

        class _Highlighter(QSyntaxHighlighter):
            def __init__(inner_self, doc):
                super().__init__(doc)
                inner_self.formats = {}
                inner_self.set_colors(colors)

            def set_colors(inner_self, colors):
                inner_self.colors = colors

                def fmt(color, bold=False):
                    f = QTextCharFormat()
                    f.setForeground(QColor(color))
                    if bold:
                        f.setFontWeight(QFont.DemiBold)
                    return f

                inner_self.formats = {
                    "ts": fmt(colors["ts"]),
                    "rx": fmt(colors["rx"], True),
                    "tx": fmt(colors["tx"], True),
                    "seq": fmt(colors["seq"]),
                    "len": fmt(colors["len"]),
                    "data": fmt(colors["data"]),
                    "ok": fmt(colors["ok"], True),
                    "bad": fmt(colors["bad"], True),
                    "none": fmt(colors["none"]),
                    "system": fmt(colors["system"]),
                    "warn": fmt(colors["warn"]),
                    "error": fmt(colors["error"]),
                }

            def highlightBlock(inner_self, text):
                m = _FRAME_RE.match(text)
                if m:
                    fmts = inner_self.formats
                    if m.start(1) >= 0:
                        inner_self.setFormat(m.start(1), m.end(1) - m.start(1),
                                             fmts["ts"])
                    direction = m.group(2)
                    inner_self.setFormat(m.start(2), 2,
                                         fmts["rx" if direction == "RX" else "tx"])
                    inner_self.setFormat(m.start(3), m.end(3) - m.start(3),
                                         fmts["seq"])
                    inner_self.setFormat(m.start(4), m.end(4) - m.start(4),
                                         fmts["len"])
                    check = m.group(5)
                    key = {"✓": "ok", "✗": "bad", "⊕": "tx"}.get(check, "none")
                    inner_self.setFormat(m.start(5), 1, fmts[key])
                    inner_self.setFormat(m.start(6), m.end(6) - m.start(6),
                                         fmts["data"])
                    return
                s = _SYSTEM_RE.match(text)
                if s:
                    fmts = inner_self.formats
                    if s.start(1) >= 0:
                        inner_self.setFormat(s.start(1), s.end(1) - s.start(1),
                                             fmts["ts"])
                    marker = s.group(2)
                    key = "system" if marker == "──" else (
                        "warn" if marker == "⚠" else "error")
                    inner_self.setFormat(s.start(2), s.end(2) - s.start(2),
                                         fmts[key])
                    inner_self.setFormat(s.start(3), s.end(3) - s.start(3),
                                         fmts[key])

        self.impl = _Highlighter(document)

    def set_colors(self, colors: dict) -> None:
        self.impl.set_colors(colors)
        self.impl.rehighlight()


class LogView(QPlainTextEdit):
    clear_requested = Signal()
    save_requested = Signal()

    MAX_BLOCKS = 20000

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("LogView")
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setMaximumBlockCount(self.MAX_BLOCKS)
        self.setPlaceholderText(
            "等待数据…\n\n连接串口后，接收到的每一帧会在这里逐行显示。\n"
            "也可以选择 DEMO 虚拟回环，无需硬件先体验完整功能。")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)
        self.setFont(theme.mono_font(14))
        self._autoscroll = True
        self._line_open = False
        self._colors = theme.log_colors("dark")
        self._highlighter = LogHighlighter(self.document(), self._colors)
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    # ---- 设置 --------------------------------------------------------------
    def set_autoscroll(self, enabled: bool) -> None:
        self._autoscroll = bool(enabled)

    def apply_theme(self, theme_name: str, font_px: int, wrap: bool) -> None:
        self._colors = theme.log_colors(theme_name)
        self._highlighter.set_colors(self._colors)
        font = theme.mono_font(font_px)
        self.setFont(font)
        metrics = QFontMetricsF(font)
        self.setTabStopDistance(metrics.horizontalAdvance(" ") * 4)
        self.setLineWrapMode(
            QPlainTextEdit.WidgetWidth if wrap else QPlainTextEdit.NoWrap)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff if wrap else Qt.ScrollBarAsNeeded)

    # ---- 追加 --------------------------------------------------------------
    def _cursor_at_end(self) -> QTextCursor:
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.End)
        return cursor

    def _scroll_end(self) -> None:
        if self._autoscroll:
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())

    def append_system(self, text: str) -> None:
        cursor = self._cursor_at_end()
        if self._line_open:
            cursor.insertText("\n")
        cursor.insertText(text)
        self._line_open = True
        self._scroll_end()

    def append_frames(self, lines: list[str], line_break: bool = True) -> None:
        if not lines:
            return
        omitted = 0
        if len(lines) > 900:
            omitted = len(lines) - 700
            lines = lines[-700:]
        if omitted:
            self.append_system(
                "⚠  显示限流：本批省略 %d 帧（计数与存盘不受影响）" % omitted)
        cursor = self._cursor_at_end()
        if line_break:
            if self._line_open:
                cursor.insertText("\n")
            cursor.insertText("\n".join(lines))
            self._line_open = True
        else:
            text = "".join(lines)
            if self._line_open and len(cursor.block().text()) > 1800:
                cursor.insertText("\n")
                self._line_open = False
            cursor.insertText(text)
            self._line_open = len(cursor.block().text()) < 1800
            if not self._line_open:
                cursor.insertText("\n")
        self._scroll_end()

    def clear_log(self) -> None:
        self.clear()
        self._line_open = False

    @property
    def line_count(self) -> int:
        return max(0, self.document().blockCount())

    # ---- 右键菜单 ----------------------------------------------------------
    def _show_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        copy_action = QAction("复制选中", self)
        copy_action.setEnabled(self.textCursor().hasSelection())
        copy_action.triggered.connect(self.copy)
        all_action = QAction("复制全部", self)
        all_action.triggered.connect(self._copy_all)
        clear_action = QAction("清空日志", self)
        clear_action.triggered.connect(self.clear_requested)
        save_action = QAction("保存日志…", self)
        save_action.triggered.connect(self.save_requested)
        menu.addAction(copy_action)
        menu.addAction(all_action)
        menu.addSeparator()
        menu.addAction(clear_action)
        menu.addAction(save_action)
        menu.exec(self.mapToGlobal(pos))

    def _copy_all(self) -> None:
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.document().toPlainText())


# ---------------------------------------------------------------------------
# 状态胶囊
# ---------------------------------------------------------------------------
class StatusPill(QLabel):
    def __init__(self, text: str = "● 未连接", parent=None) -> None:
        super().__init__(text, parent)
        self.setObjectName("StatusPill")
        self.setProperty("state", "off")
        self.setAlignment(Qt.AlignCenter)

    def set_state(self, state: str, text: str) -> None:
        self.setText(text)
        self.setProperty("state", state)
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()


# ---------------------------------------------------------------------------
# 文件拖放区
# ---------------------------------------------------------------------------
class DropZone(QFrame):
    clicked = Signal()
    file_dropped = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(96)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(2)
        self.icon_label = QLabel("⇩")
        self.icon_label.setObjectName("DropIcon")
        self.icon_label.setAlignment(Qt.AlignCenter)
        self.title_label = QLabel("点击选择文件，或直接拖入窗口")
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setStyleSheet("font-size:12px;")
        self.hint_label = QLabel("支持任意二进制/文本文件")
        self.hint_label.setObjectName("Caption")
        self.hint_label.setAlignment(Qt.AlignCenter)
        for widget in (self.icon_label, self.title_label, self.hint_label):
            widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            layout.addWidget(widget)
        self._path = ""

    @property
    def path(self) -> str:
        return self._path

    def set_file(self, path: str) -> None:
        self._path = path
        if path:
            self.title_label.setText(os.path.basename(path))
            try:
                size = protocol.human_bytes(os.path.getsize(path))
            except OSError:
                size = "?"
            self.hint_label.setText("%s · 点击可重新选择" % size)
        else:
            self.title_label.setText("点击选择文件，或直接拖入窗口")
            self.hint_label.setText("支持任意二进制/文本文件")

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag(True)

    def dragLeaveEvent(self, event) -> None:
        self._set_drag(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._set_drag(False)
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.file_dropped.emit(url.toLocalFile())
                event.acceptProposedAction()
                return
        super().dropEvent(event)

    def _set_drag(self, active: bool) -> None:
        self.setProperty("drag", "true" if active else "false")
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()


# ---------------------------------------------------------------------------
# Toast
# ---------------------------------------------------------------------------
class Toast(QLabel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(150)
        self._hiding = False
        self._anim.finished.connect(self._on_anim_finished)

    def show_message(self, text: str, kind: str = "info",
                     duration: int = 1800) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.setProperty("kind", kind)
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.setText(text)
        self.setFixedWidth(0)
        self.setMaximumWidth(680)
        self.adjustSize()
        if self.width() > 680:
            self.setFixedWidth(680)
        else:
            self.setFixedWidth(self.width())
        self.adjustSize()
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 64
        self.move(max(12, x), max(12, y))
        self.show()
        self.raise_()
        self._anim.stop()
        self._hiding = False
        self._effect.setOpacity(0.0)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(duration)

    def _fade_out(self) -> None:
        self._anim.stop()
        self._hiding = True
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()

    def _on_anim_finished(self) -> None:
        if self._hiding:
            self._hiding = False
            self.hide()


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def icon_button(text: str, tooltip: str, size: int = 28) -> QToolButton:
    button = QToolButton()
    button.setText(text)
    button.setToolTip(tooltip)
    button.setCursor(Qt.PointingHandCursor)
    button.setFixedSize(size, size)
    return button


def field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("FieldLabel")
    return label


def hline() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    return line
