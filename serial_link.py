#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""serial_link.py —— 串口链路封装。

真实串口使用 QtSerialPort；另提供 DEMO 虚拟回环，方便无硬件时验证收发、
校验和统计功能。
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtSerialPort import QSerialPort, QSerialPortInfo

import protocol

DEMO_PORT_NAME = "DEMO"
DEMO_LABEL = "DEMO · 虚拟回环"

PARITY_MAP = {
    "none": "NoParity",
    "even": "EvenParity",
    "odd": "OddParity",
    "mark": "MarkParity",
    "space": "SpaceParity",
}
PARITY_LABELS = [
    ("none", "无校验"), ("even", "偶校验"), ("odd", "奇校验"),
    ("mark", "标记"), ("space", "空格"),
]
FLOW_MAP = {
    "none": "NoFlowControl",
    "hardware": "HardwareControl",
    "software": "SoftwareControl",
}
FLOW_LABELS = [("none", "无流控"), ("hardware", "硬件 RTS/CTS"),
               ("software", "软件 XON/XOFF")]
STOPBITS_MAP = {1: "OneStop", 1.5: "OneAndHalfStop", 2: "TwoStop"}
STOPBITS_LABELS = [(1, "1"), (1.5, "1.5"), (2, "2")]


@dataclass(frozen=True)
class PortInfo:
    name: str
    description: str = ""
    manufacturer: str = ""
    vid: int = 0
    pid: int = 0

    def display(self) -> str:
        detail = self.description or self.manufacturer
        if detail and detail.lower() not in self.name.lower():
            return "%s · %s" % (self.name, detail)
        return self.name


def list_ports() -> list[PortInfo]:
    ports = []
    for info in QSerialPortInfo.availablePorts():
        try:
            vid = info.vendorIdentifier() if info.hasVendorIdentifier() else 0
            pid = info.productIdentifier() if info.hasProductIdentifier() else 0
        except Exception:
            vid = pid = 0
        ports.append(PortInfo(info.portName(), info.description(),
                              info.manufacturer(), vid, pid))

    def sort_key(item: PortInfo):
        m = re.search(r"(\d+)$", item.name)
        return (0, int(m.group(1))) if m else (1, item.name)

    ports.sort(key=sort_key)
    return ports


class DemoPort(QObject):
    """虚拟串口：回显写入数据，并周期性发送带 CRC16 的遥测帧。"""

    readyRead = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._buffer = bytearray()
        self._open = True
        self._seq = 0
        self._timer = QTimer(self)
        self._timer.setInterval(2500)
        self._timer.timeout.connect(self._heartbeat)
        self._timer.start()
        QTimer.singleShot(500, self._heartbeat)

    # ---- QIODevice 风格接口 ------------------------------------------------
    def is_open(self) -> bool:
        return self._open

    def bytes_available(self) -> int:
        return len(self._buffer)

    def read_all(self) -> bytes:
        data = bytes(self._buffer)
        self._buffer.clear()
        return data

    def write(self, data: bytes) -> int:
        if not self._open:
            return -1
        payload = bytes(data)
        if payload:
            QTimer.singleShot(15, lambda p=payload: self._echo(p))
        return len(payload)

    def bytes_to_write(self) -> int:
        return 0

    def close(self) -> None:
        self._open = False
        self._timer.stop()

    # ---- 内部 --------------------------------------------------------------
    def _inject(self, data: bytes) -> None:
        if not self._open:
            return
        self._buffer.extend(data)
        self.readyRead.emit()

    def _echo(self, payload: bytes) -> None:
        self._inject(payload)

    def _heartbeat(self) -> None:
        if not self._open:
            return
        self._seq = (self._seq + 1) & 0xFF
        now = time.monotonic()
        values = []
        for i in range(8):
            value = int(128 + 96 * math.sin(now * 1.7 + i * 0.55))
            values.append(max(0, min(255, value)))
        body = bytes([0x01, self._seq, len(values)]) + bytes(values)
        head = b"\xAA\x55" + bytes([len(body)])
        frame = head + body + protocol.checksum_bytes(
            head + body, "crc16_modbus", "little")
        self._inject(frame)


