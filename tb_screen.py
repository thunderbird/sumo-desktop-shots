# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A screenshot of the screen, for a popup menu (#8, #13, #14).

The runner takes its pictures with a snapshot of the Thunderbird window. A popup
menu is a window of its own, so the snapshot does not show it. This file takes the
picture from the screen instead, and draws the red outline on the saved picture,
because the outline that the runner draws is inside the window. Only macOS works so
far. Windows is #13 and Linux is #14.

The module is standard library only. It reads and writes the PNG files itself.
"""

import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"


def capture_available(platform=None):
    """True on a system where a screen capture is built."""
    return (platform or sys.platform) == "darwin"


def require_capture(platform=None):
    """Raise RuntimeError on a system where no screen capture is built."""
    if not capture_available(platform):
        raise RuntimeError("a screen capture is built only for macOS so far (#13, #14)")


ASN = re.compile(r"ASN:[0-9a-fx]+-[0-9a-fx]+")


def check_front(pid, run=subprocess.run):
    """Raise RuntimeError unless the program with this process ID is the front program on
    macOS. A screen capture shows every window on the screen, so a window of another
    program on top (a terminal, for example) would be in the picture. No picture is
    taken then."""
    pid = int(pid)
    ours = ASN.search(run(["lsappinfo", "find", f"pid={pid}"], capture_output=True, text=True, check=False).stdout)
    front = ASN.search(run(["lsappinfo", "front"], capture_output=True, text=True, check=False).stdout)
    if not ours or not front or ours.group(0) != front.group(0):
        raise RuntimeError("Thunderbird is not the front program, so other windows could be in the picture")


def bring_to_front(pid, run=subprocess.run, sleep=time.sleep):
    """Make the program with this process ID the front program on macOS, and check it.
    Do this before a popup menu opens, because a change of the front program closes a
    popup menu. Raises RuntimeError if it does not work."""
    pid = int(pid)
    script = f'tell application "System Events" to set frontmost of (first process whose unix id is {pid}) to true'
    done = run(["osascript", "-e", script], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"Thunderbird could not be brought to the front: {(done.stderr or '').strip()}. "
                           "Does the terminal have the Accessibility permission in System Settings?")
    sleep(0.5)
    check_front(pid, run)


def read_png(data):
    """Read an 8-bit RGB or RGBA PNG with no interlacing. Returns (width, height,
    channels, rows), where each row is a bytearray."""
    if data[:8] != SIGNATURE:
        raise ValueError("not a PNG")
    pos, parts, header = 8, [], None
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            parts.append(body)
        elif kind == b"IEND":
            break
    if header is None or not parts:
        raise ValueError("not a whole PNG")
    width, height, depth, color, _, _, interlace = header
    if depth != 8 or color not in (2, 6) or interlace:
        raise ValueError(f"a PNG of this kind is not supported (depth {depth}, color type {color}, interlace {interlace})")
    channels = 3 if color == 2 else 4
    raw = zlib.decompress(b"".join(parts))
    stride, rows, previous, pos = width * channels, [], bytearray(width * channels), 0
    for _ in range(height):
        kind = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        unfilter(kind, line, previous, channels)
        rows.append(line)
        previous = line
    return width, height, channels, rows


def unfilter(kind, line, previous, bpp):
    """Undo one PNG filter in place."""
    if kind == 0:
        return
    if kind == 2:
        for i in range(len(line)):
            line[i] = (line[i] + previous[i]) & 255
    elif kind == 1:
        for i in range(bpp, len(line)):
            line[i] = (line[i] + line[i - bpp]) & 255
    elif kind == 3:
        for i in range(len(line)):
            left = line[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + ((left + previous[i]) >> 1)) & 255
    elif kind == 4:
        for i in range(len(line)):
            a = line[i - bpp] if i >= bpp else 0
            b = previous[i]
            c = previous[i - bpp] if i >= bpp else 0
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
    else:
        raise ValueError(f"unknown PNG filter {kind}")


def write_png(width, height, channels, rows):
    """The bytes of a PNG, with no filter."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\x00" + bytes(row) for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 6, 0, 0, 0)
    return SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def hex_color(text):
    """(red, green, blue) of a color such as #f71701."""
    return tuple(int(text.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))


def draw_outline(rows, channels, outline, color, line):
    """Draw a square-cornered frame in place. `outline` is the outer box (x, y, width,
    height) in pixels. The frame is `line` pixels wide, inside the box. The part that
    is outside the picture is not drawn."""
    height, width = len(rows), len(rows[0]) // channels
    x0, y0 = round(outline["x"]), round(outline["y"])
    x1, y1 = x0 + round(outline["width"]), y0 + round(outline["height"])
    pixel = bytes(color) + (b"\xff" if channels == 4 else b"")
    for y in range(max(y0, 0), min(y1, height)):
        row = rows[y]
        if y < y0 + line or y >= y1 - line:
            xs = range(max(x0, 0), min(x1, width))
        else:
            xs = [x for x in list(range(x0, x0 + line)) + list(range(x1 - line, x1)) if 0 <= x < width]
        for x in xs:
            row[x * channels:(x + 1) * channels] = pixel


def capture_macos(rect, scale=1, run=subprocess.run):
    """The PNG bytes of a part of the screen, at scale 1. `rect` is (x, y, width,
    height) in screen points. On a Retina screen the capture has `scale` pixels for
    each point, so it is made smaller with sips, a tool of macOS."""
    x, y, width, height = (round(v) for v in rect)
    folder = tempfile.mkdtemp(prefix="tb-screen-")
    path = os.path.join(folder, "capture.png")
    try:
        done = run(["screencapture", "-x", "-R", f"{x},{y},{width},{height}", path],
                   capture_output=True, text=True, check=False)
        if done.returncode != 0 or not os.path.isfile(path):
            raise RuntimeError(f"screencapture failed: {(done.stderr or '').strip() or 'no picture'}. "
                               "Does the terminal have the Screen Recording permission in System Settings?")
        if scale != 1:
            small = os.path.join(folder, "small.png")
            done = run(["sips", "-z", str(height), str(width), path, "--out", small],
                       capture_output=True, text=True, check=False)
            if done.returncode != 0 or not os.path.isfile(small):
                raise RuntimeError(f"sips could not make the picture smaller: {(done.stderr or '').strip()}")
            path = small
        with open(path, "rb") as f:
            return f.read()
    finally:
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        os.rmdir(folder)


def screen_shot(path, rect, scale, outline, color, line, platform=None, run=subprocess.run):
    """Save a screen capture of `rect` (screen points) to `path`, with a frame drawn on
    `outline` (pixels of the picture) if there is one. Returns (width, height)."""
    require_capture(platform)
    width, height, channels, rows = read_png(capture_macos(rect, scale, run))
    if outline:
        draw_outline(rows, channels, outline, hex_color(color), line)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(write_png(width, height, channels, rows))
    return width, height
