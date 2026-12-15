#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Run screenshot steps from Gherkin .feature files (#8).

    uv run tb_run.py check FILE.feature...
    uv run tb_run.py run --app APP --out DIR [--locale en-US] [--hide-others] FILE.feature...
    uv run tb_run.py inspect --app APP FILE.feature [--after N]

`inspect` runs the first N steps of a file (all of them with no --after) and then lists every name
in the current window, the element, and whether a step can click it or type in it. A name that looks
clickable (a click handler, a pointer) and is not found is marked. Use it to write a checklist with no
trial and error (#32).

`check` reads each file, reports the first mistake with its line number, and
prints the screenshots that a run would make. `run` starts Thunderbird for each
Scenario, does the steps, and saves a screenshot before and after each one into
DIR/FEATURE/LOCALE. The "before" shot outlines the element that the step uses.
Both shots show the same part of the window, so they compare side by side.

The profile in the first step is the folder .auth/NAME. The name "temporary"
is a new empty profile with a dummy account, with no sign-in. A step that opens a window
(Tools > Message Filters, then New...) makes that window the current one: the next steps work
in it, and go back to the window before when it closes (#29). The "after" picture of the step
that opens a window shows all of the new window, scaled to fit 620 pixels.

`--locale de` downloads the language pack of the app's version from ftp.mozilla.org
into .cache/, and starts Thunderbird in German. It needs an app that accepts an
unsigned pack, such as an ESR build.

A file uses a small part of Gherkin:

    Feature: Create a contact
      Scenario: Add Jane to the address book
        Given Thunderbird is started with profile nemo
        When I click "Address Book"
        And I type "Jane" into "First name"
        And I press "Enter"
        And I press "Ctrl+2"
        And I choose "Settings" from the "Tools" menu

A line that starts with # is a comment. Quote a value with double quotes. Inside
quotes, write \\" for a quote and \\\\ for a backslash.

A value can also use the markup of SUMO articles instead of quotes. These steps mean
the same as the ones above:

        When I click {button Address Book}
        And I type "Jane" into {pref First name}
        And I press {key Ctrl+2}
        And I choose {menu Settings} from the {menu Tools} menu
        And I click {menu ☰}

{key Ctrl}+{key 2} is the same as {key Ctrl+2}. The menu button ☰ is the "AppMenu"
button. Markup inside quotes is text, not markup.

Add #2 to a name for the second match on the page, #3 for the third (#31). This is for buttons
that have one label, such as the "+" buttons of the Filter Rules window: {button + #2}. A text
box that has no label of its own is found by the name of the drop-down list before it:
Type "nemo@thunderbird.net" in the "contains" field. A folder, a name that Thunderbird does not
have, is found by its own text: {menu test local folder for filtered emails}.

A button or link of a web page, such as {button + Add to Thunderbird} on addons.thunderbird.net,
is found by its text in the tab that shows now, after the Thunderbird strings. The "+" and the
case do not count. The first one that shows is pressed, with a real mouse click. The profile
must be signed in, because only those runs are online.
"""

import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from collections import namedtuple

import tb_screen
import tb_shot

KEYWORDS = ("Given", "When", "Then", "And", "But")

Step = namedtuple("Step", "line kind args text")
Scenario = namedtuple("Scenario", "line name steps")
Feature = namedtuple("Feature", "name scenarios")

QUOTED = r'"((?:[^"\\]|\\.)*)"'
# One pattern per verb. The text of a step starts after its keyword.
VERBS = [
    ("start", re.compile(rf"Thunderbird is started with profile (?:{QUOTED}|(\S+))$")),
    ("click", re.compile(rf"I click {QUOTED}$")),
    ("folder", re.compile(rf"I click the folder {QUOTED}$")),
    ("type", re.compile(rf"I type {QUOTED} into {QUOTED}$")),
    ("press", re.compile(rf"I press {QUOTED}$")),
    ("choose", re.compile(rf'I choose {QUOTED} from the {QUOTED} menu$')),
    ("window", re.compile(r"I take a picture of the (?:whole )?window$")),
]
VERB_HELP = [
    "Thunderbird is started with profile NAME",
    'I click "LABEL"',
    'I click the folder "NAME" (a folder or account name, ACCOUNT for the first account, ACCOUNT 2 for the second)',
    'I type "TEXT" into "FIELD"',
    'I press "KEY" (a key, or a shortcut such as Ctrl+2)',
    'I choose "ITEM" from the "MENU" menu',
    "I take a picture of the window (all of the current window, scaled to fit 620 pixels)",
    "or a value as SUMO markup: {button X}, {menu X}, {pref X}, {key Ctrl+2}",
]


class FeatureError(ValueError):
    """A mistake in a .feature file. The message names the file and line."""


def unquote(text):
    return re.sub(r"\\(.)", r"\1", text)


# Keys and shortcuts (#8). A shortcut is modifiers and a key, joined with +:
# Ctrl+2, Cmd+Shift+K, Alt+F4. The modifiers are written as they are, so a macOS
# file says Cmd and a Windows file says Ctrl. They are not changed for you.
MODIFIERS = {"ctrl": ("Ctrl", "\ue009"), "control": ("Ctrl", "\ue009"), "alt": ("Alt", "\ue00a"),
             "option": ("Alt", "\ue00a"), "shift": ("Shift", "\ue008"), "cmd": ("Cmd", "\ue03d"),
             "command": ("Cmd", "\ue03d"), "meta": ("Cmd", "\ue03d")}
MODIFIER_ORDER = ("Ctrl", "Alt", "Cmd", "Shift")  # reads Ctrl+Shift+K on Windows, Cmd+Shift+K on a Mac
NAMED_KEYS = {"enter": ("Enter", "\ue007"), "return": ("Enter", "\ue007"), "tab": ("Tab", "\ue004"),
              "escape": ("Escape", "\ue00c"), "esc": ("Escape", "\ue00c"), "backspace": ("Backspace", "\ue003"),
              "delete": ("Delete", "\ue017"), "del": ("Delete", "\ue017"), "space": ("Space", " "),
              "up": ("Up", "\ue013"), "down": ("Down", "\ue015"), "left": ("Left", "\ue012"),
              "right": ("Right", "\ue014"), "home": ("Home", "\ue011"), "end": ("End", "\ue010"),
              "pageup": ("PageUp", "\ue00e"), "pagedown": ("PageDown", "\ue00f")}
NAMED_KEYS.update({f"f{n}": (f"F{n}", chr(0xE031 + n - 1)) for n in range(1, 13)})


def parse_key(spec):
    """A key or shortcut. Returns (name, [modifier codes], key code), where the
    name is the same shortcut in one fixed spelling, such as "Ctrl+Shift+K".
    Raises ValueError for a mistake."""
    if spec == "+":
        mods, key = [], "+"
    elif spec.endswith("++"):  # the plus key itself, as in Ctrl++
        mods, key = [m for m in spec[:-2].split("+") if m], "+"
    else:
        *mods, key = spec.split("+")
    found = {}
    for m in mods:
        if m.lower() not in MODIFIERS:
            raise ValueError(f'"{m}" is not a modifier in "{spec}". Modifiers are Ctrl, Alt, Shift and Cmd')
        name, code = MODIFIERS[m.lower()]
        found[name] = code
    if key.lower() in NAMED_KEYS:
        label, code = NAMED_KEYS[key.lower()]
    elif len(key) == 1:
        label, code = key.upper(), key.lower() if mods else key
    else:
        raise ValueError(f'"{key}" is not a key in "{spec}". Use a name such as Enter, Tab, Escape, F5 or PageDown, or one character')
    ordered = [m for m in MODIFIER_ORDER if m in found]
    return "+".join(ordered + [label]), [found[m] for m in ordered], code


def key_actions(spec):
    """The WebDriver actions that press a key or shortcut: modifiers down, the
    key down and up, modifiers up."""
    _, modifiers, code = parse_key(spec)
    down = [{"type": "keyDown", "value": m} for m in modifiers]
    up = [{"type": "keyUp", "value": m} for m in reversed(modifiers)]
    return [{"type": "key", "id": "keyboard",
             "actions": down + [{"type": "keyDown", "value": code}, {"type": "keyUp", "value": code}] + up}]


# SUMO markup in a step (#8). A writer can use what the article uses: {button Save},
# {menu Settings}, {pref First name}, {key Ctrl+2}. It means the same as the quoted text.
# The menu button is written {menu ☰} (U+2630). Thunderbird labels that button "AppMenu".
# One pass, left to right. A quoted string is kept as it is. A chain of keys such as
# {key Ctrl}+{key 2} is one shortcut. A quote inside {button ...} is part of the label.
MARKUP = re.compile(r'("(?:[^"\\]|\\.)*")|(\{key [^{}]*\}(?:\+\{key [^{}]*\})*)|\{(?:button|menu|pref) ([^{}]*)\}|\{folder ([^{}]*)\}')
MARKUP_LABELS = {"☰": "AppMenu"}


def quote_value(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def markup_to_quotes(text):
    """The step with SUMO markup written as quoted text. Quoted text stays as it is.
    {key Ctrl}+{key 2} is the shortcut {key Ctrl+2}. {folder X} is `the folder "X"`."""
    def replace(m):
        if m.group(1):
            return m.group(1)
        if m.group(2):
            return quote_value("+".join(k.strip() for k in re.findall(r"\{key ([^{}]*)\}", m.group(2))))
        if m.group(4) is not None:
            return "the folder " + quote_value(m.group(4).strip())
        return quote_value(m.group(3).strip())
    return MARKUP.sub(replace, text)


def parse_step(text, where):
    text = markup_to_quotes(text)
    for kind, pattern in VERBS:
        m = pattern.match(text)
        if m:
            args = tuple(unquote(g) for g in m.groups() if g is not None)
            if kind in ("click", "choose"):
                args = tuple(MARKUP_LABELS.get(a, a) for a in args)
            if not all(args):
                raise FeatureError(f"{where}: an empty value in: {text}")
            if kind == "press":
                try:
                    parse_key(args[0])
                except ValueError as e:
                    raise FeatureError(f"{where}: {e}") from e
            return kind, args
    raise FeatureError(f"{where}: no step like that: {text}\n  Steps are: " + "; ".join(VERB_HELP))


def parse_feature(source, path="<text>"):
    """Read the text of a .feature file. Returns a Feature."""
    name, scenarios = None, []
    steps, scenario_name, scenario_line = None, None, 0
    for number, raw in enumerate(source.splitlines(), 1):
        where = f"{path}:{number}"
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        word, _, rest = line.partition(" ")
        if line.startswith("Feature:"):
            if name is not None:
                raise FeatureError(f"{where}: a file has one Feature")
            name = line[len("Feature:"):].strip() or "Feature"
        elif line.startswith("Scenario:"):
            if name is None:
                raise FeatureError(f"{where}: Scenario before Feature")
            if steps is not None:
                scenarios.append(Scenario(scenario_line, scenario_name, steps))
            steps, scenario_name, scenario_line = [], line[len("Scenario:"):].strip() or "Scenario", number
        elif word in KEYWORDS:
            if steps is None:
                raise FeatureError(f"{where}: a step outside a Scenario")
            kind, args = parse_step(rest.strip(), where)
            if kind == "start" and steps:
                raise FeatureError(f"{where}: Thunderbird can start only as the first step of a Scenario")
            if not steps and kind != "start":
                raise FeatureError(f"{where}: the first step of a Scenario must start Thunderbird")
            steps.append(Step(number, kind, args, rest.strip()))
        else:
            raise FeatureError(f"{where}: not a Feature, Scenario or step: {line}")
    if steps is not None:
        scenarios.append(Scenario(scenario_line, scenario_name, steps))
    if name is None:
        raise FeatureError(f"{path}: no Feature line")
    if not scenarios or not any(len(s.steps) > 1 for s in scenarios):
        raise FeatureError(f"{path}: no step to take a screenshot of")
    return Feature(name, scenarios)


def read_feature(path):
    with open(path, encoding="utf-8") as f:
        return parse_feature(f.read(), path)


# Finding a label in any locale (#8). The file holds the English label. Thunderbird
# builds its screens from Fluent strings, and the English ones sit in omni.ja. The
# script reads the string ID that has the English text, then finds the element
# with that ID (data-l10n-id) in the running locale, so no translation is needed.
FTL_MESSAGE = re.compile(r"^([A-Za-z][\w-]*) =[ \t]*(.*)$")
FTL_ATTRIBUTE = re.compile(r"^[ \t]+\.([\w-]+) =[ \t]*(.*)$")


def omni_of(app):
    """The omni.ja file of a Thunderbird application: a macOS .app bundle, or on
    Windows and Linux the program itself, which has omni.ja in its folder."""
    folders = [os.path.join(app, "Contents", "Resources"), app]
    if os.path.isfile(app):
        folders.append(os.path.dirname(os.path.realpath(app)))
    for folder in folders:
        path = os.path.join(folder, "omni.ja")
        if os.path.isfile(path):
            return path
    raise RuntimeError(f"no omni.ja for {app}")


def read_ftl_strings(text):
    """Plain strings of one .ftl file: {(string ID, attribute or None): text}.

    A value with a placeable ({ ... }) or on more than one line is skipped,
    because no button label looks like that.
    """
    found = {}
    current = None
    for line in text.splitlines():
        m = FTL_MESSAGE.match(line)
        if m:
            current = m.group(1)
            attribute, value = None, m.group(2)
        else:
            m = FTL_ATTRIBUTE.match(line)
            if not m or current is None:
                continue
            attribute, value = m.group(1), m.group(2)
        value = value.strip()
        if value and "{" not in value:
            found[(current, attribute)] = value
    return found


def read_ftl(text):
    """Plain labels of one .ftl file: {English text: [(string ID, attribute or None)]}."""
    found = {}
    for ident, value in read_ftl_strings(text).items():
        found.setdefault(value, []).append(ident)
    return found


# Older screens use DTD files, not Fluent. The App Menu button is one: its label is
# the entity appmenuButton.label in messenger.dtd. A DTD entity has no ID on the
# element, so it is found by its text only. It gets the string ID "dtd:FILE:NAME", the
# same in every locale, so that the English text leads to the locale's text.
DTD_ENTITY = re.compile(r"""<!ENTITY\s+([A-Za-z][\w.-]*)\s+(?:"([^"]*)"|'([^']*)')\s*>""")
DTD_REFERENCE = re.compile(r"&([A-Za-z][\w.-]*);")
XML_ENTITIES = ("amp", "lt", "gt", "quot", "apos")


def read_dtd_strings(text):
    """Plain strings of one .dtd file: {entity name: text}. A value that holds
    another entity, such as &brandShortName;, is skipped, like a Fluent placeable.
    Character references such as &#9776; are read."""
    found = {}
    for m in DTD_ENTITY.finditer(text):
        value = m.group(2) if m.group(2) is not None else m.group(3)
        if any(name not in XML_ENTITIES for name in DTD_REFERENCE.findall(value)):
            continue
        value = html.unescape(value).strip()
        if value:
            found[m.group(1)] = value
    return found


def dtd_strings(z, locale):
    """The DTD strings of a locale in an open omni.ja or language pack:
    {(string ID, None): text}."""
    prefix = f"chrome/{locale}/locale/{locale}/"
    found = {}
    for name in z.namelist():
        if name.startswith(prefix) and name.endswith(".dtd"):
            for entity, value in read_dtd_strings(z.read(name).decode("utf-8", "replace")).items():
                found[(f"dtd:{name[len(prefix):]}:{entity}", None)] = value
    return found


def read_strings(omni, locale="en-US"):
    """Every plain string of a locale in omni.ja or a language pack:
    {(string ID, attribute or None): text}."""
    strings = {}
    prefix = f"localization/{locale}/"
    with zipfile.ZipFile(omni) as z:
        for name in z.namelist():
            if name.startswith(prefix) and name.endswith(".ftl"):
                strings.update(read_ftl_strings(z.read(name).decode("utf-8", "replace")))
        strings.update(dtd_strings(z, locale))
    return strings


def read_labels(omni, prefix="localization/en-US/"):
    """Plain labels of every English .ftl and .dtd file in omni.ja."""
    labels = {}
    with zipfile.ZipFile(omni) as z:
        for name in z.namelist():
            if name.startswith(prefix) and name.endswith(".ftl"):
                for text, ids in read_ftl(z.read(name).decode("utf-8", "replace")).items():
                    labels.setdefault(text, []).extend(ids)
        for ident, text in dtd_strings(z, "en-US").items():
            labels.setdefault(text, []).append(ident)
    return labels


def label_ids(labels, text):
    """The string IDs that have the English `text`. Raises LookupError if none do."""
    plain = " ".join(text.split())
    # The label of a field ends with a colon ("Filter name:"), and an article leaves it out (#29).
    ids = labels.get(plain) or labels.get(plain + ":")
    if not ids:
        raise LookupError(f'no Thunderbird string has the English text "{text}"')
    return ids


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "step"


def shot_plan(feature, path, locale="en-US"):
    """The screenshots of a run: a list of (file name, step).

    Every step except the start gets a "before" and an "after" shot, and the
    numbers continue across scenarios. The folder is FEATURE/LOCALE, where
    FEATURE is the file name without .feature.
    """
    folder = os.path.join(slug(os.path.basename(path).removesuffix(".feature")), locale)
    plan, n = [], 0
    for scenario in feature.scenarios:
        for step in scenario.steps:
            if step.kind == "start":
                continue
            n += 1
            # A type step is named after the field, not the text.
            label = slug("window" if step.kind == "window" else
                         f"{step.kind} {step.args[1] if step.kind == 'type' else step.args[0]}")
            # "after" would sort before "before" in a folder, so the after shot is "then-after".
            for phase in ("before", "then-after"):
                plan.append((os.path.join(folder, f"{n:02d}-{phase}-{label}.png"), step))
    return plan


# --- Another language (#8) ----------------------------------------------------
# A language pack is an add-on. Thunderbird starts in its language when the pack
# is in the profile's extensions folder and the profile asks for the locale.

PACK_URL = "https://ftp.mozilla.org/pub/thunderbird/releases/{version}/linux-x86_64/xpi/{locale}.xpi"
CACHE = os.path.join(tb_shot.REPO, ".cache", "langpacks")


def pack_id(locale):
    return f"langpack-{locale}@thunderbird.mozilla.org"


def locale_prefs(locale):
    """Prefs that start Thunderbird in `locale` with an unsigned language pack, also in a signed-in profile."""
    return {
        "intl.locale.requested": locale,
        "intl.locale.matchOS": False,
        "extensions.autoDisableScopes": 0,
        "extensions.enabledScopes": 15,
        "xpinstall.signatures.required": False,
        "extensions.langpacks.signatures.required": False,
        # A signed-in profile remembers the version and build of the last run. If they are
        # the same, Thunderbird does not scan the extensions folder, and a new language pack
        # file is not registered (#12).
        "extensions.lastAppBuildId": "",
        "extensions.lastAppVersion": "",
    }


def check_pack(path, locale, version):
    """Make sure that the file is the language pack of `locale` for this version."""
    try:
        with zipfile.ZipFile(path) as z:
            gecko = json.loads(z.read("manifest.json"))["browser_specific_settings"]["gecko"]
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise RuntimeError(f"{path} is not a language pack: {e}") from e
    if gecko.get("id") != pack_id(locale):
        raise RuntimeError(f"{path} is the pack {gecko.get('id')}, not {pack_id(locale)}")
    def major(v, default):
        head = v.split(".")[0]
        return int(head) if head.isdigit() else default
    if not (major(gecko.get("strict_min_version", "0"), 0) <= major(version, 0) <= major(gecko.get("strict_max_version", "9999"), 9999)):
        raise RuntimeError(f"{path} is for Thunderbird {gecko.get('strict_min_version')} to {gecko.get('strict_max_version')}, not {version}")


DISPLAY_VERSION = re.compile(r'MOZ_APP_VERSION_DISPLAY:\s*"([^"]+)"')


def pack_version(app):
    """The version that names the language pack of an app on ftp.mozilla.org. A beta build
    says 162.0 in application.ini, but its packs are in the folder 162.0b4, the number
    that omni.ja has as MOZ_APP_VERSION_DISPLAY. Falls back to the version of the app."""
    try:
        with zipfile.ZipFile(omni_of(app)) as z:
            found = DISPLAY_VERSION.search(z.read("modules/AppConstants.sys.mjs").decode("utf-8", "replace"))
        if found:
            return re.sub(r"esr$", "", found.group(1))  # an ESR folder name is the version and "esr", tried below
    except (OSError, KeyError, RuntimeError, zipfile.BadZipFile):
        pass
    return tb_shot.version_of(app)


def language_pack(version, locale, cache=CACHE, fetch=urllib.request.urlopen, say=print):
    """The path of the language pack of `locale` for Thunderbird `version`.

    The pack is downloaded once and kept in .cache/. An ESR release is in a
    folder with "esr" after the version, so both names are tried.
    """
    locale = tb_shot.safe_name(locale)
    path = os.path.join(cache, f"thunderbird-{version}-{locale}.xpi")
    if not os.path.isfile(path):
        os.makedirs(cache, exist_ok=True)
        for folder in (version, version + "esr"):
            url = PACK_URL.format(version=folder, locale=locale)
            try:
                with fetch(url, timeout=60) as response:
                    data = response.read()
            except OSError:
                continue
            say(f"downloaded {url}")
            with tempfile.NamedTemporaryFile(dir=cache, delete=False, suffix=".part") as f:
                f.write(data)
            os.replace(f.name, path)
            break
        else:
            raise RuntimeError(f"no language pack {locale} for Thunderbird {version} on ftp.mozilla.org")
    check_pack(path, locale, version)
    return path


# --- Running the steps in Thunderbird ------------------------------------------

TEMPORARY = "temporary"
WINDOW_READY_JS = tb_shot.WINDOW_READY_JS
WINDOW = (1280, 800)  # wide enough for the address book editor; the shots are at most 620 px

# Shared by the scripts below. Each document of the main window is searched:
# the window itself, the tabs, and the frames inside them. `ox` and `oy` are the
# place of the document in the window, because a tab's browser is a boundary
# that window.frameElement does not cross.
DOCS_JS = """
// Every match of a selector in a document and in the shadow trees of its elements (the categories of
// the Add-ons Manager are in one, #32). A custom element keeps its parts there.
function deepAll(root, selector, depth = 0) {
  const found = [...root.querySelectorAll(selector)];
  if (depth > 4) return found;
  for (const host of root.querySelectorAll('*')) {
    if (host.shadowRoot) found.push(...deepAll(host.shadowRoot, selector, depth + 1));
  }
  return found;
}
function documents() {
  const found = [];
  const walk = (doc, ox, oy, depth) => {
    found.push({ doc, ox, oy });
    if (depth > 4) return;
    for (const f of doc.querySelectorAll('browser, iframe')) {
      // A browser or frame that is not shown (the panes of the other tabs) has no visible content.
      // Tab panels are stacked in a grid, so the panes of the other tabs are laid out and shown
      // under the selected one. Only the selected panel has the class deck-selected.
      if (!isShown(f) || inUnselectedTab(f)) continue;
      let inner = null;
      try { inner = f.contentDocument; } catch (e) {}
      if (!inner || !inner.documentElement) continue;
      const r = f.getBoundingClientRect();
      walk(inner, ox + r.x, oy + r.y, depth + 1);
    }
  };
  walk(document, 0, 0, 0);
  return found;
}
function inUnselectedTab(el) {
  for (let e = el; e; e = e.parentElement) {
    if (e.parentElement && e.parentElement.localName == 'tabpanels') return !e.classList.contains('deck-selected');
  }
  return false;
}
function isShown(el) {
  const w = el.ownerDocument.defaultView;
  if (!w || !el.getClientRects().length) return false;
  const cs = w.getComputedStyle(el);
  return cs.visibility == 'visible' && cs.display != 'none' && !inUnselectedTab(el);  // not hidden, not collapse
}
// The pane that holds an element: its nearest parent that is bigger than the element
// and at least 200 pixels each way, such as the contact form around a Save button.
function paneOf(el, ox, oy) {
  const own = el.getBoundingClientRect();
  for (let p = el.parentElement; p; p = p.parentElement) {
    const r = p.getBoundingClientRect();
    if (r.width >= 200 && r.height >= 200 && r.width > own.width && r.height > own.height) {
      return { x: ox + r.x, y: oy + r.y, width: r.width, height: r.height };
    }
  }
  return null;
}
"""

# The element for a list of [string ID, attribute]. It is kept in
# window.__tbRun.el, and its place in the window is returned.
LOCATE_JS = DOCS_JS + """
const [ids, role, menuIds, texts, nth] = arguments;
const wanted = new Set(ids.map((i) => i[0]));
const menus = new Set((menuIds || []).map((i) => i[0]));
const said = new Set(texts);
const CLICKABLE = 'button, toolbarbutton, a, .text-link, menuitem, menulist, [role=button], [role=tab], [role=treeitem], tab, radio, input[type=button], input[type=submit]';
// The text a person reads on an element. A title may end with a shortcut: "Address Book (Ctrl+2)".
function words(el) {
  const out = [];
  for (const a of ['label', 'title', 'aria-label', 'placeholder', 'value', 'alt']) {
    const v = el.getAttribute && el.getAttribute(a);
    if (v) out.push(v.trim().replace(/ \\([^)]*\\)$/, ''));
  }
  const t = (el.textContent || '').trim().replace(/\\s+/g, ' ');
  if (t && t.length < 80) out.push(t);
  return out;
}
const FIELDS = ['input', 'textarea', 'search-textbox', 'moz-input-search'];
function fieldOf(el, doc) {
  if (el.localName == 'label') {
    // A label may point at an id that no element has (Add-ons Manager, 162: a moz-input-search
    // with no id). Then the field is the first one next to the label.
    // A XUL label (the Filter Rules window) has a control that is the id, a string (#29).
    const c = el.control;
    el = (c && typeof c == 'object' ? c : null) || doc.getElementById(typeof c == 'string' ? c : el.htmlFor)
      || (el.parentElement && el.parentElement.querySelector(FIELDS.join(','))) || el;
  }
  return FIELDS.includes(el.localName) || el.matches('[contenteditable]') ? el : null;
}
function menuOk(el) {
  let m = el.parentElement;
  while (m && m.localName != 'menu') m = m.parentElement;
  return m && menus.has(m.getAttribute('data-l10n-id'));
}
function pointerTarget(el) {
  for (let e = el, depth = 0; e && depth < 3; e = e.parentElement, depth++) {
    const win = e.ownerDocument.defaultView;
    if (e.hasAttribute('onclick') || ['link', 'button'].includes(e.getAttribute('role'))
        || (win && win.getComputedStyle(e).cursor == 'pointer')) return e;
  }
  return null;
}
function target(el, doc) {
  if (role == 'click') {
    const t = el.closest(CLICKABLE);
    // A split button (type menu, such as New... in Message Filters): a click on the whole button
    // opens its list. The button inside it is the part that a person clicks (#29).
    const inner = t && t.localName == 'toolbarbutton' && /^menu/.test(t.getAttribute('type') || '')
      && t.querySelector(':scope > toolbarbutton');
    // The shown item of a closed drop-down list (Subject in Filter Rules) is a menuitem in a closed
    // popup. A click on it does nothing. The list is the target (#29).
    // The items of a closed list are in the page, and shown, but a click on one that is not the
    // shown item must not count: only the items of the open list do (#31).
    if (t && t.localName == 'menuitem' && t.parentElement && t.parentElement.state != 'open') {
      const list = t.closest('menulist');
      return list && list.selectedItem == t ? list : null;
    }
    // A submenu in an open popup (Local Folders in the folder list) is a menu, not a menuitem.
    const open = el.localName == 'menu' && el.parentElement && el.parentElement.state == 'open' ? el : null;
    // Anything else that a person can click: a link or a label with a click handler, or one that the
    // pointer shows as clickable (See execution order in Filter Rules). Found in advance, not by trial (#32).
    return inner || open || t || pointerTarget(el);
  }
  if (role == 'field') return fieldOf(el, doc);
  return menuOk(el) ? el : null;
}
function matches(el) {
  return wanted.has(el.getAttribute('data-l10n-id')) || words(el).some((w) => said.has(w));
}
// Every match, in the order of the page: the window first, then its tabs. The first
// one is used, so the same file picks the same element each time.
const found = [];
for (const { doc, ox, oy } of documents()) {
  const kinds = role == 'click' ? CLICKABLE + ', menu, [onclick], [role=link]' : role == 'field' ? 'label, input, textarea, search-textbox, moz-input-search' : 'menuitem, menu';
  for (const el of deepAll(doc, `[data-l10n-id], ${kinds}`)) {
    if (!matches(el)) continue;
    const t = target(el, doc);
    if (!t || found.some((f) => f.el == t)) continue;
    if (role != 'menuitem' && !isShown(t)) continue;
    found.push({ el: t, ox, oy });
  }
}
// The buttons of a dialog window (OK, Cancel) are in the dialog's own shadow tree: ask the dialog (#31).
if (role == 'click') {
  for (const { doc, ox, oy } of documents()) {
    for (const dlg of doc.querySelectorAll('dialog')) {
      if (typeof dlg.getButton != 'function') continue;
      for (const kind of ['accept', 'cancel', 'extra1', 'extra2', 'help', 'disclosure']) {
        const b = dlg.getButton(kind);
        if (b && matches(b) && isShown(b) && !found.some((f) => f.el == b)) found.push({ el: b, ox, oy });
      }
    }
  }
}
// A field with no label of its own, such as the text box after "contains" in Filter Rules: it is
// the first text box after the drop-down list that has the name (#31).
if (!found.length && role == 'field') {
  for (const { doc, ox, oy } of documents()) {
    for (const list of doc.querySelectorAll('menulist')) {
      if (!said.has(list.getAttribute('label'))) continue;
      const row = list.closest('richlistitem') || list.parentElement;
      const box = [...row.querySelectorAll('input, textarea')].find((i) => isShown(i));
      if (box) found.push({ el: box, ox, oy });
    }
  }
}
// A name that is in an open drop-down list is that item, not the closed list of another row that
// has the same name (the From of row 3, after From of row 1). Only with no "#N" (#31).
if (nth == 1) {
  const inOpen = (f) => { const p = f.el.closest('menupopup, panel'); return !!p && p.state == 'open'; };
  found.sort((a, b) => inOpen(b) - inOpen(a));  // a stable sort: the page order stays inside each group
}
// "Name #2" is the second match: the second "+" button on the page, for example.
if (found.length < nth) return null;
if (nth > 1) found.unshift(...found.splice(nth - 1, 1));
const { el, ox, oy } = found[0];
window.__tbRun = { el, shown: el };
const named = (f) => f.el.getAttribute('data-l10n-id') || f.el.id || f.el.localName;
const note = { matches: found.length, id: named(found[0]), others: found.slice(1, 4).map(named),
               native: role == 'click' && el.localName == 'menulist' };  // a list opens only for a real click
if (role == 'menuitem') return Object.assign({ menu: true }, note);
el.scrollIntoView({ block: 'nearest' });
const r = el.getBoundingClientRect();
// An element in an open popup menu has no place in the window. Its place on the
// screen, less the place of the window, is where the popup is in the window.
const popup = el.closest('panel, menupopup');
if (popup && popup.state == 'open' && typeof el.screenX == 'number') {
  return Object.assign({ x: el.screenX - window.mozInnerScreenX, y: el.screenY - window.mozInnerScreenY,
                         width: r.width, height: r.height, pane: null, popup: true }, note);
}
return Object.assign({ x: ox + r.x, y: oy + r.y, width: r.width, height: r.height, pane: paneOf(el, ox, oy) }, note);
"""

# A button or a link in a web page, such as the "Add to Thunderbird" button of
# addons.thunderbird.net, in the tab that shows now. A web page runs in its own process, so
# the window cannot read it. A frame script runs in the page, and tells the window where the
# element is. The text matches without its "+" (the page draws a plus with CSS), without case,
# and with spaces in one piece. The answer is a place in the window, or null.
# Buttons of addons.thunderbird.net, the page of every add-on. The page speaks the language of
# Thunderbird ("Zu Thunderbird hinzufügen"), and no Thunderbird string has its text, so the
# English text in a file leads to the CSS selector of the button.
WEB_BUTTONS = {"add to thunderbird": "a.button.add"}

WEB_FRAME_SCRIPT = """
const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim().replace(/^\\+\\s*/, '').toLowerCase();
const want = norm(%(text)s);
const named = (e) => [e.textContent, e.getAttribute('aria-label'), e.getAttribute('title'), e.value]
  .filter(Boolean).map(norm);
const known = %(known)s;  // a button that has the same CSS selector in every language
const hits = [...content.document.querySelectorAll('a, button, [role=button], input[type=button], input[type=submit]')]
  .filter((e) => named(e).includes(want) || (known && e.matches(known)))
  .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
if (!hits.length) {
  sendAsyncMessage(%(name)s, null);
} else {
  hits[0].scrollIntoView({ block: 'center' });
  const r = hits[0].getBoundingClientRect();
  // The row or card that holds the element: the nearest parent that is at least 400 pixels wide.
  let row = null;
  for (let n = hits[0].parentElement; n && n.localName != 'body'; n = n.parentElement) {
    const q = n.getBoundingClientRect();
    if (q.width >= 400 && q.height >= r.height) { row = { x: q.x, y: q.y, width: q.width, height: q.height }; break; }
  }
  sendAsyncMessage(%(name)s, { x: r.x, y: r.y, width: r.width, height: r.height, matches: hits.length, row, dpr: content.devicePixelRatio });
}
"""

WEB_JS = """
const [text, frameScript, name, resolve] = [arguments[0], arguments[1], arguments[2], arguments[arguments.length - 1]];
const tabs = document.getElementById('tabmail');
const info = tabs && tabs.currentTabInfo;
const browser = info && info.browser;
if (!browser || !browser.currentURI || !/^https?:/.test(browser.currentURI.spec)) return resolve(null);
const mm = browser.messageManager;
const done = (v) => { mm.removeMessageListener(name, on); resolve(v); };
function on(m) {
  if (!m.data) return done(null);
  const b = browser.getBoundingClientRect();
  // The page measures in its own pixels, and the zoom scales them. The zoom that shows is not exactly
  // the zoom that was asked for (80% shows as 78.9%), but the page knows its pixel ratio.
  const z = (m.data.dpr / window.devicePixelRatio) || 1;
  const row = m.data.row && { x: b.x + m.data.row.x * z, y: b.y + m.data.row.y * z, width: m.data.row.width * z,
                              height: m.data.row.height * z };
  done({ x: b.x + m.data.x * z, y: b.y + m.data.y * z, width: m.data.width * z, height: m.data.height * z,
         matches: m.data.matches,
         pane: row || { x: b.x, y: b.y, width: b.width, height: b.height }, web: true, id: browser.currentURI.spec });
}
mm.addMessageListener(name, on);
mm.loadFrameScript('data:application/javascript,' + encodeURIComponent(frameScript), false);
setTimeout(() => done(null), 4000);
"""

# The zoom of the web page in the tab that shows now.
WEB_ZOOM_JS = """
const browser = document.getElementById('tabmail').currentTabInfo.browser;
if (arguments[0]) browser.fullZoom = arguments[0];
return browser.fullZoom;
"""

# The standard folders, by their English names. Thunderbird shows them in the language of
# the window ("Posteingang"), but each row has the same type in every language.
FOLDER_TYPES = {"inbox": "inbox", "drafts": "drafts", "sent": "sent", "archives": "archive", "archive": "archive",
                "spam": "junk", "junk": "junk", "trash": "trash", "outbox": "outbox", "templates": "templates"}

# A folder or an account in the folder pane, for `I click the folder "NAME"`. The first
# name is the text of a row, or ACCOUNT (the first account) or ACCOUNT 2 (the second). The
# accounts are the rows that have a server type. `rest` is the names of folders inside
# that account, in order: "ACCOUNT 2 > Archives > 2026".
FOLDER_JS = DOCS_JS + """
const [name, number, rest, types] = arguments;
const rows = [];
for (const { doc, ox, oy } of documents()) {
  const tree = doc.getElementById('folderTree');
  if (!tree) continue;
  // The tab panels lie on top of each other, and all have a layout. Only the current tab shows.
  let top = null;
  for (let f = doc.defaultView.frameElement; f; f = f.ownerDocument.defaultView.frameElement) {
    if (!isShown(f)) top = { hidden: true };
    else if (!top) top = { hidden: false };
    top.frame = f;
  }
  const tabs = window.document.getElementById('tabmail');
  const panel = top && top.frame.closest('tabpanels > *');
  if ((top && top.hidden) || (panel && tabs && tabs.currentTabInfo && tabs.currentTabInfo.panel != panel)) continue;
  for (const li of tree.querySelectorAll('li[is=folder-tree-row]')) {
    if (!isShown(li)) continue;
    rows.push({ li, ox, oy, text: (li.querySelector('.name') || li).textContent.trim(), key: li.getAttribute('data-server-key'),
                type: li.getAttribute('data-folder-type') });
  }
}
// A standard folder is also found by its type, because its name is in the language of the window.
const is = (r, text, type) => r.text == text || (!!type && r.type == type);
const accounts = rows.filter((r) => r.li.hasAttribute('data-server-type'));
if (number && !accounts.length) return null;
if (number && !accounts[number - 1]) return { missing: accounts.length };
let pick = number ? accounts[number - 1] : rows.find((r) => is(r, name, types[0]));
if (!pick) return null;
const first = pick;
for (const [i, part] of rest.entries()) {
  pick = rows.slice(rows.indexOf(pick) + 1).find((r) => r.key == first.key && is(r, part, types[i + 1]));
  if (!pick) return { absent: part, account: first.text };
}
// The row itself, not the list item, which also holds the subfolders.
const el = pick.li.querySelector(':scope > .container') || pick.li;
const { ox, oy } = pick;
window.__tbRun = { el, shown: el };
el.scrollIntoView({ block: 'nearest' });
const r = el.getBoundingClientRect();
const same = number ? accounts : rows.filter((r) => is(r, name, types[0]));
return { x: ox + r.x, y: oy + r.y, width: r.width, height: r.height, pane: paneOf(el, ox, oy),
         matches: rest.length ? 1 : same.length, id: pick.text, others: same.filter((r) => r != pick).slice(0, 3).map((r) => r.text) };
"""

# Where the window is on the screen, and whether a popup menu is open. A popup is a
# window of its own, so a snapshot of the main window does not show it (#13).
POPUP_JS = """
const open = [...document.querySelectorAll('panel, menupopup')].filter((p) => p.state == 'open');
if (!open.length) return null;
return { x: window.mozInnerScreenX, y: window.mozInnerScreenY, scale: window.devicePixelRatio };
"""

# The newest open panel or menu, where it is in the window. A panel is in a window of its own,
# so its place is its place on the screen, less the place of the window.
NEW_POPUP_JS = """
const open = [...document.querySelectorAll('panel, menupopup')].filter((p) => p.state == 'open');
const p = open[open.length - 1];
if (!p) return null;
const r = p.getBoundingClientRect();
return { x: p.screenX - window.mozInnerScreenX, y: p.screenY - window.mozInnerScreenY, width: r.width, height: r.height };
"""

# The parts of the screen that are Thunderbird: the window, and every open popup (a popup is a window
# of its own, and a submenu can be outside the window). Places are in the window's pixels.
KEEP_JS = """
const out = { window: { x: 0, y: 0, width: window.innerWidth, height: window.innerHeight }, popups: [] };
for (const p of document.querySelectorAll('panel, menupopup')) {
  if (p.state != 'open') continue;
  const r = p.getBoundingClientRect();
  out.popups.push({ x: p.screenX - window.mozInnerScreenX, y: p.screenY - window.mozInnerScreenY,
                    width: r.width, height: r.height });
}
return out;
"""

# Every name in the current window that a step could use, for `tb_run.py inspect` (#32): shown elements
# with a short text of their own. Items of a closed popup are left out. "pointer" is true for an element
# that the pointer shows as clickable, or that has a click handler.
INSPECT_JS = DOCS_JS + """
const out = [], seen = new Map();
for (const { doc } of documents()) {
  for (const el of deepAll(doc, '*')) {
    if (!isShown(el)) continue;
    const popup = el.closest('menupopup, panel');
    if (popup && popup.state != 'open') continue;
    let text = '';
    for (const a of ['label', 'value', 'aria-label', 'title', 'placeholder', 'alt']) {
      const v = el.getAttribute && el.getAttribute(a);
      if (v && v.trim()) { text = v.trim(); break; }
    }
    if (!text && el.childElementCount == 0) text = (el.textContent || '').trim().replace(/\\s+/g, ' ');
    text = text.replace(/ \\([^)]*\\)$/, '');  // a shortcut at the end: "Show Cc Field (Cmd+Shift+C)"
    if (!text || text.length > 80) continue;
    // The same text twice (two rows of a filter): the second is "From #2", as a step writes it.
    const nth = (seen.get(text) || 0) + 1;
    seen.set(text, nth);
    const win = el.ownerDocument.defaultView;
    out.push({ text: nth > 1 ? text + ' #' + nth : text, nth, tag: el.localName, id: el.id || '', cls: String(el.className || '').slice(0, 30),
               pointer: el.hasAttribute('onclick') || !!(win && win.getComputedStyle(el).cursor == 'pointer') });
  }
}
return out;
"""

# Where the window is on the screen.
WINDOW_ORIGIN_JS = "return { x: window.mozInnerScreenX, y: window.mozInnerScreenY, scale: window.devicePixelRatio };"

# The element that has the keyboard focus, for a key press.
FOCUS_JS = DOCS_JS + """
let el = document.activeElement, ox = 0, oy = 0;
while (el && el.contentDocument && el.contentDocument.activeElement) {
  const r = el.getBoundingClientRect();
  ox += r.x; oy += r.y;
  el = el.contentDocument.activeElement;
}
if (!el || el == document.body || el == document.documentElement) return null;
window.__tbRun = Object.assign(window.__tbRun || {}, { shown: el });
const r = el.getBoundingClientRect();
return { x: ox + r.x, y: oy + r.y, width: r.width, height: r.height, id: el.localName, pane: paneOf(el, ox, oy) };
"""

# True when the element of the step has gone from the window, such as a Save button
# after the form closes.
GONE_JS = DOCS_JS + """
const el = window.__tbRun && window.__tbRun.shown;
return !!el && (!el.isConnected || !isShown(el));
"""

# A click that the element's own handlers see. It runs after the script
# returns, because a click that opens a modal window would hold the script.
CLICK_EL_JS = """
const el = window.__tbRun.el;
const win = el.ownerDocument.defaultView;
win.setTimeout(() => {
  // A submenu (Local Folders in the folder list) opens with its own function: a click on it
  // does nothing, and a real click lands on the window under the popup (#29).
  if (el.localName == 'menu' && el.openMenu) { el.openMenu(true); return; }
  for (const type of ['mousedown', 'mouseup', 'click']) {
    el.dispatchEvent(new win.MouseEvent(type, { bubbles: true, cancelable: true, view: win, button: 0, detail: 1 }));
  }
}, 0);
"""

TYPE_JS = """
const el = window.__tbRun.el, text = arguments[0];
el.focus();
el.select && el.select();
if ('value' in el) el.value = text; else el.textContent = text;
el.dispatchEvent(new el.ownerDocument.defaultView.Event('input', { bubbles: true }));
el.dispatchEvent(new el.ownerDocument.defaultView.Event('change', { bubbles: true }));
"""

CHOOSE_JS = """
const el = window.__tbRun.el;
if (el.doCommand) el.doCommand(); else el.click();
"""

# A picture of `crop` of the main window, with a square outline over `box`.
SHOT_JS = """
const [crop, frame, color, width, resolve] = arguments;
let mark = null;
if (frame) {
  mark = document.createElementNS('http://www.w3.org/1999/xhtml', 'div');
  mark.style.cssText = `position: fixed; z-index: 2147483647; pointer-events: none;
    box-sizing: border-box; border: ${width}px solid ${color}; border-radius: 0;
    left: ${frame.x}px; top: ${frame.y}px; width: ${frame.width}px; height: ${frame.height}px;`;
  document.documentElement.appendChild(mark);
}
const done = (v) => { if (mark) mark.remove(); resolve(v); };
window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
  const rect = new DOMRect(crop.x, crop.y, crop.width, crop.height);
  window.browsingContext.currentWindowGlobal.drawSnapshot(rect, 1, 'white').then((bitmap) => {
    const c = document.createElementNS('http://www.w3.org/1999/xhtml', 'canvas');
    c.width = bitmap.width;
    c.height = bitmap.height;
    c.getContext('2d').drawImage(bitmap, 0, 0);
    done(c.toDataURL('image/png'));
  }, (e) => done('error ' + e));
}));
"""


OUTLINE_GAP = 2  # pixels between the element and its outline


def frame_around(box, crop, line=tb_shot.OUTLINE_PX, gap=OUTLINE_GAP):
    """The outer box of the red outline of `box`, in the window: `line` pixels wide, with
    `gap` pixels of space inside. Next to the edge of the picture the gap gets smaller, so
    that the outline is not cut off there (the Address Book icon is at the edge of the
    window). It is cut off only if the element touches the edge."""
    room = min(box["x"] - crop["x"], box["y"] - crop["y"],
               crop["x"] + crop["width"] - box["x"] - box["width"],
               crop["y"] + crop["height"] - box["y"] - box["height"]) - line
    g = max(0, min(gap, room))
    return {"x": box["x"] - g - line, "y": box["y"] - g - line,
            "width": box["width"] + 2 * (g + line), "height": box["height"] + 2 * (g + line)}


def crop_start(box_start, box_size, pane_start, pane_size, window, size, margin=0):
    """Where a crop of `size` pixels starts on one axis. Without a pane, the crop is
    centered on the box. With a pane that fits in the crop, it is centered on the pane.
    With a bigger pane, it starts at the pane's edge if the box is in the first
    `size` pixels, so that the pane is not cut on that side. If the box is far in a
    bigger pane at the window's edge, the crop starts as far left as the box and its
    outline (`margin` pixels) allow."""
    start = box_start + box_size / 2 - size / 2
    if pane_start is not None:
        if pane_size <= size:
            start = pane_start + pane_size / 2 - size / 2
        elif box_start >= pane_start and box_start + box_size <= pane_start + size:
            start = pane_start
        elif start > window - size:
            # The window edge would cut the crop. Start at the left of the pane or, if the
            # box and its outline need it, further right, so that the pane is cut as little as possible.
            start = max(pane_start, box_start + box_size + margin - size)
    if box_size > size - 2 * margin and box_start < size / 2:
        # A box as wide as the picture, such as the Choose Folder list in Filter Rules: it cannot be
        # centered. Start at the left of the pane or the window, so that the label before it shows (#30).
        start = pane_start if pane_start is not None else 0
    return round(min(max(start, 0), window - size))


def web_zoom_for(row_width, zoom=1, limit=tb_shot.MAX_PX):
    """The zoom of a web page that makes a row `row_width` pixels wide fit in a picture with
    room for the outline at both sides. Steps of 5%, and not below 50%. 1 if it fits."""
    room = limit - 2 * (tb_shot.OUTLINE_PX + OUTLINE_GAP)
    if row_width <= room:
        return 1
    return max(0.5, int(zoom * room / row_width * 20) / 20)


def crop_around(box, window, limit=tb_shot.MAX_PX, pane=None):
    """The part of the window to photograph: at most `limit` pixels each way,
    around `box` (x, y, width, height) and kept inside the window. `pane` is the
    box of the pane that holds `box` (see crop_start). With no box, the top left
    corner of the window, where Thunderbird's navigation is."""
    width, height = min(limit, window[0]), min(limit, window[1])
    if box is None:
        return {"x": 0, "y": 0, "width": width, "height": height}
    p = {"x": None, "y": None, "width": 0, "height": 0}
    if pane:
        # Only the part of the pane that is in the window counts.
        left, top = max(pane["x"], 0), max(pane["y"], 0)
        p = {"x": left, "y": top, "width": min(pane["x"] + pane["width"], window[0]) - left,
             "height": min(pane["y"] + pane["height"], window[1]) - top}
    margin = tb_shot.OUTLINE_PX + OUTLINE_GAP
    return {"x": crop_start(box["x"], box["width"], p["x"], p["width"], window[0], width, margin),
            "y": crop_start(box["y"], box["height"], p["y"], p["height"], window[1], height, margin),
            "width": width, "height": height}


# Shortcuts that act on the field that has the focus. Other shortcuts, such as Ctrl+1,
# move to another tab or window.
EDITING_KEYS = ("A", "C", "V", "X", "Y", "Z")


def moves_around(spec):
    """True for a shortcut that changes what the window shows, not a field (#12)."""
    name, modifiers, _ = parse_key(spec)
    return bool(modifiers) and name.split("+")[-1].upper() not in EDITING_KEYS


def crop_pane_top(pane, window, limit=tb_shot.MAX_PX):
    """The top left of a pane, for the picture after a step that removed its element."""
    return crop_around({"x": max(pane["x"], 0), "y": max(pane["y"], 0), "width": 1, "height": 1},
                       window, limit, pane)


def profile_folder(name):
    """The profile to copy for a step, or None for a new empty profile."""
    if name == TEMPORARY:
        return None
    return os.path.join(tb_shot.REPO, ".auth", tb_shot.safe_name(name))


class MenuClosed(RuntimeError):
    """A popup menu that a step opened was closed before the next step. On macOS a change of
    the front program closes a menu, and the run cannot stop that."""


class Runner:
    """Does the steps of one Scenario in a running Thunderbird."""

    def __init__(self, tb, labels, strings, out, say=print, settle=0.8):
        self.tb, self.labels, self.strings, self.out, self.say, self.settle = tb, labels, strings, out, say, settle
        self.needs_hand = []  # pictures with a popup menu that the window snapshot cannot show
        self.menu_was_open = False  # a popup menu was open when the last step ended
        self.sub_crop = None  # the crop that shows a submenu, for the next step's "before" picture (#30)
        self.windows = None  # the window handles in the order they opened; the last one is the current window (#29)

    def locate(self, text, role="click", menu=None):
        nth = 1
        m = re.fullmatch(r"(.*\S)\s+#(\d+)", text)
        if m and int(m.group(2)) > 0:
            text, nth = m.group(1), int(m.group(2))  # "Move Message to #2": the second one on the page (#31)
        missing = None
        try:
            ids = label_ids(self.labels, text)
        except LookupError as e:
            if role != "click":
                raise
            ids, missing = [], e  # not a Thunderbird string: it may be a button of a web page
        menu_ids = label_ids(self.labels, menu) if menu else None
        texts = sorted({self.strings[i] for i in ids if i in self.strings})
        if not ids:
            # Not a Thunderbird string, such as the name of a folder that a person made: match the
            # text on the element itself (#29). A web page button is looked for after that.
            texts = [" ".join(text.split())]
        found = None
        deadline = time.time() + 10
        while time.time() < deadline:
            found = self.tb.m.js(LOCATE_JS, ids, role, menu_ids, texts, nth)
            if found:
                if found.get("matches", 1) > 1:
                    self.say(f"  note: {found['matches']} elements match \"{text}\"; using {found['id']} "
                             f"(the first on the page; others: {', '.join(found['others'])})")
                return found
            if role == "click":
                web = self.locate_web(text)
                if web:
                    return web
            if self.menu_was_open and not self.tb.m.js(POPUP_JS):
                # The menu of the last step closed while this step looked for its element. Stop at
                # once, so that the scenario runs again, and not after 10 seconds of a useless search.
                raise MenuClosed("the menu that the last step opened has closed. A change of the front program "
                                 "(a click in another program, a notification) closes a menu")
            time.sleep(0.25)
        if missing:
            raise LookupError(f"{missing}, and no button or link of the web page in the tab has that text")
        raise LookupError(f'"{text}" is in no string that shows in the window now (tried {len(ids)} string IDs). '
                          "If the item is in a menu, the menu may have closed: a change of the front program "
                          "closes a menu, so do not use the computer while a run goes")

    def locate_web(self, text):
        """A button or link of the web page in the tab that shows now: its place in the window, or None."""
        self.web_calls = getattr(self, "web_calls", 0) + 1
        name = f"tbrun:web{self.web_calls}"
        known = WEB_BUTTONS.get(re.sub(r"^\+\s*", "", " ".join(text.split())).lower())
        script = WEB_FRAME_SCRIPT % {"text": json.dumps(text), "name": json.dumps(name), "known": json.dumps(known)}
        found = self.tb.m.js_async(WEB_JS, text, script, name)
        if found and not getattr(self, "web_zoomed", False):
            zoom = web_zoom_for(found["pane"]["width"], found.get("zoom", 1))
            if zoom < 1:
                # The row of the button is wider than a picture can be, so the name of the add-on
                # and the button would not be in one picture. Show the page smaller, once.
                self.web_zoomed = True
                self.say(f"  note: the row of the button is {round(found['pane']['width'])} pixels wide: "
                         f"the page is shown at {round(zoom * 100)}% so that the picture holds all of it")
                self.tb.m.js(WEB_ZOOM_JS, zoom)
                time.sleep(1.5)  # the page lays itself out again, and the button moves
                return self.locate_web(text)
        if found and found.get("matches", 1) > 1:
            self.say(f"  note: {found['matches']} buttons or links of the page match \"{text}\"; using the first")
        return found

    def locate_folder(self, name):
        """The row of a folder or account in the folder pane (see FOLDER_JS). `name` is
        "ACCOUNT", "ACCOUNT 2" or the text of a row, and may go on with "> FOLDER" names."""
        first, *rest = [part.strip() for part in name.split(">")]
        m = re.fullmatch(r"ACCOUNT(?:\s+(\d+))?", first)
        number = int(m.group(1) or 1) if m else 0
        types = [FOLDER_TYPES.get(part.lower()) for part in [first] + rest]
        deadline = time.time() + 10
        while time.time() < deadline:
            found = self.tb.m.js(FOLDER_JS, first, number, rest, types)
            if found and "x" in found:
                if number and not rest and found["matches"] > 1 and not m.group(1):
                    self.say(f"  note: {found['matches']} accounts in the folder pane; using {found['id']} "
                             f"(the first; others: {', '.join(found['others'])}). Write ACCOUNT 2 for the second.")
                elif not number and not rest and found["matches"] > 1:
                    self.say(f"  note: {found['matches']} rows are called \"{first}\"; using the first. "
                             f"Write ACCOUNT 2 > {first} for one in another account.")
                return found
            if found and "missing" in found:
                raise LookupError(f"there is no account {number} in the folder pane (only {found['missing']})")
            if found:
                raise LookupError(f'no folder "{found["absent"]}" in {found["account"]}')
            time.sleep(0.25)
        raise LookupError(f'no folder or account "{first}" in the folder pane. Is the Mail tab the current tab? '
                          'Start the steps with: Press {key Ctrl+1}')

    def wait_for_popup(self, seconds=3):
        """A click on a web page can open a panel of Thunderbird, such as the permission request of an
        add-on. It comes a moment after the click. Waits for it, and goes on if none comes."""
        deadline = time.time() + seconds
        while time.time() < deadline and not self.tb.m.js(POPUP_JS):
            time.sleep(0.2)

    def mouse_click(self, box):
        """A real click in the middle of a box, given in window coordinates."""
        actions = [{"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"}, "actions": [
            {"type": "pointerMove", "x": int(box["x"] + box["width"] / 2), "y": int(box["y"] + box["height"] / 2),
             "origin": "viewport"},
            {"type": "pointerDown", "button": 0}, {"type": "pointerUp", "button": 0}]}]
        self.tb.m.cmd("WebDriver:PerformActions", {"actions": actions})

    def shot(self, path, crop, box):
        popup = self.tb.m.js(POPUP_JS)
        if not popup and getattr(self, "web_zoomed", False):
            # The window snapshot draws a zoomed web page at the wrong size, so the picture is
            # taken from the screen, as a picture with a popup menu is.
            popup = self.tb.m.js(WINDOW_ORIGIN_JS)
        frame = frame_around(box, crop) if box else None
        size = None
        if popup:
            size = self.screen_shot(path, crop, frame, popup)
        if size is None:
            data = self.tb.m.js_async(SHOT_JS, crop, frame, tb_shot.OUTLINE_COLOR, tb_shot.OUTLINE_PX)
            size = tb_shot.save_png(data, path)
        self.say(f"  {os.path.relpath(path, self.out)}  {size[0]}x{size[1]}")

    def window_shot(self, path):
        """A picture of the whole current window, scaled down to fit 620 pixels each way (#29)."""
        time.sleep(self.settle)  # the window lays itself out
        size = tb_shot.save_png(self.tb.m.js_async(tb_shot.WINDOW_SNAPSHOT_JS, tb_shot.MAX_PX), path)
        self.say(f"  {os.path.relpath(path, self.out)}  {size[0]}x{size[1]}")

    def screen_shot(self, path, crop, frame, popup):
        """The picture with a popup menu in it, from the screen. Returns its size, or None
        if the screen capture does not work here, or if another program is in front. Then the picture is a snapshot of the
        window without the menu, and it is on the list of pictures to make by hand."""
        outline = None
        if frame:
            outline = {"x": frame["x"] - crop["x"], "y": frame["y"] - crop["y"],
                       "width": frame["width"], "height": frame["height"]}
        rect = (popup["x"] + crop["x"], popup["y"] + crop["y"], crop["width"], crop["height"])
        try:
            tb_screen.require_capture()
            tb_screen.check_front(self.tb.proc.pid)
            return tb_screen.screen_shot(path, rect, popup.get("scale") or 1, outline,
                                         tb_shot.OUTLINE_COLOR, tb_shot.OUTLINE_PX,
                                         corners=tb_screen.corners_touching(crop, self.window_size()),
                                         keep=self.keep_rects(crop))
        except (RuntimeError, ValueError) as e:
            self.say(f"  note: a popup menu is open, and {e}")
            self.say(f"  note: {os.path.relpath(path, self.out)} does not show the menu: make this screenshot by hand")
            self.needs_hand.append(path)
            return None

    def keep_rects(self, crop):
        """The window and the open popups, as rectangles from the top left of a picture of `crop`: the rest
        of a screen capture is painted white (#30). None if the window does not tell."""
        data = self.tb.m.js(KEEP_JS)
        if not isinstance(data, dict) or "window" not in data:
            return None
        return [(r["x"] - crop["x"], r["y"] - crop["y"], r["width"], r["height"])
                for r in [data["window"]] + list(data.get("popups", []))]

    def popup_open(self):
        """True if a popup is open in the current window. False if the window has gone: a click on OK
        closes its window, and a question to a closed window fails (#31)."""
        try:
            return bool(self.tb.m.js(POPUP_JS))
        except RuntimeError as e:
            if "discarded" in str(e) or "no such window" in str(e).lower():
                return False
            raise

    def window_size(self):
        return self.tb.m.js("return [window.innerWidth, window.innerHeight]")

    def remember_windows(self):
        """The windows that are open now, before a step can open another."""
        if self.windows is None:
            self.windows = list(self.tb.m.cmd("WebDriver:GetWindowHandles"))

    def follow_windows(self, timeout=3):
        """Do the next steps in the window that the last step opened, such as Message Filters, and
        go back to the one before when it closes (#29). Waits `timeout` seconds for a new window,
        and goes on if none comes. A command in the old window fails while a prompt window is open,
        so this comes before any other command."""
        m = self.tb.m
        if self.windows is None:
            self.remember_windows()
        started = time.time()
        deadline = started + timeout
        while True:
            now = list(m.cmd("WebDriver:GetWindowHandles"))
            new = [h for h in now if h not in self.windows]
            gone = [h for h in self.windows if h not in now]
            if new or time.time() >= deadline:
                break
            if gone:
                timeout = 0  # a window closed: no new one is awaited
            time.sleep(0.2)
        self.windows = [h for h in self.windows if h in now] + new
        if not self.windows:
            return False
        if new or gone:
            m.cmd("WebDriver:SwitchToWindow", {"handle": self.windows[-1]})
            if new:
                self.tb.wait_for(WINDOW_READY_JS, timeout=10)
                time.sleep(self.settle)
                self.say(f"  note: this step opened a window ({time.time() - started:.1f} s). The next steps work in it")
            else:
                self.say("  note: a window closed. The next steps work in the one before")
            return True
        return False

    def do(self, step, before, after):
        kind, args, m = step.kind, step.args, self.tb.m
        if self.menu_was_open and not m.js(POPUP_JS):
            raise MenuClosed("the menu that the last step opened has closed. A change of the front program "
                             "(a click in another program, a notification) closes a menu")
        self.remember_windows()
        if kind == "window":
            # A picture of all of the window, before and after alike: there is nothing to do (#31).
            self.window_shot(before)
            self.window_shot(after)
            self.menu_was_open = False
            return
        if kind == "click":
            box = self.locate(args[0])
        elif kind == "folder":
            box = self.locate_folder(args[0])
        elif kind == "type":
            box = self.locate(args[1], "field")
        elif kind == "press":
            # A shortcut that moves to another tab shows the top left of the window.
            box = None if moves_around(args[0]) else m.js(FOCUS_JS)
        elif kind == "choose":
            self.locate(args[0], "menuitem", menu=args[1])
            box = None  # a menu item is not shown in the window
        else:
            raise RuntimeError(f"no code for the step {step.text}")
        box = box if box and "width" in box else None
        window = self.window_size()
        crop = crop_around(box, window, pane=box and box.get("pane"))
        if box and box.get("native"):
            self.list_crop = crop  # the crop of the click that opens a drop-down list (#30)
        elif box and box.get("popup") and getattr(self, "list_crop", None):
            crop = self.list_crop  # an item in that list or its submenu: the same part of the window
        else:
            self.list_crop = None
        self.shot(before, self.sub_crop if box and box.get("popup") and self.sub_crop else crop, box)
        popup_before = bool(m.js(POPUP_JS))
        if box and (box.get("web") or box.get("native")):
            self.mouse_click(box)  # an element of a web page is not in the window's own documents
            self.wait_for_popup()  # and a drop-down list opens for a real click only (#29)
        elif kind in ("click", "folder"):
            m.js(CLICK_EL_JS)
        elif kind == "type":
            m.js(TYPE_JS, args[0])
        elif kind == "press":
            m.cmd("WebDriver:PerformActions", {"actions": key_actions(args[0])})
        else:
            m.js(CHOOSE_JS)
        time.sleep(self.settle)
        # A short look at the list of windows, with no question to the old window: while a prompt window
        # is open, every question to the old window waits for ever (#29, #31). A window opened in 0.8 s on
        # 2026-12-14, so 1.5 s is enough. A click that opens nothing costs 1.5 s.
        changed = self.follow_windows(timeout=1.5 if kind in ("click", "folder", "choose") else 0)
        if changed:
            # The next picture is of another window: all of it, scaled to fit 620 pixels each way.
            self.window_shot(after)
            self.menu_was_open = False
            return
        # If the element has gone (a Save button after the form closes), its old place
        # is empty. Show the top of its pane, where the result is.
        if box and box.get("pane") and m.js(GONE_JS):
            crop = crop_pane_top(box["pane"], window)
        if box and box.get("web") and not popup_before:
            # A click on a web page opened a panel of Thunderbird (the permission request of an
            # add-on): the picture shows the panel, not the place of the click.
            panel = m.js(NEW_POPUP_JS) if m.js(POPUP_JS) else None
            if panel and panel["width"] > 0:
                crop = crop_around(panel, window)
        self.sub_crop = None
        if getattr(self, "list_crop", None) and m.js(POPUP_JS):
            # A submenu opens beside the list, often outside the crop, and even outside the window.
            # Move the crop right until the submenu is in it. The next step's "before" picture uses it too.
            panel = m.js(NEW_POPUP_JS)
            if panel and panel["width"] > 0 and panel["x"] + panel["width"] > crop["x"] + crop["width"]:
                self.sub_crop = dict(crop, x=round(panel["x"] + panel["width"] + OUTLINE_GAP - crop["width"]))
                crop = self.sub_crop
        self.shot(after, crop, None)
        self.menu_was_open = bool(m.js(POPUP_JS))


