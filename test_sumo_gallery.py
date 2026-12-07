# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for sumo_gallery.py. They need no Firefox and no SUMO: a fake Marionette client plays
the Upload dialog."""

import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from contextlib import redirect_stderr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sumo_gallery as g  # noqa: E402


class FakeFirefox:
    """A fake Marionette client for the Upload dialog. `mode` is ok, refused, signed-out, or
    no-link."""

    def __init__(self, mode="ok"):
        self.mode, self.calls, self.fills, self.url = mode, [], [], ""
        self.file_sent = self.clicked_upload = self.deleted = False

    def cmd(self, name, params=None):
        params = params or {}
        self.calls.append((name, params))
        if name == "WebDriver:Navigate":
            self.url = params["url"]
            if self.mode == "signed-out":
                self.url = "https://x/en-US/users/auth"
        elif name == "WebDriver:FindElement":
            css = params["value"]
            if self.mode == "no-link" and css == "a#btn-upload":
                raise RuntimeError("no such element")
            return {"value": {g.ELEMENT: css}}
        elif name == "WebDriver:GetCurrentURL":
            return {"value": self.url}
        elif name == "WebDriver:ElementSendKeys":
            self.file_sent = True
        elif name == "WebDriver:ElementClick" and params["id"].endswith("[data-name=file]"):
            self.deleted = True
        elif name == "WebDriver:ElementClick" and params["id"].endswith("[name=upload]"):
            self.clicked_upload = True
            self.clicked_upload = True
        return {"value": None}

    def js(self, script, *args):
        if script is g.SHOWN_JS:
            return True
        if script is g.IMG_JS:
            return "https://x/old.png" if self.mode == "stale-draft" else None
        if script is g.PREVIEW_JS:
            if self.file_sent:
                return "https://x/new.png"
            return "https://x/old.png" if self.mode == "stale-draft" and not self.deleted else None
        if script is g.LINKS_JS:
            old = [["https://x/en-US/gallery/image/1", "Title"]]
            new = [["https://x/en-US/gallery/image/7", "Title"]]
            return old + (new if self.clicked_upload and self.mode != "refused" else [])
        if script is g.READY_JS:
            return True
        if script is g.HAS_JS:
            return self.mode != "no-visibility"
        if script is g.FILL_JS:
            self.fills.append(args[0])
            return None
        if script is g.ERRORS_JS:
            return "Too big" if self.mode == "refused" else ""
        raise AssertionError(script)


class Pieces(unittest.TestCase):
    def test_staging_has_its_own_site_and_profile(self):
        self.assertEqual(g.target(False), (g.SITE, g.PROFILE))
        site, profile = g.target(True)
        self.assertEqual(site, "https://support.allizom.org")
        self.assertTrue(profile.endswith("sumo-firefox-stage"))
        self.assertEqual(g.gallery_url("de", site), "https://support.allizom.org/de/gallery/images")

    def test_signed_out_addresses(self):
        self.assertTrue(g.signed_out("https://x/en-US/users/login?next=/"))
        self.assertFalse(g.signed_out("https://x/en-US/gallery/images"))


class Picture(unittest.TestCase):
    def test_both_or_neither_source_is_refused(self):
        with tempfile.TemporaryDirectory() as w:
            for image, clip in ((None, False), ("a.png", True)):
                with self.assertRaises(g.Fail):
                    g.picture(image, clip, w)

    def test_a_missing_file_is_refused(self):
        with tempfile.TemporaryDirectory() as w, self.assertRaises(g.Fail):
            g.picture(os.path.join(w, "none.png"), False, w)

    def test_a_url_is_downloaded(self):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"PNGDATA")

        httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as w:
                path = g.picture(f"http://127.0.0.1:{httpd.server_port}/shot.png", False, w)
                with open(path, "rb") as f:
                    self.assertEqual(f.read(), b"PNGDATA")
                self.assertEqual(os.path.basename(path), "shot.png")
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_an_empty_clipboard_is_refused(self):
        done = unittest.mock.Mock(returncode=1)
        with tempfile.TemporaryDirectory() as w, \
                unittest.mock.patch.object(g.sys, "platform", "darwin"), \
                unittest.mock.patch.object(g.subprocess, "run", return_value=done), \
                self.assertRaises(g.Fail) as e:
            g.picture(None, True, w)
        self.assertIn("no picture", str(e.exception))

    def test_the_clipboard_is_not_used_off_macos(self):
        with tempfile.TemporaryDirectory() as w, \
                unittest.mock.patch.object(g.sys, "platform", "linux"), \
                self.assertRaises(g.Fail) as e:
            g.picture(None, True, w)
        self.assertIn("macOS", str(e.exception))


class Upload(unittest.TestCase):
    def run_upload(self, mode, dry_run=False):
        m = FakeFirefox(mode)
        out = []
        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            f.write(b"PNGDATA")
            f.flush()
            url = g.upload("Title", "Text", f.name, "de", m, dry_run, say=out.append,
                           site="https://x", load_timeout=0, file_timeout=0, submit_timeout=0)
        return url, m, out

    def test_a_good_upload_returns_the_new_page(self):
        url, m, _ = self.run_upload("ok")
        self.assertEqual(url, "https://x/en-US/gallery/image/7")
        self.assertEqual(m.calls[0], ("WebDriver:Navigate", {"url": "https://x/de/gallery/images"}))
        self.assertEqual(m.fills[0], {"knowledge_base": "public"})
        self.assertEqual(m.fills[1], {"locale": "de", "title": "Title", "description": "Text"})
        self.assertTrue(m.file_sent and m.clicked_upload)

    def test_the_file_is_chosen_before_the_title_is_filled_in(self):
        _, m, _ = self.run_upload("ok")
        names = [c[0] for c in m.calls]
        self.assertLess(names.index("WebDriver:ElementSendKeys"), len(names) - 1)
        self.assertEqual(len(m.fills), 2)

    def test_a_draft_from_an_earlier_visit_is_deleted_first(self):
        url, m, _ = self.run_upload("stale-draft")
        self.assertTrue(m.deleted)
        names = [c for c in m.calls if c[0] == "WebDriver:ElementClick"]
        self.assertTrue(any(c[1]["id"].endswith("[data-name=file]") for c in names))
        self.assertEqual(url, "https://x/en-US/gallery/image/7")

    def test_no_draft_means_nothing_is_deleted(self):
        _, m, _ = self.run_upload("ok")
        self.assertFalse(m.deleted)

    def test_a_dry_run_chooses_no_file_and_submits_nothing(self):
        url, m, out = self.run_upload("ok", dry_run=True)
        self.assertIsNone(url)
        self.assertFalse(m.file_sent or m.clicked_upload)
        self.assertIn("Nothing is uploaded", out[0])

    def test_a_form_without_the_visibility_choice_still_uploads(self):
        url, m, _ = self.run_upload("no-visibility")
        self.assertEqual(url, "https://x/en-US/gallery/image/7")
        self.assertEqual(m.fills, [{"locale": "de", "title": "Title", "description": "Text"}])

    def test_a_refused_image_shows_the_reason(self):
        with self.assertRaises(g.Fail) as e:
            self.run_upload("refused")
        self.assertIn("Too big", str(e.exception))

    def test_an_ended_session_says_to_log_in_again(self):
        with self.assertRaises(g.Fail) as e:
            self.run_upload("signed-out")
        self.assertIn("login", str(e.exception))

    def test_a_page_without_an_upload_link_is_reported(self):
        with self.assertRaises(g.Fail) as e:
            self.run_upload("no-link")
        self.assertIn("no Upload link", str(e.exception))


def titles(case):
    r = case.get("title_repeat")
    return r["char"] * r["count"] if r else case["title"]


class SharedCases(unittest.TestCase):
    """The cases in shared/sumo-gallery-cases.json. addon/test/sumo.test.js reads the same file,
    so the script and the add-on agree."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shared", "sumo-gallery-cases.json")
        with open(path, encoding="utf-8") as f:
            cls.cases = json.load(f)

    def test_the_sites_are_the_same(self):
        self.assertEqual(g.SITE, self.cases["sites"]["production"])
        self.assertEqual(g.STAGE_SITE, self.cases["sites"]["staging"])

    def test_the_gallery_addresses_are_the_same(self):
        for c in self.cases["gallery_url"]:
            self.assertEqual(g.gallery_url(c["locale"], self.cases["sites"][c["site"]]), c["url"])

    def test_the_markup_is_the_same(self):
        for c in self.cases["markup"]:
            self.assertEqual(g.markup(c["title"]), c["markup"])

    def test_the_text_checks_are_the_same(self):
        for c in self.cases["text"]:
            self.assertEqual(g.check_text(titles(c), c["description"]), c["error"])

    def test_main_stops_on_bad_text_before_it_starts_firefox(self):
        err = io.StringIO()
        with redirect_stderr(err), unittest.mock.patch.object(g, "browser") as browser:
            code = g.main(["upload", "--title", "abc", "--description", "d", "--image", __file__])
        self.assertEqual(code, 1)
        self.assertIn("at least 5 characters", err.getvalue())
        browser.assert_not_called()


