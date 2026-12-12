#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""protocol.py —— 帧数据解析、进制格式化、校验算法与接收分帧。

本模块不依赖 Qt，可单独用 unittest 测试。
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# 进制模式
# ---------------------------------------------------------------------------
MODE_TEXT = "TEXT"
MODE_HEX = "HEX"
MODE_DEC = "DEC"
MODE_BIN = "BIN"

MODE_LABELS = {
    MODE_TEXT: "文本",
    MODE_HEX: "HEX",
    MODE_DEC: "DEC",
    MODE_BIN: "BIN",
}
MODE_ORDER = (MODE_TEXT, MODE_HEX, MODE_DEC, MODE_BIN)

ENCODINGS = {
    "utf-8": "UTF-8",
    "gbk": "GBK",
    "gb18030": "GB18030",
    "ascii": "ASCII",
    "latin-1": "Latin-1",
}

# 帧格式：空闲间隔 / 固定长度 / 结束符 / 按接收块
FRAMING_MODES = {
    "gap": "空闲间隔分帧",
    "length": "固定长度分帧",
    "delimiter": "结束符分帧",
    "chunk": "按接收块",
}


class ParseError(ValueError):
    """用户输入无法解析成字节流。"""


# ---------------------------------------------------------------------------
# 输入解析
# ---------------------------------------------------------------------------
_SEP_CHARS = set(" \t\r\n,;:_-")
_SEP_RE = re.compile(r"[\s,;:_\-]+")
_HEX_TOKEN = re.compile(r"0[xX][0-9a-fA-F]+|[0-9a-fA-F]+")
_DEC_TOKEN = re.compile(r"\d+")
_BIN_TOKEN = re.compile(r"0[bB][01]+|[01]+")


def strip_comments(text: str) -> str:
    """去掉行注释：``//`` 与 ``#`` 之后的内容。"""
    out = []
    for line in text.splitlines():
        cut = len(line)
        for mark in ("//", "#"):
            idx = line.find(mark)
            if 0 <= idx < cut:
                cut = idx
        out.append(line[:cut])
    return "\n".join(out)


def _bad_char(chunk: str) -> str:
    for ch in chunk:
        if not ch.isspace() and ch not in _SEP_CHARS:
            return ch
    return chunk[:1]


def _check_gaps(cleaned: str, start: int, end: int) -> None:
    gap = cleaned[start:end]
    if gap and not _SEP_RE.fullmatch(gap):
        bad = _bad_char(gap)
        raise ParseError("HEX 数据包含非法字符 “%s”" % bad)


def parse_hex(text: str) -> bytes:
    """宽松解析 HEX 文本。

    支持 ``AA 55``、``AA55``、``0xAA,0x55``、换行/逗号/分号分隔，
    以及 ``//``、``#`` 行注释。每个字节必须是两位十六进制。
    """
    cleaned = strip_comments(text)
    out = bytearray()
    pos = 0
    for m in _HEX_TOKEN.finditer(cleaned):
        _check_gaps(cleaned, pos, m.start())
        token = m.group(0)
        prefixed = token[:2].lower() == "0x"
        digits = token[2:] if prefixed else token
        if len(digits) % 2:
            if prefixed:
                digits = "0" + digits
            else:
                raise ParseError("HEX 字节需要两位一组：“%s”" % token)
        out.extend(bytes.fromhex(digits))
        pos = m.end()
    _check_gaps(cleaned, pos, len(cleaned))
    return bytes(out)


def parse_dec(text: str) -> bytes:
    """解析十进制字节，取值 0..255，支持空格/逗号/换行分隔。"""
    cleaned = strip_comments(text)
    out = bytearray()
    pos = 0
    for m in _DEC_TOKEN.finditer(cleaned):
        gap = cleaned[pos:m.start()]
        if gap and not _SEP_RE.fullmatch(gap):
            raise ParseError("DEC 数据包含非法字符 “%s”" % _bad_char(gap))
        value = int(m.group(0), 10)
        if value > 255:
            raise ParseError("DEC 字节超出范围（0..255）：%d" % value)
        out.append(value)
        pos = m.end()
    tail = cleaned[pos:]
    if tail and not _SEP_RE.fullmatch(tail):
        raise ParseError("DEC 数据包含非法字符 “%s”" % _bad_char(tail))
    return bytes(out)


