#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""main_window.py —— AITs Serial Studio 主窗口。

布局：
    顶部：品牌、连接状态、工具
    统计：RX/TX 帧数与字节数（可单独/全部清零）
    主体：左侧串口/分帧/显示/校验/存盘，中间帧日志，右侧发送工作区
    底部：实时速率、运行时长、校验错误
"""

from __future__ import annotations

import datetime
import json
import os
import time
from pathlib import Path

from PySide6.QtCore import (QByteArray, QEvent, QSignalBlocker, Qt, QTimer,
                            QUrl)
from PySide6.QtGui import (QDesktopServices, QIntValidator, QKeySequence,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox,
                               QDialog, QFileDialog, QFrame, QHeaderView,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QSplitter,
                               QStackedWidget, QTableWidget, QTableWidgetItem,
                               QTabWidget, QToolButton, QVBoxLayout, QWidget,
                               QSpinBox)

import config
import dialogs
import protocol
import sender
import serial_link
import theme
import widgets

SHORT_CHECKSUM = {
    "none": "—", "sum8": "SUM8", "xor8": "XOR8", "lrc8": "LRC8",
    "sum16": "SUM16", "crc16_modbus": "MODBUS", "crc16_ccitt": "CCITT",
    "crc16_xmodem": "XMODEM", "crc32": "CRC32",
}

NEWLINE_OPTIONS = [("无", "none"), ("CRLF (\\r\\n)", "crlf"),
                   ("LF (\\n)", "lf"), ("CR (\\r)", "cr")]


def _newline_bytes(mode: str) -> bytes:
    return {"none": b"", "crlf": b"\r\n", "lf": b"\n", "cr": b"\r"}.get(mode, b"")


def _short_checksum(key: str) -> str:
    return SHORT_CHECKSUM.get(key, (key or "—").upper())


class RxSink:
    """接收数据落盘（追加写）。"""

    def __init__(self, path: str, text_mode: bool, line_mode: str = "HEX",
                 line_encoding: str = "utf-8",
                 line_timestamp: bool = True) -> None:
        self.path = Path(path)
        self.text_mode = text_mode
        self.line_mode = line_mode
        self.line_encoding = line_encoding
        self.line_timestamp = line_timestamp
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "ab")
        self.written = 0

    def write_raw(self, data: bytes) -> bool:
        try:
            self.handle.write(data)
            self.handle.flush()
            self.written += len(data)
            return True
        except OSError:
            return False

    def write_line(self, line: str) -> bool:
        data = (line + "\n").encode("utf-8")
        try:
            self.handle.write(data)
            self.written += len(data)
            return True
        except OSError:
            return False

    def flush(self) -> bool:
        try:
            self.handle.flush()
            return True
        except OSError:
            return False

    def close(self) -> None:
        try:
            self.handle.close()
        except OSError:
            pass


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = config.load_settings()
        self._loading = True
        self._closing = False

        self._link = serial_link.SerialLink(self)
        self._engine = sender.SendEngine(lambda: self._link, self)
        self._splitter = protocol.FrameSplitter()

        self._rx_frames = 0
        self._rx_bytes = 0
        self._tx_frames = 0
        self._tx_bytes = 0
        self._crc_errors = 0
        self._rx_rate = 0.0
        self._tx_rate = 0.0
        self._rx_frame_rate = 0.0
        self._tx_frame_rate = 0.0
        self._last_rx_bytes = 0
        self._last_tx_bytes = 0
        self._last_rx_frames = 0
        self._last_tx_frames = 0
        self._last_stat_time = time.monotonic()
        self._session_start = time.monotonic()

        self._paused = False
        self._paused_dropped = 0
        self._pending_lines: list[str] = []
        self._sink: RxSink | None = None
        self._busy_kind: str | None = None
        self._payload_ok = False
        self._port_signature = None
        self._sequence_frames: list[dict] = []
        self._recent: list[dict] = []
        self._display_mode = "HEX"
        self._encoding = "utf-8"
        self._theme_name = self.settings["display"]["theme"]
        self._delimiter_bytes = b"\r\n"

        self._create_timers()
        self._build_ui()
        self._wire_signals()
        self._refresh_ports(initial=True)
        self._load_settings()
        self._loading = False
        self._apply_theme(self._theme_name, initial=True)
        self._start_timers()
        self._restore_window()
        self._append_system(
            config.APP_SHORT + " 已就绪 · 选择串口连接，或用 DEMO 体验收发。")

    # ------------------------------------------------------------------
    # 定时器
    # ------------------------------------------------------------------
    def _create_timers(self) -> None:
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(40)
        self._ui_timer.timeout.connect(self._flush_ui)

        self._stats_timer = QTimer(self)
        self._stats_timer.setInterval(500)
        self._stats_timer.timeout.connect(self._update_stats)

        self._port_timer = QTimer(self)
        self._port_timer.setInterval(2500)
        self._port_timer.timeout.connect(lambda: self._refresh_ports(False))

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(800)
        self._save_timer.timeout.connect(self._save_now)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(150)
        self._preview_timer.timeout.connect(self._update_preview)

        self._rx_gap_timer = QTimer(self)
        self._rx_gap_timer.setSingleShot(True)
        self._rx_gap_timer.timeout.connect(self._on_rx_gap)

    def _start_timers(self) -> None:
        self._ui_timer.start()
        self._stats_timer.start()
        self._port_timer.start()

    # ------------------------------------------------------------------
    # 界面构建
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setWindowTitle("%s · RS-485 / RS-422 / RS-232 帧收发工具" %
                            config.APP_NAME)
        self.setWindowIcon(theme.make_app_icon())
        self.setMinimumSize(1220, 700)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(16, 13, 16, 9)
        body_layout.setSpacing(11)
        body_layout.addWidget(self._build_stats())

        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)
        self.splitter.addWidget(self._build_left())
        self.splitter.addWidget(self._build_center())
        self.splitter.addWidget(self._build_right())
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        body_layout.addWidget(self.splitter, 1)
        root.addWidget(body, 1)

        self._build_statusbar()
        self.toast = widgets.Toast(self)

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(66)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(18, 0, 14, 0)
        layout.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(theme.make_app_icon().pixmap(38, 38))
        logo.setFixedSize(38, 38)
        layout.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(1)
        title = QLabel(config.APP_SHORT)
        title.setObjectName("BrandTitle")
        subtitle = QLabel("RS-485 / RS-422 / RS-232 帧收发工作台")
        subtitle.setObjectName("BrandSub")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)

        self.status_pill = widgets.StatusPill("● 未连接")
        layout.addWidget(self.status_pill)

        self.checksum_tool_btn = QPushButton("校验工具")
        self.checksum_tool_btn.setProperty("kind", "ghost")
        self.checksum_tool_btn.setToolTip("打开校验和计算与验证工具")
        layout.addWidget(self.checksum_tool_btn)

        self.theme_btn = widgets.icon_button("☀", "切换到浅色主题")
        layout.addWidget(self.theme_btn)
        self.about_btn = widgets.icon_button("?", "关于与快捷键")
        self.about_btn.setStyleSheet("font-size:14px;font-weight:600;")
        layout.addWidget(self.about_btn)
        return header

    def _build_stats(self) -> QWidget:
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self.card_rx_frames = widgets.StatCard("RX 帧数", "#14B8A6")
        self.card_rx_frames.set_unit("帧")
        self.card_rx_frames.set_sub("↓ 0 帧/s")
        self.card_rx_bytes = widgets.StatCard("RX 字节", "#3B82F6")
        self.card_rx_bytes.set_unit("B")
        self.card_rx_bytes.set_sub("↓ 0 B/s")
        self.card_tx_frames = widgets.StatCard("TX 帧数", "#F59E0B")
        self.card_tx_frames.set_unit("帧")
        self.card_tx_frames.set_sub("↑ 0 帧/s")
        self.card_tx_bytes = widgets.StatCard("TX 字节", "#8B5CF6")
        self.card_tx_bytes.set_unit("B")
        self.card_tx_bytes.set_sub("↑ 0 B/s")
        for card in (self.card_rx_frames, self.card_rx_bytes,
                     self.card_tx_frames, self.card_tx_bytes):
            row.addWidget(card, 1)

        reset_box = QWidget()
        reset_box.setFixedWidth(100)
        reset_layout = QVBoxLayout(reset_box)
        reset_layout.setContentsMargins(0, 4, 0, 4)
        reset_layout.setSpacing(3)
        self.reset_all_btn = QPushButton("清零计数")
        self.reset_all_btn.setMinimumHeight(34)
        self.reset_all_btn.setToolTip("清零全部收发计数与运行时长")
        reset_caption = QLabel("随时清零")
        reset_caption.setObjectName("Caption")
        reset_caption.setAlignment(Qt.AlignCenter)
        reset_layout.addWidget(self.reset_all_btn)
        reset_layout.addWidget(reset_caption)
        reset_layout.addStretch(1)
        row.addWidget(reset_box)
        return container

    # ---- 左侧面板 -----------------------------------------------------
    def _build_left(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setObjectName("LeftScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(272)
        scroll.setMaximumWidth(390)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 5, 0)
        layout.setSpacing(11)

        layout.addWidget(self._build_serial_card())
        layout.addWidget(self._build_framing_card())
        layout.addWidget(self._build_display_card())
        layout.addWidget(self._build_rx_check_card())
        layout.addWidget(self._build_rx_save_card())
        layout.addStretch(1)
        scroll.setWidget(container)
        return scroll

    def _build_serial_card(self) -> QWidget:
        card, layout = self._card("串口连接", "RS-485 / RS-422 / RS-232")

        port_row = QWidget()
        port_layout = QHBoxLayout(port_row)
        port_layout.setContentsMargins(0, 0, 0, 0)
        port_layout.setSpacing(6)
        self.port_combo = widgets.NoWheelComboBox()
        self.port_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.port_combo.setMinimumContentsLength(10)
        self.port_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.refresh_btn = widgets.icon_button("⟳", "刷新串口列表")
        port_layout.addWidget(self.port_combo, 1)
        port_layout.addWidget(self.refresh_btn)
        layout.addWidget(self._field("端口", port_row))

        self.baud_combo = widgets.NoWheelComboBox()
        self.baud_combo.setEditable(True)
        self.baud_combo.setInsertPolicy(QComboBox.NoInsert)
        self.baud_combo.addItems(["9600", "19200", "38400", "57600", "115200",
                                  "230400", "460800", "921600", "1000000",
                                  "1500000", "2000000", "3000000"])
        self.baud_combo.setValidator(QIntValidator(1, 12000000, self))
        if self.baud_combo.lineEdit():
            self.baud_combo.lineEdit().setPlaceholderText("921600")
        layout.addWidget(self._field("波特率", self.baud_combo))

        self.databits_combo = self._combo(
            [("8", 8), ("7", 7), ("6", 6), ("5", 5)], 8)
        self.stopbits_combo = self._combo(
            [("1", 1), ("1.5", 1.5), ("2", 2)], 1)
        layout.addWidget(self._pair("数据位", self.databits_combo,
                                    "停止位", self.stopbits_combo))

        self.parity_combo = self._combo(
            [(label, key) for key, label in serial_link.PARITY_LABELS], "none")
        self.flow_combo = self._combo(
            [(label, key) for key, label in serial_link.FLOW_LABELS], "none")
        layout.addWidget(self._pair("校验位", self.parity_combo,
                                    "流控", self.flow_combo))

        lines_row = QWidget()
        lines_layout = QHBoxLayout(lines_row)
        lines_layout.setContentsMargins(0, 0, 0, 0)
        lines_layout.setSpacing(8)
        self.dtr_switch = widgets.SwitchRow(
            "DTR", False, "数据终端就绪；部分 RS-485 转换器用于方向控制")
        self.rts_switch = widgets.SwitchRow(
            "RTS", False, "请求发送；部分 RS-485 转换器用于收/发切换")
        lines_layout.addWidget(self.dtr_switch, 1)
        lines_layout.addWidget(self.rts_switch, 1)
        layout.addWidget(lines_row)

        self.connect_btn = QPushButton("连接串口")
        self.connect_btn.setProperty("kind", "primary")
        self.connect_btn.setMinimumHeight(34)
        self.connect_btn.setToolTip("F5")
        layout.addWidget(self.connect_btn)

        self.serial_hint = QLabel("参数修改需先断开连接 · F5 连接/断开")
        self.serial_hint.setObjectName("Hint")
        self.serial_hint.setWordWrap(True)
        layout.addWidget(self.serial_hint)
        return card

    def _build_display_card(self) -> QWidget:
        card, layout = self._card("显示设置", "编码与日志视图")
        self.encoding_combo = self._combo(
            [(protocol.ENCODINGS[key], key) for key in protocol.ENCODINGS],
            "utf-8")
        self.font_spin = widgets.NoWheelSpinBox()
        self.font_spin.setRange(10, 22)
        self.font_spin.setValue(14)
        self.font_spin.setSuffix(" px")
        layout.addWidget(self._pair("文本编码（收发共用）", self.encoding_combo,
                                    "数据字号", self.font_spin))

        grid = QWidget()
        grid_layout = QHBoxLayout(grid)
        grid_layout.setContentsMargins(0, 0, 0, 0)
        grid_layout.setSpacing(6)
        left = QVBoxLayout()
        left.setSpacing(6)
        right = QVBoxLayout()
        right.setSpacing(6)
        self.timestamp_switch = widgets.SwitchRow(
            "时间戳", True, "每帧显示毫秒级时间戳")
        self.autoscroll_switch = widgets.SwitchRow(
            "自动滚动", True, "有新帧时自动滚到底部")
        self.frame_newline_switch = widgets.SwitchRow(
            "每帧换行", True, "每帧结束后自动换行")
        self.wrap_switch = widgets.SwitchRow(
            "长行折行", True, "超长帧自动折行显示")
        left.addWidget(self.timestamp_switch)
        left.addWidget(self.frame_newline_switch)
        right.addWidget(self.autoscroll_switch)
        right.addWidget(self.wrap_switch)
        grid_layout.addLayout(left, 1)
        grid_layout.addLayout(right, 1)
        layout.addWidget(grid)

        hint = QLabel("接收日志最多保留 20,000 行，超出后自动丢弃最旧行。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return card

    def _build_framing_card(self) -> QWidget:
        card, layout = self._card("接收分帧", "决定每一帧的边界")
        self.framing_combo = widgets.NoWheelComboBox()
        for key, label in protocol.FRAMING_MODES.items():
            self.framing_combo.addItem(label, key)
        layout.addWidget(self._field("分帧方式", self.framing_combo))

        self.gap_spin = widgets.NoWheelSpinBox()
        self.gap_spin.setRange(2, 5000)
        self.gap_spin.setValue(25)
        self.gap_spin.setSuffix(" ms")
        self.max_frame_spin = widgets.NoWheelSpinBox()
        self.max_frame_spin.setRange(64, 1048576)
        self.max_frame_spin.setSingleStep(1024)
        self.max_frame_spin.setValue(16384)
        self.max_frame_spin.setSuffix(" B")
        self.gap_box = self._field("空闲阈值", self.gap_spin)
        self.max_frame_box = self._field("最大帧长", self.max_frame_spin)
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(9)
        row_layout.addWidget(self.gap_box, 1)
        row_layout.addWidget(self.max_frame_box, 1)
        layout.addWidget(row)

        self.length_spin = widgets.NoWheelSpinBox()
        self.length_spin.setRange(1, 1048576)
        self.length_spin.setValue(64)
        self.length_spin.setSuffix(" B")
        self.delimiter_edit = QLineEdit("0D 0A")
        self.delimiter_edit.setPlaceholderText("HEX，如 0D 0A")
        self.delimiter_edit.setFont(theme.mono_font(12))
        self.length_box = self._field("帧长度", self.length_spin)
        self.delimiter_box = self._field("结束符", self.delimiter_edit)
        row2 = QWidget()
        row2_layout = QHBoxLayout(row2)
        row2_layout.setContentsMargins(0, 0, 0, 0)
        row2_layout.setSpacing(9)
        row2_layout.addWidget(self.length_box, 1)
        row2_layout.addWidget(self.delimiter_box, 1)
        layout.addWidget(row2)

        self.include_delim_switch = widgets.SwitchRow(
            "保留结束符", True, "关闭后切帧时去掉结束符")
        layout.addWidget(self.include_delim_switch)

        self.framing_error = QLabel("")
        self.framing_error.setObjectName("ErrorText")
        self.framing_error.setWordWrap(True)
        layout.addWidget(self.framing_error)

        self.framing_hint = QLabel("")
        self.framing_hint.setObjectName("Hint")
        self.framing_hint.setWordWrap(True)
        layout.addWidget(self.framing_hint)
        return card

    def _build_rx_check_card(self) -> QWidget:
        card, layout = self._card("接收校验", "帧尾校验结果标记")
        self.rx_check_switch = widgets.SwitchRow(
            "启用帧尾校验", False, "对收到的每一帧验证帧尾校验字节")
        layout.addWidget(self.rx_check_switch)
        self.rx_algo_combo = self._combo(
            [(protocol.checksum_spec(k).label, k)
             for k in protocol.CHECKSUM_ORDER if k != "none"],
            "crc16_modbus")
        layout.addWidget(self._field("校验算法", self.rx_algo_combo))
        self.rx_endian_combo = self._combo(
            [("小端", "little"), ("大端", "big")], "little")
        self.rx_skip_spin = widgets.NoWheelSpinBox()
        self.rx_skip_spin.setRange(0, 255)
        self.rx_skip_spin.setSuffix(" B")
        layout.addWidget(self._pair("字节序", self.rx_endian_combo,
                                    "跳过帧头", self.rx_skip_spin))
        hint = QLabel("正确标 ✓，错误标 ✗；错误数量显示在底部状态栏。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return card

    def _build_rx_save_card(self) -> QWidget:
        card, layout = self._card("接收存盘", "边接收边写文件")
        self.rx_save_switch = widgets.SwitchRow(
            "自动保存接收数据", False, "接收到的数据实时追加写入文件")
        layout.addWidget(self.rx_save_switch)

        path_row = QWidget()
        path_layout = QHBoxLayout(path_row)
        path_layout.setContentsMargins(0, 0, 0, 0)
        path_layout.setSpacing(6)
        self.rx_path_edit = QLineEdit()
        self.rx_path_edit.setPlaceholderText("留空自动生成 logs/rx_时间戳.bin")
        self.rx_browse_btn = widgets.icon_button("…", "选择存盘文件")
        path_layout.addWidget(self.rx_path_edit, 1)
        path_layout.addWidget(self.rx_browse_btn)
        layout.addWidget(self._field("文件路径", path_row))

        self.rx_format_combo = self._combo(
            [("原始二进制 .bin", "bin"), ("文本帧 .txt", "text")], "bin")
        layout.addWidget(self._field("文件格式", self.rx_format_combo))

        bottom = QWidget()
        bottom_layout = QHBoxLayout(bottom)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(6)
        self.rx_open_dir_btn = QPushButton("打开目录")
        self.rx_open_dir_btn.setProperty("kind", "ghost")
        self.rx_size_label = QLabel("未启用")
        self.rx_size_label.setObjectName("Caption")
        self.rx_size_label.setWordWrap(True)
        bottom_layout.addWidget(self.rx_open_dir_btn)
        bottom_layout.addWidget(self.rx_size_label, 1)
        layout.addWidget(bottom)

        hint = QLabel("文件以追加方式写入；切换格式会自动更换扩展名。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return card

    # ---- 中间日志 -----------------------------------------------------
    def _build_center(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumWidth(430)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 11)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(7)
        title = QLabel("接收数据")
        title.setObjectName("SectionTitle")
        badge = QLabel("RX")
        badge.setObjectName("Badge")
        top.addWidget(title)
        top.addWidget(badge)
        top.addStretch(1)
        self.pause_btn = QPushButton("暂停")
        self.pause_btn.setCheckable(True)
        self.pause_btn.setProperty("kind", "ghost")
        self.pause_btn.setToolTip("暂停/恢复显示；接收与计数继续")
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setProperty("kind", "ghost")
        self.clear_btn.setToolTip("清空日志（Ctrl+K），计数保留")
        self.save_log_btn = QPushButton("保存")
        self.save_log_btn.setProperty("kind", "ghost")
        self.save_log_btn.setToolTip("保存日志为文本（Ctrl+S）")
        top.addWidget(self.pause_btn)
        top.addWidget(self.clear_btn)
        top.addWidget(self.save_log_btn)
        layout.addLayout(top)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        mode_label = widgets.field_label("显示进制")
        mode_row.addWidget(mode_label, 0, Qt.AlignVCenter)
        self.display_seg = widgets.SegmentedControl(
            [(protocol.MODE_LABELS[m], m) for m in protocol.MODE_ORDER], "HEX")
        mode_row.addWidget(self.display_seg, 1)
        layout.addLayout(mode_row)

        self.log = widgets.LogView()
        layout.addWidget(self.log, 1)

        bottom = QHBoxLayout()
        self.log_info = QLabel("显示 0 行 · 上限 20,000")
        self.log_info.setObjectName("Caption")
        bottom.addWidget(self.log_info)
        bottom.addStretch(1)
        self.pending_label = QLabel("")
        self.pending_label.setObjectName("Caption")
        bottom.addWidget(self.pending_label)
        layout.addLayout(bottom)
        return card

    # ---- 右侧发送 -----------------------------------------------------
    def _build_right(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        card.setMinimumWidth(392)
        card.setMaximumWidth(560)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("发送数据")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        self.send_busy_badge = QLabel("空闲")
        self.send_busy_badge.setObjectName("Badge")
        head.addWidget(self.send_busy_badge)
        head.addStretch(1)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setProperty("kind", "danger")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(self._stop_job)
        head.addWidget(self.stop_btn)
        layout.addLayout(head)

        self.send_tabs = QTabWidget()
        self.send_tabs.addTab(self._scroll_page(self._build_single_page()),
                              "单帧")
        self.send_tabs.addTab(self._scroll_page(self._build_sequence_page()),
                              "序列")
        self.send_tabs.addTab(self._scroll_page(self._build_file_page()),
                              "文件")
        layout.addWidget(self.send_tabs, 1)
        return card

    def _build_single_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 3, 2)
        layout.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(7)
        self.send_seg = widgets.SegmentedControl(
            [(protocol.MODE_LABELS[m], m) for m in protocol.MODE_ORDER], "HEX")
        self.checksum_btn = QPushButton("校验")
        self.checksum_btn.setProperty("kind", "ghost")
        self.checksum_btn.setFixedWidth(50)
        self.checksum_btn.setToolTip("用当前内容打开校验计算器")
        row.addWidget(self.send_seg, 1)
        row.addWidget(self.checksum_btn)
        layout.addLayout(row)

        self.send_editor = QPlainTextEdit()
        self.send_editor.setObjectName("SendEditor")
        self.send_editor.setFont(theme.mono_font(13))
        self.send_editor.setFixedHeight(112)
        self.send_editor.setPlaceholderText(
            "AA 55 01 02 0D 0A\n支持空格、逗号、0x 前缀与 // 注释")
        self.send_editor.installEventFilter(self)
        layout.addWidget(self.send_editor)

        self.send_error = QLabel("")
        self.send_error.setObjectName("ErrorText")
        self.send_error.setWordWrap(True)
        self.send_error.setVisible(False)
        layout.addWidget(self.send_error)

        preview = QFrame()
        preview.setObjectName("Preview")
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(10, 8, 10, 8)
        preview_layout.setSpacing(2)
        preview_head = QHBoxLayout()
        preview_caption = QLabel("发送预览")
        preview_caption.setObjectName("FieldLabel")
        self.preview_count = QLabel("")
        self.preview_count.setObjectName("Caption")
        preview_head.addWidget(preview_caption)
        preview_head.addStretch(1)
        preview_head.addWidget(self.preview_count)
        self.preview_label = QLabel("输入内容后显示实际字节")
        self.preview_label.setFont(theme.mono_font(11))
        self.preview_label.setWordWrap(True)
        self.preview_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.checksum_label = QLabel("未追加校验")
        self.checksum_label.setObjectName("AccentCaption")
        self.checksum_label.setWordWrap(True)
        preview_layout.addLayout(preview_head)
        preview_layout.addWidget(self.preview_label)
        preview_layout.addWidget(self.checksum_label)
        layout.addWidget(preview)

        checksum_head = QHBoxLayout()
        checksum_head.setSpacing(8)
        self.send_checksum_switch = widgets.SwitchRow(
            "自动追加校验", True, "在帧尾追加校验字节")
        self.send_algo_combo = self._combo(
            [(protocol.checksum_spec(k).label, k)
             for k in protocol.CHECKSUM_ORDER], "crc16_modbus")
        self.send_algo_combo.setMinimumWidth(142)
        checksum_head.addWidget(self.send_checksum_switch, 1)
        checksum_head.addWidget(self.send_algo_combo, 0)
        layout.addLayout(checksum_head)

        self.send_checksum_opts = QWidget()
        opts_layout = QHBoxLayout(self.send_checksum_opts)
        opts_layout.setContentsMargins(0, 0, 0, 0)
        opts_layout.setSpacing(9)
        self.send_endian_combo = self._combo(
            [("小端", "little"), ("大端", "big")], "little")
        self.send_skip_spin = widgets.NoWheelSpinBox()
        self.send_skip_spin.setRange(0, 65535)
        self.send_skip_spin.setSuffix(" B")
        opts_layout.addWidget(self._field("字节序", self.send_endian_combo), 1)
        opts_layout.addWidget(self._field("跳过帧头", self.send_skip_spin), 1)
        layout.addWidget(self.send_checksum_opts)

        self.send_text_opts = QWidget()
        text_layout = QHBoxLayout(self.send_text_opts)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(9)
        self.send_newline_combo = self._combo(NEWLINE_OPTIONS, "none")
        text_layout.addWidget(self._field("文本行尾", self.send_newline_combo), 1)
        self.send_encoding_hint = QLabel("文本编码：UTF-8")
        self.send_encoding_hint.setObjectName("Hint")
        text_layout.addWidget(self.send_encoding_hint, 1, Qt.AlignBottom)
        layout.addWidget(self.send_text_opts)

        self.send_loop_switch = widgets.SwitchRow(
            "循环发送", False, "按固定间隔重复发送当前帧")
        layout.addWidget(self.send_loop_switch)

        self.send_loop_opts = QWidget()
        loop_layout = QHBoxLayout(self.send_loop_opts)
        loop_layout.setContentsMargins(0, 0, 0, 0)
        loop_layout.setSpacing(9)
        self.send_interval_spin = widgets.NoWheelSpinBox()
        self.send_interval_spin.setRange(0, 600000)
        self.send_interval_spin.setValue(100)
        self.send_interval_spin.setSuffix(" ms")
        self.send_count_spin = widgets.NoWheelSpinBox()
        self.send_count_spin.setRange(0, 100000000)
        self.send_count_spin.setSpecialValueText("∞")
        self.send_count_spin.setValue(0)
        self.send_count_spin.setSuffix(" 次")
        loop_layout.addWidget(self._field("间隔", self.send_interval_spin), 1)
        loop_layout.addWidget(self._field("次数", self.send_count_spin), 1)
        layout.addWidget(self.send_loop_opts)

        self.send_btn = QPushButton("发送  Ctrl+Enter")
        self.send_btn.setProperty("kind", "primary")
        self.send_btn.setMinimumHeight(38)
        layout.addWidget(self.send_btn)

        self.loop_progress = QProgressBar()
        self.loop_progress.setTextVisible(False)
        self.loop_progress.setVisible(False)
        self.loop_progress_label = QLabel("")
        self.loop_progress_label.setObjectName("Caption")
        layout.addWidget(self.loop_progress)
        layout.addWidget(self.loop_progress_label)

        recent_row = QHBoxLayout()
        recent_row.setSpacing(6)
        recent_label = widgets.field_label("最近")
        recent_row.addWidget(recent_label)
        self.recent_combo = widgets.NoWheelComboBox()
        self.recent_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.recent_clear_btn = widgets.icon_button("⌫", "清空最近发送记录", 24)
        recent_row.addWidget(self.recent_combo, 1)
        recent_row.addWidget(self.recent_clear_btn)
        layout.addLayout(recent_row)

        tips = QFrame()
        tips.setObjectName("Preview")
        tips_layout = QVBoxLayout(tips)
        tips_layout.setContentsMargins(11, 9, 11, 9)
        tips_layout.setSpacing(3)
        tips_title = QLabel("小贴士")
        tips_title.setObjectName("FieldLabel")
        tips_layout.addWidget(tips_title)
        for text in (
                "Ctrl+Enter 发送当前帧，F5 连接/断开。",
                "接收日志右键可复制全部或保存为文本。",
                "帧尾校验开启后，结果以 ✓ / ✗ 标记。"):
            line = QLabel(text)
            line.setObjectName("Hint")
            line.setWordWrap(True)
            tips_layout.addWidget(line)
        layout.addWidget(tips)
        layout.addStretch(1)
        return page

    def _build_sequence_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 3, 2)
        layout.setSpacing(7)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.seq_add_btn = QPushButton("＋ 添加帧")
        self.seq_add_btn.setMinimumHeight(30)
        self.seq_import_btn = QPushButton("导入")
        self.seq_import_btn.setMinimumHeight(30)
        self.seq_export_btn = QPushButton("导出")
        self.seq_export_btn.setMinimumHeight(30)
        toolbar.addWidget(self.seq_add_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(self.seq_import_btn)
        toolbar.addWidget(self.seq_export_btn)
        layout.addLayout(toolbar)

        toolbar2 = QHBoxLayout()
        toolbar2.setSpacing(6)
        self.seq_edit_btn = QPushButton("编辑")
        self.seq_delete_btn = QPushButton("删除")
        self.seq_up_btn = QPushButton("上移")
        self.seq_down_btn = QPushButton("下移")
        for button in (self.seq_edit_btn, self.seq_delete_btn,
                       self.seq_up_btn, self.seq_down_btn):
            button.setMinimumHeight(28)
            toolbar2.addWidget(button)
        toolbar2.addStretch(1)
        self.seq_count_label = QLabel("共 0 帧")
        self.seq_count_label.setObjectName("Caption")
        toolbar2.addWidget(self.seq_count_label)
        layout.addLayout(toolbar2)

        self.seq_table = QTableWidget(0, 6)
        self.seq_table.setHorizontalHeaderLabels(
            ["#", "名称", "格式", "内容", "校验", "延时ms"])
        self.seq_table.verticalHeader().setVisible(False)
        self.seq_table.verticalHeader().setDefaultSectionSize(28)
        self.seq_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.seq_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.seq_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.seq_table.setAlternatingRowColors(True)
        self.seq_table.setShowGrid(False)
        header = self.seq_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.seq_table.setColumnWidth(0, 30)
        self.seq_table.setColumnWidth(1, 80)
        self.seq_table.setColumnWidth(2, 54)
        self.seq_table.setColumnWidth(4, 78)
        self.seq_table.setColumnWidth(5, 60)
        self.seq_table.setMinimumHeight(176)
        self.seq_table.setMaximumHeight(236)
        layout.addWidget(self.seq_table)

        settings_row = QHBoxLayout()
        settings_row.setSpacing(9)
        self.seq_loops_spin = widgets.NoWheelSpinBox()
        self.seq_loops_spin.setRange(0, 100000000)
        self.seq_loops_spin.setSpecialValueText("∞")
        self.seq_loops_spin.setValue(1)
        self.seq_loops_spin.setSuffix(" 轮")
        self.seq_round_gap_spin = widgets.NoWheelSpinBox()
        self.seq_round_gap_spin.setRange(0, 600000)
        self.seq_round_gap_spin.setValue(200)
        self.seq_round_gap_spin.setSuffix(" ms")
        settings_row.addWidget(self._field("循环轮数", self.seq_loops_spin), 1)
        settings_row.addWidget(self._field("轮间间隔",
                                           self.seq_round_gap_spin), 1)
        layout.addLayout(settings_row)

        self.seq_start_btn = QPushButton("按序开始发送")
        self.seq_start_btn.setProperty("kind", "primary")
        self.seq_start_btn.setMinimumHeight(36)
        layout.addWidget(self.seq_start_btn)

        self.seq_progress = QProgressBar()
        self.seq_progress.setTextVisible(False)
        self.seq_progress.setVisible(False)
        self.seq_progress_label = QLabel("尚未开始")
        self.seq_progress_label.setObjectName("Caption")
        layout.addWidget(self.seq_progress)
        layout.addWidget(self.seq_progress_label)

        hint = QLabel("每帧的“发送后延时”决定节奏；轮间间隔在每轮最后一帧后生效。"
                      "校验字节序沿用单帧页设置。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _build_file_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 3, 2)
        layout.setSpacing(8)

        self.file_zone = widgets.DropZone()
        self.file_zone.setMinimumHeight(92)
        layout.addWidget(self.file_zone)

        self.file_mode_combo = self._combo(
            [("原始二进制（分块发送）", "binary"), ("文本按行发送", "text")],
            "binary")
        layout.addWidget(self._field("发送方式", self.file_mode_combo))

        self.file_stack = QStackedWidget()
        binary_page = QWidget()
        binary_layout = QHBoxLayout(binary_page)
        binary_layout.setContentsMargins(0, 0, 0, 0)
        binary_layout.setSpacing(9)
        self.file_chunk_spin = widgets.NoWheelSpinBox()
        self.file_chunk_spin.setRange(1, 65536)
        self.file_chunk_spin.setValue(256)
        self.file_chunk_spin.setSuffix(" B")
        binary_layout.addWidget(self._field("分块大小",
                                            self.file_chunk_spin), 1)
        self.file_binary_hint = QLabel("按块原样写入串口")
        self.file_binary_hint.setObjectName("Hint")
        binary_layout.addWidget(self.file_binary_hint, 1, Qt.AlignBottom)
        self.file_stack.addWidget(binary_page)

        text_page = QWidget()
        text_layout = QVBoxLayout(text_page)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(7)
        self.file_newline_combo = self._combo(
            [("保留原行尾", "keep"), ("不追加", "none"),
             ("CRLF", "crlf"), ("LF", "lf"), ("CR", "cr")], "keep")
        text_layout.addWidget(self._field("行尾处理",
                                          self.file_newline_combo))
        file_check_row = QHBoxLayout()
        file_check_row.setSpacing(8)
        self.file_checksum_switch = widgets.SwitchRow(
            "逐行追加校验", False, "每行数据末尾追加校验字节")
        self.file_algo_combo = self._combo(
            [(protocol.checksum_spec(k).label, k)
             for k in protocol.CHECKSUM_ORDER if k != "none"],
            "crc16_modbus")
        self.file_algo_combo.setMinimumWidth(142)
        file_check_row.addWidget(self.file_checksum_switch, 1)
        file_check_row.addWidget(self.file_algo_combo, 0)
        text_layout.addLayout(file_check_row)
        self.file_stack.addWidget(text_page)
        layout.addWidget(self.file_stack)

        common_row = QHBoxLayout()
        common_row.setSpacing(9)
        self.file_interval_spin = widgets.NoWheelSpinBox()
        self.file_interval_spin.setRange(0, 600000)
        self.file_interval_spin.setValue(10)
        self.file_interval_spin.setSuffix(" ms")
        self.file_repeat_spin = widgets.NoWheelSpinBox()
        self.file_repeat_spin.setRange(0, 100000000)
        self.file_repeat_spin.setSpecialValueText("∞")
        self.file_repeat_spin.setValue(1)
        self.file_repeat_spin.setSuffix(" 轮")
        common_row.addWidget(self._field("发送间隔",
                                         self.file_interval_spin), 1)
        common_row.addWidget(self._field("重复轮数",
                                         self.file_repeat_spin), 1)
        layout.addLayout(common_row)

        self.file_start_btn = QPushButton("开始发送文件")
        self.file_start_btn.setProperty("kind", "primary")
        self.file_start_btn.setMinimumHeight(36)
        layout.addWidget(self.file_start_btn)

        self.file_progress = QProgressBar()
        self.file_progress.setTextVisible(False)
        self.file_progress.setVisible(False)
        self.file_progress_label = QLabel("尚未开始")
        self.file_progress_label.setObjectName("Caption")
        self.file_progress_label.setWordWrap(True)
        layout.addWidget(self.file_progress)
        layout.addWidget(self.file_progress_label)

        hint = QLabel("文本模式按原始字节逐行发送，不做转码；"
                      "逐行校验在行尾字节前追加。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # 信号连接
    # ------------------------------------------------------------------
    def _wire_signals(self) -> None:
        self.connect_btn.clicked.connect(self._toggle_connection)
        self.refresh_btn.clicked.connect(lambda: self._refresh_ports(True))
        self.port_combo.currentIndexChanged.connect(
            self._on_serial_setting_changed)
        self.baud_combo.currentTextChanged.connect(
            self._on_serial_setting_changed)
        for combo in (self.databits_combo, self.stopbits_combo,
                      self.parity_combo, self.flow_combo):
            combo.currentIndexChanged.connect(self._on_serial_setting_changed)
        self.dtr_switch.toggled.connect(self._on_control_lines)
        self.rts_switch.toggled.connect(self._on_control_lines)

        self.framing_combo.currentIndexChanged.connect(self._on_framing_changed)
        for spin in (self.gap_spin, self.max_frame_spin, self.length_spin):
            spin.valueChanged.connect(self._on_framing_changed)
        self.delimiter_edit.textChanged.connect(self._on_framing_changed)
        self.include_delim_switch.toggled.connect(self._on_framing_changed)

        self.display_seg.changed.connect(self._on_display_mode_changed)
        self.encoding_combo.currentIndexChanged.connect(
            self._on_encoding_changed)
        self.timestamp_switch.toggled.connect(lambda _: self._schedule_save())
        self.frame_newline_switch.toggled.connect(
            lambda _: self._schedule_save())
        self.autoscroll_switch.toggled.connect(self._on_autoscroll)
        self.wrap_switch.toggled.connect(self._on_wrap_changed)
        self.font_spin.valueChanged.connect(self._on_font_changed)

        self.rx_check_switch.toggled.connect(self._on_rx_check_toggled)
        self.rx_algo_combo.currentIndexChanged.connect(
            lambda _: self._schedule_save())
        self.rx_endian_combo.currentIndexChanged.connect(
            lambda _: self._schedule_save())
        self.rx_skip_spin.valueChanged.connect(lambda _: self._schedule_save())

        self.rx_save_switch.toggled.connect(self._on_rx_save_toggled)
        self.rx_path_edit.textChanged.connect(self._on_rx_path_changed)
        self.rx_browse_btn.clicked.connect(self._browse_rx_path)
        self.rx_format_combo.currentIndexChanged.connect(
            self._on_rx_format_changed)
        self.rx_open_dir_btn.clicked.connect(self._open_rx_dir)

        self.send_seg.changed.connect(self._on_send_mode_changed)
        self.send_editor.textChanged.connect(
            lambda: self._preview_timer.start())
        self.send_checksum_switch.toggled.connect(
            self._on_send_checksum_toggled)
        self.send_algo_combo.currentIndexChanged.connect(
            self._on_send_checksum_detail)
        self.send_endian_combo.currentIndexChanged.connect(
            self._on_send_checksum_detail)
        self.send_skip_spin.valueChanged.connect(
            self._on_send_checksum_detail)
        self.send_newline_combo.currentIndexChanged.connect(
            self._on_send_newline_changed)
        self.send_loop_switch.toggled.connect(self._on_loop_toggled)
        self.send_interval_spin.valueChanged.connect(
            lambda _: self._schedule_save())
        self.send_count_spin.valueChanged.connect(
            lambda _: self._schedule_save())
        self.send_btn.clicked.connect(self._on_send_clicked)
        self.recent_combo.activated.connect(self._on_recent_activated)
        self.recent_clear_btn.clicked.connect(self._clear_recent)

        self.seq_add_btn.clicked.connect(self._sequence_add)
        self.seq_edit_btn.clicked.connect(self._sequence_edit)
        self.seq_delete_btn.clicked.connect(self._sequence_delete)
        self.seq_up_btn.clicked.connect(lambda: self._sequence_move(-1))
        self.seq_down_btn.clicked.connect(lambda: self._sequence_move(1))
        self.seq_import_btn.clicked.connect(self._sequence_import)
        self.seq_export_btn.clicked.connect(self._sequence_export)
        self.seq_table.itemDoubleClicked.connect(
            lambda *_: self._sequence_edit())
        self.seq_table.itemSelectionChanged.connect(
            self._sequence_selection_changed)
        self.seq_loops_spin.valueChanged.connect(lambda _: self._schedule_save())
        self.seq_round_gap_spin.valueChanged.connect(
            lambda _: self._schedule_save())
        self.seq_start_btn.clicked.connect(self._sequence_start)

        self.file_zone.clicked.connect(self._browse_send_file)
        self.file_zone.file_dropped.connect(self._set_send_file)
        self.file_mode_combo.currentIndexChanged.connect(
            self._on_file_mode_changed)
        self.file_checksum_switch.toggled.connect(self._on_file_checksum)
        for widget in (self.file_chunk_spin, self.file_interval_spin,
                       self.file_repeat_spin):
            widget.valueChanged.connect(lambda _: self._schedule_save())
        self.file_newline_combo.currentIndexChanged.connect(
            lambda _: self._schedule_save())
        self.file_algo_combo.currentIndexChanged.connect(
            lambda _: self._schedule_save())
        self.file_start_btn.clicked.connect(self._file_start)

        self.pause_btn.toggled.connect(self._on_pause_toggled)
        self.clear_btn.clicked.connect(self._clear_log)
        self.save_log_btn.clicked.connect(self._save_log)
        self.log.clear_requested.connect(self._clear_log)
        self.log.save_requested.connect(self._save_log)

        self.reset_all_btn.clicked.connect(self._reset_all_counters)
        self.card_rx_frames.reset_requested.connect(
            lambda: self._reset_counter("rx_frames"))
        self.card_rx_bytes.reset_requested.connect(
            lambda: self._reset_counter("rx_bytes"))
        self.card_tx_frames.reset_requested.connect(
            lambda: self._reset_counter("tx_frames"))
        self.card_tx_bytes.reset_requested.connect(
            lambda: self._reset_counter("tx_bytes"))

        self.checksum_tool_btn.clicked.connect(self._open_checksum_tool)
        self.checksum_btn.clicked.connect(self._open_checksum_tool)
        self.theme_btn.clicked.connect(self._toggle_theme)
        self.about_btn.clicked.connect(self._open_about)

        self._link.received.connect(self._on_rx_bytes)
        self._link.opened.connect(self._on_link_opened)
        self._link.closed.connect(self._on_link_closed)
        self._link.failed.connect(self._on_link_failed)

        self._engine.frame_sent.connect(self._on_tx_frame)
        self._engine.progress_changed.connect(self._on_tx_progress)
        self._engine.finished.connect(self._on_tx_finished)
        self._engine.failed.connect(self._on_tx_failed)

        for key, callback in (
                ("F5", self._toggle_connection),
                ("Ctrl+Return", self._on_send_clicked),
                ("Ctrl+Enter", self._on_send_clicked),
                ("Ctrl+K", self._clear_log),
                ("Ctrl+S", self._save_log),
                ("Ctrl+L", lambda: self.send_editor.setFocus())):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(callback)

    # ------------------------------------------------------------------
    # 配置读写
    # ------------------------------------------------------------------
    def _load_settings(self) -> None:
        ser = self.settings["serial"]
        self.baud_combo.setEditText(str(ser.get("baud", 921600)))
        self._select_combo_data(self.databits_combo, ser.get("databits", 8))
        self._select_combo_data(self.stopbits_combo, ser.get("stopbits", 1))
        self._select_combo_data(self.parity_combo, ser.get("parity", "none"))
        self._select_combo_data(self.flow_combo, ser.get("flow", "none"))
        self.dtr_switch.setChecked(bool(ser.get("dtr", False)))
        self.rts_switch.setChecked(bool(ser.get("rts", False)))
        self._select_combo_data(self.port_combo, ser.get("port", ""))

        framing = self.settings["framing"]
        self._select_combo_data(self.framing_combo,
                                framing.get("mode", "gap"))
        self.gap_spin.setValue(int(framing.get("gap_ms", 25)))
        self.max_frame_spin.setValue(int(framing.get("max_frame", 16384)))
        self.length_spin.setValue(int(framing.get("length", 64)))
        self.delimiter_edit.setText(framing.get("delimiter", "0D 0A"))
        self.include_delim_switch.setChecked(
            bool(framing.get("include_delim", True)))

        display = self.settings["display"]
        self.display_seg.set_current(display.get("mode", "HEX"))
        self._display_mode = self.display_seg.current()
        self._select_combo_data(self.encoding_combo,
                                display.get("encoding", "utf-8"))
        self._encoding = self.encoding_combo.currentData() or "utf-8"
        self.timestamp_switch.setChecked(bool(display.get("timestamp", True)))
        self.autoscroll_switch.setChecked(bool(display.get("autoscroll", True)))
        self.frame_newline_switch.setChecked(
            bool(display.get("frame_newline", True)))
        self.wrap_switch.setChecked(bool(display.get("wrap", True)))
        self.font_spin.setValue(int(display.get("font_px", 14)))
        self._theme_name = display.get("theme", "dark")

        check = self.settings["rx_check"]
        self.rx_check_switch.setChecked(bool(check.get("enabled", False)))
        self._select_combo_data(self.rx_algo_combo,
                                check.get("algo", "crc16_modbus"))
        self._select_combo_data(self.rx_endian_combo,
                                check.get("endian", "little"))
        self.rx_skip_spin.setValue(int(check.get("skip", 0)))

        save = self.settings["rx_save"]
        self.rx_path_edit.setText(save.get("path", ""))
        self._select_combo_data(self.rx_format_combo,
                                save.get("format", "bin"))
        self.rx_save_switch.setChecked(bool(save.get("enabled", False)))

        send = self.settings["send"]
        self.send_seg.set_current(send.get("mode", "HEX"))
        self.send_editor.setPlainText(send.get("text", ""))
        self._select_combo_data(self.send_newline_combo,
                                send.get("newline", "none"))
        self.send_checksum_switch.setChecked(
            bool(send.get("checksum_enabled", True)))
        self._select_combo_data(self.send_algo_combo,
                                send.get("algo", "crc16_modbus"))
        self._select_combo_data(self.send_endian_combo,
                                send.get("endian", "little"))
        self.send_skip_spin.setValue(int(send.get("skip", 0)))
        self.send_loop_switch.setChecked(bool(send.get("loop", False)))
        self.send_interval_spin.setValue(int(send.get("interval_ms", 100)))
        self.send_count_spin.setValue(int(send.get("count", 0)))

        self._recent = list(send.get("recent", []))[:12]
        self._refresh_recent()

        self._select_combo_data(self.file_mode_combo,
                                send.get("file_mode", "binary"))
        self.file_chunk_spin.setValue(int(send.get("file_chunk", 256)))
        self.file_interval_spin.setValue(int(send.get("file_interval", 10)))
        self.file_repeat_spin.setValue(int(send.get("file_repeat", 1)))
        self._select_combo_data(self.file_newline_combo,
                                send.get("file_newline", "keep"))
        self.file_checksum_switch.setChecked(
            bool(send.get("file_checksum", False)))
        self._select_combo_data(self.file_algo_combo,
                                send.get("file_algo", "crc16_modbus"))
        file_path = send.get("file_path", "")
        if file_path and os.path.isfile(file_path):
            self.file_zone.set_file(file_path)
        self._on_file_mode_changed()

        seq = self.settings["sequence"]
        self.seq_loops_spin.setValue(int(seq.get("loops", 1)))
        self.seq_round_gap_spin.setValue(int(seq.get("round_gap_ms", 200)))
        self._sequence_frames = []
        for item in seq.get("frames", []):
            if not isinstance(item, dict) or "text" not in item:
                continue
            mode = item.get("mode", "HEX")
            if mode not in protocol.MODE_ORDER:
                mode = "HEX"
            algo = item.get("checksum", "none")
            if algo not in protocol.CHECKSUM_LOOKUP:
                algo = "none"
            self._sequence_frames.append({
                "name": str(item.get("name", "帧")),
                "mode": mode,
                "text": str(item.get("text", "")),
                "checksum": algo,
                "delay_ms": int(item.get("delay_ms", 100)),
                "repeat": max(1, int(item.get("repeat", 1))),
            })
        self._refresh_sequence_table()

        self._on_display_mode_changed(self._display_mode)
        self._on_encoding_changed()
        self._on_framing_changed()
        self._on_rx_check_toggled(self.rx_check_switch.isChecked())
        self._on_send_checksum_toggled(
            self.send_checksum_switch.isChecked())
        self._on_loop_toggled(self.send_loop_switch.isChecked())
        self._on_file_checksum(self.file_checksum_switch.isChecked())
        self._update_rx_save_ui()
        self._update_send_states()
        self._update_preview()
        self._refresh_send_controls()

    def _collect_settings(self) -> dict:
        s = self.settings
        baud_text = self.baud_combo.currentText().strip().replace(",", "")
        try:
            baud = int(baud_text) if baud_text else 921600
        except ValueError:
            baud = 921600
        s["serial"] = {
            "port": self.port_combo.currentData() or "",
            "baud": baud,
            "databits": self.databits_combo.currentData() or 8,
            "stopbits": self.stopbits_combo.currentData() or 1,
            "parity": self.parity_combo.currentData() or "none",
            "flow": self.flow_combo.currentData() or "none",
            "dtr": self.dtr_switch.isChecked(),
            "rts": self.rts_switch.isChecked(),
        }
        s["framing"] = {
            "mode": self.framing_combo.currentData() or "gap",
            "gap_ms": self.gap_spin.value(),
            "max_frame": self.max_frame_spin.value(),
            "length": self.length_spin.value(),
            "delimiter": self.delimiter_edit.text(),
            "include_delim": self.include_delim_switch.isChecked(),
            "tail_flush": True,
        }
        s["display"] = {
            "mode": self.display_seg.current(),
            "encoding": self._encoding,
            "timestamp": self.timestamp_switch.isChecked(),
            "autoscroll": self.autoscroll_switch.isChecked(),
            "frame_newline": self.frame_newline_switch.isChecked(),
            "wrap": self.wrap_switch.isChecked(),
            "font_px": self.font_spin.value(),
            "theme": self._theme_name,
        }
        s["rx_check"] = {
            "enabled": self.rx_check_switch.isChecked(),
            "algo": self.rx_algo_combo.currentData() or "crc16_modbus",
            "skip": self.rx_skip_spin.value(),
            "endian": self.rx_endian_combo.currentData() or "little",
        }
        s["rx_save"] = {
            "enabled": self.rx_save_switch.isChecked(),
            "path": self.rx_path_edit.text().strip(),
            "format": self.rx_format_combo.currentData() or "bin",
        }
        send = s["send"]
        send.update({
            "mode": self.send_seg.current(),
            "text": self.send_editor.toPlainText(),
            "newline": self.send_newline_combo.currentData() or "none",
            "checksum_enabled": self.send_checksum_switch.isChecked(),
            "algo": self.send_algo_combo.currentData() or "crc16_modbus",
            "endian": self.send_endian_combo.currentData() or "little",
            "skip": self.send_skip_spin.value(),
            "loop": self.send_loop_switch.isChecked(),
            "interval_ms": self.send_interval_spin.value(),
            "count": self.send_count_spin.value(),
            "recent": self._recent,
            "file_mode": self.file_mode_combo.currentData() or "binary",
            "file_path": self.file_zone.path,
            "file_chunk": self.file_chunk_spin.value(),
            "file_interval": self.file_interval_spin.value(),
            "file_checksum": self.file_checksum_switch.isChecked(),
            "file_algo": self.file_algo_combo.currentData() or "crc16_modbus",
            "file_newline": self.file_newline_combo.currentData() or "keep",
            "file_repeat": self.file_repeat_spin.value(),
        })
        s["sequence"] = {
            "frames": self._sequence_frames,
            "loops": self.seq_loops_spin.value(),
            "round_gap_ms": self.seq_round_gap_spin.value(),
        }
        s["window"] = {
            "geometry": bytes(self.saveGeometry().toBase64()).decode("ascii"),
            "splitter": list(self.splitter.sizes()),
        }
        return s

    def _schedule_save(self) -> None:
        if not self._loading:
            self._save_timer.start()

    def _save_now(self) -> None:
        try:
            config.save_settings(self._collect_settings())
        except Exception:
            pass

    def _restore_window(self) -> None:
        window = self.settings.get("window", {})
        geometry = window.get("geometry", "")
        restored = False
        if geometry:
            try:
                restored = self.restoreGeometry(
                    QByteArray.fromBase64(geometry.encode("ascii")))
            except Exception:
                restored = False
        if not restored:
            screen = QApplication.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                width = min(1480, max(1220, area.width() - 100))
                height = min(940, max(700, area.height() - 100))
                self.resize(width, height)
                self.move(area.center().x() - self.width() // 2,
                          area.center().y() - self.height() // 2)
            else:
                self.resize(1480, 940)
        sizes = window.get("splitter") or []
        if isinstance(sizes, list) and len(sizes) == 3 and sum(sizes) > 0:
            try:
                self.splitter.setSizes([int(v) for v in sizes])
            except (TypeError, ValueError):
                pass

    def _build_statusbar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        bar.setFixedHeight(26)
        self.status_message = QLabel("就绪 · 选择串口后点击连接")
        self.status_message.setContentsMargins(8, 0, 0, 0)
        bar.addWidget(self.status_message, 1)
        self.status_rates = QLabel("↓ 0 B/s    ↑ 0 B/s")
        self.status_uptime = QLabel("运行 00:00:00")
        self.status_crc = QLabel("校验错误 0")
        for label in (self.status_rates, self.status_uptime, self.status_crc):
            label.setContentsMargins(8, 0, 8, 0)
            bar.addPermanentWidget(label)

    # ------------------------------------------------------------------
    # 界面小工具
    # ------------------------------------------------------------------
    def _card(self, title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 13)
        layout.setSpacing(9)
        head = QVBoxLayout()
        head.setSpacing(1)
        title_label = QLabel(title)
        title_label.setObjectName("SectionTitle")
        head.addWidget(title_label)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("Caption")
            sub.setWordWrap(True)
            head.addWidget(sub)
        layout.addLayout(head)
        return card, layout

    def _field(self, label: str, widget: QWidget) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(widgets.field_label(label))
        layout.addWidget(widget)
        return box

    def _pair(self, label1: str, widget1: QWidget,
              label2: str, widget2: QWidget) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        layout.addWidget(self._field(label1, widget1), 1)
        layout.addWidget(self._field(label2, widget2), 1)
        return row

    @staticmethod
    def _combo(items: list[tuple[str, object]],
               current: object = None) -> QComboBox:
        combo = widgets.NoWheelComboBox()
        for label, data in items:
            combo.addItem(label, data)
        if current is not None:
            index = combo.findData(current)
            if index >= 0:
                combo.setCurrentIndex(index)
        return combo

    @staticmethod
    def _select_combo_data(combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    @staticmethod
    def _scroll_page(page: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    @staticmethod
    def _set_kind(button: QPushButton, kind: str) -> None:
        if button.property("kind") == kind:
            return
        button.setProperty("kind", kind)
        style = button.style()
        style.unpolish(button)
        style.polish(button)
        button.update()

    def _toast(self, text: str, kind: str = "info",
               duration: int = 1800) -> None:
        if hasattr(self, "toast"):
            self.toast.show_message(text, kind, duration)

    # ------------------------------------------------------------------
    # 主题
    # ------------------------------------------------------------------
    def _apply_theme(self, name: str, initial: bool = False) -> None:
        self._theme_name = name if name in theme.PALETTES else "dark"
        app = QApplication.instance()
        if app is not None:
            theme.apply_theme(app, self._theme_name)
        self.log.apply_theme(self._theme_name, self.font_spin.value(),
                             self.wrap_switch.isChecked())
        for switch in self.findChildren(widgets.Switch):
            switch.update()
        dark = self._theme_name == "dark"
        self.theme_btn.setText("☀" if dark else "☾")
        self.theme_btn.setToolTip("切换到浅色主题" if dark else "切换到深色主题")
        if not initial:
            self.settings["display"]["theme"] = self._theme_name
            self._schedule_save()
            self._toast("已切换为%s主题" % ("深色" if dark else "浅色"),
                        "info", 1200)

    def _toggle_theme(self) -> None:
        self._apply_theme("light" if self._theme_name == "dark" else "dark")

    def _on_font_changed(self, value: int) -> None:
        self.log.apply_theme(self._theme_name, value,
                             self.wrap_switch.isChecked())
        self._schedule_save()

    def _on_wrap_changed(self, checked: bool) -> None:
        self.log.apply_theme(self._theme_name, self.font_spin.value(), checked)
        self._schedule_save()

    def _on_autoscroll(self, checked: bool) -> None:
        self.log.set_autoscroll(checked)
        self._schedule_save()

    # ------------------------------------------------------------------
    # 串口
    # ------------------------------------------------------------------
    def _refresh_ports(self, initial: bool = False) -> None:
        if self._link.is_open():
            return
        current = self.port_combo.currentData()
        if not current:
            current = self.settings["serial"].get("port", "")
        ports = serial_link.list_ports()
        signature = tuple((p.name, p.description) for p in ports)
        if not initial and signature == self._port_signature:
            return
        self._port_signature = signature
        with QSignalBlocker(self.port_combo):
            self.port_combo.clear()
            self.port_combo.addItem(serial_link.DEMO_LABEL,
                                    serial_link.DEMO_PORT_NAME)
            self.port_combo.setItemData(
                0, "虚拟回环：用于无硬件时体验收发与校验", Qt.ToolTipRole)
            for info in ports:
                self.port_combo.addItem(info.display(), info.name)
                index = self.port_combo.count() - 1
                details = [info.description, info.manufacturer]
                if info.vid:
                    details.append("VID:%04X PID:%04X" % (info.vid, info.pid))
                tooltip = " · ".join(d for d in details if d)
                if tooltip:
                    self.port_combo.setItemData(index, tooltip,
                                                Qt.ToolTipRole)
            index = self.port_combo.findData(current)
            if index < 0:
                index = 0
            self.port_combo.setCurrentIndex(index)

    def _current_serial_cfg(self) -> dict:
        text = self.baud_combo.currentText().strip().replace(",", "")
        if not text.isdigit():
            raise ValueError("波特率必须是整数")
        baud = int(text)
        if not (1 <= baud <= 12000000):
            raise ValueError("波特率范围为 1..12,000,000")
        return {
            "baud": baud,
            "databits": int(self.databits_combo.currentData() or 8),
            "stopbits": float(self.stopbits_combo.currentData() or 1),
            "parity": self.parity_combo.currentData() or "none",
            "flow": self.flow_combo.currentData() or "none",
            "dtr": self.dtr_switch.isChecked(),
            "rts": self.rts_switch.isChecked(),
        }

    def _serial_summary(self) -> str:
        parity = {"none": "N", "even": "E", "odd": "O",
                  "mark": "M", "space": "S"}.get(
                      self.parity_combo.currentData(), "N")
        stop = self.stopbits_combo.currentText()
        return "%s · %s · %s%s%s · %s" % (
            self.port_combo.currentData() or "?",
            self.baud_combo.currentText().strip(),
            self.databits_combo.currentText(), parity, stop,
            self.flow_combo.currentText())

    def _toggle_connection(self) -> None:
        if self._link.is_open():
            self._link.close()
            return
        port = self.port_combo.currentData()
        if not port:
            self._toast("请选择串口", "warn")
            return
        try:
            cfg = self._current_serial_cfg()
        except ValueError as exc:
            self._toast(str(exc), "warn")
            self._append_system(str(exc), "warn")
            return
        ok, message = self._link.open(port, **cfg)
        if not ok:
            self._append_system("连接失败：%s" % message, "error")
            self._toast(message, "error", 2600)
            self.status_pill.set_state("off", "● 未连接")
            self.status_message.setText("连接失败 · %s" % message)

    def select_and_connect_demo(self) -> None:
        """选择并连接 DEMO 虚拟回环（演示/无硬件自测）。"""
        if self._link.is_open() and not self._link.is_demo:
            self._link.close()
        index = self.port_combo.findData(serial_link.DEMO_PORT_NAME)
        if index >= 0:
            self.port_combo.setCurrentIndex(index)
        if not self._link.is_open():
            self._toggle_connection()

    def _on_serial_setting_changed(self, *args) -> None:
        if self._loading:
            return
        self._schedule_save()

    def _on_control_lines(self, *args) -> None:
        if self._loading:
            return
        if self._link.is_open():
            self._link.set_control_lines(self.dtr_switch.isChecked(),
                                         self.rts_switch.isChecked())
        self._schedule_save()

    def _on_link_opened(self, name: str, is_demo: bool) -> None:
        self._set_connected_ui(True, is_demo, name)
        self._rx_gap_timer.stop()
        self._splitter.reset()
        if is_demo:
            self.status_pill.set_state("demo", "● DEMO · 虚拟回环")
            self._append_system(
                "已连接 DEMO 虚拟回环：写入数据约 15 ms 后回显，"
                "每 2.5 s 收到一帧带 CRC16 的遥测数据。")
        else:
            self.status_pill.set_state(
                "on", "● %s · %s" % (name,
                                     self.baud_combo.currentText().strip()))
            self._append_system("已连接 %s" % self._serial_summary())
        self.status_message.setText("已连接 · %s" % self._serial_summary())
        if self.rx_save_switch.isChecked():
            self._open_sink()
        self._toast("已连接 %s" % name, "success")
        self._schedule_save()

    def _on_link_closed(self) -> None:
        if self._closing:
            return
        self._rx_gap_timer.stop()
        frames = self._splitter.flush()
        self._process_frames(frames)
        self._splitter.reset()
        self._flush_ui()
        self._close_sink("连接断开")
        if self._engine.is_running:
            self._engine.stop()
        self._set_connected_ui(False)
        self._append_system("已断开连接")
        self.status_message.setText("就绪 · 选择串口后点击连接")
        self._toast("已断开连接", "info", 1200)

    def _on_link_failed(self, message: str) -> None:
        if self._closing:
            return
        self._rx_gap_timer.stop()
        frames = self._splitter.flush()
        self._process_frames(frames)
        self._splitter.reset()
        self._flush_ui()
        self._close_sink("连接异常")
        if self._engine.is_running:
            self._engine.stop()
        self._set_connected_ui(False)
        self.status_pill.set_state("error", "● 连接异常")
        self._append_system("串口错误：%s" % message, "error")
        self._toast(message, "error", 3000)
        self.status_message.setText("连接异常 · %s" % message)
        QTimer.singleShot(3200, self._restore_pill)

    def _restore_pill(self) -> None:
        if not self._link.is_open():
            self.status_pill.set_state("off", "● 未连接")

    def _set_connected_ui(self, connected: bool, is_demo: bool = False,
                          name: str = "") -> None:
        for widget in (self.port_combo, self.refresh_btn, self.baud_combo,
                       self.databits_combo, self.stopbits_combo,
                       self.parity_combo, self.flow_combo):
            widget.setEnabled(not connected)
        if connected:
            self.connect_btn.setText("断开串口")
            self._set_kind(self.connect_btn, "danger")
            self.serial_hint.setText("参数已锁定；如需修改请先断开连接。")
        else:
            self.connect_btn.setText("连接串口")
            self._set_kind(self.connect_btn, "primary")
            self.serial_hint.setText("参数修改需先断开连接 · F5 连接/断开")
            if self.status_pill.property("state") != "error":
                self.status_pill.set_state("off", "● 未连接")
        self._refresh_send_controls()

    # ------------------------------------------------------------------
    # 接收分帧
    # ------------------------------------------------------------------
    def _framing_cfg(self) -> dict:
        mode = self.framing_combo.currentData() or "gap"
        return {
            "mode": mode,
            "gap_ms": self.gap_spin.value(),
            "length": self.length_spin.value(),
            "delimiter": self._delimiter_bytes,
            "include": self.include_delim_switch.isChecked(),
            "max_frame": self.max_frame_spin.value(),
        }

    def _on_framing_changed(self, *args) -> None:
        mode = self.framing_combo.currentData() or "gap"
        self.gap_box.setEnabled(mode in ("gap", "length", "delimiter"))
        self.max_frame_box.setEnabled(mode in ("gap", "delimiter"))
        self.length_box.setEnabled(mode == "length")
        self.delimiter_box.setEnabled(mode == "delimiter")
        self.include_delim_switch.setEnabled(mode == "delimiter")

        self.framing_error.setText("")
        if mode == "delimiter":
            try:
                self._delimiter_bytes = protocol.parse_hex(
                    self.delimiter_edit.text())
            except protocol.ParseError as exc:
                self._delimiter_bytes = b""
                self.framing_error.setText(str(exc))
            if not self._delimiter_bytes:
                self.framing_error.setText("结束符不能为空")
        hints = {
            "gap": "两次数据之间的间隔超过阈值即切帧，适合大多数二进制协议。",
            "length": "每满 N 字节切一帧；收尾不足一帧的数据在超时阈值后发出。",
            "delimiter": "按指定字节序列切帧；结束符可选择保留或去除。",
            "chunk": "每次串口就绪事件的数据作为一帧，不等待空闲，适合观察裸流。",
        }
        self.framing_hint.setText(hints.get(mode, ""))
        self._splitter.reset()
        if self._rx_gap_timer.isActive():
            self._rx_gap_timer.stop()
        self._schedule_save()

    def _on_rx_bytes(self, data: bytes) -> None:
        if not data:
            return
        self._rx_bytes += len(data)
        if self._sink and not self._sink.text_mode:
            if not self._sink.write_raw(data):
                self._sink_failed()
        cfg = self._framing_cfg()
        frames = self._splitter.feed(
            data, mode=cfg["mode"], length=cfg["length"],
            delimiter=cfg["delimiter"], include_delimiter=cfg["include"],
            max_frame=cfg["max_frame"])
        self._process_frames(frames)
        if cfg["mode"] != "chunk":
            self._rx_gap_timer.start(cfg["gap_ms"])

    def _on_rx_gap(self) -> None:
        frames = self._splitter.flush()
        self._process_frames(frames)

    def _process_frames(self, frames: list[bytes]) -> None:
        if not frames:
            return
        timestamp = self._now()
        check_enabled = self.rx_check_switch.isChecked()
        algo = self.rx_algo_combo.currentData() or "crc16_modbus"
        endian = self.rx_endian_combo.currentData() or "little"
        skip = self.rx_skip_spin.value()
        for frame in frames:
            self._rx_frames += 1
            marker = "·"
            if check_enabled:
                valid = protocol.validate_frame(frame, algo, endian, skip)
                marker = "✓" if valid else "✗"
                if not valid:
                    self._crc_errors += 1
            line = self._make_line("RX", self._rx_frames, frame, marker,
                                   timestamp)
            if self._sink and self._sink.text_mode:
                sink_line = self._make_line(
                    "RX", self._rx_frames, frame, marker, timestamp,
                    mode=self._sink.line_mode,
                    encoding=self._sink.line_encoding,
                    timestamp_enabled=self._sink.line_timestamp)
                if not self._sink.write_line(sink_line):
                    self._sink_failed()
            if self._paused:
                self._paused_dropped += 1
            else:
                self._pending_lines.append(line)

    # ------------------------------------------------------------------
    # 接收存盘
    # ------------------------------------------------------------------
    def _on_rx_save_toggled(self, enabled: bool) -> None:
        self._update_rx_save_ui()
        if self._loading:
            return
        if enabled:
            self._open_sink()
        else:
            self._close_sink("手动停止")
        self._schedule_save()

    def _on_rx_path_changed(self, text: str) -> None:
        self._update_rx_save_ui()
        self._schedule_save()

    def _browse_rx_path(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "选择接收存盘文件",
            self.rx_path_edit.text() or str(config.logs_dir() / "rx_log.bin"),
            "二进制文件 (*.bin);;文本文件 (*.txt);;所有文件 (*.*)")
        if path:
            self.rx_path_edit.setText(path)
            if self.rx_save_switch.isChecked():
                if self._sink:
                    self._close_sink("更换文件")
                self._open_sink()

    def _on_rx_format_changed(self, *args) -> None:
        if self._loading:
            return
        self._adjust_sink_suffix()
        if self._sink:
            self._close_sink("切换格式")
            self._open_sink()
        self._update_rx_save_ui()
        self._schedule_save()

    def _adjust_sink_suffix(self) -> None:
        path = self.rx_path_edit.text().strip()
        if not path:
            return
        desired = ".bin" if self.rx_format_combo.currentData() == "bin" \
            else ".txt"
        current = Path(path)
        if current.suffix.lower() != desired:
            try:
                new_path = current.with_suffix(desired)
            except ValueError:
                return
            self.rx_path_edit.setText(str(new_path))

    def _auto_sink_path(self) -> str:
        ext = ".bin" if self.rx_format_combo.currentData() == "bin" else ".txt"
        name = "rx_%s%s" % (datetime.datetime.now().strftime("%Y%m%d_%H%M%S"),
                            ext)
        return str(config.logs_dir() / name)

    def _open_sink(self) -> bool:
        if self._sink is not None:
            return True
        path = self.rx_path_edit.text().strip()
        if not path:
            path = self._auto_sink_path()
            self.rx_path_edit.setText(path)
        self._adjust_sink_suffix()
        path = self.rx_path_edit.text().strip()
        text_mode = self.rx_format_combo.currentData() == "text"
        try:
            self._sink = RxSink(
                path, text_mode, self._display_mode, self._encoding,
                self.timestamp_switch.isChecked())
        except OSError as exc:
            self._sink = None
            with QSignalBlocker(self.rx_save_switch.switch):
                self.rx_save_switch.setChecked(False)
            self._update_rx_save_ui()
            self._append_system("接收存盘失败：%s" % exc, "error")
            self._toast("接收存盘失败：%s" % exc, "error", 3000)
            self._schedule_save()
            return False
        self._append_system("接收存盘已开始 → %s" % path)
        self._update_rx_save_ui()
        return True

    def _close_sink(self, reason: str, quiet: bool = False) -> None:
        if self._sink is None:
            return
        sink = self._sink
        sink.flush()
        sink.close()
        self._sink = None
        if not quiet:
            self._append_system("接收存盘已停止（%s），本次写入 %s。" % (
                reason, protocol.human_bytes(sink.written)))
        self._update_rx_save_ui()

    def _sink_failed(self) -> None:
        if self._sink is None:
            return
        path = self._sink.path
        self._sink.close()
        self._sink = None
        with QSignalBlocker(self.rx_save_switch.switch):
            self.rx_save_switch.setChecked(False)
        self._update_rx_save_ui()
        self._append_system("接收存盘写入失败（%s），已停止。磁盘可能已满或无权限。"
                            % path, "error")
        self._toast("接收存盘写入失败，已停止", "error", 3000)
        self._schedule_save()

    def _update_rx_save_ui(self) -> None:
        active = self._sink is not None
        self.rx_path_edit.setEnabled(not active)
        self.rx_format_combo.setEnabled(not active)
        self.rx_browse_btn.setEnabled(not active)
        path = self.rx_path_edit.text().strip()
        self.rx_open_dir_btn.setEnabled(bool(path))
        if active:
            name = self._sink.path.name
            self.rx_size_label.setText("%s · 本次 %s" % (
                name, protocol.human_bytes(self._sink.written)))
        elif self.rx_save_switch.isChecked():
            self.rx_size_label.setText(
                "等待连接" if not self._link.is_open() else "准备中")
        else:
            self.rx_size_label.setText("未启用")

    def _open_rx_dir(self) -> None:
        path = self.rx_path_edit.text().strip()
        if not path:
            return
        folder = Path(path).parent
        if folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ------------------------------------------------------------------
    # 日志与计数
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]

    def _make_line(self, direction: str, seq: int, data: bytes,
                   marker: str, timestamp: str, mode: str | None = None,
                   encoding: str | None = None,
                   timestamp_enabled: bool | None = None) -> str:
        cap = 1024
        shown = data[:cap]
        text = protocol.format_payload(shown, mode or self._display_mode,
                                       encoding or self._encoding)
        if len(data) > cap:
            text += "  …(+%d B)" % (len(data) - cap)
        parts = []
        show_timestamp = self.timestamp_switch.isChecked()             if timestamp_enabled is None else timestamp_enabled
        if show_timestamp:
            parts.append(timestamp)
        parts.append(direction)
        parts.append("#%06d" % seq)
        parts.append("%5dB" % len(data))
        parts.append(marker)
        parts.append(text)
        return "  ".join(parts)

    def _append_system(self, message: str, kind: str = "info") -> None:
        marker = {"info": "──", "warn": "⚠", "error": "✖"}.get(kind, "──")
        parts = []
        if self.timestamp_switch.isChecked():
            parts.append(self._now())
        parts.append(marker)
        parts.append(message)
        self.log.append_system("  ".join(parts))

    def _flush_ui(self) -> None:
        if not self._pending_lines:
            return
        lines = self._pending_lines
        self._pending_lines = []
        if self._paused:
            return
        self.log.append_frames(
            lines, self.frame_newline_switch.isChecked())

    def _on_pause_toggled(self, checked: bool) -> None:
        if checked:
            self._flush_ui()
            self._paused = True
            self.pause_btn.setText("继续")
            self._append_system("显示已暂停（接收、计数与存盘继续）。")
        else:
            self._paused = False
            self.pause_btn.setText("暂停")
            if self._paused_dropped:
                self._append_system(
                    "显示已恢复：暂停期间 %s 帧未显示。" %
                    protocol.format_count(self._paused_dropped))
                self._paused_dropped = 0
            self._flush_ui()
        self._update_log_info()

    def _update_log_info(self) -> None:
        parts = ["显示 %s 行" % protocol.format_count(self.log.line_count),
                 "上限 20,000"]
        if self._paused:
            parts.append("已暂停")
            if self._paused_dropped:
                parts.append("暂停期间 %s 帧未显示" %
                             protocol.format_count(self._paused_dropped))
        self.log_info.setText(" · ".join(parts))
        self.pending_label.setText("")

    def _clear_log(self) -> None:
        self.log.clear_log()
        self._pending_lines.clear()
        self._paused_dropped = 0
        self._update_log_info()
        self._toast("日志已清空（计数保留）", "info", 1200)

    def _save_log(self) -> None:
        text = self.log.document().toPlainText()
        if not text.strip():
            self._toast("日志为空，无需保存", "warn", 1200)
            return
        default = config.logs_dir() / (
            "serial_log_%s.txt" %
            datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        path, _ = QFileDialog.getSaveFileName(
            self, "保存日志", str(default),
            "文本文件 (*.txt);;所有文件 (*.*)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".txt"
        try:
            Path(path).write_text(text, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self._toast("日志已保存 → %s" % Path(path).name, "success", 2200)

    def _update_stats(self) -> None:
        now = time.monotonic()
        dt = max(0.05, now - self._last_stat_time)
        rx_bytes_delta = max(0, self._rx_bytes - self._last_rx_bytes)
        tx_bytes_delta = max(0, self._tx_bytes - self._last_tx_bytes)
        rx_frames_delta = max(0, self._rx_frames - self._last_rx_frames)
        tx_frames_delta = max(0, self._tx_frames - self._last_tx_frames)
        self._rx_rate = rx_bytes_delta / dt
        self._tx_rate = tx_bytes_delta / dt
        self._rx_frame_rate = rx_frames_delta / dt
        self._tx_frame_rate = tx_frames_delta / dt
        self._last_stat_time = now
        self._last_rx_bytes = self._rx_bytes
        self._last_tx_bytes = self._tx_bytes
        self._last_rx_frames = self._rx_frames
        self._last_tx_frames = self._tx_frames

        self.card_rx_frames.set_value(protocol.format_count(self._rx_frames))
        self.card_rx_frames.set_sub("↓ %d 帧/s" % round(self._rx_frame_rate))
        self.card_rx_bytes.set_value(protocol.format_count(self._rx_bytes))
        self.card_rx_bytes.set_sub("↓ %s · 累计 %s" % (
            protocol.human_rate(self._rx_rate),
            protocol.human_bytes(self._rx_bytes)))
        self.card_tx_frames.set_value(protocol.format_count(self._tx_frames))
        self.card_tx_frames.set_sub("↑ %d 帧/s" % round(self._tx_frame_rate))
        self.card_tx_bytes.set_value(protocol.format_count(self._tx_bytes))
        self.card_tx_bytes.set_sub("↑ %s · 累计 %s" % (
            protocol.human_rate(self._tx_rate),
            protocol.human_bytes(self._tx_bytes)))

        elapsed = int(max(0, now - self._session_start))
        hours, rem = divmod(elapsed, 3600)
        minutes, seconds = divmod(rem, 60)
        self.status_rates.setText("↓ %s    ↑ %s" % (
            protocol.human_rate(self._rx_rate),
            protocol.human_rate(self._tx_rate)))
        self.status_uptime.setText("运行 %02d:%02d:%02d" %
                                   (hours, minutes, seconds))
        self.status_crc.setText("校验错误 %s" %
                                protocol.format_count(self._crc_errors))
        self._update_log_info()
        if self._sink is not None:
            if not self._sink.flush():
                self._sink_failed()
            else:
                self._update_rx_save_ui()

    def _reset_all_counters(self) -> None:
        self._rx_frames = 0
        self._rx_bytes = 0
        self._tx_frames = 0
        self._tx_bytes = 0
        self._crc_errors = 0
        self._paused_dropped = 0
        self._reset_rate_baseline()
        self._session_start = time.monotonic()
        self._update_stats()
        self._toast("计数已清零", "success", 1200)

    def _reset_counter(self, key: str) -> None:
        if key == "rx_frames":
            self._rx_frames = 0
        elif key == "rx_bytes":
            self._rx_bytes = 0
        elif key == "tx_frames":
            self._tx_frames = 0
        elif key == "tx_bytes":
            self._tx_bytes = 0
        self._reset_rate_baseline()
        self._update_stats()
        self._toast("已清零 %s" % {
            "rx_frames": "RX 帧数", "rx_bytes": "RX 字节",
            "tx_frames": "TX 帧数", "tx_bytes": "TX 字节"}.get(key, key),
            "info", 1000)

    def _reset_rate_baseline(self) -> None:
        self._last_stat_time = time.monotonic()
        self._last_rx_bytes = self._rx_bytes
        self._last_tx_bytes = self._tx_bytes
        self._last_rx_frames = self._rx_frames
        self._last_tx_frames = self._tx_frames

    # ------------------------------------------------------------------
    # 显示设置
    # ------------------------------------------------------------------
    def _on_display_mode_changed(self, mode: str) -> None:
        self._display_mode = mode
        self._schedule_save()

    def _on_encoding_changed(self, *args) -> None:
        self._encoding = self.encoding_combo.currentData() or "utf-8"
        label = protocol.ENCODINGS.get(self._encoding, self._encoding)
        self.send_encoding_hint.setText("文本编码：%s" % label)
        self._update_preview()
        self._schedule_save()

    def _on_rx_check_toggled(self, checked: bool) -> None:
        for widget in (self.rx_algo_combo, self.rx_endian_combo,
                       self.rx_skip_spin):
            widget.setEnabled(checked)
        self._schedule_save()

    # ------------------------------------------------------------------
    # 发送：单帧
    # ------------------------------------------------------------------
    def _compose_send(self) -> tuple[bytes, bytes]:
        mode = self.send_seg.current()
        text = self.send_editor.toPlainText()
        data = protocol.parse_payload(text, mode, self._encoding)
        if not data:
            raise protocol.ParseError("发送内容为空")
        crc = b""
        if self.send_checksum_switch.isChecked():
            algo = self.send_algo_combo.currentData() or "none"
            if algo != "none":
                crc = protocol.frame_checksum(
                    data, algo, self.send_endian_combo.currentData() or "little",
                    skip=self.send_skip_spin.value())
                data = data + crc
        if mode == protocol.MODE_TEXT:
            data += _newline_bytes(self.send_newline_combo.currentData())
        return data, crc

    def _update_preview(self) -> None:
        mode = self.send_seg.current()
        algo = self.send_algo_combo.currentData() or "none"
        size = protocol.checksum_size(algo)
        self.send_endian_combo.setEnabled(
            self.send_checksum_switch.isChecked() and size > 1)
        self.send_skip_spin.setEnabled(
            self.send_checksum_switch.isChecked() and size > 0)
        if not self.send_editor.toPlainText().strip():
            self.preview_label.setText("输入内容后显示实际字节")
            self.preview_count.setText("")
            self.checksum_label.setText("未追加校验")
            self.send_error.setVisible(False)
            self._payload_ok = False
            self._refresh_send_controls()
            return
        try:
            payload, crc = self._compose_send()
        except protocol.ParseError as exc:
            self.send_error.setText(str(exc))
            self.send_error.setVisible(True)
            self.preview_label.setText("—")
            self.preview_count.setText("")
            self.checksum_label.setText("未追加校验")
            self._payload_ok = False
            self._refresh_send_controls()
            return
        self.send_error.setVisible(False)
        preview = protocol.format_checksum_bytes(payload[:48])
        if len(payload) > 48:
            preview += " …"
        self.preview_label.setText(preview)
        self.preview_count.setText("%d B" % len(payload))
        if crc:
            endian = protocol.ENDIAN_LABELS.get(
                self.send_endian_combo.currentData() or "little", "")
            note = "末尾校验 %s · %s · %s" % (
                protocol.format_checksum_bytes(crc),
                protocol.checksum_spec(algo).label, endian)
            if self.send_skip_spin.value():
                note += " · 跳过 %d B" % self.send_skip_spin.value()
            if mode == protocol.MODE_TEXT:
                note += " · 校验在行尾前"
            self.checksum_label.setText(note)
        else:
            self.checksum_label.setText("未追加校验")
        self._payload_ok = True
        self._refresh_send_controls()

    def _on_send_mode_changed(self, mode: str) -> None:
        placeholders = {
            protocol.MODE_HEX: "AA 55 01 02 0D 0A\n"
                               "支持空格、逗号、0x 前缀与 // 注释",
            protocol.MODE_TEXT: "输入要发送的文本，例如：AT+VERSION?",
            protocol.MODE_DEC: "170 85 1 2（0..255）",
            protocol.MODE_BIN: "10101010 01010101",
        }
        self.send_editor.setPlaceholderText(placeholders.get(mode, ""))
        self._update_send_states()
        self._update_preview()
        self._schedule_save()

    def _on_send_checksum_toggled(self, checked: bool) -> None:
        self._update_send_states()
        self._update_preview()
        self._schedule_save()

    def _on_send_checksum_detail(self, *args) -> None:
        self._update_preview()
        self._schedule_save()

    def _on_send_newline_changed(self, *args) -> None:
        self._update_preview()
        self._schedule_save()

    def _on_loop_toggled(self, checked: bool) -> None:
        self._update_send_states()
        self._schedule_save()

    def _update_send_states(self) -> None:
        self.send_text_opts.setVisible(
            self.send_seg.current() == protocol.MODE_TEXT)
        self.send_checksum_opts.setVisible(
            self.send_checksum_switch.isChecked())
        self.send_loop_opts.setVisible(self.send_loop_switch.isChecked())
        self.send_algo_combo.setEnabled(
            self.send_checksum_switch.isChecked())
        self._refresh_send_controls()

    def _refresh_send_controls(self) -> None:
        busy = self._busy_kind
        connected = self._link.is_open()
        if busy == "loop":
            self.send_btn.setText("停止循环发送")
            self._set_kind(self.send_btn, "danger")
            self.send_btn.setEnabled(True)
        else:
            if self.send_loop_switch.isChecked():
                self.send_btn.setText("开始循环发送  Ctrl+Enter")
            else:
                self.send_btn.setText("发送  Ctrl+Enter")
            self._set_kind(self.send_btn, "primary")
            self.send_btn.setEnabled(
                busy is None and connected and self._payload_ok)

        if busy == "sequence":
            self.seq_start_btn.setText("停止序列发送")
            self._set_kind(self.seq_start_btn, "danger")
            self.seq_start_btn.setEnabled(True)
        else:
            self.seq_start_btn.setText("按序开始发送")
            self._set_kind(self.seq_start_btn, "primary")
            self.seq_start_btn.setEnabled(
                busy is None and connected and bool(self._sequence_frames))

        if busy == "file":
            self.file_start_btn.setText("停止文件发送")
            self._set_kind(self.file_start_btn, "danger")
            self.file_start_btn.setEnabled(True)
        else:
            self.file_start_btn.setText("开始发送文件")
            self._set_kind(self.file_start_btn, "primary")
            self.file_start_btn.setEnabled(busy is None and connected)

        self.stop_btn.setVisible(busy is not None)
        labels = {"loop": "循环发送", "sequence": "序列发送",
                  "file": "文件发送"}
        self.send_busy_badge.setText(labels.get(busy, "空闲"))

    def _save_recent(self, text: str, mode: str) -> None:
        entry = {"text": text, "mode": mode}
        self._recent = [item for item in self._recent
                        if not (item.get("mode") == mode
                                and item.get("text") == text)]
        self._recent.insert(0, entry)
        self._recent = self._recent[:12]
        self._refresh_recent()
        self._schedule_save()

    def _refresh_recent(self) -> None:
        with QSignalBlocker(self.recent_combo):
            self.recent_combo.clear()
            self.recent_combo.addItem("最近发送…", None)
            for item in self._recent:
                if not isinstance(item, dict):
                    continue
                mode = item.get("mode", "HEX")
                text = protocol.preview_text(str(item.get("text", "")), 36)
                self.recent_combo.addItem("[%s] %s" % (mode, text), item)
            self.recent_combo.setCurrentIndex(0)

    def _on_recent_activated(self, index: int) -> None:
        item = self.recent_combo.itemData(index)
        if not isinstance(item, dict):
            return
        mode = item.get("mode", "HEX")
        if mode not in protocol.MODE_ORDER:
            mode = "HEX"
        self.send_seg.set_current(mode)
        self.send_editor.setPlainText(str(item.get("text", "")))
        self._update_send_states()
        self._toast("已载入最近发送", "info", 1000)
        self.recent_combo.setCurrentIndex(0)

    def _clear_recent(self) -> None:
        self._recent = []
        self._refresh_recent()
        self._schedule_save()
        self._toast("最近发送记录已清空", "info", 1000)

    def _on_send_clicked(self) -> None:
        if self._busy_kind is not None:
            if self._busy_kind == "loop":
                self._engine.stop()
            return
        if not self._link.is_open():
            self._toast("请先连接串口", "warn")
            return
        try:
            payload, crc = self._compose_send()
        except protocol.ParseError as exc:
            self.send_error.setText(str(exc))
            self.send_error.setVisible(True)
            self._toast(str(exc), "warn", 2200)
            return
        text = self.send_editor.toPlainText()
        mode = self.send_seg.current()
        marker = "⊕" if crc else "·"
        self._save_recent(text, mode)
        if self.send_loop_switch.isChecked():
            interval = self.send_interval_spin.value()
            count = self.send_count_spin.value()
            if self._engine.start(
                    "循环发送",
                    sender.iter_loop(payload, interval, count, "循环发送",
                                     marker)):
                self._set_busy("loop")
                self.loop_progress.setVisible(True)
                self.loop_progress_label.setText("准备发送…")
                self._append_system(
                    "开始循环发送：%d B，间隔 %d ms，次数 %s。" % (
                        len(payload), interval,
                        "无限" if count == 0 else count))
            else:
                self._toast("发送任务启动失败", "error")
            return
        written = self._link.write(payload)
        if written != len(payload):
            message = "写入串口失败（%d/%d 字节）" % (
                max(written, 0), len(payload))
            self._append_system(message, "error")
            self._toast(message, "error", 2600)
            return
        self._record_tx(payload, marker, True)

    # ------------------------------------------------------------------
    # 发送任务
    # ------------------------------------------------------------------
    def _record_tx(self, data: bytes, marker: str = "·",
                   log: bool = True) -> None:
        self._tx_frames += 1
        self._tx_bytes += len(data)
        if log and not self._paused:
            self._pending_lines.append(
                self._make_line("TX", self._tx_frames, data, marker,
                                self._now()))

    def _on_tx_frame(self, data: bytes, label: str, log: bool,
                     marker: str) -> None:
        self._record_tx(data, marker or "·", log)

    def _on_tx_progress(self, current: int, total: int, note: str) -> None:
        kind = self._busy_kind
        bar = {"loop": self.loop_progress,
               "sequence": self.seq_progress,
               "file": self.file_progress}.get(kind)
        label = {"loop": self.loop_progress_label,
                 "sequence": self.seq_progress_label,
                 "file": self.file_progress_label}.get(kind)
        if bar is None or label is None:
            return
        if total > 0:
            bar.setRange(0, total)
            bar.setValue(min(current, total))
        else:
            bar.setRange(0, 0)
        label.setText(note)
        if kind == "sequence" and 1 <= current <= self.seq_table.rowCount():
            self.seq_table.selectRow(current - 1)

    def _set_busy(self, kind: str | None) -> None:
        self._busy_kind = kind
        self._sequence_selection_changed()
        self._refresh_send_controls()

    def _stop_job(self) -> None:
        if self._engine.is_running:
            self._engine.stop()

    def _on_tx_failed(self, message: str) -> None:
        self._append_system("发送失败：%s" % message, "error")
        self._toast(message, "error", 3000)

    def _on_tx_finished(self, reason: str) -> None:
        kind = self._busy_kind
        self._set_busy(None)
        for bar in (self.loop_progress, self.seq_progress,
                    self.file_progress):
            bar.setVisible(False)
            bar.setRange(0, 100)
            bar.setValue(0)
        if reason == "done":
            self._append_system("发送任务完成。")
            self._toast("发送任务完成", "success", 1600)
        elif reason == "stopped":
            self._append_system("发送任务已停止。")
            self._toast("发送任务已停止", "info", 1400)
        if kind == "sequence":
            self.seq_progress_label.setText(
                "发送完成" if reason == "done" else "已停止")
        elif kind == "file":
            self.file_progress_label.setText(
                "发送完成" if reason == "done" else "已停止")
        elif kind == "loop":
            self.loop_progress_label.setText(
                "发送完成" if reason == "done" else "已停止")

    # ------------------------------------------------------------------
    # 发送：序列
    # ------------------------------------------------------------------
    def _refresh_sequence_table(self) -> None:
        selected = self.seq_table.currentRow()
        with QSignalBlocker(self.seq_table):
            self.seq_table.setRowCount(0)
            for index, frame in enumerate(self._sequence_frames):
                self.seq_table.insertRow(index)
                values = [
                    str(index + 1),
                    frame.get("name", ""),
                    frame.get("mode", "HEX"),
                    protocol.preview_text(str(frame.get("text", "")), 32),
                    _short_checksum(frame.get("checksum", "none")),
                    str(int(frame.get("delay_ms", 100))),
                ]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if column in (0, 2, 4, 5):
                        item.setTextAlignment(Qt.AlignCenter)
                    if column == 3:
                        item.setToolTip(str(frame.get("text", "")))
                    self.seq_table.setItem(index, column, item)
            if 0 <= selected < self.seq_table.rowCount():
                self.seq_table.selectRow(selected)
            elif self.seq_table.rowCount():
                self.seq_table.selectRow(0)
        self.seq_count_label.setText("共 %d 帧" % len(self._sequence_frames))
        self._sequence_selection_changed()
        self._refresh_send_controls()

    def _sequence_selection_changed(self) -> None:
        row = self.seq_table.currentRow()
        busy = self._busy_kind is not None
        has = row >= 0 and not busy
        self.seq_edit_btn.setEnabled(has)
        self.seq_delete_btn.setEnabled(has)
        self.seq_up_btn.setEnabled(has and row > 0)
        self.seq_down_btn.setEnabled(
            has and row < self.seq_table.rowCount() - 1)
        for button in (self.seq_add_btn, self.seq_import_btn,
                       self.seq_export_btn):
            button.setEnabled(not busy)

    def _default_frame_algo(self) -> str:
        if self.send_checksum_switch.isChecked():
            return self.send_algo_combo.currentData() or "none"
        return "none"

    def _sequence_add(self) -> None:
        if self._busy_kind is not None:
            return
        dialog = dialogs.FrameDialog(
            self, None, len(self._sequence_frames) + 1, self._encoding,
            self._default_frame_algo(),
            self.send_newline_combo.currentData() or "none",
            self.send_endian_combo.currentData() or "little")
        if dialog.exec() == QDialog.Accepted and dialog.result_data():
            self._sequence_frames.append(dialog.result_data())
            self._refresh_sequence_table()
            self._schedule_save()

    def _sequence_edit(self) -> None:
        if self._busy_kind is not None:
            return
        row = self.seq_table.currentRow()
        if not (0 <= row < len(self._sequence_frames)):
            return
        dialog = dialogs.FrameDialog(
            self, self._sequence_frames[row], row + 1, self._encoding,
            self._default_frame_algo(),
            self.send_newline_combo.currentData() or "none",
            self.send_endian_combo.currentData() or "little")
        if dialog.exec() == QDialog.Accepted and dialog.result_data():
            self._sequence_frames[row] = dialog.result_data()
            self._refresh_sequence_table()
            self._schedule_save()

    def _sequence_delete(self) -> None:
        if self._busy_kind is not None:
            return
        row = self.seq_table.currentRow()
        if not (0 <= row < len(self._sequence_frames)):
            return
        frame = self._sequence_frames.pop(row)
        self._refresh_sequence_table()
        self._schedule_save()
        self._toast("已删除「%s」" % frame.get("name", "帧"), "info", 1000)

    def _sequence_move(self, delta: int) -> None:
        if self._busy_kind is not None:
            return
        row = self.seq_table.currentRow()
        target = row + delta
        if not (0 <= row < len(self._sequence_frames)):
            return
        if not (0 <= target < len(self._sequence_frames)):
            return
        self._sequence_frames[row], self._sequence_frames[target] = \
            self._sequence_frames[target], self._sequence_frames[row]
        self._refresh_sequence_table()
        self.seq_table.selectRow(target)
        self._schedule_save()

    def _sequence_import(self) -> None:
        if self._busy_kind is not None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "导入发送序列", "",
            "序列文件 (*.json *.txt);;所有文件 (*.*)")
        if not path:
            return
        try:
            new_frames = self._parse_imported_frames(path)
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", str(exc))
            return
        if not new_frames:
            QMessageBox.information(self, "导入", "没有找到可导入的帧。")
            return
        self._sequence_frames.extend(new_frames)
        self._refresh_sequence_table()
        self._schedule_save()
        self._toast("已导入 %d 帧" % len(new_frames), "success", 1800)

    def _parse_imported_frames(self, path: str) -> list[dict]:
        if Path(path).suffix.lower() == ".json":
            obj = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            items = obj.get("frames") if isinstance(obj, dict) else obj
            if not isinstance(items, list):
                raise ValueError("JSON 中缺少 frames 数组")
            result = []
            for item in items:
                if not isinstance(item, dict) or "text" not in item:
                    continue
                mode = item.get("mode", "HEX")
                if mode not in protocol.MODE_ORDER:
                    mode = "TEXT"
                algo = item.get("checksum", "none")
                if algo not in protocol.CHECKSUM_LOOKUP:
                    algo = "none"
                result.append({
                    "name": str(item.get("name", "帧")),
                    "mode": mode,
                    "text": str(item.get("text", "")),
                    "checksum": algo,
                    "delay_ms": int(item.get("delay_ms", 100)),
                    "repeat": max(1, int(item.get("repeat", 1))),
                })
            return result
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        result = []
        for line_no, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                protocol.parse_hex(line)
                mode = protocol.MODE_HEX
            except protocol.ParseError:
                mode = protocol.MODE_TEXT
            result.append({
                "name": "行 %d" % line_no,
                "mode": mode,
                "text": line,
                "checksum": "none",
                "delay_ms": 100,
                "repeat": 1,
            })
        return result

    def _sequence_export(self) -> None:
        if self._busy_kind is not None:
            return
        if not self._sequence_frames:
            self._toast("发送序列为空", "warn")
            return
        default = config.logs_dir() / (
            "send_sequence_%s.json" %
            datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        path, _ = QFileDialog.getSaveFileName(
            self, "导出发送序列", str(default),
            "序列 JSON (*.json);;所有文件 (*.*)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".json"
        try:
            Path(path).write_text(json.dumps(
                {"version": 1, "frames": self._sequence_frames},
                ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        self._toast("序列已导出 → %s" % Path(path).name, "success", 1800)

    def _sequence_start(self) -> None:
        if self._busy_kind is not None:
            if self._busy_kind == "sequence":
                self._engine.stop()
            return
        if not self._link.is_open():
            self._toast("请先连接串口", "warn")
            return
        if not self._sequence_frames:
            self._toast("发送序列为空，请先添加帧", "warn")
            return
        prepared = []
        for index, frame in enumerate(self._sequence_frames, 1):
            try:
                data = protocol.parse_payload(
                    str(frame.get("text", "")), frame.get("mode", "HEX"),
                    self._encoding)
                if not data:
                    raise protocol.ParseError("帧内容为空")
                algo = frame.get("checksum", "none")
                if algo != "none":
                    data = protocol.append_checksum(
                        data, algo,
                        self.send_endian_combo.currentData() or "little")
                if frame.get("mode") == protocol.MODE_TEXT:
                    data += _newline_bytes(
                        self.send_newline_combo.currentData())
            except protocol.ParseError as exc:
                QMessageBox.warning(
                    self, "序列帧有误",
                    "第 %d 帧「%s」：%s" % (
                        index, frame.get("name", "帧"), exc))
                return
            prepared.append(sender.PreparedFrame(
                name=str(frame.get("name", "帧 %d" % index)),
                data=data,
                delay_ms=int(frame.get("delay_ms", 100)),
                repeat=max(1, int(frame.get("repeat", 1))),
                marker="⊕" if frame.get("checksum", "none") != "none"
                else "·"))
        generator = sender.iter_sequence(
            prepared, self.seq_loops_spin.value(),
            self.seq_round_gap_spin.value())
        if self._engine.start("序列发送", generator):
            self._set_busy("sequence")
            self.seq_progress.setVisible(True)
            self.seq_progress_label.setText("准备按序发送…")
            self._append_system(
                "开始按序发送：%d 帧，循环 %s。" % (
                    len(prepared),
                    "无限" if self.seq_loops_spin.value() == 0
                    else "%d 轮" % self.seq_loops_spin.value()))
        else:
            self._toast("发送任务启动失败", "error")

    # ------------------------------------------------------------------
    # 发送：文件
    # ------------------------------------------------------------------
    def _browse_send_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要发送的文件", "",
            "所有文件 (*.*);;二进制文件 (*.bin);;文本文件 (*.txt)")
        if path:
            self._set_send_file(path)

    def _set_send_file(self, path: str) -> None:
        if not os.path.isfile(path):
            self._toast("文件不存在：%s" % path, "error", 2600)
            return
        self.file_zone.set_file(path)
        self._schedule_save()

    def _on_file_mode_changed(self, *args) -> None:
        binary = self.file_mode_combo.currentData() == "binary"
        self.file_stack.setCurrentIndex(0 if binary else 1)
        self._on_file_checksum(self.file_checksum_switch.isChecked())
        self._schedule_save()

    def _on_file_checksum(self, checked: bool) -> None:
        self.file_algo_combo.setEnabled(checked)
        self._schedule_save()

    def _file_start(self) -> None:
        if self._busy_kind is not None:
            if self._busy_kind == "file":
                self._engine.stop()
            return
        if not self._link.is_open():
            self._toast("请先连接串口", "warn")
            return
        path = self.file_zone.path
        if not path:
            self._browse_send_file()
            path = self.file_zone.path
            if not path:
                return
        binary = self.file_mode_combo.currentData() == "binary"
        repeat = self.file_repeat_spin.value()
        if binary:
            generator = sender.iter_file(
                path, True, self.file_chunk_spin.value(),
                self.file_interval_spin.value(), repeat=repeat)
            summary = "原始二进制，分块 %d B" % self.file_chunk_spin.value()
        else:
            algo = self.file_algo_combo.currentData() \
                if self.file_checksum_switch.isChecked() else "none"
            generator = sender.iter_file(
                path, False, 0, self.file_interval_spin.value(),
                self.file_newline_combo.currentData() or "keep",
                algo or "none",
                self.send_endian_combo.currentData() or "little",
                repeat)
            summary = "文本按行" + (
                "，逐行校验 %s" % protocol.checksum_spec(algo).label
                if algo and algo != "none" else "")
        if self._engine.start("文件发送", generator):
            self._set_busy("file")
            self.file_progress.setVisible(True)
            self.file_progress_label.setText("准备发送文件…")
            self._append_system(
                "开始发送文件：%s（%s），重复 %s。" % (
                    Path(path).name, summary,
                    "无限" if repeat == 0 else "%d 轮" % repeat))
        else:
            self._toast("发送任务启动失败", "error")

    # ------------------------------------------------------------------
    # 工具与快捷键
    # ------------------------------------------------------------------
    def _open_checksum_tool(self) -> None:
        text = ""
        if self.send_seg.current() == protocol.MODE_HEX:
            text = self.send_editor.toPlainText()
        else:
            try:
                payload = protocol.parse_payload(
                    self.send_editor.toPlainText(), self.send_seg.current(),
                    self._encoding)
                text = protocol.format_checksum_bytes(payload[:128])
            except protocol.ParseError:
                text = ""
        dialog = dialogs.ChecksumDialog(self, text)
        dialog.exec()

    def _open_about(self) -> None:
        dialogs.AboutDialog(self).exec()

    def eventFilter(self, obj, event) -> bool:
        # 编辑框获得焦点时，保证发送/清空/连接等快捷键不被文本框吞掉
        if obj is self.send_editor and event.type() == QEvent.KeyPress:
            key = event.key()
            if event.modifiers() & Qt.ControlModifier:
                if key in (Qt.Key_Return, Qt.Key_Enter):
                    self._on_send_clicked()
                    return True
                if key == Qt.Key_K:
                    self._clear_log()
                    return True
                if key == Qt.Key_L:
                    self.send_editor.setFocus()
                    return True
                if key == Qt.Key_S:
                    self._save_log()
                    return True
            elif key == Qt.Key_F5:
                self._toggle_connection()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------
    # 窗口关闭
    # ------------------------------------------------------------------
    def closeEvent(self, event) -> None:
        self._closing = True
        try:
            if self._engine.is_running:
                self._engine.stop()
            self._rx_gap_timer.stop()
            frames = self._splitter.flush()
            self._process_frames(frames)
            self._flush_ui()
            self._close_sink("程序退出", quiet=True)
            self._save_now()
            self._link.close()
        finally:
            super().closeEvent(event)