class Markup(unittest.TestCase):
    def test_the_markup_names_the_image_by_its_title(self):
        self.assertEqual(g.markup("tb-161"), "[[Image:tb-161]]")

    def test_the_markup_goes_to_the_clipboard_on_macos(self):
        calls = []
        done = unittest.mock.Mock(returncode=0)
        run = lambda cmd, input: calls.append((cmd, input)) or done  # noqa: E731
        self.assertTrue(g.copy_to_clipboard("[[Image:a]]", "darwin", run))
        self.assertEqual(calls, [(["pbcopy"], b"[[Image:a]]")])

    def test_the_clipboard_is_left_alone_off_macos(self):
        self.assertFalse(g.copy_to_clipboard("x", "linux", run=None))


class Browser(unittest.TestCase):
    def test_no_profile_means_no_session(self):
        with tempfile.TemporaryDirectory() as w, self.assertRaises(g.Fail) as e:
            with g.browser(__file__, w):
                pass
        self.assertIn("login", str(e.exception))

    def test_a_missing_firefox_is_reported(self):
        with self.assertRaises(g.Fail) as e:
            with g.browser("/no/such/firefox", g.PROFILE):
                pass
        self.assertIn("Firefox not found", str(e.exception))

    def test_staging_names_itself_in_the_login_hint(self):
        with self.assertRaises(g.Fail) as e:
            with g.browser(__file__, "/no/such/profile-folder-" + "x"):
                pass
        self.assertIn("login", str(e.exception))


class Main(unittest.TestCase):
    def test_main_reports_a_failure_and_returns_1(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = g.main(["upload", "--title", "tb-161", "--description", "d"])
        self.assertEqual(code, 1)
        self.assertIn("--image or --clipboard", err.getvalue())


if __name__ == "__main__":
    unittest.main()
