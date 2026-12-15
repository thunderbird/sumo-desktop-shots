# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for tb_screen.py. They need no screen and no Thunderbird."""

import os
import re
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


class CornerTests(unittest.TestCase):
    """The rounded corner of a window shows the desktop behind it. It is painted over."""

    WHITE, DARK = (255, 255, 255), (11, 36, 47)

    def picture(self, size=60, radius=14):
        """A white window whose top right corner is rounded: outside the arc is dark, as in a capture."""
        import math
        rows = [bytearray(self.WHITE * size) for _ in range(size)]
        for y in range(radius):
            cut = math.ceil(radius - math.sqrt(radius ** 2 - (radius - y - 0.5) ** 2))
            for x in range(size - cut, size):
                rows[y][x * 3:x * 3 + 3] = bytes(self.DARK)
        return rows

    def pixel(self, rows, x, y):
        return tuple(rows[y][x * 3:x * 3 + 3])

    def test_the_corner_is_dark_before_and_white_after(self):
        rows = self.picture()
        self.assertEqual(self.pixel(rows, 59, 0), self.DARK)
        s.square_corners(rows, 3, ["tr"])
        for y in range(14):
            for x in range(40, 60):
                self.assertEqual(self.pixel(rows, x, y), self.WHITE, (x, y))

    def test_the_rest_of_the_picture_is_not_changed(self):
        rows, before = self.picture(), self.picture()
        s.square_corners(rows, 3, ["tr"])
        for y in range(60):
            for x in range(60):
                if x < 40 or y >= s.EDGE_ROWS:
                    self.assertEqual(self.pixel(rows, x, y), self.pixel(before, x, y))

    def test_the_soft_edge_line_below_the_arc_is_painted_over_too(self):
        # Measured on macOS 26: in rows 14 to 23 the last pixel column still has a green tint.
        rows = self.picture()
        for y in range(14, 24):
            rows[y][59 * 3:59 * 3 + 3] = bytes((112, 145, 134))
        s.square_corners(rows, 3, ["tr"])
        for y in range(24):
            self.assertEqual(self.pixel(rows, 59, y), self.WHITE, y)

    def test_all_four_corners_work_and_a_corner_that_is_not_asked_for_stays(self):
        rows = self.picture()
        s.square_corners(rows, 3, ["tl", "bl", "br"])
        self.assertEqual(self.pixel(rows, 59, 0), self.DARK)  # the top right was not asked for
        rows = [bytearray(self.WHITE * 60) for _ in range(60)]
        for corner in ("tl", "tr", "bl", "br"):
            s.square_corners(rows, 3, [corner])
        self.assertTrue(all(self.pixel(rows, x, y) == self.WHITE for x in (0, 59) for y in (0, 59)))

    def test_an_rgba_picture_and_a_tiny_picture_work(self):
        rows = [bytearray((255, 255, 255, 255) * 5) for _ in range(5)]
        s.square_corners(rows, 4, ["tl", "tr", "bl", "br"])
        self.assertEqual(tuple(rows[0][:4]), (255, 255, 255, 255))

    def test_the_corners_that_a_crop_touches(self):
        window = (1280, 800)
        crop = lambda x, y: {"x": x, "y": y, "width": 620, "height": 620}
        self.assertEqual(s.corners_touching(crop(660, 0), window), ["tr"])
        self.assertEqual(s.corners_touching(crop(0, 0), window), ["tl"])
        self.assertEqual(s.corners_touching(crop(660, 180), window), ["br"])
        self.assertEqual(s.corners_touching(crop(0, 180), window), ["bl"])
        self.assertEqual(s.corners_touching(crop(300, 100), window), [])
        self.assertEqual(s.corners_touching({"x": 0, "y": 0, "width": 800, "height": 600}, (800, 600)),
                         ["tl", "tr", "bl", "br"])

    def test_a_saved_screen_shot_has_square_corners(self):
        import base64
        rows = self.picture()
        png = s.write_png(60, 60, 3, rows)
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(folder))
        path = os.path.join(folder, "x.png")
        fake = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
        original = s.capture_macos
        s.capture_macos = lambda rect, scale, run: png
        self.addCleanup(lambda: setattr(s, "capture_macos", original))
        s.screen_shot(path, (0, 0, 60, 60), 1, None, "#f71701", 6, platform="darwin", run=fake, corners=["tr"])
        _, _, _, saved = s.read_png(open(path, "rb").read())
        self.assertEqual(tuple(saved[0][59 * 3:59 * 3 + 3]), self.WHITE)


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
        s.bring_to_front(4242, run, sleep=lambda t: None, platform="darwin")
        self.assertIn("unix id is 4242", calls[0][-1])
        self.assertEqual([c[0] for c in calls], ["osascript", "lsappinfo", "lsappinfo"])

    def test_a_check_only_looks_and_does_not_change_the_front_program(self):
        run, calls = self.fake_run("ASN:0x0-0x758157a:")
        s.check_front(4242, run, platform="darwin")
        self.assertEqual([c[0] for c in calls], ["lsappinfo", "lsappinfo"])
        run, _ = self.fake_run("ASN:0x0-0x14014:")
        with self.assertRaisesRegex(RuntimeError, "not the front program"):
            s.check_front(4242, run, platform="darwin")

    def test_another_front_program_is_refused(self):
        run, _ = self.fake_run("ASN:0x0-0x14014:")
        with self.assertRaisesRegex(RuntimeError, "not the front program"):
            s.bring_to_front(4242, run, sleep=lambda t: None, platform="darwin")

    def test_a_refused_script_names_the_permission(self):
        run, _ = self.fake_run("", osascript_code=1)
        with self.assertRaisesRegex(RuntimeError, "Accessibility permission"):
            s.bring_to_front(4242, run, sleep=lambda t: None, platform="darwin")

    def test_no_capture_is_built_for_other_systems(self):
        s.require_capture("darwin")
        with self.assertRaisesRegex(RuntimeError, "#14"):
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
        with self.assertRaisesRegex(RuntimeError, "#14"):
            s.screen_shot("x.png", (0, 0, 2, 2), 1, None, "#f71701", 2, platform="linux")

    def test_only_macos_and_windows_have_a_capture(self):
        self.assertTrue(s.capture_available("darwin"))
        self.assertTrue(s.capture_available("win32"))
        self.assertFalse(s.capture_available("linux"))


