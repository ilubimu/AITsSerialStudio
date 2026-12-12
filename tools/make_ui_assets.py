#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""make_ui_assets.py —— 生成下拉/步进箭头贴图（深/浅主题各一套）。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

COLORS = {"dark": "#A9B7C9", "light": "#5B6B80"}


def chevron(direction: str, color: str) -> Image.Image:
    scale = 8
    canvas = (32 * scale, 20 * scale)
    image = Image.new("RGBA", canvas, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if direction == "down":
        points = [(3, 4), (16, 17), (29, 4)]
    else:
        points = [(3, 16), (16, 3), (29, 16)]
    points = [(x * scale, y * scale) for x, y in points]
    width = 4 * scale
    draw.line(points, fill=color, width=width, joint="curve")
    radius = width / 2
    for x, y in (points[0], points[-1]):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill=color)
    return image.resize((32, 20), Image.LANCZOS)


def main() -> int:
    out = Path(__file__).resolve().parent.parent / "assets"
    out.mkdir(parents=True, exist_ok=True)
    for theme_name, color in COLORS.items():
        for direction in ("down", "up"):
            path = out / ("arrow-%s-%s.png" % (direction, theme_name))
            chevron(direction, color).save(path)
            print("written:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
