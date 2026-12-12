#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""sender.py —— 发送任务调度与循环/序列/文件数据源。

所有任务都在主线程用细粒度定时器驱动，串口写入本身由 Qt 的非阻塞缓冲区
完成；当驱动缓冲区积压超过阈值时自动等待，避免一次性灌爆驱动。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Callable, Iterator

from PySide6.QtCore import QObject, QTimer, Qt, Signal

import protocol

MAX_PENDING_BYTES = 256 * 1024


@dataclass
class TxItem:
    """一次待发送的数据块。

    delay_ms 表示本块写完后到下一块的等待时间；data 为空表示仅延时
    （用于序列轮间间隔）。``log=False`` 用于文件分块，避免刷屏。
    """

    data: bytes = b""
    label: str = ""
    delay_ms: int = 0
    progress: tuple[int, int] | None = None
    note: str = ""
    log: bool = True
    marker: str = "·"


@dataclass
class PreparedFrame:
    name: str
    data: bytes
    delay_ms: int = 100
    repeat: int = 1
    marker: str = "·"


class SendEngine(QObject):
    """串行执行一个数据源（生成器），支持随时停止。"""

    frame_sent = Signal(bytes, str, bool, str)
    progress_changed = Signal(int, int, str)
    started = Signal(str)
    finished = Signal(str)      # done / stopped / error
    failed = Signal(str)

    def __init__(self, link_getter: Callable, parent=None) -> None:
        super().__init__(parent)
        self._link_getter = link_getter
        self._iterator: Iterator[TxItem] | None = None
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(5)
        self._timer.timeout.connect(self._tick)
        self._running = False
        self._due = 0.0
        self._job_name = ""
        self._last_progress = 0.0

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def job_name(self) -> str:
        return self._job_name

    def start(self, job_name: str, items: Iterator[TxItem]) -> bool:
        if self._running:
            return False
        link = self._link_getter()
        if link is None or not link.is_open():
            self.failed.emit("串口未连接，无法启动发送任务")
            return False
        self._job_name = job_name
        self._iterator = iter(items)
        self._running = True
        self._due = 0.0
        self._last_progress = 0.0
        self.started.emit(job_name)
        self._timer.start()
        return True

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._timer.stop()
        self._iterator = None
        self.finished.emit("stopped")

    # ------------------------------------------------------------------
    def _tick(self) -> None:
        if not self._running or self._iterator is None:
            return
        link = self._link_getter()
        if link is None or not link.is_open():
            self._fail("串口已断开，发送任务停止")
            return
        if link.bytes_to_write() > MAX_PENDING_BYTES:
            return
        budget = 64
        while self._running and budget > 0:
            now = time.monotonic()
            if now < self._due:
                break
            try:
                item = next(self._iterator)
            except StopIteration:
                self._finish("done")
                return
            except Exception as exc:  # 文件读取/编码等错误
                self._fail(str(exc))
                return
            if item.data:
                written = link.write(item.data)
                if written != len(item.data):
                    self._fail("写入串口失败（%d/%d 字节）" %
                               (max(written, 0), len(item.data)))
                    return
                self.frame_sent.emit(item.data, item.label, item.log,
                                     item.marker)
            self._due = now + max(0, int(item.delay_ms)) / 1000.0
            budget -= 1
            if item.progress is not None or item.note:
                self._emit_progress(item)
            if item.delay_ms > 0:
                break

    def _emit_progress(self, item: TxItem) -> None:
        now = time.monotonic()
        if now - self._last_progress < 0.06:
            return
        self._last_progress = now
        if item.progress is None:
            self.progress_changed.emit(0, 0, item.note)
        else:
            self.progress_changed.emit(item.progress[0], item.progress[1],
                                       item.note)

    def _finish(self, reason: str) -> None:
        self._running = False
        self._timer.stop()
        self._iterator = None
        self.finished.emit(reason)

    def _fail(self, message: str) -> None:
        self._running = False
        self._timer.stop()
        self._iterator = None
        self.failed.emit(message)
        self.finished.emit("error")


# ---------------------------------------------------------------------------
# 数据源生成器
# ---------------------------------------------------------------------------
def iter_loop(data: bytes, interval_ms: int, count: int,
              label: str = "单帧循环", marker: str = "·") -> Iterator[TxItem]:
    """同一帧循环发送；count=0 表示无限。"""
    sent = 0
    total = max(0, int(count))
    interval = max(0, int(interval_ms))
    while total == 0 or sent < total:
        if total:
            note = "第 %d/%d 次" % (sent + 1, total)
            progress = (sent + 1, total)
        else:
            note = "第 %d 次（无限循环）" % (sent + 1)
            progress = (0, 0)
        yield TxItem(data=data, label=label, delay_ms=interval,
                     progress=progress, note=note, marker=marker)
        sent += 1


