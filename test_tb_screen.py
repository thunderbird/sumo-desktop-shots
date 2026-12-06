# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for tb_screen.py. They need no screen and no Thunderbird."""

import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tb_screen as s  # noqa: E402


def gradient(width, height, channels):
    return [bytearray((x * 7 + y * 13 + c * 29) & 255 for x in range(width) for c in range(channels))
            for y in range(height)]


def filtered_png(rows, channels, kinds):
    """A PNG whose rows use the PNG filters in `kinds`, one after the other."""
    width, height = len(rows[0]) // channels, len(rows)
    out, previous = bytearray(), bytearray(len(rows[0]))
    for y, row in enumerate(rows):
        kind = kinds[y % len(kinds)]
        line = bytearray()
        for i, value in enumerate(row):
            a = row[i - channels] if i >= channels else 0
            b = previous[i]
            c = previous[i - channels] if i >= channels else 0
            if kind == 0:
                predicted = 0
            elif kind == 1:
                predicted = a
            elif kind == 2:
                predicted = b
            elif kind == 3:
                predicted = (a + b) // 2
            else:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                predicted = a if pa <= pb and pa <= pc else b if pb <= pc else c
            line.append((value - predicted) & 255)
        out += bytes([kind]) + line
        previous = row

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    header = struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 6, 0, 0, 0)
    return s.SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(out))) + chunk(b"IEND", b"")


class PngTests(unittest.TestCase):
    def test_every_filter_is_undone(self):
        for channels in (3, 4):
            rows = gradient(9, 7, channels)
            width, height, got_channels, got = s.read_png(filtered_png(rows, channels, [0, 1, 2, 3, 4]))
            self.assertEqual((width, height, got_channels), (9, 7, channels))
            self.assertEqual([bytes(r) for r in got], [bytes(r) for r in rows])

    def test_write_then_read_gives_the_same_picture(self):
        rows = gradient(5, 4, 4)
        _, _, _, got = s.read_png(s.write_png(5, 4, 4, rows))
        self.assertEqual([bytes(r) for r in got], [bytes(r) for r in rows])

    def test_other_kinds_of_png_are_refused_with_a_reason(self):
        with self.assertRaisesRegex(ValueError, "not a PNG"):
            s.read_png(b"nope")
        gray = bytearray(s.write_png(2, 2, 3, gradient(2, 2, 3)))
        gray[25] = 0  # color type 0 in the header
        with self.assertRaisesRegex(ValueError, "not supported"):
            s.read_png(bytes(gray))


class OutlineTests(unittest.TestCase):
    def test_a_frame_is_drawn_inside_the_box(self):
        rows = [bytearray(10 * 4) for _ in range(10)]
        s.draw_outline(rows, 4, {"x": 2, "y": 2, "width": 6, "height": 6}, (247, 23, 1), 2)
        red = bytes((247, 23, 1, 255))
        pixel = lambda x, y: bytes(rows[y][x * 4:x * 4 + 4])
        for x, y in ((2, 2), (7, 2), (2, 7), (7, 7), (3, 3), (6, 6), (2, 5), (7, 5), (5, 2), (5, 7)):
            self.assertEqual(pixel(x, y), red, (x, y))
        for x, y in ((4, 4), (5, 5), (1, 1), (8, 8), (4, 4)):
            self.assertEqual(pixel(x, y), bytes(4), (x, y))

    def test_the_part_outside_the_picture_is_cut_off(self):
        rows = [bytearray(4 * 3) for _ in range(4)]
        s.draw_outline(rows, 3, {"x": -1, "y": -1, "width": 20, "height": 20}, (1, 2, 3), 2)
        self.assertEqual(bytes(rows[0][:3]), bytes((1, 2, 3)))  # no error, and the top row is drawn
        self.assertEqual(bytes(rows[3][3:6]), bytes(3))  # the inside stays empty

    def test_colors(self):
        self.assertEqual(s.hex_color("#f71701"), (247, 23, 1))


