#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Author: Hengchen Tian (ilubimu)
"""协议层单元测试：python -m unittest discover -s tests -v"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import protocol as p  # noqa: E402


class ParseTests(unittest.TestCase):
    def test_hex_variants(self):
        self.assertEqual(p.parse_hex("AA 55 01 02"), b"\xAA\x55\x01\x02")
        self.assertEqual(p.parse_hex("aa55,0x01;02"), b"\xAA\x55\x01\x02")
        self.assertEqual(p.parse_hex("AA\n55\r\n01"), b"\xAA\x55\x01")
        self.assertEqual(p.parse_hex("AA 55 // tail\n01 # note"), b"\xAA\x55\x01")
        self.assertEqual(p.parse_hex("0x1"), b"\x01")
        self.assertEqual(p.parse_hex(""), b"")

    def test_hex_errors(self):
        with self.assertRaises(p.ParseError):
            p.parse_hex("AA 5")
        with self.assertRaises(p.ParseError):
            p.parse_hex("AA ZZ")
        with self.assertRaises(p.ParseError):
            p.parse_hex("AA55=")

    def test_dec(self):
        self.assertEqual(p.parse_dec("170 85 0 255"), b"\xAA\x55\x00\xFF")
        self.assertEqual(p.parse_dec("170,85;1"), b"\xAA\x55\x01")
        with self.assertRaises(p.ParseError):
            p.parse_dec("256")
        with self.assertRaises(p.ParseError):
            p.parse_dec("1 2 3x")

    def test_bin(self):
        self.assertEqual(p.parse_bin("10101010 01010101"), b"\xAA\x55")
        self.assertEqual(p.parse_bin("0b10101010,11111111"), b"\xAA\xFF")
        with self.assertRaises(p.ParseError):
            p.parse_bin("100000000")
        with self.assertRaises(p.ParseError):
            p.parse_bin("10102")

    def test_text_encoding(self):
        self.assertEqual(p.parse_payload("AB\r\n", p.MODE_TEXT), b"AB\r\n")
        self.assertEqual(p.parse_payload("中文", p.MODE_TEXT, "gbk"),
                         "中文".encode("gbk"))
        with self.assertRaises(p.ParseError):
            p.parse_payload("中文", p.MODE_TEXT, "ascii")


class FormatTests(unittest.TestCase):
    def test_hex(self):
        self.assertEqual(p.format_payload(b"\xAA\x55\x01", p.MODE_HEX),
                         "AA 55 01")

    def test_text_keeps_one_line(self):
        text = p.format_payload(b"AB\r\nCD\t\x01", p.MODE_TEXT)
        self.assertEqual(text, "AB␍␊CD␉·")
        self.assertNotIn("\n", text)

    def test_dec_bin(self):
        self.assertEqual(p.format_payload(b"\xAA\x55", p.MODE_DEC), "170  85")
        self.assertEqual(p.format_payload(b"\xAA\x55", p.MODE_BIN),
                         "10101010 01010101")

    def test_human(self):
        self.assertEqual(p.format_count(1234567), "1,234,567")
        self.assertEqual(p.human_bytes(0), "0 B")
        self.assertEqual(p.human_bytes(1536), "1.5 KB")


class ChecksumTests(unittest.TestCase):
    DATA = b"123456789"

    def test_known_vectors(self):
        self.assertEqual(p.checksum_value(self.DATA, "sum8"), 0xDD)
        self.assertEqual(p.checksum_value(self.DATA, "xor8"), 0x31)
        self.assertEqual(p.checksum_value(self.DATA, "lrc8"), 0x23)
        self.assertEqual(p.checksum_value(self.DATA, "crc16_modbus"), 0x4B37)
        self.assertEqual(p.checksum_value(self.DATA, "crc16_ccitt"), 0x29B1)
        self.assertEqual(p.checksum_value(self.DATA, "crc16_xmodem"), 0x31C3)
        self.assertEqual(p.checksum_value(self.DATA, "crc32"), 0xCBF43926)
        self.assertEqual(p.checksum_value(self.DATA, "sum16"),
                         sum(self.DATA))

    def test_endian(self):
        self.assertEqual(p.checksum_bytes(self.DATA, "crc16_modbus", "little"),
                         b"\x37\x4B")
        self.assertEqual(p.checksum_bytes(self.DATA, "crc16_modbus", "big"),
                         b"\x4B\x37")

    def test_append_and_validate(self):
        payload = b"\xAA\x55\x01\x02"
        frame = p.append_checksum(payload, "crc16_modbus", "little")
        self.assertEqual(len(frame), len(payload) + 2)
        self.assertTrue(p.validate_frame(frame, "crc16_modbus", "little"))
        self.assertFalse(p.validate_frame(frame, "crc16_modbus", "big"))
        damaged = bytearray(frame)
        damaged[2] ^= 0x01
        self.assertFalse(p.validate_frame(bytes(damaged), "crc16_modbus"))

    def test_skip_header(self):
        frame = p.append_checksum(b"HDR!" + b"\x01\x02\x03",
                                  "xor8", skip=4)
        self.assertTrue(p.validate_frame(frame, "xor8", skip=4))
        self.assertEqual(frame[-1], 0x01 ^ 0x02 ^ 0x03)

    def test_short_frame(self):
        self.assertFalse(p.validate_frame(b"\x01", "crc16_modbus"))


class SplitterTests(unittest.TestCase):
    def test_gap(self):
        s = p.FrameSplitter()
        self.assertEqual(s.feed(b"AB", "gap"), [])
        self.assertEqual(s.pending, 2)
        self.assertEqual(s.flush(), [b"AB"])
        self.assertEqual(s.flush(), [])

    def test_length(self):
        s = p.FrameSplitter()
        frames = s.feed(bytes(range(150)), "length", length=64)
        self.assertEqual([len(f) for f in frames], [64, 64])
        self.assertEqual(s.pending, 22)
        self.assertEqual(s.flush(), [bytes(range(128, 150))])

    def test_delimiter(self):
        s = p.FrameSplitter()
        frames = s.feed(b"AB\r\nCD\r\nE", "delimiter", delimiter=b"\r\n")
        self.assertEqual(frames, [b"AB\r\n", b"CD\r\n"])
        self.assertEqual(s.flush(), [b"E"])

    def test_delimiter_strip(self):
        s = p.FrameSplitter()
        frames = s.feed(b"AB\r\nCD\r\n", "delimiter", delimiter=b"\r\n",
                        include_delimiter=False)
        self.assertEqual(frames, [b"AB", b"CD"])

    def test_delimiter_across_chunks(self):
        s = p.FrameSplitter()
        self.assertEqual(s.feed(b"AB\r", "delimiter", delimiter=b"\r\n"), [])
        self.assertEqual(s.feed(b"\nCD\r\n", "delimiter", delimiter=b"\r\n"),
                         [b"AB\r\n", b"CD\r\n"])

    def test_chunk(self):
        s = p.FrameSplitter()
        self.assertEqual(s.feed(b"AB", "chunk"), [b"AB"])
        self.assertEqual(s.feed(b"CD", "chunk"), [b"CD"])

    def test_max_frame_guard(self):
        s = p.FrameSplitter()
        frames = s.feed(b"A" * 40, "gap", max_frame=16)
        self.assertEqual([len(f) for f in frames], [16, 16])
        self.assertEqual(s.pending, 8)


if __name__ == "__main__":
    unittest.main(verbosity=2)
