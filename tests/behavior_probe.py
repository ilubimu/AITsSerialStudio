#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""behavior_probe.py —— 暂停、无限循环停止、二进制文件、最近记录、配置保存。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import config
import theme
from main_window import MainWindow


def main() -> int:
    app = QApplication([])
    theme.apply_theme(app, "dark")
    window = MainWindow()
    window.setAttribute(Qt.WA_DontShowOnScreen, True)
    window.resize(1480, 940)
    window.show()
    QTest.qWait(300)
    window.select_and_connect_demo()
    QTest.qWait(700)
    result = {}

    # 发送一段正常数据，作为最近记录
    window.send_seg.set_current("HEX", emit=True)
    window.send_checksum_switch.setChecked(True)
    window.send_editor.setPlainText("AA 55 01 02")
    QTest.qWait(100)
    window._on_send_clicked()
    QTest.qWait(250)

    # 1) 暂停显示：计数继续，日志暂停
    window.send_editor.setPlainText("03 04")
    QTest.qWait(100)
    window.pause_btn.setChecked(True)
    QTest.qWait(100)
    rx_before = window._rx_frames
    window._on_send_clicked()
    QTest.qWait(300)
    result["paused_dropped"] = window._paused_dropped
    result["paused_rx_delta"] = window._rx_frames - rx_before
    window.pause_btn.setChecked(False)
    QTest.qWait(200)

    # 2) 无限循环发送并可停止
    window.send_loop_switch.setChecked(True)
    window.send_count_spin.setValue(0)
    window.send_interval_spin.setValue(40)
    window.send_editor.setPlainText("01 02 03")
    QTest.qWait(100)
    tx_before = window._tx_frames
    window._on_send_clicked()
    QTest.qWait(350)
    result["loop_running"] = window._busy_kind
    window._stop_job()
    QTest.qWait(250)
    result["loop_tx_delta"] = window._tx_frames - tx_before
    result["loop_stopped"] = window._busy_kind is None
    window.send_loop_switch.setChecked(False)

    # 3) 二进制文件：500 B / 100 B × 2 轮 = 10 帧
    tmpdir = Path(tempfile.mkdtemp(prefix="serialstudio_beh_"))
    bin_path = tmpdir / "payload.bin"
    bin_path.write_bytes(bytes(range(250)) + bytes(range(250)))
    window._set_send_file(str(bin_path))
    window.file_mode_combo.setCurrentIndex(0)
    window.file_chunk_spin.setValue(100)
    window.file_interval_spin.setValue(0)
    window.file_repeat_spin.setValue(2)
    window.send_tabs.setCurrentIndex(2)
    QTest.qWait(100)
    tx_before = window._tx_frames
    window._file_start()
    QTest.qWait(900)
    result["file_binary_tx"] = window._tx_frames - tx_before
    result["file_binary_busy"] = window._busy_kind
    result["file_binary_label"] = window.file_progress_label.text()

    # 4) 最近发送载入
    count = window.recent_combo.count()
    result["recent_items"] = count
    if count > 1:
        window.recent_combo.setCurrentIndex(1)
        window._on_recent_activated(1)
        result["recent_loaded_mode"] = window.send_seg.current()
        result["recent_loaded_text"] = window.send_editor.toPlainText()

    # 5) 文本行尾
    window.send_seg.set_current("TEXT", emit=True)
    window.send_checksum_switch.setChecked(False)
    window.send_newline_combo.setCurrentIndex(
        window.send_newline_combo.findData("crlf"))
    window.send_editor.setPlainText("AB")
    QTest.qWait(100)
    result["text_newline_payload"] = window._compose_send()[0].hex()

    # 6) 关闭保存配置
    window.close()
    QTest.qWait(100)
    settings_file = config.settings_path()
    result["settings_file"] = str(settings_file)
    result["settings_exists"] = settings_file.exists()
    if settings_file.exists():
        saved = json.loads(settings_file.read_text(encoding="utf-8"))
        result["saved_send_mode"] = saved.get("send", {}).get("mode")
        result["saved_text"] = saved.get("send", {}).get("text")
        result["saved_chunk"] = saved.get("send", {}).get("file_chunk")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    (Path(tempfile.gettempdir()) / "serialstudio_behavior.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
