# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for make_chrome_addon.py. They need no Chrome."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import make_chrome_addon as m  # noqa: E402


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "chrome")
        self.files = m.build(self.out)

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, name, base=None):
        with open(os.path.join(base or self.out, name), "rb") as f:
            return f.read()

    def test_the_folder_has_the_manifest_the_worker_and_the_shared_files(self):
        self.assertEqual(self.files, sorted(
            ["manifest.json", "background.chrome.js", "sumo.js", "prompt.html", "prompt.js", "prompt.css"]))

    def test_the_shared_files_are_the_same_as_the_firefox_add_on(self):
        for name in m.SHARED:
            self.assertEqual(self.read(name), self.read(name, m.ADDON), name)

    def test_the_manifest_is_manifest_v3_and_names_a_worker_that_exists(self):
        manifest = json.loads(self.read("manifest.json"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn(manifest["background"]["service_worker"], self.files)
        self.assertNotIn("browser_specific_settings", manifest)

    def test_the_chrome_manifest_asks_for_the_same_sites_as_the_firefox_manifest(self):
        with open(os.path.join(m.ADDON, "manifest.json"), encoding="utf-8") as f:
            firefox = json.load(f)
        chrome = json.loads(self.read("manifest.json"))
        sites = lambda perms: sorted(p for p in perms if p.startswith("https://"))  # noqa: E731
        self.assertEqual(sites(firefox["permissions"]), sorted(chrome["host_permissions"]))
        self.assertEqual(firefox["version"], chrome["version"])
        self.assertEqual(firefox["name"], chrome["name"])

    def test_every_script_that_the_prompt_page_loads_is_in_the_folder(self):
        html = self.read("prompt.html").decode()
        for name in ("sumo.js", "prompt.js", "prompt.css"):
            self.assertIn(name, html)
            self.assertIn(name, self.files)

    def test_a_second_build_replaces_the_first(self):
        open(os.path.join(self.out, "stale.txt"), "w").close()
        self.assertNotIn("stale.txt", m.build(self.out))


if __name__ == "__main__":
    unittest.main()