def run_feature(feature, path, app, out, locale="en-US", say=print, labels=None):
    """Run a Feature in Thunderbird `app`. Returns the number of screenshots."""
    labels = labels or read_labels(omni_of(app))
    pack = None
    if locale == "en-US":
        strings = read_strings(omni_of(app), locale)
    else:
        pack = language_pack(pack_version(app), locale, say=say)
        strings = read_strings(pack, locale)
    plan = shot_plan(feature, path, locale)
    shots = [name for name, _ in plan]
    used, by_hand = 0, []
    for scenario in feature.scenarios:
        say(f"Scenario: {scenario.name}")
        mine = shots[used:used + 2 * (len(scenario.steps) - 1)]
        for attempt in (1, 2):
            try:
                by_hand += run_scenario(scenario, path, app, out, locale, say, labels, strings, pack, mine)
                break
            except MenuClosed as e:
                if attempt == 2:
                    raise
                say(f"  note: {e}")
                say("  note: starting the scenario again, once")
        used += len(mine)
    if by_hand:
        write_needs_hand(os.path.dirname(os.path.join(out, plan[0][0])), by_hand, out, say)
    return used


def run_scenario(scenario, path, app, out, locale, say, labels, strings, pack, shots):
    """One try of a Scenario in a new Thunderbird. `shots` are the file names of its pictures.
    Returns the pictures that need a hand-made version. Raises MenuClosed if a menu closed."""
    profile = profile_folder(scenario.steps[0].args[0])
    extra = {"extra_prefs": locale_prefs(locale), "extensions": {pack_id(locale) + ".xpi": pack}} if pack else {}
    tb = tb_shot.Thunderbird(app, account_profile=profile, **extra)
    hidden = []
    try:
        shown = tb.locale()
        if shown != locale:
            raise RuntimeError(f"Thunderbird shows {shown}, not {locale}: the language pack did not load")
        tb.m.cmd("WebDriver:SetWindowRect", {"width": WINDOW[0], "height": WINDOW[1]})
        if tb_screen.capture_available():
            # Once, before any popup menu opens: a change of the front program closes one.
            try:
                tb_screen.bring_to_front(tb.proc.pid)
            except RuntimeError as e:
                say(f"  note: {e}. A picture of a popup menu will be left for you to make by hand.")
        if HIDE_OTHERS:
            try:
                hidden = tb_screen.hide_other_apps(tb.proc.pid)
                say(f"  note: hid {len(hidden)} other programs until the run ends" if hidden
                    else "  note: no other programs were hidden (macOS only)")
            except RuntimeError as e:
                say(f"  note: {e}")
        runner = Runner(tb, labels, strings, out, say)
        for number, step in enumerate(scenario.steps[1:]):
            say(f" {step.text}")
            try:
                runner.do(step, os.path.join(out, shots[2 * number]), os.path.join(out, shots[2 * number + 1]))
            except MenuClosed as e:
                raise MenuClosed(f"{path}:{step.line}: {step.text}: {e}") from e
            except (LookupError, RuntimeError) as e:
                raise RuntimeError(f"{path}:{step.line}: {step.text}: {e}") from e
        return runner.needs_hand
    finally:
        tb.quit()
        if hidden:
            tb_screen.show_apps(hidden)


