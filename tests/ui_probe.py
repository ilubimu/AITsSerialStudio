#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""ui_probe.py —— 开发期界面/功能探针（不参与打包）。

用法（Windows，隐藏窗口渲染）：
    set QT_QPA_PLATFORM=windows
    set SERIALSTUDIO_CONFIG=<临时目录>
    python tests/ui_probe.py docs
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QScrollArea

import dialogs
import protocol
import theme
from main_window import MainWindow


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    theme.apply_theme(app, "dark")
    window = MainWindow()
    window.setAttribute(Qt.WA_DontShowOnScreen, True)
    window.resize(1520, 950)
    window.show()
    QTest.qWait(400)

    result = {}
    window.select_and_connect_demo()
    QTest.qWait(800)

    # 滚动左侧到底部，检查分帧/显示/校验/存盘卡片
    left = window.findChild(QScrollArea, "LeftScroll")
    if left:
        left.verticalScrollBar().setValue(left.verticalScrollBar().maximum())
        QTest.qWait(200)
        window.grab().save(str(out / "probe-left-bottom.png"))
        left.verticalScrollBar().setValue(0)

    # 序列帧
    window._sequence_frames = [
        {"name": "读版本", "mode": "HEX", "text": "AA 55 03 00 00 01",
         "checksum": "crc16_modbus", "delay_ms": 300, "repeat": 1},
        {"name": "PING", "mode": "TEXT", "text": "PING", "checksum": "none",
         "delay_ms": 300, "repeat": 1},
        {"name": "设置输出", "mode": "HEX", "text": "AA 55 04 01 64",
         "checksum": "crc16_modbus", "delay_ms": 300, "repeat": 2},
    ]
    window._refresh_sequence_table()
    window.seq_loops_spin.setValue(2)
    window.seq_round_gap_spin.setValue(120)
    window.send_tabs.setCurrentIndex(1)
    QTest.qWait(200)
    window.grab().save(str(out / "probe-sequence.png"))

    tx_before = window._tx_frames
    window._sequence_start()
    QTest.qWait(700)
    window.grab().save(str(out / "probe-sequence-running.png"))
    busy_running = window._busy_kind
    QTest.qWait(2200)
    result["sequence_tx"] = window._tx_frames - tx_before
    result["sequence_busy_running"] = busy_running
    result["sequence_busy_done"] = window._busy_kind
    result["sequence_progress"] = window.seq_progress_label.text()

    # 文件发送
    fd, path = tempfile.mkstemp(suffix=".txt", text=False)
    os.close(fd)
    Path(path).write_bytes(
        b"AA 55 01 00\r\nhello\r\nAA 55 02 00\r\nworld\r\n")
    window._set_send_file(path)
    window.file_mode_combo.setCurrentIndex(1)
    window.file_checksum_switch.setChecked(True)
    window.file_interval_spin.setValue(40)
    window.file_repeat_spin.setValue(1)
    window.send_tabs.setCurrentIndex(2)
    QTest.qWait(200)
    window.grab().save(str(out / "probe-file.png"))
    tx_before = window._tx_frames
    window._file_start()
    QTest.qWait(700)
    result["file_tx"] = window._tx_frames - tx_before
    result["file_busy"] = window._busy_kind
    result["file_progress"] = window.file_progress_label.text()

    # 单帧循环
    window.send_tabs.setCurrentIndex(0)
    window.send_seg.set_current("HEX")
    window.send_editor.setPlainText("01 02 03 04")
    window.send_checksum_switch.setChecked(False)
    window.send_loop_switch.setChecked(True)
    window.send_interval_spin.setValue(120)
    window.send_count_spin.setValue(3)
    QTest.qWait(200)
    tx_before = window._tx_frames
    window._on_send_clicked()
    QTest.qWait(800)
    result["loop_tx"] = window._tx_frames - tx_before
    result["loop_busy"] = window._busy_kind

    # 文本模式
    window.send_tabs.setCurrentIndex(0)
    window.display_seg.set_current("TEXT", emit=True)
    window.encoding_combo.setCurrentIndex(
        window.encoding_combo.findData("utf-8"))
    window.send_seg.set_current("TEXT", emit=True)
    window.send_checksum_switch.setChecked(False)
    window.send_newline_combo.setCurrentIndex(
        window.send_newline_combo.findData("crlf"))
    window.send_editor.setPlainText("Hello AITs!")
    QTest.qWait(120)
    window._on_send_clicked()
    QTest.qWait(300)
    window.grab().save(str(out / "probe-text-mode.png"))

    # 对话框
    frame_data = protocol.append_checksum(b"\xAA\x55\x01\x02\x03",
                                          "crc16_modbus", "little")
    dialog = dialogs.FrameDialog(
        window,
        {"name": "读版本", "mode": "HEX",
         "text": protocol.format_checksum_bytes(b"\xAA\x55\x03\x00\x00\x01"),
         "checksum": "crc16_modbus", "delay_ms": 120, "repeat": 1},
        2, "utf-8", "crc16_modbus", "none", "little")
    dialog.show()
    QTest.qWait(250)
    dialog.grab().save(str(out / "probe-frame-dialog.png"))
    dialog.close()

    checksum_dialog = dialogs.ChecksumDialog(
        window, protocol.format_checksum_bytes(frame_data))
    checksum_dialog.tail_spin.setValue(2)
    checksum_dialog.show()
    QTest.qWait(250)
    checksum_dialog.grab().save(str(out / "probe-checksum-dialog.png"))
    checksum_dialog.close()

    about = dialogs.AboutDialog(window)
    about.show()
    QTest.qWait(200)
    about.grab().save(str(out / "probe-about.png"))
    about.close()

    # 浅色主题 + 序列页
    window._apply_theme("light")
    window.send_tabs.setCurrentIndex(1)
    QTest.qWait(300)
    window.grab().save(str(out / "probe-light-sequence.png"))

    # 清零
    QTest.qWait(300)
    window._reset_all_counters()
    result["reset_rx"] = window._rx_frames
    result["reset_tx"] = window._tx_frames
    result["reset_errors"] = window._crc_errors

    (out / "probe.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    window.close()
    app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