class SerialLink(QObject):
    """串口打开/关闭/读写与错误统一入口。"""

    received = Signal(bytes)
    opened = Signal(str, bool)       # 端口名, 是否 DEMO
    closed = Signal()
    failed = Signal(str)             # 致命错误（链路已关闭）
    noted = Signal(str)              # 非致命提示

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._port = None
        self._is_demo = False
        self._closing = False
        self._port_name = ""

    # ---- 状态 --------------------------------------------------------------
    def is_open(self) -> bool:
        if self._port is None:
            return False
        try:
            return bool(self._port.is_open() if self._is_demo
                        else self._port.isOpen())
        except RuntimeError:
            return False

    @property
    def port_name(self) -> str:
        return self._port_name

    @property
    def is_demo(self) -> bool:
        return self._is_demo

    # ---- 打开/关闭 ---------------------------------------------------------
    def open(self, port_name: str, baud: int, databits: int = 8,
             stopbits: float = 1, parity: str = "none", flow: str = "none",
             dtr: bool = False, rts: bool = False) -> tuple[bool, str]:
        self.close(emit=False)
        port_name = (port_name or "").strip()
        if not port_name:
            return False, "请选择串口"
        if not (1 <= int(baud) <= 12000000):
            return False, "波特率超出范围（1..12,000,000）"
        self._port_name = port_name
        self._is_demo = port_name.upper().startswith(DEMO_PORT_NAME)

        if self._is_demo:
            demo = DemoPort(self)
            demo.readyRead.connect(self._on_ready_read)
            self._port = demo
            self.opened.emit(port_name, True)
            return True, ""

        port = QSerialPort(self)
        port.setPortName(port_name)
        if not port.setBaudRate(int(baud)):
            port.deleteLater()
            return False, "当前驱动不支持波特率 %d" % int(baud)
        data_enum = getattr(QSerialPort, "Data%d" % int(databits), None)
        if data_enum is None:
            port.deleteLater()
            return False, "数据位只支持 5/6/7/8"
        port.setDataBits(data_enum)
        stop_name = STOPBITS_MAP.get(float(stopbits), "OneStop")
        port.setStopBits(getattr(QSerialPort, stop_name))
        parity_name = PARITY_MAP.get(parity, "NoParity")
        port.setParity(getattr(QSerialPort, parity_name))
        flow_name = FLOW_MAP.get(flow, "NoFlowControl")
        port.setFlowControl(getattr(QSerialPort, flow_name))

        if not port.open(QSerialPort.ReadWrite):
            message = port.errorString() or "未知错误"
            port.deleteLater()
            return False, "打开 %s 失败：%s" % (port_name, message)

        port.readyRead.connect(self._on_ready_read)
        port.errorOccurred.connect(self._on_error)
        try:
            port.clear(QSerialPort.AllDirections)
        except Exception:
            pass
        try:
            port.setDataTerminalReady(bool(dtr))
            if flow != "hardware":
                port.setRequestToSend(bool(rts))
        except Exception:
            pass

        self._port = port
        self.opened.emit(port_name, False)
        return True, ""

    def close(self, emit: bool = True) -> None:
        if self._port is None:
            return
        self._closing = True
        port = self._port
        self._port = None
        try:
            if self._is_demo:
                port.close()
                # 等待回显的 singleShot 结束再释放，避免对象提前销毁
                QTimer.singleShot(120, port.deleteLater)
            else:
                try:
                    port.readyRead.disconnect(self._on_ready_read)
                except (RuntimeError, TypeError):
                    pass
                try:
                    port.errorOccurred.disconnect(self._on_error)
                except (RuntimeError, TypeError):
                    pass
                port.close()
                port.deleteLater()
        except RuntimeError:
            pass
        self._is_demo = False
        self._closing = False
        self._port_name = ""
        if emit:
            self.closed.emit()

    # ---- 数据 --------------------------------------------------------------
    def write(self, data: bytes) -> int:
        if not self.is_open():
            return -1
        try:
            if self._is_demo:
                return self._port.write(bytes(data))
            return int(self._port.write(bytes(data)))
        except RuntimeError:
            return -1

    def bytes_to_write(self) -> int:
        if not self.is_open():
            return 0
        try:
            if self._is_demo:
                return self._port.bytes_to_write()
            return int(self._port.bytesToWrite())
        except RuntimeError:
            return 0

    def set_control_lines(self, dtr: bool, rts: bool) -> None:
        if not self.is_open() or self._is_demo:
            return
        try:
            self._port.setDataTerminalReady(bool(dtr))
            if self._port.flowControl() != QSerialPort.HardwareControl:
                self._port.setRequestToSend(bool(rts))
        except RuntimeError:
            pass

    # ---- 内部 --------------------------------------------------------------
    def _on_ready_read(self) -> None:
        if not self.is_open():
            return
        try:
            data = self._port.read_all() if self._is_demo \
                else bytes(self._port.readAll())
        except RuntimeError:
            return
        if data:
            self.received.emit(data)

    def _on_error(self, error) -> None:
        if self._closing or not self.is_open():
            return
        if error == QSerialPort.NoError:
            return
        try:
            detail = self._port.errorString()
        except RuntimeError:
            detail = ""
        text = "%s：%s" % (_error_name(error), detail or "未知错误")
        self.close(emit=False)
        self.failed.emit(text)


def _error_name(error) -> str:
    mapping = {
        QSerialPort.DeviceNotFoundError: "串口不存在",
        QSerialPort.PermissionError: "串口被占用或无权限",
        QSerialPort.OpenError: "串口打开失败",
        QSerialPort.NotOpenError: "串口未打开",
        QSerialPort.ResourceError: "串口设备异常（可能已拔出）",
        QSerialPort.TimeoutError: "串口操作超时",
        QSerialPort.UnknownError: "串口未知错误",
    }
    return mapping.get(error, "串口错误")
