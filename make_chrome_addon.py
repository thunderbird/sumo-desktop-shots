#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Put the Chrome version of the add-on (#17) in addon/dist-chrome/.

    uv run make_chrome_addon.py [--out DIR]

The Firefox add-on and the Chrome add-on share sumo.js and the prompt window. Only the manifest
and the background script differ: addon/manifest.chrome.json becomes manifest.json, and
addon/background.chrome.js is the service worker. This script copies the files into one folder, so
that nothing is written twice. Then in Chrome: chrome://extensions, Developer mode, "Load unpacked",
and pick the folder. Standard library only.
"""

import argparse
import json
import os
import shutil
import sys

REPO = os.path.dirname(os.path.abspath(__file__))
ADDON = os.path.join(REPO, "addon")
DEFAULT_OUT = os.path.join(ADDON, "dist-chrome")
# Files that Firefox and Chrome share, copied as they are.
SHARED = ["sumo.js", "prompt.html", "prompt.js", "prompt.css"]


def build(out=DEFAULT_OUT, addon=ADDON):
    """Make `out` with the Chrome add-on in it. Return the list of files."""
    with open(os.path.join(addon, "manifest.chrome.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    worker = manifest["background"]["service_worker"]
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(out)
    for name in SHARED + [worker]:
        shutil.copy(os.path.join(addon, name), os.path.join(out, name))
    shutil.copy(os.path.join(addon, "manifest.chrome.json"), os.path.join(out, "manifest.json"))
    return sorted(os.listdir(out))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", default=DEFAULT_OUT)
    a = p.parse_args(argv)
    files = build(a.out)
    print(f"Wrote {len(files)} files to {a.out}: {', '.join(files)}")
    print("In Chrome: chrome://extensions, turn on Developer mode, click Load unpacked, pick that folder.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
