#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""make_icon.py —— 用程序绘制应用图标，生成 assets/app.ico 与 app_icon.png。

需要 Pillow（仅打包/生成图标时使用）：
    python tools/make_icon.py
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication
from PIL import Image

import theme


def main() -> int:
    app = QApplication([])
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = {}
    for size in sizes:
        pixmap = theme._draw_logo(size)
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        pixmap.save(buffer, "PNG")
        images[size] = Image.open(io.BytesIO(bytes(buffer.data())))
    out = Path(__file__).resolve().parent.parent / "assets"
    out.mkdir(parents=True, exist_ok=True)
    base = images[256].convert("RGBA")
    base.save(out / "app_icon.png")
    base.save(out / "app.ico", format="ICO",
              sizes=[(s, s) for s in sizes])
    print("written:", out / "app.ico")
    print("written:", out / "app_icon.png")
    app.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
