#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""main.py —— AITs Serial Studio 启动入口。

用法：
    python main.py           正常启动
    python main.py --demo    启动后自动连接 DEMO 虚拟回环
    python main.py --smoke-test <目录>   无头/自动截图自测（开发用）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

import config
import theme


def _run_smoke(app: QApplication, window, out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    window.resize(1520, 950)
    window.select_and_connect_demo()
    window.display_seg.set_current("HEX")
    window.rx_check_switch.setChecked(True)
    window.send_editor.setPlainText("AA 55 01 02 03 04 05 06 07 08")

    # 等首个遥测帧真正处理完再发送，避免演示回显与遥测帧落在同一空闲间隔内
    def send_when_ready() -> None:
        if window._rx_frames >= 1:
            QTimer.singleShot(150, window._on_send_clicked)
        else:
            QTimer.singleShot(100, send_when_ready)

    QTimer.singleShot(300, send_when_ready)

    def capture_dark() -> None:
        window.grab().save(str(out / "screenshot-dark.png"))
        window._apply_theme("light")
        QTimer.singleShot(1500, capture_light)

    def capture_light() -> None:
        window.grab().save(str(out / "screenshot-light.png"))
        data = {
            "rx_frames": window._rx_frames,
            "rx_bytes": window._rx_bytes,
            "tx_frames": window._tx_frames,
            "tx_bytes": window._tx_bytes,
            "crc_errors": window._crc_errors,
            "link_open": window._link.is_open(),
            "log_lines": window.log.line_count,
            "send_enabled": window.send_btn.isEnabled(),
        }
        (out / "smoke.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        app.quit()

    QTimer.singleShot(3600, capture_dark)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AITs Serial Studio")
    parser.add_argument("--demo", action="store_true",
                        help="启动后自动连接 DEMO 虚拟回环")
    parser.add_argument("--smoke-test", metavar="DIR", default=None,
                        help="自动连接 DEMO、收发并保存界面截图（开发用）")
    args, qt_args = parser.parse_known_args(argv)

    app = QApplication([sys.argv[0]] + list(qt_args))
    app.setApplicationName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    app.setOrganizationName("AITs")
    app.setWindowIcon(theme.make_app_icon())
    theme.apply_theme(app, config.load_settings()["display"]["theme"])

    from main_window import MainWindow
    window = MainWindow()
    if args.smoke_test:
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
    window.show()

    if args.demo:
        QTimer.singleShot(250, window.select_and_connect_demo)
    if args.smoke_test:
        _run_smoke(app, window, args.smoke_test)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