class FrontTests(unittest.TestCase):
    def fake_run(self, front_asn, osascript_code=0):
        calls = []

        def run(command, **kw):
            calls.append(command)
            out = {"osascript": "", "lsappinfo find": 'ASN:0x0-0x758157a-"Thunderbird":',
                   "lsappinfo front": front_asn}.get(" ".join(command[:2]) if command[0] == "lsappinfo" else command[0], "")
            return subprocess.CompletedProcess(command, osascript_code if command[0] == "osascript" else 0, out, "denied")
        return run, calls

    def test_the_program_is_brought_to_the_front_and_checked(self):
        run, calls = self.fake_run("ASN:0x0-0x758157a:")
        s.bring_to_front(4242, run, sleep=lambda t: None)
        self.assertIn("unix id is 4242", calls[0][-1])
        self.assertEqual([c[0] for c in calls], ["osascript", "lsappinfo", "lsappinfo"])

    def test_a_check_only_looks_and_does_not_change_the_front_program(self):
        run, calls = self.fake_run("ASN:0x0-0x758157a:")
        s.check_front(4242, run)
        self.assertEqual([c[0] for c in calls], ["lsappinfo", "lsappinfo"])
        run, _ = self.fake_run("ASN:0x0-0x14014:")
        with self.assertRaisesRegex(RuntimeError, "not the front program"):
            s.check_front(4242, run)

    def test_another_front_program_is_refused(self):
        run, _ = self.fake_run("ASN:0x0-0x14014:")
        with self.assertRaisesRegex(RuntimeError, "not the front program"):
            s.bring_to_front(4242, run, sleep=lambda t: None)

    def test_a_refused_script_names_the_permission(self):
        run, _ = self.fake_run("", osascript_code=1)
        with self.assertRaisesRegex(RuntimeError, "Accessibility permission"):
            s.bring_to_front(4242, run, sleep=lambda t: None)

    def test_no_capture_is_built_for_other_systems(self):
        s.require_capture("darwin")
        with self.assertRaisesRegex(RuntimeError, "#13, #14"):
            s.require_capture("linux")


class CaptureTests(unittest.TestCase):
    def fake_run(self, picture, fail=None):
        calls = []

        def run(command, **kw):
            calls.append(command)
            if command[0] == fail:
                return subprocess.CompletedProcess(command, 1, "", "denied")
            if command[0] == "screencapture":
                with open(command[-1], "wb") as f:
                    f.write(picture)
            elif command[0] == "sips":
                with open(command[command.index("--out") + 1], "wb") as f:
                    f.write(picture)
            return subprocess.CompletedProcess(command, 0, "", "")
        return run, calls

    def test_capture_asks_for_the_rectangle_in_points(self):
        run, calls = self.fake_run(s.write_png(4, 4, 3, gradient(4, 4, 3)))
        s.capture_macos((10.4, 20.6, 4, 4), 1, run)
        self.assertEqual(calls, [["screencapture", "-x", "-R", "10,21,4,4", calls[0][-1]]])

    def test_a_retina_capture_is_made_smaller(self):
        run, calls = self.fake_run(s.write_png(4, 4, 3, gradient(4, 4, 3)))
        s.capture_macos((0, 0, 2, 2), 2, run)
        self.assertEqual([c[0] for c in calls], ["screencapture", "sips"])
        self.assertEqual(calls[1][1:4], ["-z", "2", "2"])  # height, then width

    def test_a_failed_capture_names_the_permission(self):
        run, _ = self.fake_run(b"", fail="screencapture")
        with self.assertRaisesRegex(RuntimeError, "Screen Recording permission"):
            s.capture_macos((0, 0, 2, 2), 1, run)

    def test_the_temporary_files_are_removed(self):
        run, calls = self.fake_run(s.write_png(2, 2, 3, gradient(2, 2, 3)))
        s.capture_macos((0, 0, 2, 2), 2, run)
        self.assertFalse(os.path.exists(os.path.dirname(calls[0][-1])))

    def test_a_screen_shot_is_saved_with_the_frame(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(d))
        run, _ = self.fake_run(s.write_png(12, 12, 4, [bytearray(12 * 4) for _ in range(12)]))
        path = os.path.join(d, "more", "a.png")
        size = s.screen_shot(path, (0, 0, 12, 12), 1, {"x": 1, "y": 1, "width": 10, "height": 10},
                             "#f71701", 2, platform="darwin", run=run)
        self.assertEqual(size, (12, 12))
        with open(path, "rb") as f:
            _, _, channels, rows = s.read_png(f.read())
        self.assertEqual(bytes(rows[1][4:8]), bytes((247, 23, 1, 255)))
        self.assertEqual(bytes(rows[6][24:28]), bytes(4))

    def test_other_systems_say_which_issue(self):
        with self.assertRaisesRegex(RuntimeError, "#13, #14"):
            s.screen_shot("x.png", (0, 0, 2, 2), 1, None, "#f71701", 2, platform="win32")

    def test_only_macos_has_a_capture(self):
        self.assertTrue(s.capture_available("darwin"))
        self.assertFalse(s.capture_available("win32"))
        self.assertFalse(s.capture_available("linux"))


if __name__ == "__main__":
    unittest.main()
