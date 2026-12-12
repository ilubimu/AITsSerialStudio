#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""functional_probe.py —— 接收分帧、校验、存盘与导入的功能探针。"""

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

import protocol
import theme
from main_window import MainWindow


def main() -> int:
    app = QApplication([])
    theme.apply_theme(app, "dark")
    window = MainWindow()
    window.setAttribute(Qt.WA_DontShowOnScreen, True)
    window.resize(1480, 940)
    window.show()
    QTest.qWait(400)
    window.select_and_connect_demo()
    QTest.qWait(700)
    result = {}

    # 1) 结束符分帧：LABEL\n 两行应切出两帧
    window.framing_combo.setCurrentIndex(
        window.framing_combo.findData("delimiter"))
    window.delimiter_edit.setText("0A")
    window.include_delim_switch.setChecked(True)
    window.send_checksum_switch.setChecked(False)
    window.send_seg.set_current("HEX")
    window.send_editor.setPlainText("41 0A 42 0A")
    QTest.qWait(100)
    rx_before = window._rx_frames
    window._on_send_clicked()
    QTest.qWait(300)
    result["delimiter_frames"] = window._rx_frames - rx_before

    # 2) 帧尾校验错误：无校验的 3 字节帧应标错
    window.framing_combo.setCurrentIndex(window.framing_combo.findData("gap"))
    window.gap_spin.setValue(20)
    window.rx_check_switch.setChecked(True)
    window.send_editor.setPlainText("01 02 03")
    QTest.qWait(100)
    errors_before = window._crc_errors
    window._on_send_clicked()
    QTest.qWait(300)
    result["crc_errors_added"] = window._crc_errors - errors_before

    # 3) 文本接收存盘
    tmpdir = Path(tempfile.mkdtemp(prefix="serialstudio_"))
    text_path = tmpdir / "rx.txt"
    window.rx_format_combo.setCurrentIndex(
        window.rx_format_combo.findData("text"))
    window.rx_path_edit.setText(str(text_path))
    window.rx_save_switch.setChecked(True)
    QTest.qWait(100)
    window.send_editor.setPlainText("AA 55 01")
    window.send_checksum_switch.setChecked(True)
    window._on_send_clicked()
    QTest.qWait(350)
    window.rx_save_switch.setChecked(False)
    QTest.qWait(100)
    text_data = text_path.read_text(encoding="utf-8") if text_path.exists() \
        else ""
    result["text_sink_bytes"] = len(text_data.encode("utf-8"))
    result["text_sink_has_rx"] = "RX" in text_data
    result["text_sink_has_crc_mark"] = ("✓" in text_data or "✗" in text_data)

    # 4) 二进制接收存盘：写入字节数应等于期间 RX 字节数
    bin_path = tmpdir / "rx.bin"
    window.rx_format_combo.setCurrentIndex(
        window.rx_format_combo.findData("bin"))
    window.rx_path_edit.setText(str(bin_path))
    window.rx_save_switch.setChecked(True)
    QTest.qWait(100)
    rx_bytes_before = window._rx_bytes
    window.send_editor.setPlainText("10 20 30 40 50")
    window._on_send_clicked()
    QTest.qWait(350)
    window.rx_save_switch.setChecked(False)
    QTest.qWait(100)
    bin_size = bin_path.stat().st_size if bin_path.exists() else 0
    result["bin_sink_size"] = bin_size
    result["bin_sink_matches_rx"] = (
        bin_size == window._rx_bytes - rx_bytes_before)

    # 5) GBK 文本收发
    window.encoding_combo.setCurrentIndex(
        window.encoding_combo.findData("gbk"))
    window.display_seg.set_current("TEXT", emit=True)
    window.send_seg.set_current("TEXT", emit=True)
    window.send_checksum_switch.setChecked(False)
    window.send_newline_combo.setCurrentIndex(0)
    window.send_editor.setPlainText("中文测试")
    window.send_loop_switch.setChecked(False)
    QTest.qWait(100)
    window._on_send_clicked()
    QTest.qWait(300)
    result["gbk_visible"] = "中文测试" in window.log.document().toPlainText()

    # 6) 序列导入解析
    json_path = tmpdir / "seq.json"
    json_path.write_text(json.dumps({"frames": [
        {"name": "A", "mode": "HEX", "text": "AA 55", "checksum": "none"},
        {"name": "B", "mode": "TEXT", "text": "hello"},
    ]}, ensure_ascii=False), encoding="utf-8")
    result["json_import"] = len(window._parse_imported_frames(str(json_path)))
    txt_path = tmpdir / "seq.txt"
    txt_path.write_text("AA 55 01\nhello world\n", encoding="utf-8")
    imported = window._parse_imported_frames(str(txt_path))
    result["txt_import"] = len(imported)
    result["txt_import_modes"] = [item["mode"] for item in imported]

    # 7) 分帧器直接验证固定长度
    splitter = protocol.FrameSplitter()
    result["length_split"] = [
        len(f) for f in splitter.feed(bytes(range(100)), "length", length=32)]

    print(json.dumps(result, ensure_ascii=False, indent=2))
    (Path(tempfile.gettempdir()) / "serialstudio_functional.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    window.close()
    app.processEvents()
    return 0


if __name__ == "__main__":
    sys.exit(main())
