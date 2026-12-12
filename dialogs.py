#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""dialogs.py —— 校验计算器、序列帧编辑与关于对话框。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

import config
import protocol
import theme
import widgets
from PySide6.QtWidgets import QSizePolicy


def _value_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    label.setFont(theme.mono_font(14, bold=True))
    label.setStyleSheet("color:%s;" % theme.CURRENT["palette"]["accent"])
    return label


class ChecksumDialog(QDialog):
    def __init__(self, parent=None, initial_text: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("校验计算器")
        self.setModal(True)
        self.resize(640, 560)
        self._build()
        if initial_text:
            self.input_edit.setPlainText(initial_text)
        self._calculate()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)

        title = QLabel("校验计算器")
        title.setObjectName("BrandTitle")
        root.addWidget(title)
        sub = QLabel("粘贴一帧数据，选择算法与计算范围，验证帧尾或生成追加校验后的完整帧。")
        sub.setObjectName("Caption")
        sub.setWordWrap(True)
        root.addWidget(sub)

        self.input_edit = QPlainTextEdit()
        self.input_edit.setObjectName("SendEditor")
        self.input_edit.setPlaceholderText(
            "AA 55 01 02 03 04\n支持空格、逗号、0x 前缀与 // 注释")
        self.input_edit.setFont(theme.mono_font(13))
        self.input_edit.setMinimumHeight(120)
        self.input_edit.setSizePolicy(QSizePolicy.Expanding,
                                      QSizePolicy.Expanding)
        root.addWidget(self.input_edit)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.addWidget(widgets.field_label("校验算法"), 0, 0)
        grid.addWidget(widgets.field_label("字节序"), 0, 1)
        grid.addWidget(widgets.field_label("跳过帧头"), 0, 2)
        grid.addWidget(widgets.field_label("帧尾已含校验"), 0, 3)
        self.algo_combo = widgets.NoWheelComboBox()
        for key in protocol.CHECKSUM_ORDER:
            if key == "none":
                continue
            self.algo_combo.addItem(protocol.checksum_spec(key).label, key)
        self.algo_combo.setCurrentIndex(
            max(0, self.algo_combo.findData("crc16_modbus")))
        self.endian_combo = widgets.NoWheelComboBox()
        self.endian_combo.addItem("小端（低字节在前）", "little")
        self.endian_combo.addItem("大端（高字节在前）", "big")
        self.skip_spin = widgets.NoWheelSpinBox()
        self.skip_spin.setRange(0, 65535)
        self.skip_spin.setSuffix(" B")
        self.tail_spin = widgets.NoWheelSpinBox()
        self.tail_spin.setRange(0, 8)
        self.tail_spin.setSuffix(" B")
        grid.addWidget(self.algo_combo, 1, 0)
        grid.addWidget(self.endian_combo, 1, 1)
        grid.addWidget(self.skip_spin, 1, 2)
        grid.addWidget(self.tail_spin, 1, 3)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 1)
        grid.setColumnStretch(3, 1)
        root.addLayout(grid)

        preview = QFrame()
        preview.setObjectName("Preview")
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(12, 10, 12, 10)
        preview_layout.setSpacing(5)
        self.result_label = _value_label("")
        self.value_label = QLabel("")
        self.value_label.setObjectName("Caption")
        self.check_label = QLabel("")
        self.check_label.setObjectName("Caption")
        self.frame_edit = QPlainTextEdit()
        self.frame_edit.setReadOnly(True)
        self.frame_edit.setFixedHeight(84)
        self.frame_edit.setFont(theme.mono_font(12))
        self.frame_edit.setPlaceholderText("完整帧（含末尾校验字节）")
        self.frame_caption = QLabel("完整帧（含末尾校验字节）")
        self.frame_caption.setObjectName("FieldLabel")
        frame_row = QHBoxLayout()
        frame_row.setSpacing(6)
        frame_row.addWidget(self.frame_edit, 1)
        copy_frame = QPushButton("复制帧")
        copy_frame.setProperty("kind", "ghost")
        copy_frame.clicked.connect(self._copy_frame)
        frame_row.addWidget(copy_frame, 0, Qt.AlignBottom)
        preview_layout.addWidget(self.frame_caption)
        preview_layout.addLayout(frame_row)
        preview_layout.insertWidget(0, self.result_label)
        preview_layout.insertWidget(1, self.value_label)
        preview_layout.insertWidget(2, self.check_label)
        root.addWidget(preview)

        self.error_label = QLabel("")
        self.error_label.setObjectName("ErrorText")
        self.error_label.setWordWrap(True)
        root.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        copy_button = QPushButton("复制校验字节")
        copy_button.clicked.connect(self._copy_checksum)
        close_button = QPushButton("关闭")
        close_button.setProperty("kind", "primary")
        close_button.clicked.connect(self.accept)
        buttons.addWidget(copy_button)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

        self.input_edit.textChanged.connect(self._calculate)
        self.algo_combo.currentIndexChanged.connect(self._calculate)
        self.endian_combo.currentIndexChanged.connect(self._calculate)
        self.skip_spin.valueChanged.connect(self._calculate)
        self.tail_spin.valueChanged.connect(self._calculate)
        self._checksum = b""
        self._full_frame = b""

    def _calculate(self) -> None:
        self.error_label.setText("")
        try:
            data = protocol.parse_hex(self.input_edit.toPlainText())
        except protocol.ParseError as exc:
            self.error_label.setText("解析失败：%s" % exc)
            self.result_label.setText("—")
            self.value_label.setText("")
            self.check_label.setText("")
            self.frame_edit.setPlainText("")
            self._full_frame = b""
            self._checksum = b""
            return
        if not data:
            self.result_label.setText("请输入数据")
            self.value_label.setText("")
            self.check_label.setText("")
            self.frame_edit.setPlainText("")
            self._full_frame = b""
            self._checksum = b""
            return
        algo = self.algo_combo.currentData() or "crc16_modbus"
        endian = self.endian_combo.currentData() or "little"
        skip = self.skip_spin.value()
        tail = self.tail_spin.value()
        checksum = protocol.frame_checksum(data, algo, endian,
                                           skip=skip, tail=tail)
        self._checksum = checksum
        self.result_label.setText("校验字节  %s" % protocol.format_checksum_bytes(
            checksum))
        if len(checksum) == 2:
            self.value_label.setText("0x%04X" % int.from_bytes(
                checksum, "big" if endian == "big" else "little"))
        elif len(checksum) == 4:
            self.value_label.setText("0x%08X" % int.from_bytes(
                checksum, "big" if endian == "big" else "little"))
        else:
            self.value_label.setText("0x%02X" % checksum[0])
        if tail:
            available = len(data) - skip - tail
            if available <= 0:
                self.check_label.setText("✗ 帧长不足以包含帧尾校验")
                self.check_label.setStyleSheet("color:%s;" %
                                               theme.CURRENT["palette"]["red"])
            else:
                expected = data[len(data) - tail:]
                if expected == checksum:
                    self.check_label.setText("✓ 帧尾校验一致")
                    self.check_label.setStyleSheet(
                        "color:%s;" % theme.CURRENT["palette"]["green"])
                else:
                    self.check_label.setText(
                        "✗ 帧尾校验不一致（帧尾 %s，计算 %s）" % (
                            protocol.format_checksum_bytes(expected),
                            protocol.format_checksum_bytes(checksum)))
                    self.check_label.setStyleSheet(
                        "color:%s;" % theme.CURRENT["palette"]["red"])
        else:
            self.check_label.setText("")
        self.frame_caption.setText(
            "完整帧（替换帧尾校验）" if tail else "完整帧（含末尾校验字节）")
        if tail and len(data) >= tail:
            full = data[:len(data) - tail] + checksum
        else:
            full = data + checksum
        self._full_frame = full
        preview = protocol.format_checksum_bytes(full[:160])
        if len(full) > 160:
            preview += " …（共 %d B）" % len(full)
        self.frame_edit.setPlainText(preview)

    def _copy_checksum(self) -> None:
        from PySide6.QtWidgets import QApplication
        if self._checksum:
            QApplication.clipboard().setText(
                protocol.format_checksum_bytes(self._checksum))

    def _copy_frame(self) -> None:
        from PySide6.QtWidgets import QApplication
        if self._full_frame:
            QApplication.clipboard().setText(
                protocol.format_checksum_bytes(self._full_frame))