class WindowsTests(unittest.TestCase):
    def fake_run(self, stdout="", code=0, png=None):
        calls = []

        def run(command, **kw):
            calls.append(command[-1])
            if png is not None and "Save(" in command[-1]:
                path = re.search(r"Save\('([^']+)'", command[-1]).group(1)
                with open(path, "wb") as f:
                    f.write(png)
            return subprocess.CompletedProcess(command, code, stdout, "boom" if code else "")
        return run, calls

    def test_the_front_window_must_be_the_program(self):
        run, _ = self.fake_run("4242\n")
        s.check_front(4242, run, platform="win32")
        run, _ = self.fake_run("99\n")
        with self.assertRaisesRegex(RuntimeError, "not the front program"):
            s.check_front(4242, run, platform="win32")

    def test_the_program_is_brought_to_the_front_and_checked(self):
        run, calls = self.fake_run("4242\n")
        s.bring_to_front(4242, run, sleep=lambda t: None, platform="win32")
        self.assertIn("Get-Process -Id 4242", calls[0])
        self.assertEqual(len(calls), 2)

    def test_a_failed_bring_to_front_says_so(self):
        run, _ = self.fake_run("", code=1)
        with self.assertRaisesRegex(RuntimeError, "could not be brought to the front"):
            s.bring_to_front(4242, run, sleep=lambda t: None, platform="win32")

    def test_the_capture_is_scaled_down_and_returned(self):
        run, calls = self.fake_run(png=b"PNGDATA")
        self.assertEqual(s.capture_windows((10.4, 20.6, 40, 30), 1.5, run), b"PNGDATA")
        self.assertIn("$s = 1.5", calls[0])
        self.assertIn("Bitmap 40, 30", calls[0])

    def test_a_failed_capture_says_so(self):
        run, _ = self.fake_run(code=1)
        with self.assertRaisesRegex(RuntimeError, "capture failed"):
            s.capture_windows((0, 0, 2, 2), 1, run)