def iter_sequence(frames: list[PreparedFrame], loops: int,
                  round_gap_ms: int = 0) -> Iterator[TxItem]:
    """按列表顺序发送，可重复整轮。"""
    if not frames:
        raise ValueError("发送序列为空")
    loops = max(0, int(loops))
    round_index = 0
    while loops == 0 or round_index < loops:
        round_index += 1
        total_rounds = loops if loops else 0
        for index, frame in enumerate(frames):
            repeat = max(1, int(frame.repeat))
            for rep in range(repeat):
                extra = ""
                if repeat > 1:
                    extra = " · 重复 %d/%d" % (rep + 1, repeat)
                if total_rounds:
                    note = "第 %d/%d 轮 · 帧 %d/%d%s" % (
                        round_index, total_rounds, index + 1, len(frames), extra)
                else:
                    note = "第 %d 轮 · 帧 %d/%d%s" % (
                        round_index, index + 1, len(frames), extra)
                delay = max(0, int(frame.delay_ms))
                is_last = index == len(frames) - 1 and rep == repeat - 1
                if is_last:
                    delay += max(0, int(round_gap_ms))
                yield TxItem(data=frame.data, label=frame.name,
                             delay_ms=delay,
                             progress=(index + 1, len(frames)), note=note,
                             marker=frame.marker)


def _split_line_ending(line: bytes) -> tuple[bytes, bytes]:
    ending = b""
    body = line
    if body.endswith(b"\n"):
        ending = b"\n" + ending
        body = body[:-1]
    if body.endswith(b"\r"):
        ending = b"\r" + ending
        body = body[:-1]
    return body, ending


def _newline_bytes(mode: str, original: bytes) -> bytes:
    if mode == "keep":
        return original
    if mode == "crlf":
        return b"\r\n"
    if mode == "lf":
        return b"\n"
    if mode == "cr":
        return b"\r"
    return b""


def iter_file(path: str, binary: bool, chunk_size: int, interval_ms: int,
              newline_mode: str = "keep", checksum_algo: str = "none",
              endian: str = "little", repeat: int = 1) -> Iterator[TxItem]:
    """按原始分块或按文本行发送文件。"""
    if not os.path.isfile(path):
        raise ValueError("文件不存在：%s" % path)
    size = os.path.getsize(path)
    if size == 0:
        raise ValueError("文件为空")
    name = os.path.basename(path)
    loops = max(0, int(repeat))
    chunk_size = max(1, int(chunk_size))
    interval = max(0, int(interval_ms))
    round_index = 0

    while loops == 0 or round_index < loops:
        round_index += 1
        if binary:
            sent_in_round = 0
            with open(path, "rb") as handle:
                while True:
                    chunk = handle.read(chunk_size)
                    if not chunk:
                        break
                    sent_in_round += len(chunk)
                    if loops:
                        total = size * loops
                        current = (round_index - 1) * size + sent_in_round
                        progress = (current, total)
                        note = "第 %d/%d 轮 · %s / %s" % (
                            round_index, loops,
                            protocol.human_bytes(sent_in_round),
                            protocol.human_bytes(size))
                    else:
                        progress = (0, 0)
                        note = "第 %d 轮 · %s / %s" % (
                            round_index,
                            protocol.human_bytes(sent_in_round),
                            protocol.human_bytes(size))
                    yield TxItem(data=chunk, label=name, delay_ms=interval,
                                 progress=progress, note=note, log=False,
                                 marker="·")
        else:
            read_in_round = 0
            with open(path, "rb") as handle:
                line_no = 0
                while True:
                    line = handle.readline()
                    if not line:
                        break
                    line_no += 1
                    read_in_round += len(line)
                    body, ending = _split_line_ending(line)
                    if not body:
                        continue
                    payload = body
                    if checksum_algo != "none":
                        payload += protocol.frame_checksum(
                            payload, checksum_algo, endian)
                    payload += _newline_bytes(newline_mode, ending)
                    if loops:
                        total = size * loops
                        current = (round_index - 1) * size + read_in_round
                        progress = (current, total)
                        note = "第 %d/%d 轮 · 行 %d · %s" % (
                            round_index, loops, line_no,
                            protocol.human_bytes(read_in_round))
                    else:
                        progress = (0, 0)
                        note = "第 %d 轮 · 行 %d · %s" % (
                            round_index, line_no,
                            protocol.human_bytes(read_in_round))
                    yield TxItem(data=payload, label="%s:%d" % (name, line_no),
                                 delay_ms=interval, progress=progress,
                                 note=note, log=False,
                                 marker="⊕" if checksum_algo != "none" else "·")
