#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Upload one image to the SUMO image gallery, signed in as you.

The Firefox add-on in addon/ does the same job. Keep the two in step: docs/sumo-gallery-upload.md.

    uv run sumo_gallery.py login [--staging] [--firefox PATH]
    uv run sumo_gallery.py upload --title TITLE --description TEXT
                          (--image URL-OR-FILE | --clipboard)
                          [--locale en-US] [--visible-to public] [--no-clipboard] [--staging] [--firefox PATH] [--dry-run]

`login` opens Firefox with its own profile in .auth/sumo-firefox (gitignored). You sign in to SUMO
there yourself. The script never types or stores a password. Close Firefox when you are done.
`upload` starts Firefox on that profile and drives it with Marionette (a plain script cannot pass
SUMO's Client Challenge page). This is a stopgap: when the SUMO team gives us an API key or
another way past the challenge, use plain HTTP requests instead (see git commit 648a364). It opens the upload form, fills in the title and the description,
attaches the picture, and submits. It prints the address of the new gallery page, and copies
the SUMO markup for the image, [[Image:TITLE]], to the clipboard (macOS). Firefox opens a
window while it works. Quit any other Firefox that uses the same profile first.

--staging uses https://support.allizom.org and its own profile, .auth/sumo-firefox-stage. Run
`login --staging` once for it. Staging has its own accounts and its own gallery.

Example: upload the picture that is on the clipboard (macOS), for a Thunderbird 162 article.

    % uv run sumo_gallery.py upload --title tb162-macos-signature-switch-add-on \\
          --description "permission dialog for uploading an addon in TB 162 for macOS" --clipboard
    https://support.mozilla.org/en-US/gallery/image/60302

--clipboard reads the picture from the clipboard itself. The script prints the address of the new gallery
page, and puts [[Image:tb162-macos-signature-switch-add-on]] on the clipboard. Paste that
markup into the SUMO article.

--clipboard needs macOS (it uses osascript). Standard library only (it imports tb_shot.py for the Marionette client).
"""

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import tb_shot

REPO = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(REPO, ".auth", "sumo-firefox")
SITE = "https://support.mozilla.org"
STAGE_SITE = "https://support.allizom.org"
STAGE_PROFILE = os.path.join(REPO, ".auth", "sumo-firefox-stage")
FIREFOX = "/Applications/Firefox.app/Contents/MacOS/firefox"
# The title limits of the form (minlength and maxlength). addon/sumo.js has the same numbers.
TITLE_MIN = 5
TITLE_MAX = 255


class Fail(Exception):
    pass


def target(staging):
    """The site address and the Firefox profile folder: production, or staging with --staging."""
    return (STAGE_SITE, STAGE_PROFILE) if staging else (SITE, PROFILE)


def gallery_url(locale, site=SITE):
    return f"{site}/{locale}/gallery/images"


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


def signed_out(url):
    return any(p in url for p in ("/users/login", "/users/auth", "accounts.firefox.com"))


ELEMENT = "element-6066-11e4-a52e-4f735466cecf"


def find(m, css):
    """The Marionette element for a CSS selector, or None."""
    try:
        return m.cmd("WebDriver:FindElement", {"using": "css selector", "value": css})["value"][ELEMENT]
    except RuntimeError:
        return None


def page_url(m):
    return m.cmd("WebDriver:GetCurrentURL")["value"]


def wait_for(fn, timeout, step=0.5):
    """Call fn until it returns something true, or until timeout seconds pass."""
    end = time.time() + timeout
    while True:
        value = fn()
        if value or time.time() > end:
            return value
        time.sleep(step)


FORM = "#gallery-upload-image"
# The dialog's form. The file input is outside it (form="gallery-file-detached") and uploads by
# itself when a file is chosen. Then the title, description and Upload button show.
FILL_JS = """
const form = document.querySelector(arguments[1]);
for (const [name, value] of Object.entries(arguments[0])) {
  const e = form && form.elements[name];
  if (!e) return 'The upload form has no field ' + name + '.';
  e.value = value;
  e.dispatchEvent(new Event('input', {bubbles: true}));
  e.dispatchEvent(new Event('change', {bubbles: true}));
}
return null;
"""
LINKS_JS = """return [...document.querySelectorAll('a[href*="/gallery/image/"]')].map(
  a => [a.href, (a.querySelector('img')?.alt || a.title || a.textContent).trim()]);"""
# The file input has no box of its own (a label stands in for it), and the title shows before the
# file is chosen. So the dialog is open when #gallery-upload-modal shows. SUMO keeps a person's
# draft between visits and shows it in the dialog, and `data-file` is not a reliable sign. So the
# script deletes a leftover draft first, and the file is in when the preview shows a new picture.
IMG_JS = "const i = document.querySelector('.preview-image img'); return i ? i.src : null;"
PREVIEW_JS = ("const i = document.querySelector('.preview-image img'); "
              "return document.querySelector('.preview.file.on') && i ? i.src : null;")
READY_JS = "return document.readyState === 'complete';"
HAS_JS = "return !!document.querySelector(arguments[0]);"
SHOWN_JS = "const e = document.querySelector(arguments[0]); return !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';"
ERRORS_JS = "return [...document.querySelectorAll('.errorlist, .errors, .error, .progress-message')].map(e => e.textContent.trim()).filter(Boolean).join(' ');"


def upload(title, description, path, locale, m, dry_run=False, say=print, site=SITE,
           load_timeout=60, file_timeout=90, submit_timeout=90, visible_to="public"):
    """Open the Upload dialog in a Firefox that Marionette drives, fill it in, and submit it."""
    url = gallery_url(locale, site)
    m.cmd("WebDriver:Navigate", {"url": url})
    # A Client Challenge page may come first. It loads the real page by itself.
    opener = wait_for(lambda: find(m, "a#btn-upload") or signed_out(page_url(m)), load_timeout)
    if signed_out(page_url(m)):
        raise Fail("The SUMO session ended. Run: uv run sumo_gallery.py login"
                   + FLAG.get(urllib.parse.urlparse(site).hostname, ""))
    if not opener:
        raise Fail("The gallery page has no Upload link. SUMO may have changed the page, or you "
                   "may not be signed in. Look at the Firefox window.")
    # A click before the page's scripts are ready does nothing, so wait, and click again if needed.
    wait_for(lambda: m.js(READY_JS), load_timeout)
    for _ in range(3):
        m.cmd("WebDriver:ElementClick", {"id": find(m, "a#btn-upload")})
        if wait_for(lambda: m.js(SHOWN_JS, "#gallery-upload-modal"), 8):
            break
    else:
        raise Fail("The Upload dialog did not open. SUMO may have changed the page.")
    # Staging asks who can see the image. Production may not yet, so ask only if the form does.
    has_choice = m.js(HAS_JS, f"{FORM} [name=knowledge_base]")
    if has_choice:
        problem = m.js(FILL_JS, {"knowledge_base": visible_to}, FORM)
        if problem:
            raise Fail(problem)
    if dry_run:
        # Choosing the file uploads it at once, so a dry run stops before that step.
        problem = m.js(FILL_JS, {"locale": locale}, FORM)
        say(f"Dry run. The Upload dialog at {url} opened"
            + (f" and accepted 'visible to {visible_to}'" if has_choice else " (it has no visibility choice)")
            + ". "
            f"It would upload {path} ({os.path.getsize(path)} bytes) with title={title!r} and "
            f"description={description!r}. Nothing is uploaded.")
        return None
    if m.js(PREVIEW_JS):  # a draft from an earlier visit: delete it, so that its picture is not mistaken for ours
        m.cmd("WebDriver:ElementClick", {"id": find(m, f"{FORM} input[name=cancel][data-name=file]")})
        if not wait_for(lambda: not m.js(PREVIEW_JS), 15):
            raise Fail("SUMO did not delete the draft image that was in the Upload dialog.")
    old = m.js(IMG_JS)
    m.cmd("WebDriver:ElementSendKeys", {"id": find(m, "#id_file"), "text": os.path.abspath(path)})
    if not wait_for(lambda: (src := m.js(PREVIEW_JS)) and src != old, file_timeout):
        why = " ".join((m.js(ERRORS_JS) or "").split())
        raise Fail("SUMO did not take the file" + (f": {why}" if why else "."))
    problem = m.js(FILL_JS, {"locale": locale, "title": title, "description": description}, FORM)
    if problem:
        raise Fail(problem)
    before = {href for href, _ in m.js(LINKS_JS) or []}
    m.cmd("WebDriver:ElementClick", {"id": find(m, f"{FORM} input[name=upload]")})
    # SUMO goes back to the gallery list, not to the new image. Find the new image by its title.
    final = wait_for(lambda: "/gallery/image/" in page_url(m) and page_url(m) or next(
        (href for href, label in m.js(LINKS_JS) or [] if href not in before and label == title), None),
        submit_timeout)
    if not final:
        why = " ".join((m.js(ERRORS_JS) or "").split())
        raise Fail("SUMO did not accept the image" + (f": {why}" if why else "."))
    return final


FLAG = {"support.mozilla.org": "", "support.allizom.org": " --staging"}


def markup(title):
    """The SUMO markup that shows the image in an article."""
    return f"[[Image:{title}]]"


def check_text(title, description):
    """The problem with the title and the description, or None (checkText() in addon/sumo.js)."""
    if len(title) < TITLE_MIN:
        return f"The title must have at least {TITLE_MIN} characters."
    if len(title) > TITLE_MAX:
        return f"The title must have at most {TITLE_MAX} characters."
    if not description.strip():
        return "The description must not be empty."
    return None


def copy_to_clipboard(text, platform=sys.platform, run=subprocess.run):
    """Put text on the clipboard (macOS only for now). Return True if it worked."""
    if platform != "darwin":
        return False
    return run(["pbcopy"], input=text.encode("utf-8")).returncode == 0


def login(firefox, site=SITE, profile=PROFILE, say=print):
    if not os.path.exists(firefox):
        raise Fail(f"Firefox not found at {firefox}. Use --firefox PATH.")
    os.makedirs(profile, exist_ok=True)
    say(f"Firefox opens now. Sign in to {site} there with your own account, then quit Firefox.")
    subprocess.run([firefox, "-no-remote", "-profile", profile, f"{site}/en-US/users/auth"])
    say("Done. Run: uv run sumo_gallery.py upload"
        + FLAG.get(urllib.parse.urlparse(site).hostname, "") + " --title ... --description ... --image ...")


@contextlib.contextmanager
def browser(firefox, profile):
    """Firefox on the signed-in profile, driven through Marionette. It quits at the end."""
    if not os.path.exists(firefox):
        raise Fail(f"Firefox not found at {firefox}. Use --firefox PATH.")
    if not os.path.isfile(os.path.join(profile, "prefs.js")):
        raise Fail("No SUMO session yet. Run: uv run sumo_gallery.py login"
                   + (" --staging" if profile == STAGE_PROFILE else ""))
    port = tb_shot.free_port()
    prefs = {"marionette.port": port, "browser.shell.checkDefaultBrowser": False,
             "browser.aboutwelcome.enabled": False, "datareporting.policy.dataSubmissionEnabled": False,
             "browser.startup.homepage_override.mstone": "ignore", "app.update.auto": False}
    with open(os.path.join(profile, "user.js"), "w", encoding="utf-8") as f:
        f.write("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items()))
    proc = subprocess.Popen([firefox, "-no-remote", "-profile", profile, "-marionette", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    m = None
    try:
        try:
            m = tb_shot.Marionette(port)
        except RuntimeError as e:
            raise Fail(f"{e}. Is another Firefox using {profile}? Quit it and run again.")
        m.cmd("WebDriver:NewSession", {"capabilities": {}})
        m.cmd("WebDriver:SetTimeouts", {"script": 30000, "pageLoad": 60000})
        yield m
    finally:
        try:
            if m:
                m.cmd("Marionette:Quit", {"flags": ["eForceQuit"]})
        except Exception:
            pass
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if m:
            m.close()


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
    up.add_argument("--firefox", default=FIREFOX)
    up.add_argument("--visible-to", default="public",
                    help="who sees the image, if the site asks: public, or a knowledge base ID")
    up.add_argument("--profile", help="Firefox profile folder (default: the one login made)")
    up.add_argument("--no-clipboard", action="store_true",
                    help="do not copy the SUMO markup [[Image:TITLE]] to the clipboard")
    up.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    try:
        site, profile = target(a.staging)
        if a.cmd == "login":
            login(a.firefox, site, profile)
            return 0
        problem = check_text(a.title, a.description)
        if problem:
            raise Fail(problem)
        with tempfile.TemporaryDirectory() as work:
            path = picture(a.image, a.clipboard, work)
            with browser(a.firefox, a.profile or profile) as m:
                result = upload(a.title, a.description, path, a.locale, m, a.dry_run, site=site,
                                visible_to=a.visible_to)
        if result:
            print(result)
            text = markup(a.title)
            if a.no_clipboard:
                print(f"SUMO markup: {text}")
            elif copy_to_clipboard(text):
                print(f"Copied to the clipboard: {text}")
            else:
                print(f"SUMO markup (the clipboard works on macOS only for now): {text}")
        return 0
    except Fail as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
