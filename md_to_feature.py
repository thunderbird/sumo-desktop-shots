#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Write a .feature file from a numbered list of steps with SUMO markup (#8).

    uv run md_to_feature.py --file STEPS.md --out FILE.feature [--profile NAME] [--name TITLE] [--force]
    uv run md_to_feature.py --issue OWNER/REPO#N --out FILE.feature
    uv run md_to_feature.py --issue https://github.com/OWNER/REPO/issues/N#issuecomment-ID --out FILE.feature
    uv run md_to_feature.py --clipboard --out FILE.feature

The list comes from a markdown file, from a GitHub issue or one comment of it (through
`gh`), or from the clipboard. Only the numbered items count. Other text is ignored. There must be one list only:
a second list (the numbers start again at 1) is an error.
Write each item as a short sentence that uses the markup of SUMO articles:

    1. Click {button Address Book}.
    2. Click {button New Contact}.
    3. Type "Jane" in the {pref First name} field.
    4. Press {key Ctrl}+{key 2}.
    5. Choose {menu Settings} from the {menu Tools} menu.
    6. Click {menu ☰}, then {menu Settings}.
    7. Click {folder ACCOUNT}.
    8. Take a picture of the whole window.

A {folder X} is a folder or an account in the folder pane. X is the name of the row, or
ACCOUNT for the first account, or ACCOUNT 2 for the second. (This markup is only for
these tools. It is not in the SUMO markup guide.)

An item that is not like these becomes a comment that starts with TODO, so that you
can fix it by hand. The result is checked with `tb_run.py`'s parser before it is written.
The first step starts Thunderbird with the profile NAME (default: temporary).
"""

import os
import re
import subprocess
import sys

import tb_run

ITEM = re.compile(r"^\s*(\d+)[.)]\s+(\S.*?)\s*$")
QUOTED = r'"(?:[^"\\]|\\.)*"'
MARKUP = r"\{(?:button|menu|pref|key|folder) [^{}]*\}"
TOKEN = rf"(?:{MARKUP}|{QUOTED})"
KEYS = rf"(?:\{{key [^{{}}]*\}}(?:\+\{{key [^{{}}]*\}})*|{QUOTED})"
NOUNS = r"(?:button|icon|menu|tab|link|field|option|item|checkbox|setting)"

WINDOW = re.compile(r"^(?:take|make)\s+a\s+(?:picture|screenshot)\s+of\s+the\s+(?:whole\s+)?window$", re.I)
PRESS = re.compile(rf"^(?:press|hit)\s+({KEYS})$", re.I)
TYPE = re.compile(rf"^(?:type|enter)\s+({QUOTED})\s+(?:in|into)\s+(?:the\s+)?({TOKEN})(?:\s+{NOUNS})?$", re.I)
CHOOSE = re.compile(rf"^(?:choose|select|click)\s+(?:the\s+)?({TOKEN})\s+from\s+the\s+({TOKEN})\s+menu$", re.I)
CLICK = re.compile(rf"^(?:click|select|choose|open|tap|go to)\s+(?:the\s+)?{TOKEN}(?:\s+{NOUNS})?"
                   rf"(?:\s*(?:>|,?\s*(?:and then|then|and)|,)\s*(?:the\s+)?{TOKEN}(?:\s+{NOUNS})?)*$", re.I)


def items(markdown):
    """The text of each numbered item, in order, without markdown emphasis."""
    found = []
    for line in markdown.splitlines():
        m = ITEM.match(line)
        if m:
            if found and int(m.group(1)) == 1:
                # One list in one file or comment: a second list would run as a part of the first.
                raise ValueError("more than one numbered list (the numbers start again at 1): "
                                 "put each list in a file or a comment of its own")
            text = m.group(2).replace("`", "").replace("**", "").replace("__", "").replace("\\#", "#")  # \# stops GitHub linking #2
            text = re.sub(r"^(?:then|now|next)[,\s]+", "", text, flags=re.I).rstrip(" .:;")
            found.append(text)
    return found


def steps_of(text):
    """The step texts (without a keyword) for one item, or [] if it is not a step."""
    if WINDOW.match(text):
        return ["I take a picture of the window"]
    if m := PRESS.match(text):
        return [f"I press {m.group(1)}"]
    if m := TYPE.match(text):
        return [f"I type {m.group(1)} into {m.group(2)}"]
    if m := CHOOSE.match(text):
        return [f"I choose {m.group(1)} from the {m.group(2)} menu"]
    if CLICK.match(text) or re.fullmatch(r"\{folder [^{}]*\}", text):
        return [f"I click {t}" for t in re.findall(TOKEN, text)]
    return []


def feature_text(markdown, profile="temporary", name="Steps from a list"):
    """The text of a .feature file. Returns (text, number of steps, number of TODO lines)."""
    lines = [f"Feature: {name}", "  Scenario: Steps", "    Given Thunderbird is started with profile "
             + (profile if re.fullmatch(r"\w+", profile) else tb_run_quote(profile))]
    count, todo = 0, 0
    for number, text in enumerate(items(markdown), 1):
        steps = steps_of(text)
        if not steps:
            lines.append(f"    # TODO: item {number} is not a step like these: {text}")
            todo += 1
        for step in steps:
            lines.append(f"    {'When' if count == 0 else 'And'} {step}")
            count += 1
    return "\n".join(lines) + "\n", count, todo


def tb_run_quote(text):
    return tb_run.quote_value(text)


# --- Where the list comes from -----------------------------------------------

ISSUE_URL = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)(?:#issuecomment-(\d+))?$")
ISSUE_REF = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")


def issue_api_path(ref):
    """The `gh api` path of an issue or of one comment: from OWNER/REPO#N or an issue URL."""
    ref = ref.strip()
    m = ISSUE_URL.match(ref)
    if m:
        repo, number, comment = m.groups()
        return f"repos/{repo}/issues/comments/{comment}" if comment else f"repos/{repo}/issues/{number}"
    m = ISSUE_REF.match(ref)
    if m:
        return f"repos/{m.group(1)}/issues/{m.group(2)}"
    raise ValueError(f"not an issue: {ref} (write OWNER/REPO#N or the link of an issue or a comment)")


