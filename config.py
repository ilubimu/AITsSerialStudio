#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""config.py —— 应用常量与配置读写。"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

APP_NAME = "AITs Serial Studio"
APP_SHORT = "AITs Serial Studio"
APP_VERSION = "2.0.0"
APP_ID = "AITsSerialStudio"

DEFAULT_SETTINGS = {
    "serial": {
        "port": "",
        "baud": 921600,
        "databits": 8,
        "stopbits": 1,
        "parity": "none",
        "flow": "none",
        "dtr": False,
        "rts": False,
    },
    "framing": {
        "mode": "gap",
        "gap_ms": 25,
        "max_frame": 16384,
        "length": 64,
        "delimiter": "0D 0A",
        "include_delim": True,
        "tail_flush": True,
    },
    "display": {
        "mode": "HEX",
        "encoding": "utf-8",
        "timestamp": True,
        "autoscroll": True,
        "frame_newline": True,
        "wrap": True,
        "font_px": 14,
        "theme": "dark",
    },
    "rx_check": {
        "enabled": False,
        "algo": "crc16_modbus",
        "skip": 0,
        "endian": "little",
    },
    "rx_save": {
        "enabled": False,
        "path": "",
        "format": "bin",
    },
    "send": {
        "mode": "HEX",
        "text": "",
        "newline": "none",
        "checksum_enabled": True,
        "algo": "crc16_modbus",
        "endian": "little",
        "skip": 0,
        "loop": False,
        "interval_ms": 100,
        "count": 0,
        "recent": [],
        "file_mode": "binary",
        "file_path": "",
        "file_chunk": 256,
        "file_interval": 10,
        "file_checksum": False,
        "file_algo": "crc16_modbus",
        "file_newline": "keep",
        "file_repeat": 1,
    },
    "sequence": {
        "frames": [],
        "loops": 1,
        "round_gap_ms": 200,
    },
    "window": {
        "geometry": "",
        "splitter": [292, 760, 408],
    },
}


def app_root() -> Path:
    """程序所在目录（打包后为 exe 目录，开发时为源码目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def config_dir() -> Path:
    """配置目录；可用 SERIALSTUDIO_CONFIG 环境变量重定向（测试/便携用）。"""
    override = os.environ.get("SERIALSTUDIO_CONFIG")
    if override:
        path = Path(override)
    else:
        path = app_root() / "config"
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return path
    except OSError:
        from PySide6.QtCore import QStandardPaths
        fallback = Path(QStandardPaths.writableLocation(
            QStandardPaths.AppConfigLocation))
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def settings_path() -> Path:
    return config_dir() / "settings.json"


def logs_dir() -> Path:
    path = app_root() / "logs"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        path = config_dir() / "logs"
        path.mkdir(parents=True, exist_ok=True)
    return path


def _merge(base: dict, incoming: dict) -> dict:
    """把保存的配置合并到默认配置上，兼容旧版本缺字段。"""
    for key, value in (incoming or {}).items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base


def load_settings() -> dict:
    data = copy.deepcopy(DEFAULT_SETTINGS)
    path = settings_path()
    try:
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                _merge(data, saved)
    except (OSError, ValueError, TypeError):
        pass
    return data


def save_settings(data: dict) -> bool:
    path = settings_path()
    try:
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        os.replace(temp, path)
        return True
    except OSError:
        return False