class FrameDialog(QDialog):
    """序列中单帧的编辑对话框。"""

    def __init__(self, parent=None, frame: dict | None = None,
                 index: int = 1, encoding: str = "utf-8",
                 default_algo: str = "crc16_modbus",
                 newline: str = "none", endian: str = "little") -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑发送帧")
        self.setModal(True)
        self.resize(640, 620)
        self._encoding = encoding
        self._newline = newline
        self._endian = endian
        self._default_algo = default_algo
        self._index = index
        self._result: dict | None = None
        self._build()
        if frame:
            self.name_edit.setText(frame.get("name", ""))
            mode = frame.get("mode", "HEX")
            idx = self.mode_combo.findData(mode)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
            self.content_edit.setPlainText(frame.get("text", ""))
            algo = frame.get("checksum", default_algo)
            idx = self.checksum_combo.findData(algo)
            if idx >= 0:
                self.checksum_combo.setCurrentIndex(idx)
            self.delay_spin.setValue(int(frame.get("delay_ms", 100)))
            self.repeat_spin.setValue(int(frame.get("repeat", 1)))
        else:
            self.name_edit.setText("帧 %d" % index)
            self.content_edit.setPlainText("")
        self._update_preview()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(9)

        title = QLabel("序列帧")
        title.setObjectName("BrandTitle")
        root.addWidget(title)
        sub = QLabel("按序发送时，每一帧独立选择格式与校验算法。")
        sub.setObjectName("Caption")
        root.addWidget(sub)

        row = QHBoxLayout()
        row.setSpacing(10)
        name_box = QVBoxLayout()
        name_box.setSpacing(4)
        name_box.addWidget(widgets.field_label("名称"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例如：读版本号")
        name_box.addWidget(self.name_edit)
        row.addLayout(name_box, 3)

        mode_box = QVBoxLayout()
        mode_box.setSpacing(4)
        mode_box.addWidget(widgets.field_label("数据格式"))
        self.mode_combo = widgets.NoWheelComboBox()
        for mode in protocol.MODE_ORDER:
            self.mode_combo.addItem(protocol.MODE_LABELS[mode], mode)
        self.mode_combo.setCurrentIndex(1)
        mode_box.addWidget(self.mode_combo)
        row.addLayout(mode_box, 2)

        checksum_box = QVBoxLayout()
        checksum_box.setSpacing(4)
        checksum_box.addWidget(widgets.field_label("追加校验"))
        self.checksum_combo = widgets.NoWheelComboBox()
        self.checksum_combo.addItem("不追加", "none")
        for key in protocol.CHECKSUM_ORDER:
            if key == "none":
                continue
            self.checksum_combo.addItem(protocol.checksum_spec(key).label, key)
        idx = self.checksum_combo.findData(self._default_algo)
        if idx >= 0:
            self.checksum_combo.setCurrentIndex(idx)
        checksum_box.addWidget(self.checksum_combo)
        row.addLayout(checksum_box, 3)
        root.addLayout(row)

        root.addWidget(widgets.field_label("帧内容"))
        self.content_edit = QPlainTextEdit()
        self.content_edit.setObjectName("SendEditor")
        self.content_edit.setFont(theme.mono_font(13))
        self.content_edit.setMinimumHeight(120)
        self.content_edit.setSizePolicy(QSizePolicy.Expanding,
                                       QSizePolicy.Expanding)
        root.addWidget(self.content_edit)

        timing = QHBoxLayout()
        timing.setSpacing(10)
        delay_box = QVBoxLayout()
        delay_box.setSpacing(4)
        delay_box.addWidget(widgets.field_label("发送后延时"))
        self.delay_spin = widgets.NoWheelSpinBox()
        self.delay_spin.setRange(0, 600000)
        self.delay_spin.setValue(100)
        self.delay_spin.setSuffix(" ms")
        delay_box.addWidget(self.delay_spin)
        timing.addLayout(delay_box, 1)
        repeat_box = QVBoxLayout()
        repeat_box.setSpacing(4)
        repeat_box.addWidget(widgets.field_label("本帧重复次数"))
        self.repeat_spin = widgets.NoWheelSpinBox()
        self.repeat_spin.setRange(1, 10000)
        self.repeat_spin.setValue(1)
        repeat_box.addWidget(self.repeat_spin)
        timing.addLayout(repeat_box, 1)
        timing.addStretch(1)
        root.addLayout(timing)

        preview = QFrame()
        preview.setObjectName("Preview")
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(12, 9, 12, 9)
        preview_layout.setSpacing(3)
        caption = QLabel("实际发送预览")
        caption.setObjectName("FieldLabel")
        self.preview_label = QLabel("—")
        self.preview_label.setFont(theme.mono_font(12))
        self.preview_label.setWordWrap(True)
        self.preview_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.error_label = QLabel("")
        self.error_label.setObjectName("ErrorText")
        self.error_label.setWordWrap(True)
        preview_layout.addWidget(caption)
        preview_layout.addWidget(self.preview_label)
        preview_layout.addWidget(self.error_label)
        preview.setMaximumHeight(124)
        root.addWidget(preview)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存帧")
        save.setProperty("kind", "primary")
        save.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.content_edit.textChanged.connect(self._update_preview)
        self.checksum_combo.currentIndexChanged.connect(self._update_preview)
        self._mode_changed()

    def _mode_changed(self) -> None:
        mode = self.mode_combo.currentData()
        placeholders = {
            protocol.MODE_HEX: "AA 55 01 02 0D 0A\n支持空格、逗号、0x 前缀与 // 注释",
            protocol.MODE_TEXT: "任意文本，例如：AT+VERSION?",
            protocol.MODE_DEC: "170 85 1 2（0..255）",
            protocol.MODE_BIN: "10101010 01010101",
        }
        self.content_edit.setPlaceholderText(placeholders.get(mode, ""))
        self._update_preview()

    def _build_bytes(self) -> bytes:
        mode = self.mode_combo.currentData()
        data = protocol.parse_payload(self.content_edit.toPlainText(), mode,
                                      self._encoding)
        if not data:
            raise protocol.ParseError("帧内容为空")
        algo = self.checksum_combo.currentData()
        if algo and algo != "none":
            data = protocol.append_checksum(data, algo, self._endian)
        if mode == protocol.MODE_TEXT:
            data += _newline_bytes(self._newline)
        return data

    def _update_preview(self) -> None:
        try:
            data = self._build_bytes()
        except protocol.ParseError as exc:
            self.preview_label.setText("—")
            self.error_label.setText(str(exc))
            return
        self.error_label.setText("")
        preview = protocol.format_checksum_bytes(data[:96])
        if len(data) > 96:
            preview += " …"
        self.preview_label.setText("%s\n共 %d 字节" % (preview, len(data)))

    def _accept(self) -> None:
        try:
            self._build_bytes()
        except protocol.ParseError as exc:
            self.error_label.setText(str(exc))
            return
        name = self.name_edit.text().strip() or ("帧 %d" % self._index)
        self._result = {
            "name": name,
            "mode": self.mode_combo.currentData(),
            "text": self.content_edit.toPlainText(),
            "checksum": self.checksum_combo.currentData(),
            "delay_ms": self.delay_spin.value(),
            "repeat": self.repeat_spin.value(),
        }
        self.accept()

    def result_data(self) -> dict | None:
        return self._result


def _newline_bytes(mode: str) -> bytes:
    return {"none": b"", "crlf": b"\r\n", "lf": b"\n", "cr": b"\r"}.get(mode, b"")


class AboutDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("关于 AITs Serial Studio")
        self.setModal(True)
        self.resize(560, 420)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(10)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(theme.make_app_icon().pixmap(56, 56))
        head.addWidget(logo)
        head_text = QVBoxLayout()
        head_text.setSpacing(2)
        title = QLabel(config.APP_NAME)
        title.setObjectName("BrandTitle")
        head_text.addWidget(title)
        version = QLabel("版本 %s · RS-485 / RS-422 / RS-232 帧收发工具" %
                         config.APP_VERSION)
        version.setObjectName("Caption")
        head_text.addWidget(version)
        author = QLabel("作者：Hengchen Tian (ilubimu)")
        author.setObjectName("Caption")
        head_text.addWidget(author)
        head.addLayout(head_text, 1)
        root.addLayout(head)
        root.addWidget(widgets.hline())

        description = QLabel(
            "面向嵌入式调试的串口工作台：帧级收发日志、多进制显示、"
            "校验和自动追加与验证、循环/序列/文件发送、实时计数与存盘。")
        description.setWordWrap(True)
        root.addWidget(description)

        shortcuts = QLabel(
            "快捷键\n"
            "Ctrl+Enter    发送当前帧\n"
            "F5            连接 / 断开\n"
            "Ctrl+K        清空日志\n"
            "Ctrl+S        保存日志\n"
            "Ctrl+L        聚焦发送编辑框")
        shortcuts.setFont(theme.mono_font(12))
        shortcuts.setStyleSheet(
            "background:%s;border:1px solid %s;border-radius:8px;"
            "padding:10px 12px;" % (theme.CURRENT["palette"]["input"],
                                    theme.CURRENT["palette"]["border"]))
        root.addWidget(shortcuts)

        features = QLabel(
            "支持：帧级收发日志 · 空闲/长度/结束符分帧 · CRC 校验与验证\n"
            "多进制显示与发送 · 循环/序列/文件发送 · 接收存盘 · DEMO 回环")
        features.setObjectName("Caption")
        features.setWordWrap(True)
        root.addWidget(features)

        tips = QLabel(
            "提示：没有硬件时可在端口列表选择 DEMO 虚拟回环，"
            "发送的数据会在约 15 ms 后回显，并每 2.5 s 收到一帧带 CRC16 的遥测数据。")
        tips.setObjectName("Caption")
        tips.setWordWrap(True)
        root.addWidget(tips)
        root.addStretch(1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("关闭")
        close.setProperty("kind", "primary")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        root.addLayout(bottom)