def clipboard_command(platform=None):
    """The command that prints the clipboard on this system."""
    platform = platform or sys.platform
    if platform == "darwin":
        return ["pbpaste"]
    if platform.startswith("win"):
        return ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]
    return ["wl-paste", "--no-newline"]


def read_source(options, run=subprocess.run):
    """The markdown text from --file, --issue or --clipboard."""
    chosen = [o for o in ("--file", "--issue", "--clipboard") if o in options]
    if len(chosen) != 1:
        raise ValueError("give one of --file, --issue and --clipboard")
    if chosen[0] == "--file":
        with open(options["--file"], encoding="utf-8") as f:
            return f.read()
    if chosen[0] == "--issue":
        done = run(["gh", "api", issue_api_path(options["--issue"]), "--jq", ".body"],
                   capture_output=True, text=True, encoding="utf-8", check=False)
        if done.returncode != 0:
            raise ValueError(f"gh could not read the issue: {done.stderr.strip()}")
        return done.stdout
    done = run(clipboard_command(), capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        raise ValueError(f"could not read the clipboard: {done.stderr.strip()}")
    return done.stdout


def parse_options(argv):
    options = {}
    flags = ("--clipboard", "--force")
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            options[a] = True
        elif a in ("--file", "--issue", "--out", "--profile", "--name") and i + 1 < len(argv):
            options[a] = argv[i + 1]
            i += 1
        else:
            raise ValueError(f"not an option: {a}")
        i += 1
    return options


def main(argv=None, run=subprocess.run, say=print):
    try:
        options = parse_options(sys.argv[1:] if argv is None else argv)
        if "--out" not in options:
            raise ValueError("give --out FILE.feature")
        out = options["--out"]
        if os.path.exists(out) and "--force" not in options:
            raise ValueError(f"{out} exists: use --force to replace it")
        text, count, todo = feature_text(read_source(options, run), options.get("--profile", "temporary"),
                                         options.get("--name", "Steps from a list"))
        if not count:
            raise ValueError("no numbered item is a step: nothing to write")
        try:
            tb_run.parse_feature(text, out)
        except tb_run.FeatureError as e:
            raise ValueError(str(e)) from e
    except (ValueError, OSError) as e:
        sys.exit(f"{e}\n\n{__doc__}" if "option" in str(e) or str(e).startswith("give ") else str(e))
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    say(f"wrote {out}: {count} steps" + (f", {todo} items to fix by hand (search for TODO)" if todo else ""))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # a Windows console is not UTF-8 (#22)
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
