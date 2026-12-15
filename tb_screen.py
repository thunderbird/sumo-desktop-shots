# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""A screenshot of the screen, for a popup menu (#8, #13, #14).

The runner takes its pictures with a snapshot of the Thunderbird window. A popup
menu is a window of its own, so the snapshot does not show it. This file takes the
picture from the screen instead, and draws the red outline on the saved picture,
because the outline that the runner draws is inside the window. macOS and Windows work
(Windows: #13, #22). Linux is #14.

The module is standard library only. It reads and writes the PNG files itself.
"""

import os
import math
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
    return (platform or sys.platform) in ("darwin", "win32")


def require_capture(platform=None):
    """Raise RuntimeError on a system where no screen capture is built."""
    if not capture_available(platform):
        raise RuntimeError("a screen capture is built only for macOS and Windows so far (#14)")


ASN = re.compile(r"ASN:[0-9a-fx]+-[0-9a-fx]+")


# Windows: PowerShell with the user32 functions. A popup menu is a window of the same
# program, so the front window belongs to the process of Thunderbird.
WIN_API = """
Add-Type -AssemblyName System.Drawing
Add-Type -Name W -Namespace T3 -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
[DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
'@
[T3.W]::SetProcessDPIAware() | Out-Null
"""


def run_powershell(script, run=subprocess.run):
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
               capture_output=True, text=True, encoding="utf-8", check=False)


def front_pid_windows(run=subprocess.run):
    """The process ID of the front window on Windows, or None."""
    done = run_powershell(WIN_API + "$p = 0; [T3.W]::GetWindowThreadProcessId([T3.W]::GetForegroundWindow(), [ref]$p) | Out-Null; $p", run)
    try:
        return int((done.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def check_front(pid, run=subprocess.run, platform=None):
    """Raise RuntimeError unless the program with this process ID is the front program on
    macOS. A screen capture shows every window on the screen, so a window of another
    program on top (a terminal, for example) would be in the picture. No picture is
    taken then. On Windows it is the front window that is checked."""
    pid = int(pid)
    if (platform or sys.platform) == "win32":
        if front_pid_windows(run) != pid:
            raise RuntimeError("Thunderbird is not the front program, so other windows could be in the picture")
        return
    ours = ASN.search(run(["lsappinfo", "find", f"pid={pid}"], capture_output=True, text=True, check=False).stdout)
    front = ASN.search(run(["lsappinfo", "front"], capture_output=True, text=True, check=False).stdout)
    if not ours or not front or ours.group(0) != front.group(0):
        raise RuntimeError("Thunderbird is not the front program, so other windows could be in the picture")


def bring_to_front(pid, run=subprocess.run, sleep=time.sleep, platform=None):
    """Make the program with this process ID the front program on macOS, and check it.
    Do this before a popup menu opens, because a change of the front program closes a
    popup menu. Raises RuntimeError if it does not work."""
    pid = int(pid)
    if (platform or sys.platform) == "win32":
        # Windows lets a program take the front only after a key press: a tap on Alt allows it.
        script = (WIN_API + f"[T3.W]::keybd_event(0x12,0,0,[UIntPtr]::Zero); [T3.W]::keybd_event(0x12,0,2,[UIntPtr]::Zero); "
                  f"$h = (Get-Process -Id {pid}).MainWindowHandle; [T3.W]::ShowWindow($h, 9) | Out-Null; [T3.W]::SetForegroundWindow($h) | Out-Null")
        done = run_powershell(script, run)
        if done.returncode != 0:
            raise RuntimeError(f"Thunderbird could not be brought to the front: {(done.stderr or '').strip()}")
        sleep(0.5)
        check_front(pid, run, platform)
        return
    script = f'tell application "System Events" to set frontmost of (first process whose unix id is {pid}) to true'
    done = run(["osascript", "-e", script], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"Thunderbird could not be brought to the front: {(done.stderr or '').strip()}. "
                           "Does the terminal have the Accessibility permission in System Settings?")
    sleep(0.5)
    check_front(pid, run, platform)


def hide_other_apps(pid, run=subprocess.run, platform=None):
    """macOS: hide every other program that shows windows, so that nothing of the person's work is
    on the screen behind Thunderbird when a picture is taken (#30). The front program does not change,
    so an open popup menu stays open. Returns the process IDs that were hidden, for show_apps. Other
    systems: nothing is hidden, and the list is empty.

    A program is found by its process ID, not by its name: two programs can have one name (Firefox and
    Firefox Nightly are both "firefox"), and a name would hide only one of them."""
    if (platform or sys.platform) != "darwin":
        return []
    # Two steps. The IDs are read first, as a plain list, because the list of programs that show windows
    # changes while they are hidden. If hiding fails half way, everything that was read is shown again.
    listing = ('tell application "System Events"\n'
               "set pids to unix id of (every application process whose visible is true and background only is false)\n"
               "set AppleScript's text item delimiters to linefeed\n"
               "return pids as text\n"
               "end tell")
    done = run(["osascript", "-e", listing], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"other programs could not be hidden: {(done.stderr or '').strip()}")
    others = [int(line) for line in (done.stdout or "").split() if line.strip().isdigit() and int(line) != int(pid)]
    lines = ['tell application "System Events"']
    for one in others:
        lines.append(f"try\nset visible of (first application process whose unix id is {one}) to false\nend try")
    lines.append("end tell")
    done = run(["osascript", "-e", "\n".join(lines)], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        show_apps(others, run, platform)
        raise RuntimeError(f"other programs could not be hidden: {(done.stderr or '').strip()}")
    return others


def show_apps(pids, run=subprocess.run, platform=None):
    """Show the programs that hide_other_apps hid. Does nothing for an empty list."""
    if (platform or sys.platform) != "darwin" or not pids:
        return
    lines = ['tell application "System Events"']
    for one in pids:
        lines.append(f"try\nset visible of (first application process whose unix id is {int(one)}) to true\nend try")
    lines.append("end tell")
    run(["osascript", "-e", "\n".join(lines)], capture_output=True, text=True, check=False)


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


CORNER_RADIUS = 14  # pixels: a little more than the rounded corner of a macOS window
CORNER_MARGIN = 3   # pixels inside the corner, where the color is taken from
EDGE_ROWS = 28      # below the arc, the window's soft edge line goes on in the last pixels of the side
EDGE_PIXELS = 2


def corners_touching(crop, window):
    """The corners of the window that a crop touches: a list of "tl", "tr", "bl", "br".
    crop is {"x", "y", "width", "height"}, window is (width, height), both in pixels."""
    left, top = crop["x"] <= 0, crop["y"] <= 0
    right, bottom = crop["x"] + crop["width"] >= window[0], crop["y"] + crop["height"] >= window[1]
    return [name for name, on in (("tl", top and left), ("tr", top and right),
                                  ("bl", bottom and left), ("br", bottom and right)) if on]


def square_corners(rows, channels, corners, radius=CORNER_RADIUS, margin=CORNER_MARGIN):
    """Paint over the rounded corners of the window in a screen capture, in place. What
    shows through a rounded corner is the desktop or another program, not Thunderbird.
    In each row of a corner, the pixels outside the arc get the color of the pixel just
    inside it, so that the corner looks square. `corners` is from corners_touching."""
    height, width = len(rows), len(rows[0]) // channels
    for corner in corners:
        top, left = corner[0] == "t", corner[1] == "l"
        for step in range(min(EDGE_ROWS, height)):
            y = step if top else height - 1 - step
            if step < radius:
                # How far the arc cuts into this row from the side, in pixels.
                cut = math.ceil(radius - math.sqrt(max(radius ** 2 - (radius - step - 0.5) ** 2, 0)))
                span = min(cut + margin, width - 1)
            else:
                span = min(EDGE_PIXELS, width - 1)
            sample_y = min(max(step, margin), height - 1) if top else max(min(height - 1 - step, height - 1 - margin), 0)
            x_inside = span if left else width - 1 - span
            pixel = rows[sample_y][x_inside * channels:(x_inside + 1) * channels]
            xs = range(0, span) if left else range(width - span, width)
            for x in xs:
                rows[y][x * channels:(x + 1) * channels] = pixel


def white_outside(rows, channels, keep, scale=1):
    """Paint white, in place, every pixel that is not in one of the rectangles `keep`. A rectangle is
    (x, y, width, height) in points from the top left of the picture, and `scale` is pixels per point.
    What is outside the window and its popups is the desktop or another program, not Thunderbird (#30)."""
    height, width = len(rows), len(rows[0]) // channels
    boxes = []
    for x, y, w, h in keep:
        boxes.append((max(math.floor(x * scale), 0), max(math.floor(y * scale), 0),
                      min(math.ceil((x + w) * scale), width), min(math.ceil((y + h) * scale), height)))
    white = bytes([255] * channels)
    for y in range(height):
        spans = sorted((x0, x1) for x0, y0, x1, y1 in boxes if y0 <= y < y1 and x1 > x0)
        row, at = rows[y], 0
        for x0, x1 in spans + [(width, width)]:
            for x in range(at, max(min(x0, width), at)):
                row[x * channels:(x + 1) * channels] = white
            at = max(at, x1)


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


def capture_windows(rect, scale=1, run=subprocess.run):
    """The PNG bytes of a part of the screen on Windows, at scale 1. `rect` is (x, y, width,
    height) in CSS pixels. The screen has `scale` pixels for each one, so the capture is
    made smaller to width x height."""
    x, y, width, height = (round(v) for v in rect)
    folder = tempfile.mkdtemp(prefix="tb-screen-")
    path = os.path.join(folder, "capture.png")
    try:
        script = (WIN_API + f"$s = {float(scale)}; "
                  f"$pw = [int][math]::Round({width} * $s); $ph = [int][math]::Round({height} * $s); "
                  f"$big = New-Object System.Drawing.Bitmap $pw, $ph; "
                  "$g = [System.Drawing.Graphics]::FromImage($big); "
                  f"$g.CopyFromScreen([int][math]::Round({x} * $s), [int][math]::Round({y} * $s), 0, 0, $big.Size); $g.Dispose(); "
                  f"$out = New-Object System.Drawing.Bitmap {width}, {height}; "
                  "$g = [System.Drawing.Graphics]::FromImage($out); "
                  "$g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic; "
                  f"$g.DrawImage($big, 0, 0, {width}, {height}); $g.Dispose(); "
                  f"$out.Save('{path}', [System.Drawing.Imaging.ImageFormat]::Png)")
        done = run_powershell(script, run)
        if done.returncode != 0 or not os.path.isfile(path):
            raise RuntimeError(f"the screen capture failed: {(done.stderr or '').strip() or 'no picture'}")
        with open(path, "rb") as f:
            return f.read()
    finally:
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        os.rmdir(folder)


def screen_shot(path, rect, scale, outline, color, line, platform=None, run=subprocess.run, corners=(), keep=None):
    """Save a screen capture of `rect` (screen points) to `path`, with a frame drawn on
    `outline` (pixels of the picture) if there is one. `corners` are the window corners that
    the picture touches: they are squared (see square_corners). `keep` is a list of rectangles
    (x, y, width, height), in points from the top left of the picture: everything else is painted
    white, because it is not Thunderbird (see white_outside). Returns (width, height)."""
    require_capture(platform)
    capture = capture_windows if (platform or sys.platform) == "win32" else capture_macos
    width, height, channels, rows = read_png(capture(rect, scale, run))
    if corners:
        square_corners(rows, channels, corners)
    if keep:
        white_outside(rows, channels, keep)  # the capture is at scale 1 already: a pixel is a point
    if outline:
        draw_outline(rows, channels, outline, hex_color(color), line)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(write_png(width, height, channels, rows))
    return width, height
