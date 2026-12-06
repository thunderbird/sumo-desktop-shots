#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Record a person using Thunderbird, and write a .feature file (#9).

    uv run tb_record.py --app APP --out FILE.feature [--profile NAME]
                        [--seconds N] [--replay DIR] [--force]

The script starts Thunderbird (the profile NAME in .auth/, or "temporary", a new
empty profile) and watches the main window. Click and type as you would for a
SUMO article. Close Thunderbird to stop. The script then writes one step for
each click, each field that you typed in, each Enter, Escape or function key, and each
shortcut such as Ctrl+2 or Cmd+K. The modifiers are written as you pressed them. With
--replay DIR it runs the new file once through tb_run.py, and saves the
screenshots in DIR, to prove that the file replays.

A step names an element by its English label, the same label that `tb_run.py`
looks up. If the script cannot find an English label, it writes the text that
it saw and a comment that starts with TODO. A password field is written as
<redacted>. Only the main window is watched so far, and menus are not, because
macOS menus are not in the window (#9).
"""

import os
import sys
import time
from datetime import date

import tb_run
import tb_shot

# Keys that are recorded without a modifier. Tab, the arrows and Backspace are not:
# they edit or move around, and a person does not mean them as a step.
BARE_KEYS = ("Enter", "Escape") + tuple(f"F{n}" for n in range(1, 13))
ARROWS = {"ArrowUp": "Up", "ArrowDown": "Down", "ArrowLeft": "Left", "ArrowRight": "Right", " ": "Space"}
ATTRIBUTES = (None, "label", "title", "aria-label", "placeholder")

# Hooks every document of the main window, then returns the events since the last
# call. It runs again and again, because tabs and dialogs open new documents.
HOOK_JS = tb_run.DOCS_JS + """
const CLICKABLE = 'button, toolbarbutton, a, menuitem, [role=button], [role=tab], tab, input[type=button], input[type=submit]';
const FIELD = 'input, textarea, search-textbox, [contenteditable]';
const BARE = ['Enter', 'Escape', 'F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10', 'F11', 'F12'];
const queue = window.__tbRec = window.__tbRec || [];
const hooked = window.__tbRecDocs = window.__tbRecDocs || new WeakSet();
function words(el) {
  const out = [];
  if (!el || !el.getAttribute) return out;
  for (const a of ['label', 'title', 'aria-label', 'placeholder', 'alt']) {
    const v = el.getAttribute(a);
    if (v) out.push(v.trim().replace(/ \\([^)]*\\)$/, ''));
  }
  const t = (el.textContent || '').trim().replace(/\\s+/g, ' ');
  if (t && t.length < 80) out.push(t);
  return out;
}
function parents(el) {
  const out = [];
  for (let e = el.parentElement, i = 0; e && i < 4; e = e.parentElement, i++) {
    const id = e.getAttribute && e.getAttribute('data-l10n-id');
    if (id) out.push(id);
  }
  return out;
}
function describe(el) {
  const own = el.getAttribute('data-l10n-id');
  return { ids: own ? [own] : [], parents: parents(el), words: words(el), tag: el.localName };
}
function fieldLabels(el) {
  const out = [];
  for (const l of el.labels || []) out.push(describe(l));
  const doc = el.ownerDocument;
  if (el.id) for (const l of doc.querySelectorAll('label[for="' + el.id + '"]')) out.push(describe(l));
  out.push(describe(el));
  return out;
}
if (!window.__tbRecHandler) {
  window.__tbRecHandler = (ev) => {
    const el = ev.target;
    if (!el || !el.closest) return;
    // Events in a tab also reach the window's listener, so one event is seen twice.
    const stamp = ev.type + ev.timeStamp;
    if (window.__tbRecLast == stamp) return;
    window.__tbRecLast = stamp;
    if (ev.type == 'click') {
      if (el.closest(FIELD)) return;  // a click that only gives a field the focus
      const t = el.closest(CLICKABLE);
      if (t) queue.push(Object.assign({ kind: 'click' }, describe(t)));
    } else if (ev.type == 'input') {
      const f = el.closest(FIELD);
      if (!f) return;
      queue.push({ kind: 'type', value: 'value' in f ? f.value : f.textContent,
                   secret: f.type == 'password', labels: fieldLabels(f),
                   key: (f.id || '') + '|' + fieldLabels(f).map((l) => l.ids.join()).join('|') });
    } else if (ev.type == 'keydown') {
      const mod = ev.ctrlKey || ev.altKey || ev.metaKey;
      if (['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'Dead', 'Process', 'Unidentified'].includes(ev.key)) return;
      // Option alone types letters such as é on a Mac.
      if (ev.altKey && !ev.ctrlKey && !ev.metaKey && el.closest(FIELD)) return;
      if (!mod && !BARE.includes(ev.key)) return;
      queue.push({ kind: 'key', key: ev.key, code: ev.code, ctrl: ev.ctrlKey, alt: ev.altKey,
                   shift: ev.shiftKey, meta: ev.metaKey });
    }
  };
}
for (const { doc } of documents()) {
  if (hooked.has(doc)) continue;
  hooked.add(doc);
  for (const type of ['click', 'input', 'keydown']) doc.addEventListener(type, window.__tbRecHandler, true);
}
return queue.splice(0);
"""


def quote(text):
    """A value for a step: in double quotes, with \\ and " escaped."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def english(info, labels, strings):
    """The English label of what a person used, or None.

    First the string ID of the element: the English text of the same ID, in any
    language. Then the text on the element, which is English already when the
    window is in English. Only an element with no text at all, such as an icon,
    uses the string IDs of its parents.
    """
    for ident in info.get("ids", []):
        for attribute in ATTRIBUTES:
            text = strings.get((ident, attribute))
            if text and text in labels:
                return text
    for word in info.get("words", []):
        if word in labels:
            return word
    if not info.get("words"):
        for ident in info.get("parents", []):
            for attribute in ATTRIBUTES:
                text = strings.get((ident, attribute))
                if text and text in labels:
                    return text
    return None


def key_spec(event):
    """The shortcut that a key event is, such as "Ctrl+2", or None."""
    key, code = event["key"], event.get("code", "")
    mods = [name for name, on in (("Ctrl", event.get("ctrl")), ("Alt", event.get("alt")),
                                  ("Cmd", event.get("meta")), ("Shift", event.get("shift"))) if on]
    if mods and code.startswith("Key") and len(code) == 4:
        key = code[3]  # the key, not the character that Option or Shift made
    elif mods and code.startswith("Digit") and len(code) == 6:
        key = code[5]
    key = ARROWS.get(key, key)
    spec = "+".join(mods + [key])
    try:
        return tb_run.parse_key(spec)[0]
    except ValueError:
        return None


def merge_events(events):
    """Join the keystrokes in one field into one event with the last value."""
    merged = []
    for event in events:
        if event["kind"] == "type" and merged and merged[-1]["kind"] == "type" and merged[-1]["key"] == event["key"]:
            merged[-1] = event
        else:
            merged.append(event)
    return merged


def build_steps(events, labels, strings):
    """Steps for the events: a list of (comments, step text without keyword)."""
    steps = []
    for event in merge_events(events):
        comments = []
        if event["kind"] == "click":
            label = english(event, labels, strings)
            if label is None:
                label = (event["words"] or [event["tag"]])[0]
                comments.append(f'TODO: "{label}" is not an English label that Thunderbird has. Edit this step.')
            steps.append((comments, f"I click {quote(label)}"))
        elif event["kind"] == "type":
            field = next((english(info, labels, strings) for info in event["labels"] if english(info, labels, strings)), None)
            if field is None:
                guess = next((w for info in event["labels"] for w in info["words"]), "field")
                field = guess
                comments.append(f'TODO: "{field}" is not an English label that Thunderbird has. Edit this step.')
            value = event["value"]
            if event["secret"]:
                value = "<redacted>"
                comments.append("A password field: type the password by hand. This step only marks the place.")
            if not value:
                continue  # the person cleared the field again
            steps.append((comments, f"I type {quote(value)} into {quote(field)}"))
        elif event["kind"] == "key":
            spec = key_spec(event)
            if spec:
                steps.append(([], f"I press {quote(spec)}"))
    return steps


def feature_text(name, profile, steps, today=None):
    """The text of a .feature file."""
    if not steps:
        raise ValueError("nothing was recorded")
    lines = [f"# Recorded with tb_record.py on {today or date.today().isoformat()}. Check each step.",
             f"Feature: {name}", "  Scenario: Recorded steps",
             f"    Given Thunderbird is started with profile {profile if profile.isalnum() else quote(profile)}"]
    for i, (comments, text) in enumerate(steps):
        lines += [f"    # {c}" for c in comments]
        lines.append(f"    {'When' if i == 0 else 'And'} {text}")
    return "\n".join(lines) + "\n"


def record(tb, poll=0.3, deadline=None, on_poll=None, say=print):
    """Collect events until Thunderbird closes, or `deadline`. Returns the events."""
    events, errors, n = [], 0, 0
    while deadline is None or time.time() < deadline:
        try:
            if on_poll:
                on_poll(n)
            batch = tb.m.js(HOOK_JS) or []
            errors = 0
        except RuntimeError as e:
            if tb.proc is not None and tb.proc.poll() is not None:
                break
            errors += 1
            say(f"  (the window did not answer: {e})")
            if errors >= 5:
                raise
            batch = []
        except (OSError, ValueError, EOFError):
            break  # Thunderbird closed the connection
        events += batch
        n += 1
        time.sleep(poll)
    return events


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    options, flags, it = {}, set(), iter(args)
    for a in it:
        if a in ("--app", "--out", "--profile", "--seconds", "--replay"):
            options[a] = next(it, None)
        elif a == "--force":
            flags.add(a)
        else:
            sys.exit(__doc__)
    if not options.get("--app") or not options.get("--out") or None in options.values():
        sys.exit(__doc__)
    app, out = options["--app"], options["--out"]
    profile = options.get("--profile", tb_run.TEMPORARY)
    if os.path.exists(out) and "--force" not in flags:
        print(f"{out} exists: use --force to replace it", file=sys.stderr)
        return 1
    try:
        labels = tb_run.read_labels(tb_run.omni_of(app))
        strings = tb_run.read_strings(tb_run.omni_of(app))
        tb = tb_shot.Thunderbird(app, account_profile=tb_run.profile_folder(profile))
        try:
            tb.m.cmd("WebDriver:SetWindowRect", {"width": tb_run.WINDOW[0], "height": tb_run.WINDOW[1]})
            print("Recording. Use Thunderbird as you would for the article, then close it.")
            seconds = options.get("--seconds")
            events = record(tb, deadline=time.time() + float(seconds) if seconds else None)
        finally:
            tb.quit()
        name = tb_shot.safe_name(os.path.basename(out).removesuffix(".feature")).replace("-", " ").capitalize()
        text = feature_text(name, profile, build_steps(events, labels, strings))
        tb_run.parse_feature(text, out)  # a file that the runner cannot read is a bug here
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {out}")
        if options.get("--replay"):
            feature = tb_run.read_feature(out)
            total = tb_run.run_feature(feature, out, app, options["--replay"], labels=labels)
            print(f"replayed: {total} screenshots in {options['--replay']}")
    except (tb_run.FeatureError, RuntimeError, LookupError, ValueError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
