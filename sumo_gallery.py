#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Upload one image to the SUMO image gallery, signed in as you.

    uv run sumo_gallery.py login [--staging] [--firefox PATH]
    uv run sumo_gallery.py upload --title TITLE --description TEXT
                          (--image URL-OR-FILE | --clipboard)
                          [--locale en-US] [--staging] [--dry-run]

`login` opens Firefox with its own profile in .auth/sumo-firefox (gitignored). You sign in to SUMO
there yourself. The script never types or stores a password. Close Firefox when you are done.
`upload` reads the SUMO session cookies from that profile, opens the upload form, and posts the
title, the description and the picture. It prints the address of the new gallery page.

--staging uses https://support.allizom.org and its own profile, .auth/sumo-firefox-stage. Run
`login --staging` once for it. Staging has its own accounts and its own gallery.

--clipboard needs macOS (it uses osascript). Standard library only.
"""

import argparse
import http.cookiejar
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid

REPO = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(REPO, ".auth", "sumo-firefox")
SITE = "https://support.mozilla.org"
STAGE_SITE = "https://support.allizom.org"
STAGE_PROFILE = os.path.join(REPO, ".auth", "sumo-firefox-stage")
FIREFOX = "/Applications/Firefox.app/Contents/MacOS/firefox"


class Fail(Exception):
    pass


def target(staging):
    """The site address and the Firefox profile folder: production, or staging with --staging."""
    return (STAGE_SITE, STAGE_PROFILE) if staging else (SITE, PROFILE)


def upload_url(locale, site=SITE):
    return f"{site}/{locale}/gallery/upload/image"


def read_cookies(profile, host="support.mozilla.org"):
    """The SUMO cookies of a Firefox profile, as a CookieJar. Firefox locks the file, so copy it."""
    src = os.path.join(profile, "cookies.sqlite")
    if not os.path.exists(src):
        raise Fail("No SUMO session yet. Run: uv run sumo_gallery.py login" + FLAG.get(host, ""))
    jar = http.cookiejar.CookieJar()
    with tempfile.TemporaryDirectory() as tmp:
        dst = os.path.join(tmp, "cookies.sqlite")
        shutil.copy(src, dst)
        for ext in ("-wal", "-shm"):  # Firefox keeps recent cookies in the write-ahead log
            if os.path.exists(src + ext):
                shutil.copy(src + ext, dst + ext)
        db = sqlite3.connect(dst)
        try:
            rows = db.execute(
                "select name, value, host, path, expiry, isSecure from moz_cookies "
                "where host = ? or host = ?", (host, "." + host)).fetchall()
        finally:
            db.close()
    for name, value, host, path, expiry, secure in rows:
        jar.set_cookie(http.cookiejar.Cookie(
            0, name, value, None, False, host, True, host.startswith("."), path, True,
            bool(secure), expiry // 1000 if expiry > 1e11 else expiry or None, not expiry,
            None, None, {}))
    return jar


def picture(image, clipboard, work):
    """Return the path of the picture: download a URL, take a file, or read the clipboard."""
    if bool(image) == bool(clipboard):
        raise Fail("Use --image or --clipboard, not both and not neither.")
    if clipboard:
        if sys.platform != "darwin":
            raise Fail("--clipboard works on macOS only for now. Use --image with a file.")
        path = os.path.join(work, "clipboard.png")
        script = ('write (the clipboard as «class PNGf») to '
                  f'(open for access POSIX file "{path}" with write permission)')
        run = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if run.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) == 0:
            raise Fail("The clipboard has no picture. Copy a picture, then run again.")
        return path
    if urllib.parse.urlparse(image).scheme in ("http", "https"):
        name = os.path.basename(urllib.parse.urlparse(image).path) or "image.png"
        path = os.path.join(work, name)
        try:
            with urllib.request.urlopen(image, timeout=60) as r, open(path, "wb") as f:
                shutil.copyfileobj(r, f)
        except (urllib.error.URLError, OSError) as e:
            raise Fail(f"Cannot download {image}: {e}")
        return path
    if not os.path.isfile(image):
        raise Fail(f"No such file: {image}")
    return image


def multipart(fields, file_field, path):
    """Body and content type for a multipart form with one file."""
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                   .encode())
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    name = os.path.basename(path).replace('"', "")
    out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
               f'filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'.encode())
    with open(path, "rb") as f:
        out.append(f.read())
    out.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def form_fields(html):
    """The hidden fields of the upload form (the CSRF token and others), as a dict."""
    fields = {}
    for tag in re.findall(r"<input\b[^>]*>", html):
        if re.search(r'type=["\']hidden["\']', tag):
            n = re.search(r'name=["\']([^"\']+)', tag)
            v = re.search(r'value=["\']([^"\']*)', tag)
            if n:
                fields[n.group(1)] = v.group(1) if v else ""
    return fields


def signed_out(url):
    return any(p in url for p in ("/users/login", "/users/auth", "accounts.firefox.com"))


def upload(title, description, path, locale, jar, dry_run=False, say=print, site=SITE):
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    url = upload_url(locale, site)
    try:
        page = opener.open(urllib.request.Request(url), timeout=60)
    except urllib.error.URLError as e:
        raise Fail(f"Cannot open {url}: {e}")
    if signed_out(page.geturl()):
        raise Fail("The SUMO session ended. Run: uv run sumo_gallery.py login"
                   + FLAG.get(urllib.parse.urlparse(site).hostname, ""))
    fields = form_fields(page.read().decode("utf-8", "replace"))
    if "csrfmiddlewaretoken" not in fields:
        raise Fail("The upload form has no CSRF token. SUMO may have changed the form.")
    fields.update({"locale": locale, "title": title, "description": description})
    if dry_run:
        say(f"Dry run. Would post to {url}: title={title!r}, description={description!r}, "
            f"file={path} ({os.path.getsize(path)} bytes)")
        return None
    body, ctype = multipart(fields, "file", path)
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": ctype, "Referer": url, "Origin": site})
    try:
        done = opener.open(req, timeout=120)
    except urllib.error.HTTPError as e:
        raise Fail(f"SUMO refused the upload (HTTP {e.code}).")
    final = done.geturl()
    text = done.read().decode("utf-8", "replace")
    if final.rstrip("/") == url.rstrip("/") or "errorlist" in text:
        msgs = re.findall(r'class="errorlist[^>]*>(.*?)</ul>', text, re.S)
        why = re.sub(r"<[^>]+>", " ", " ".join(msgs)).strip()
        raise Fail("SUMO did not accept the image" + (f": {' '.join(why.split())}" if why else "."))
    return final


FLAG = {"support.mozilla.org": "", "support.allizom.org": " --staging"}


def login(firefox, site=SITE, profile=PROFILE, say=print):
    if not os.path.exists(firefox):
        raise Fail(f"Firefox not found at {firefox}. Use --firefox PATH.")
    os.makedirs(profile, exist_ok=True)
    say(f"Firefox opens now. Sign in to {site} there with your own account, then quit Firefox.")
    subprocess.run([firefox, "-no-remote", "-profile", profile, f"{site}/en-US/users/auth"])
    say("Done. Run: uv run sumo_gallery.py upload"
        + FLAG.get(urllib.parse.urlparse(site).hostname, "") + " --title ... --description ... --image ...")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    lg = sub.add_parser("login", help="sign in to SUMO in a Firefox profile")
    lg.add_argument("--firefox", default=FIREFOX)
    lg.add_argument("--staging", action="store_true", help="use support.allizom.org")
    up = sub.add_parser("upload", help="upload one image")
    up.add_argument("--title", required=True)
    up.add_argument("--description", required=True)
    up.add_argument("--image", help="URL or file path")
    up.add_argument("--clipboard", action="store_true", help="use the picture on the clipboard")
    up.add_argument("--locale", default="en-US")
    up.add_argument("--staging", action="store_true", help="use support.allizom.org")
    up.add_argument("--profile", help="Firefox profile folder (default: the one login made)")
    up.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.cmd == "login":
            site, profile = target(a.staging)
            login(a.firefox, site, profile)
            return 0
        with tempfile.TemporaryDirectory() as work:
            path = picture(a.image, a.clipboard, work)
            site, profile = target(a.staging)
            jar = read_cookies(a.profile or profile, urllib.parse.urlparse(site).hostname)
            result = upload(a.title, a.description, path, a.locale, jar, a.dry_run, site=site)
        if result:
            print(result)
        return 0
    except Fail as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