def parse_bin(text: str) -> bytes:
    """解析二进制字节，支持 ``10101010`` 或 ``0b10101010``，最多 8 位。"""
    cleaned = strip_comments(text)
    out = bytearray()
    pos = 0
    for m in _BIN_TOKEN.finditer(cleaned):
        gap = cleaned[pos:m.start()]
        if gap and not _SEP_RE.fullmatch(gap):
            raise ParseError("BIN 数据包含非法字符 “%s”" % _bad_char(gap))
        token = m.group(0)
        digits = token[2:] if token[:2].lower() == "0b" else token
        if len(digits) > 8:
            raise ParseError("BIN 字节最多 8 位：“%s”" % token)
        out.append(int(digits, 2))
        pos = m.end()
    tail = cleaned[pos:]
    if tail and not _SEP_RE.fullmatch(tail):
        raise ParseError("BIN 数据包含非法字符 “%s”" % _bad_char(tail))
    return bytes(out)


def parse_payload(text: str, mode: str, encoding: str = "utf-8") -> bytes:
    """按界面模式把编辑框内容解析为字节流。"""
    if mode == MODE_HEX:
        return parse_hex(text)
    if mode == MODE_DEC:
        return parse_dec(text)
    if mode == MODE_BIN:
        return parse_bin(text)
    if mode == MODE_TEXT:
        try:
            return text.encode(encoding)
        except LookupError:
            raise ParseError("未知文本编码：%s" % encoding)
        except UnicodeEncodeError as exc:
            bad = exc.object[exc.start:exc.end]
            raise ParseError("字符 “%s” 无法用 %s 编码" %
                             (bad, ENCODINGS.get(encoding, encoding)))
    raise ParseError("未知数据格式：%s" % mode)


# ---------------------------------------------------------------------------
# 显示格式化
# ---------------------------------------------------------------------------
_CONTROL_GLYPHS = {
    "\x00": "␀", "\t": "␉", "\n": "␊", "\r": "␍",
}


def _visible_text(text: str) -> str:
    out = []
    for ch in text:
        glyph = _CONTROL_GLYPHS.get(ch)
        if glyph is not None:
            out.append(glyph)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append("·")
        else:
            out.append(ch)
    return "".join(out)


def format_payload(data: bytes, mode: str, encoding: str = "utf-8") -> str:
    """把一帧字节格式化为单行字符串（不会输出真正的换行）。"""
    if not data:
        return ""
    if mode == MODE_HEX:
        return " ".join("%02X" % b for b in data)
    if mode == MODE_DEC:
        return " ".join("%3d" % b for b in data).strip()
    if mode == MODE_BIN:
        return " ".join(format(b, "08b") for b in data)
    try:
        text = data.decode(encoding, errors="replace")
    except LookupError:
        text = data.decode("utf-8", errors="replace")
    return _visible_text(text)


def format_checksum_bytes(data: bytes) -> str:
    return " ".join("%02X" % b for b in data)


def format_count(value: int) -> str:
    return format(int(value), ",")


def human_bytes(value: float) -> str:
    value = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(value) < 1024.0 or unit == "TB":
            if unit == "B":
                return "%d B" % int(value)
            return "%.1f %s" % (value, unit)
        value /= 1024.0
    return "%.1f TB" % value


def human_rate(value: float) -> str:
    return human_bytes(value) + "/s"


def preview_text(text: str, limit: int = 52) -> str:
    text = text.replace("\r", " ").replace("\n", " ").strip()
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


# ---------------------------------------------------------------------------
# 校验算法
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ChecksumSpec:
    key: str
    label: str
    size: int


CHECKSUM_SPECS = (
    ChecksumSpec("none", "不校验", 0),
    ChecksumSpec("sum8", "SUM8 累加和", 1),
    ChecksumSpec("xor8", "XOR8 异或", 1),
    ChecksumSpec("lrc8", "LRC8 (Modbus ASCII)", 1),
    ChecksumSpec("sum16", "SUM16 累加和", 2),
    ChecksumSpec("crc16_modbus", "CRC16 / MODBUS", 2),
    ChecksumSpec("crc16_ccitt", "CRC16 / CCITT-FALSE", 2),
    ChecksumSpec("crc16_xmodem", "CRC16 / XMODEM", 2),
    ChecksumSpec("crc32", "CRC32", 4),
)
CHECKSUM_LOOKUP = {spec.key: spec for spec in CHECKSUM_SPECS}
CHECKSUM_ORDER = [spec.key for spec in CHECKSUM_SPECS]

ENDIAN_LABELS = {"little": "小端", "big": "大端"}


def checksum_spec(key: str) -> ChecksumSpec:
    return CHECKSUM_LOOKUP.get(key, CHECKSUM_LOOKUP["none"])


