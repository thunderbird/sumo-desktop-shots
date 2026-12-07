# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for sumo_gallery.py. They need no Firefox and no SUMO: a small local web server
plays the upload form."""

import http.cookiejar
import http.server
import io
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import unittest.mock
from contextlib import redirect_stderr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sumo_gallery as g  # noqa: E402

FORM = '<form><input type="hidden" name="csrfmiddlewaretoken" value="tok"></form>'


class Server:
    """Answers GET with the form and POST by the mode: ok, error, or signed-out."""

    def __init__(self, mode="ok"):
        outer = self
        self.mode, self.posts = mode, []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body="", location=None):
                self.send_response(code)
                if location:
                    self.send_header("Location", location)
                self.end_headers()
                self.wfile.write(body.encode())

            def do_GET(self):
                if self.path.startswith("/en-US/users/login"):
                    return self.send(200, "login")
                if outer.mode == "signed-out":
                    return self.send(302, location="/en-US/users/login?next=x")
                if self.path.startswith("/en-US/gallery/upload/image"):
                    return self.send(200, FORM)
                self.send(200, "new image page")

            def do_POST(self):
                n = int(self.headers["Content-Length"])
                outer.posts.append(self.rfile.read(n))
                if outer.mode == "error":
                    return self.send(200, '<ul class="errorlist"><li>Too big</li></ul>' + FORM)
                self.send(302, location="/en-US/gallery/image/7")

        self.httpd = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.site = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Pieces(unittest.TestCase):
    def test_the_hidden_fields_are_found(self):
        self.assertEqual(g.form_fields(FORM), {"csrfmiddlewaretoken": "tok"})

    def test_staging_has_its_own_site_and_profile(self):
        self.assertEqual(g.target(False), (g.SITE, g.PROFILE))
        site, profile = g.target(True)
        self.assertEqual(site, "https://support.allizom.org")
        self.assertTrue(profile.endswith("sumo-firefox-stage"))
        self.assertEqual(g.upload_url("de", site), "https://support.allizom.org/de/gallery/upload/image")

    def test_the_multipart_body_has_the_fields_and_the_file(self):
        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            f.write(b"PNGDATA")
            f.flush()
            body, ctype = g.multipart({"title": "T"}, "file", f.name)
        self.assertIn(b'name="title"\r\n\r\nT', body)
        self.assertIn(b"Content-Type: image/png\r\n\r\nPNGDATA", body)
        self.assertIn(ctype.split("boundary=")[1].encode(), body)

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
        s = Server()
        try:
            with tempfile.TemporaryDirectory() as w:
                path = g.picture(s.site + "/shot.png", False, w)
                self.assertEqual(open(path, "rb").read(), b"new image page")
                self.assertEqual(os.path.basename(path), "shot.png")
        finally:
            s.close()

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


class Cookies(unittest.TestCase):
    def test_no_profile_means_no_session(self):
        with tempfile.TemporaryDirectory() as w, self.assertRaises(g.Fail) as e:
            g.read_cookies(w)
        self.assertIn("login", str(e.exception))

    def test_only_the_site_cookies_are_read(self):
        with tempfile.TemporaryDirectory() as w:
            db = sqlite3.connect(os.path.join(w, "cookies.sqlite"))
            db.execute("create table moz_cookies (name, value, host, path, expiry, isSecure)")
            db.executemany("insert into moz_cookies values (?,?,?,?,?,?)", [
                ("sessionid", "abc", "support.mozilla.org", "/", 0, 1),
                ("other", "no", "example.com", "/", 0, 1)])
            db.commit()
            db.close()
            jar = g.read_cookies(w)
        self.assertEqual([(c.name, c.value) for c in jar], [("sessionid", "abc")])


class Upload(unittest.TestCase):
    def run_upload(self, mode, dry_run=False):
        s = Server(mode)
        try:
            with tempfile.NamedTemporaryFile(suffix=".png") as f:
                f.write(b"PNGDATA")
                f.flush()
                out = []
                url = g.upload("Title", "Text", f.name, "en-US", http.cookiejar.CookieJar(),
                               dry_run, say=out.append, site=s.site)
            return url, s, out
        finally:
            s.close()

    def test_a_good_upload_returns_the_new_page(self):
        url, s, _ = self.run_upload("ok")
        self.assertTrue(url.endswith("/en-US/gallery/image/7"))
        post = s.posts[0]
        for part in (b'name="csrfmiddlewaretoken"\r\n\r\ntok', b'name="title"\r\n\r\nTitle',
                     b'name="description"\r\n\r\nText', b'name="locale"\r\n\r\nen-US', b"PNGDATA"):
            self.assertIn(part, post)

    def test_a_dry_run_sends_nothing(self):
        url, s, out = self.run_upload("ok", dry_run=True)
        self.assertIsNone(url)
        self.assertEqual(s.posts, [])
        self.assertIn("Dry run", out[0])

    def test_a_refused_file_shows_the_reason(self):
        with self.assertRaises(g.Fail) as e:
            self.run_upload("error")
        self.assertIn("Too big", str(e.exception))

    def test_an_ended_session_says_to_log_in_again(self):
        with self.assertRaises(g.Fail) as e:
            self.run_upload("signed-out")
        self.assertIn("login", str(e.exception))


class Main(unittest.TestCase):
    def test_main_reports_a_failure_and_returns_1(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = g.main(["upload", "--title", "t", "--description", "d"])
        self.assertEqual(code, 1)
        self.assertIn("--image or --clipboard", err.getvalue())

    def test_staging_names_itself_in_the_login_hint(self):
        with tempfile.TemporaryDirectory() as w, self.assertRaises(g.Fail) as e:
            g.read_cookies(w, "support.allizom.org")
        self.assertIn("--staging", str(e.exception))


if __name__ == "__main__":
    unittest.main()