NEEDS_HAND = "NEEDS-HAND-MADE.txt"


def write_needs_hand(folder, paths, out, say=print):
    """List the pictures that do not show a popup menu, next to the pictures (#13, #14)."""
    names = [os.path.relpath(p, out) for p in paths]
    with open(os.path.join(folder, NEEDS_HAND), "w", encoding="utf-8") as f:
        f.write("These pictures had a popup menu open, and the runner could not show the menu here.\n"
                "Each file is a picture of the window without the menu. Make each one by hand.\n\n"
                + "\n".join(names) + "\n")
    say(f"{len(names)} picture{'s' if len(names) != 1 else ''} to make by hand: see {os.path.join(os.path.relpath(folder, out), NEEDS_HAND)}")


HIDE_OTHERS = False  # --hide-others: hide the other programs during a run (macOS, #30)

HANDS_OFF = (
    "Hands off the computer until this run ends. Do not type (in a chat with Claude too), do not click,\n"
    "and do not start another program. A key press or a program that comes to the front closes a menu\n"
    "and can spoil a picture. The run says when it is done.\n"
    "A picture of a submenu can show what is on the screen behind Thunderbird. Close or move your other\n"
    "windows, or use --hide-others (macOS) to hide the other programs during the run.\n")


def run_command(args):
    options, files, it = {}, [], iter(args)
    for a in it:
        if a in ("--app", "--out", "--locale"):
            options[a] = next(it, None)
        elif a == "--hide-others":
            global HIDE_OTHERS
            HIDE_OTHERS = True
        else:
            files.append(a)
    if not files or not options.get("--app") or not options.get("--out") or None in options.values():
        sys.exit(__doc__)
    locale = options.get("--locale", "en-US")
    try:
        features = [(f, read_feature(f)) for f in files]
        labels = read_labels(omni_of(options["--app"]))
        print(HANDS_OFF)
        for path, feature in features:
            out = os.path.join(options["--out"])
            total = run_feature(feature, path, options["--app"], out, locale, labels=labels)
            print(f"{path}: {total} screenshots in {os.path.join(out, slug(os.path.basename(path).removesuffix('.feature')), locale)}")
    except (FeatureError, RuntimeError, LookupError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def inspect_lines(runner, items):
    """The lines of the report of `inspect`: for each name in the window, whether a step can click it or
    type in it. `items` is from INSPECT_JS. A name that looks clickable and is not found is marked."""
    lines = []
    for item in items:
        text = item["text"]
        how = []
        for role in ("click", "field"):
            try:
                found = runner.tb.m.js(LOCATE_JS, [], role, None, [text.rsplit(" #", 1)[0]], item.get("nth", 1))
            except RuntimeError:
                found = None
            if found:
                how.append(role)
        kind = f"{item['tag']}{'.' + item['cls'].split()[0] if item['cls'] else ''}{'#' + item['id'] if item['id'] else ''}"
        if how:
            lines.append(f"  {text!r:50.50}  {kind:34.34}  {' and '.join(how)}")
        elif item["pointer"]:
            lines.append(f"  {text!r:50.50}  {kind:34.34}  LOOKS CLICKABLE, NOT FOUND")
    return lines


def inspect_command(args):
    """`inspect --app APP FILE.feature [--after N]`: run the first N steps (all, with no --after), then list
    the names in the current window and how a step finds each. For writing a checklist: see what is
    there, with no trial and error (#32)."""
    options, files, it = {}, [], iter(args)
    for a in it:
        if a in ("--app", "--after"):
            options[a] = next(it, None)
        elif a != "--hide-others":
            files.append(a)
    if len(files) != 1 or not options.get("--app"):
        sys.exit(__doc__)
    try:
        feature = read_feature(files[0])
        app = options["--app"]
        labels = read_labels(omni_of(app))
        strings = read_strings(omni_of(app), "en-US")
        steps = feature.scenarios[0].steps
        count = int(options["--after"]) if options.get("--after") else len(steps) - 1
        tb = tb_shot.Thunderbird(app, account_profile=profile_folder(steps[0].args[0]))
        out = tempfile.mkdtemp(prefix="tb-inspect-")
        try:
            tb.m.cmd("WebDriver:SetWindowRect", {"width": WINDOW[0], "height": WINDOW[1]})
            if tb_screen.capture_available():
                tb_screen.bring_to_front(tb.proc.pid)
            runner = Runner(tb, labels, strings, out, say=lambda m: None)
            for number, step in enumerate(steps[1:1 + count]):
                print(f" {step.text}")
                runner.do(step, os.path.join(out, f"{number}b.png"), os.path.join(out, f"{number}a.png"))
            print(f"The window now ({len(steps) - 1 if not options.get('--after') else count} steps done). "
                  "A name, the element, and how a step finds it:")
            print("\n".join(inspect_lines(runner, tb.m.js(INSPECT_JS))))
        finally:
            tb.quit()
            shutil.rmtree(out, ignore_errors=True)
    except (FeatureError, RuntimeError, LookupError, OSError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "run":
        return run_command(args[1:])
    if args and args[0] == "inspect":
        return inspect_command(args[1:])
    if len(args) < 2 or args[0] != "check":
        sys.exit(__doc__)
    failed = False
    for path in args[1:]:
        try:
            feature = read_feature(path)
        except (FeatureError, OSError) as e:
            print(e, file=sys.stderr)
            failed = True
            continue
        plan = shot_plan(feature, path)
        print(f"{path}: {feature.name}: {len(plan)} screenshots")
        for name, step in plan:
            print(f"  {name}   (line {step.line})")
    return 1 if failed else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # a Windows console is not UTF-8 (#22)
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