class HideOtherAppsTests(unittest.TestCase):
    def fake_run(self, stdout="", code=0):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, code, stdout, "")
        return run, calls

    def test_the_process_ids_that_were_hidden_come_back_for_show_apps(self):
        run, calls = self.fake_run("501\n123\n777\n")
        self.assertEqual(s.hide_other_apps(123, run, "darwin"), [501, 777])  # not the Thunderbird of the run
        self.assertEqual(len(calls), 2)  # one call reads the IDs, one hides
        hide = calls[1][2]
        self.assertIn("unix id is 501", hide)  # by ID: Firefox and Firefox Nightly share a name
        self.assertIn("unix id is 777", hide)
        self.assertNotIn("unix id is 123", hide)

    def test_a_failure_half_way_shows_everything_again(self):
        answers = iter([subprocess.CompletedProcess([], 0, "501\n777\n", ""), subprocess.CompletedProcess([], 1, "", "boom"),
                        subprocess.CompletedProcess([], 0, "", "")])
        sent = []

        def run(cmd, **kw):
            sent.append(cmd[2])
            return next(answers)
        with self.assertRaisesRegex(RuntimeError, "could not be hidden: boom"):
            s.hide_other_apps(1, run, "darwin")
        self.assertIn("unix id is 501) to true", sent[2])
        self.assertIn("unix id is 777) to true", sent[2])

    def test_show_apps_shows_each_process_id(self):
        run, calls = self.fake_run()
        s.show_apps([501, 777], run, "darwin")
        self.assertIn("unix id is 501", calls[0][2])
        self.assertIn("unix id is 777", calls[0][2])

    def test_nothing_is_hidden_on_another_system(self):
        run, calls = self.fake_run("501")
        self.assertEqual(s.hide_other_apps(1, run, "win32"), [])
        s.show_apps([501], run, "linux")
        self.assertEqual(calls, [])

    def test_a_failure_says_so(self):
        run, _ = self.fake_run(code=1)
        with self.assertRaisesRegex(RuntimeError, "could not be hidden"):
            s.hide_other_apps(1, run, "darwin")


class WhiteOutsideTests(unittest.TestCase):
    def grey(self, width, height, channels=3):
        return [bytearray([100] * (width * channels)) for _ in range(height)]

    def pixel(self, rows, x, y, channels=3):
        return tuple(rows[y][x * channels:(x + 1) * channels])

    def test_only_the_kept_rectangles_stay(self):
        rows = self.grey(10, 10)
        s.white_outside(rows, 3, [(0, 0, 4, 10), (6, 2, 4, 3)])
        self.assertEqual(self.pixel(rows, 1, 5), (100, 100, 100))  # in the window
        self.assertEqual(self.pixel(rows, 5, 5), (255, 255, 255))  # between
        self.assertEqual(self.pixel(rows, 7, 3), (100, 100, 100))  # in a popup that is outside the window
        self.assertEqual(self.pixel(rows, 7, 8), (255, 255, 255))  # below the popup
        self.assertEqual(self.pixel(rows, 9, 2), (100, 100, 100))

    def test_the_rectangles_are_in_points_and_the_picture_in_pixels(self):
        rows = self.grey(8, 4)
        s.white_outside(rows, 3, [(0, 0, 2, 4)], scale=2)  # 2 points are 4 pixels
        self.assertEqual(self.pixel(rows, 3, 0), (100, 100, 100))
        self.assertEqual(self.pixel(rows, 4, 0), (255, 255, 255))

    def test_an_alpha_channel_stays_opaque(self):
        rows = self.grey(4, 2, 4)
        s.white_outside(rows, 4, [(0, 0, 1, 2)])
        self.assertEqual(self.pixel(rows, 3, 0, 4), (255, 255, 255, 255))

    def test_a_rectangle_that_goes_past_the_picture_is_cut(self):
        rows = self.grey(4, 4)
        s.white_outside(rows, 3, [(-5, -5, 100, 100)])
        self.assertEqual(self.pixel(rows, 3, 3), (100, 100, 100))

    def test_a_screen_shot_paints_outside_the_kept_rectangles_white(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(d))
        png = s.write_png(8, 8, 3, self.grey(8, 8))
        original = s.capture_macos
        s.capture_macos = lambda rect, scale, run: png
        self.addCleanup(lambda: setattr(s, "capture_macos", original))
        path = os.path.join(d, "a.png")
        # On a Retina screen (scale 2) the capture is made smaller to scale 1, so a pixel is a point.
        for scale in (1, 2):
            s.screen_shot(path, (0, 0, 8, 8), scale, None, "#f71701", 2, platform="darwin", run=None, keep=[(0, 0, 4, 8)])
            _, _, _, saved = s.read_png(open(path, "rb").read())
            self.assertEqual(self.pixel(saved, 1, 1), (100, 100, 100))
            self.assertEqual(self.pixel(saved, 6, 1), (255, 255, 255))


if __name__ == "__main__":
    unittest.main()