def checksum_size(key: str) -> int:
    return checksum_spec(key).size


def _crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def _crc16_ccitt(data: bytes, init: int) -> int:
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc & 0xFFFF


def checksum_value(data: bytes, key: str) -> int:
    """计算校验值（整数形式）。"""
    if key == "sum8":
        return sum(data) & 0xFF
    if key == "xor8":
        value = 0
        for byte in data:
            value ^= byte
        return value
    if key == "lrc8":
        return (-sum(data)) & 0xFF
    if key == "sum16":
        return sum(data) & 0xFFFF
    if key == "crc16_modbus":
        return _crc16_modbus(data)
    if key == "crc16_ccitt":
        return _crc16_ccitt(data, 0xFFFF)
    if key == "crc16_xmodem":
        return _crc16_ccitt(data, 0x0000)
    if key == "crc32":
        return zlib.crc32(data) & 0xFFFFFFFF
    return 0


def checksum_bytes(data: bytes, key: str, endian: str = "little") -> bytes:
    size = checksum_size(key)
    if size == 0:
        return b""
    value = checksum_value(data, key)
    return value.to_bytes(size, "big" if endian == "big" else "little",
                          signed=False)


def frame_checksum(frame: bytes, key: str, endian: str = "little",
                   skip: int = 0, tail: int = 0) -> bytes:
    """计算 frame 的校验字节。

    ``skip``：跳过帧头字节数；``tail``：帧尾预留的校验字节数（计算时排除）。
    """
    size = checksum_size(key)
    if size == 0:
        return b""
    start = max(0, int(skip))
    end = len(frame) - int(tail) if tail else len(frame)
    if end < start:
        end = start
    return checksum_bytes(frame[start:end], key, endian)


def append_checksum(payload: bytes, key: str, endian: str = "little",
                    skip: int = 0) -> bytes:
    """在数据末尾追加校验字节，返回完整帧。"""
    return payload + frame_checksum(payload, key, endian, skip=skip, tail=0)


def validate_frame(frame: bytes, key: str, endian: str = "little",
                   skip: int = 0) -> bool:
    """校验帧尾自带的多字节校验。帧长不足时返回 False。"""
    size = checksum_size(key)
    if size == 0 or len(frame) < size + max(0, int(skip)):
        return False
    expected = frame[len(frame) - size:]
    actual = frame_checksum(frame, key, endian, skip=skip, tail=size)
    return expected == actual


# ---------------------------------------------------------------------------
# 接收分帧
# ---------------------------------------------------------------------------
class FrameSplitter:
    """按配置把字节流切成帧。

    - ``gap``：只缓存，由外部空闲定时器调用 :meth:`flush` 出帧；
    - ``length``：每满 ``length`` 字节出一帧；
    - ``delimiter``：按结束符出帧（可保留/去除结束符）；
    - ``chunk``：每个接收块作为一帧。

    ``max_frame`` 用于兜底，防止对端异常导致缓存无限增长。
    """

    def __init__(self) -> None:
        self._buf = bytearray()

    @property
    def pending(self) -> int:
        return len(self._buf)

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes, mode: str = "gap", length: int = 64,
             delimiter: bytes = b"", include_delimiter: bool = True,
             max_frame: int = 16384) -> list[bytes]:
        if not data:
            return []
        max_frame = max(16, int(max_frame))
        self._buf.extend(data)
        out: list[bytes] = []

        if mode == "chunk":
            out.append(bytes(self._buf))
            self._buf.clear()
            return out

        if mode == "length":
            size = max(1, int(length))
            while len(self._buf) >= size:
                out.append(bytes(self._buf[:size]))
                del self._buf[:size]
            return out

        if mode == "delimiter" and delimiter:
            while True:
                idx = self._buf.find(delimiter)
                if idx < 0:
                    break
                end = idx + len(delimiter)
                frame = bytes(self._buf[:end]) if include_delimiter \
                    else bytes(self._buf[:idx])
                del self._buf[:end]
                if frame:
                    out.append(frame)
            while len(self._buf) > max_frame:
                out.append(bytes(self._buf[:max_frame]))
                del self._buf[:max_frame]
            return out

        # gap：缓存，等待空闲超时；超长时强制出帧
        while len(self._buf) >= max_frame:
            out.append(bytes(self._buf[:max_frame]))
            del self._buf[:max_frame]
        return out

    def flush(self) -> list[bytes]:
        """空闲超时/停止接收时，把缓存残留作为一帧发出。"""
        if not self._buf:
            return []
        frame = bytes(self._buf)
        self._buf.clear()
        return [frame]
