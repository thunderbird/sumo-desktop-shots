# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for tb_run.py (#8). Standard library only, and no Thunderbird.

    python3 test_tb_run.py
"""

import json
import os
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tb_run  # noqa: E402
import tb_shot  # noqa: E402

GOOD = """\
# A comment
Feature: Create a contact
  Scenario: Add Jane to the address book
    Given Thunderbird is started with profile nemo
    When I click "Address Book"
    And I click "New Contact"
    And I type "Jane" into "First name"
    And I press "Enter"
    And I choose "Settings" from the "Tools" menu
"""


def bad(text):
    return tb_run.FeatureError, text


class ParseTests(unittest.TestCase):
    def test_the_example_parses(self):
        feature = tb_run.parse_feature(GOOD)
        self.assertEqual(feature.name, "Create a contact")
        steps = feature.scenarios[0].steps
        self.assertEqual([s.kind for s in steps], ["start", "click", "click", "type", "press", "choose"])
        self.assertEqual(steps[0].args, ("nemo",))
        self.assertEqual(steps[3].args, ("Jane", "First name"))
        self.assertEqual(steps[5].args, ("Settings", "Tools"))

    def test_a_quoted_profile_name_works(self):
        feature = tb_run.parse_feature(GOOD.replace("profile nemo", 'profile "my profile"'))
        self.assertEqual(feature.scenarios[0].steps[0].args, ("my profile",))

    def test_escapes_in_quotes(self):
        feature = tb_run.parse_feature(GOOD.replace('"Address Book"', r'"Say \"hi\" \\ bye"'))
        self.assertEqual(feature.scenarios[0].steps[1].args, ('Say "hi" \\ bye',))

    def test_and_and_but_work_like_when(self):
        feature = tb_run.parse_feature(GOOD.replace("And I press", "But I press"))
        self.assertEqual(feature.scenarios[0].steps[4].kind, "press")

    def test_text_with_a_hash_inside_quotes_is_not_a_comment(self):
        feature = tb_run.parse_feature(GOOD.replace('"Address Book"', '"Item #1"'))
        self.assertEqual(feature.scenarios[0].steps[1].args, ("Item #1",))

    def test_two_scenarios(self):
        two = GOOD + GOOD.split("Feature: Create a contact\n")[1]
        self.assertEqual(len(tb_run.parse_feature(two).scenarios), 2)

    def test_mistakes_name_the_line(self):
        cases = {
            "no step like that": GOOD.replace('I click "New Contact"', "I tap New Contact"),
            "an empty value": GOOD.replace('"Jane" into', '"" into'),
            "a step outside a Scenario": "Feature: x\n  When I click \"a\"\n",
            "Scenario before Feature": "Scenario: x\n",
            "a file has one Feature": GOOD + "Feature: again\n",
            "no Feature line": "# nothing\n",
            "no step to take a screenshot of": "Feature: x\n  Scenario: y\n    Given Thunderbird is started with profile a\n",
            "the first step of a Scenario must start Thunderbird": "Feature: x\n  Scenario: y\n    When I click \"a\"\n",
            "only as the first step": GOOD + "    And Thunderbird is started with profile b\n",
            "not a Feature, Scenario or step": GOOD + "    maybe\n",
        }
        for message, text in cases.items():
            with self.subTest(message):
                with self.assertRaisesRegex(tb_run.FeatureError, message):
                    tb_run.parse_feature(text, "x.feature")

    def test_sumo_markup_means_the_same_as_quotes(self):
        # A writer uses what the article uses (#8).
        step = lambda text: tb_run.parse_step(text, "x")
        self.assertEqual(step("I click {button Save}"), ("click", ("Save",)))
        self.assertEqual(step("I click {menu Settings}"), ("click", ("Settings",)))
        self.assertEqual(step("I type \"Jane\" into {pref First name}"), ("type", ("Jane", "First name")))
        self.assertEqual(step("I press {key Ctrl+2}"), ("press", ("Ctrl+2",)))
        self.assertEqual(step("I choose {menu Settings} from the {menu Tools} menu"), ("choose", ("Settings", "Tools")))

    def test_a_shortcut_can_be_written_as_one_key_each(self):
        step = lambda text: tb_run.parse_step(text, "x")
        self.assertEqual(step("I press {key Ctrl}+{key 2}"), ("press", ("Ctrl+2",)))
        self.assertEqual(step("I press {key Cmd}+{key Shift}+{key K}"), ("press", ("Cmd+Shift+K",)))

    def test_the_menu_button_is_the_app_menu(self):
        self.assertEqual(tb_run.parse_step("I click {menu ☰}", "x"), ("click", ("AppMenu",)))
        self.assertEqual(tb_run.parse_step('I click "☰"', "x"), ("click", ("AppMenu",)))
        # Typed text and keys are not labels, so they stay as they are.
        self.assertEqual(tb_run.parse_step('I type "☰" into "Nickname"', "x"), ("type", ("☰", "Nickname")))

    def test_a_folder_step(self):
        # {folder X} is a folder or an account in the folder pane, not a label (#12).
        want = ("folder", ("ACCOUNT",))
        self.assertEqual(tb_run.parse_step("I click {folder ACCOUNT}", "x"), want)
        self.assertEqual(tb_run.parse_step('I click the folder "ACCOUNT"', "x"), want)
        self.assertEqual(tb_run.parse_step("I click {folder ACCOUNT 2}", "x"), ("folder", ("ACCOUNT 2",)))
        self.assertEqual(tb_run.parse_step("I click {folder Local Folders}", "x"), ("folder", ("Local Folders",)))
        self.assertEqual(tb_run.parse_step('I click "Inbox"', "x"), ("click", ("Inbox",)))

    def test_markup_inside_quotes_is_text(self):
        self.assertEqual(tb_run.parse_step('I type "{button X}" into "Nickname"', "x"), ("type", ("{button X}", "Nickname")))

    def test_markup_with_a_quote_in_it(self):
        self.assertEqual(tb_run.parse_step('I click {button Say "hi"}', "x"), ("click", ('Say "hi"',)))

    def test_markup_mistakes(self):
        for text, message in (("I click {button }", "an empty value"),
                              ("I click {note Save}", "no step like that"),
                              ("I press {key Ctrl+Hello}", "Hello")):
            with self.subTest(text):
                with self.assertRaisesRegex(tb_run.FeatureError, message):
                    tb_run.parse_step(text, "x")

    def test_a_file_can_use_markup(self):
        feature = tb_run.parse_feature(GOOD.replace('I click "New Contact"', "I click {button New Contact}")
                                       .replace('I press "Enter"', "I press {key Ctrl}+{key 2}"))
        steps = feature.scenarios[0].steps
        self.assertEqual((steps[2].args, steps[4].args), (("New Contact",), ("Ctrl+2",)))

    def test_the_line_number_is_right(self):
        with self.assertRaisesRegex(tb_run.FeatureError, r"x\.feature:6: "):
            tb_run.parse_feature(GOOD.replace('I click "New Contact"', "I tap"), "x.feature")


class PlanTests(unittest.TestCase):
    def test_a_folder_step_is_named_after_the_folder_not_the_account_address(self):
        feature = tb_run.parse_feature("Feature: F\n  Scenario: S\n    Given Thunderbird is started with profile temporary\n"
                                       "    When I click {folder ACCOUNT 2}\n")
        names = [os.path.basename(n) for n, _ in tb_run.shot_plan(feature, "a.feature")]
        self.assertEqual(names, ["01-before-folder-account-2.png", "01-then-after-folder-account-2.png"])

    def test_each_step_has_a_before_and_an_after(self):
        feature = tb_run.parse_feature(GOOD)
        plan = tb_run.shot_plan(feature, "tests/create-contact.feature")
        names = [name for name, _ in plan]
        self.assertEqual(len(names), 10)  # five steps after the start
        self.assertEqual(names[0], os.path.join("create-contact", "en-US", "01-before-click-address-book.png"))
        self.assertEqual(names[1], os.path.join("create-contact", "en-US", "01-then-after-click-address-book.png"))
        self.assertEqual(names[-1], os.path.join("create-contact", "en-US", "05-then-after-choose-settings.png"))

    def test_the_after_shot_sorts_after_the_before_shot(self):
        # In a folder, "after" would come before "before" (#12).
        feature = tb_run.parse_feature(GOOD)
        names = [os.path.basename(name) for name, _ in tb_run.shot_plan(feature, "x/create-contact.feature")]
        self.assertEqual(names, sorted(names))

    def test_a_type_step_is_named_after_the_field(self):
        names = [n for n, _ in tb_run.shot_plan(tb_run.parse_feature(GOOD), "a.feature")]
        self.assertIn(os.path.join("a", "en-US", "03-before-type-first-name.png"), names)

    def test_the_locale_is_in_the_folder(self):
        plan = tb_run.shot_plan(tb_run.parse_feature(GOOD), "a.feature", locale="de")
        self.assertTrue(all(name.startswith(os.path.join("a", "de") + os.sep) for name, _ in plan))

    def test_numbers_continue_across_scenarios(self):
        two = GOOD + GOOD.split("Feature: Create a contact\n")[1]
        names = [n for n, _ in tb_run.shot_plan(tb_run.parse_feature(two), "a.feature")]
        self.assertIn(os.path.join("a", "en-US", "06-before-click-address-book.png"), names)

    def test_file_names_are_plain(self):
        text = GOOD.replace('"Address Book"', '"../../etc/Ünï/ x"')
        for name, _ in tb_run.shot_plan(tb_run.parse_feature(text), "a.feature"):
            self.assertNotIn("..", name)
            self.assertEqual(os.path.dirname(name), os.path.join("a", "en-US"))


FTL = """\
## a comment
about-addressbook-toolbar-add-address-book =
  .label = Add Local Address Book
books-pane-create-contact-button = New Contact
  .title = Create a new contact
greeting = Hello { $name }
many =
  first line
  second line
"""


DTD = """\
<!ENTITY appmenuButton.label "AppMenu">
<!ENTITY appmenuButton1.tooltip "Display the &brandShortName; Menu">
<!ENTITY single.label 'It&apos;s single'>
<!ENTITY menu.symbol "&#9776;">
<!ENTITY empty.label "">
"""


class LabelTests(unittest.TestCase):
    def omni(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d))
        path = os.path.join(d, "omni.ja")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("localization/en-US/messenger/a.ftl", FTL)
            z.writestr("localization/de/messenger/a.ftl", "books-pane-create-contact-button = Neuer Kontakt\n")
            z.writestr("chrome/en-US/locale/en-US/messenger/messenger.dtd", DTD)
            z.writestr("chrome/de/locale/de/messenger/messenger.dtd", DTD.replace('"AppMenu"', '"App-Menue"'))
        return path

    def test_values_and_attributes_are_read(self):
        labels = tb_run.read_ftl(FTL)
        self.assertEqual(labels["New Contact"], [("books-pane-create-contact-button", None)])
        self.assertEqual(labels["Create a new contact"], [("books-pane-create-contact-button", "title")])
        self.assertEqual(labels["Add Local Address Book"], [("about-addressbook-toolbar-add-address-book", "label")])

    def test_placeables_and_many_lines_are_skipped(self):
        labels = tb_run.read_ftl(FTL)
        self.assertFalse([t for t in labels if "Hello" in t or "first" in t or "second" in t])

    def test_dtd_strings_are_read(self):
        # The App Menu button is labeled by a DTD entity, not a Fluent string (#8).
        self.assertEqual(tb_run.read_dtd_strings(DTD),
                         {"appmenuButton.label": "AppMenu", "single.label": "It's single", "menu.symbol": "\u2630"})

    def test_the_english_dtd_labels_are_found(self):
        labels = tb_run.read_labels(self.omni())
        self.assertEqual(tb_run.label_ids(labels, "AppMenu"), [("dtd:messenger/messenger.dtd:appmenuButton.label", None)])

    def test_a_dtd_label_leads_to_the_text_of_the_locale(self):
        ident = ("dtd:messenger/messenger.dtd:appmenuButton.label", None)
        self.assertEqual(tb_run.read_strings(self.omni(), "en-US")[ident], "AppMenu")
        self.assertEqual(tb_run.read_strings(self.omni(), "de")[ident], "App-Menue")

    def test_only_the_english_files_count(self):
        labels = tb_run.read_labels(self.omni())
        self.assertIn("New Contact", labels)
        self.assertNotIn("Neuer Kontakt", labels)

    def test_a_label_with_odd_spaces_still_matches(self):
        labels = tb_run.read_labels(self.omni())
        self.assertEqual(tb_run.label_ids(labels, "New   Contact"), [("books-pane-create-contact-button", None)])

    def test_a_field_label_that_ends_with_a_colon_matches_the_text_without_it(self):
        labels = {"Filter name:": [("filter-editor-name", "value")], "Filter": [("other", None)]}
        self.assertEqual(tb_run.label_ids(labels, "Filter name"), [("filter-editor-name", "value")])
        self.assertEqual(tb_run.label_ids(labels, "Filter"), [("other", None)])  # the exact text comes first

    def test_a_missing_label_names_the_text(self):
        with self.assertRaisesRegex(LookupError, 'no Thunderbird string has the English text "Nope"'):
            tb_run.label_ids(tb_run.read_labels(self.omni()), "Nope")

    def test_omni_is_found_on_macos_and_elsewhere(self):
        for sub in (("Contents", "Resources"), ()):
            d = tempfile.mkdtemp()
            self.addCleanup(lambda d=d: __import__("shutil").rmtree(d))
            os.makedirs(os.path.join(d, *sub), exist_ok=True)
            open(os.path.join(d, *sub, "omni.ja"), "w").close()
            self.assertEqual(tb_run.omni_of(d), os.path.join(d, *sub, "omni.ja"))
        with self.assertRaisesRegex(RuntimeError, "no omni.ja"):
            tb_run.omni_of(tempfile.gettempdir() + "/nothing-here")

    def test_omni_is_found_next_to_the_program_on_windows_and_linux(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d))
        for name in ("omni.ja", "thunderbird", "thunderbird.exe"):
            open(os.path.join(d, name), "w").close()
        for program in ("thunderbird", "thunderbird.exe"):
            self.assertEqual(os.path.realpath(tb_run.omni_of(os.path.join(d, program))), os.path.realpath(os.path.join(d, "omni.ja")))


def make_pack(path, locale="de", low="153.0", high="153.*"):
    manifest = {"browser_specific_settings": {"gecko": {
        "id": f"langpack-{locale}@thunderbird.mozilla.org", "strict_min_version": low, "strict_max_version": high}}}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        z.writestr(f"localization/{locale}/messenger/a.ftl", "books-pane-create-contact-button = Neuer Kontakt\n")


class PackVersionTests(unittest.TestCase):
    def app(self, constants):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d))
        with zipfile.ZipFile(os.path.join(d, "omni.ja"), "w") as z:
            if constants is not None:
                z.writestr("modules/AppConstants.sys.mjs", constants)
        return d

    def test_a_beta_uses_its_display_version(self):
        # application.ini says 162.0, but the packs are in the folder 162.0b4 (#12).
        app = self.app('  MOZ_APP_VERSION: "162.0",\n  MOZ_APP_VERSION_DISPLAY: "162.0b4",\n')
        self.assertEqual(tb_run.pack_version(app), "162.0b4")

    def test_a_release_uses_its_version(self):
        self.assertEqual(tb_run.pack_version(self.app('  MOZ_APP_VERSION_DISPLAY: "161.0",\n')), "161.0")

    def test_an_esr_display_version_loses_its_esr(self):
        self.assertEqual(tb_run.pack_version(self.app('  MOZ_APP_VERSION_DISPLAY: "153.6.0esr",\n')), "153.6.0")

    def test_without_the_constant_the_version_of_the_app_is_used(self):
        for constants in (None, "nothing here"):
            app = self.app(constants)
            original = tb_run.tb_shot.version_of
            tb_run.tb_shot.version_of = lambda a: "159.0"
            self.addCleanup(lambda: setattr(tb_run.tb_shot, "version_of", original))
            self.assertEqual(tb_run.pack_version(app), "159.0")


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class LanguagePackTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir))
        self.good = os.path.join(self.dir, "good.xpi")
        make_pack(self.good)
        with open(self.good, "rb") as f:
            self.bytes = f.read()

    def fetcher(self, only):
        asked = []

        def fetch(url, timeout=0):
            asked.append(url)
            if only in url:
                return FakeResponse(self.bytes)
            raise OSError("404")
        fetch.asked = asked
        return fetch

    def test_the_pack_is_checked(self):
        tb_run.check_pack(self.good, "de", "153.6.0")
        with self.assertRaisesRegex(RuntimeError, "not langpack-ja@"):
            tb_run.check_pack(self.good, "ja", "153.6.0")
        with self.assertRaisesRegex(RuntimeError, "not 162.0"):
            tb_run.check_pack(self.good, "de", "162.0")
        with open(os.path.join(self.dir, "bad.xpi"), "w") as f:
            f.write("not a zip")
        with self.assertRaisesRegex(RuntimeError, "not a language pack"):
            tb_run.check_pack(os.path.join(self.dir, "bad.xpi"), "de", "153.6.0")

    def test_an_esr_pack_is_found_in_the_esr_folder_and_kept(self):
        fetch = self.fetcher("153.6.0esr")
        cache = os.path.join(self.dir, "cache")
        path = tb_run.language_pack("153.6.0", "de", cache=cache, fetch=fetch, say=lambda m: None)
        self.assertEqual(len(fetch.asked), 2)  # the plain folder first, then esr
        self.assertTrue(os.path.isfile(path))
        again = tb_run.language_pack("153.6.0", "de", cache=cache, fetch=fetch, say=lambda m: None)
        self.assertEqual((again, len(fetch.asked)), (path, 2))  # no new download

    def test_a_missing_pack_names_the_version(self):
        with self.assertRaisesRegex(RuntimeError, "no language pack xx for Thunderbird 153.6.0"):
            tb_run.language_pack("153.6.0", "xx", cache=os.path.join(self.dir, "c"), fetch=self.fetcher("never"))

    def test_a_locale_cannot_leave_the_cache_folder(self):
        fetch = self.fetcher("evil")
        with self.assertRaises(RuntimeError):
            tb_run.language_pack("153.6.0", "../evil", cache=os.path.join(self.dir, "c"), fetch=fetch, say=lambda m: None)
        self.assertFalse(any(".." in u for u in fetch.asked))

    def test_strings_are_read_from_the_pack(self):
        self.assertEqual(tb_run.read_strings(self.good, "de"),
                         {("books-pane-create-contact-button", None): "Neuer Kontakt"})

    def test_the_prefs_ask_for_the_locale(self):
        prefs = tb_run.locale_prefs("de")
        self.assertEqual(prefs["intl.locale.requested"], "de")
        self.assertIs(prefs["xpinstall.signatures.required"], False)
        self.assertIn('user_pref("intl.locale.requested", "de");',
                      tb_shot.user_js(2829, extra=prefs).splitlines())

    def test_the_prefs_make_a_signed_in_profile_scan_for_the_pack(self):
        # A signed-in profile knows the version and build of its last run. With the same
        # values, Thunderbird does not register a new language pack file (#12).
        prefs = tb_run.locale_prefs("de")
        self.assertEqual(prefs["extensions.lastAppBuildId"], "")
        self.assertEqual(prefs["extensions.lastAppVersion"], "")
        lines = tb_shot.user_js(2829, extra=prefs).splitlines()
        self.assertIn('user_pref("extensions.lastAppBuildId", "");', lines)

    def test_the_pack_is_copied_into_the_profile(self):
        # The profile folder is made before Thunderbird starts, so a fake program is enough.
        app = os.path.join(self.dir, "App.app")
        os.makedirs(os.path.join(app, "Contents", "MacOS"))
        fake = os.path.join(app, "Contents", "MacOS", "thunderbird")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(fake, 0o755)
        made = []
        real_popen = tb_shot.subprocess.Popen

        def popen(command, **kw):
            profile = command[command.index("-profile") + 1]
            made.append(os.listdir(os.path.join(profile, "extensions")))
            raise RuntimeError("stop here")
        tb_shot.subprocess.Popen = popen
        self.addCleanup(lambda: setattr(tb_shot.subprocess, "Popen", real_popen))
        with self.assertRaisesRegex(RuntimeError, "stop here"):
            tb_shot.Thunderbird(app, extensions={tb_run.pack_id("de") + ".xpi": self.good})
        self.assertEqual(made, [["langpack-de@thunderbird.mozilla.org.xpi"]])


class KeyTests(unittest.TestCase):
    def test_keys_and_shortcuts_get_one_spelling(self):
        for spec, name in (("Enter", "Enter"), ("esc", "Escape"), ("ctrl+2", "Ctrl+2"), ("Cmd+Shift+k", "Cmd+Shift+K"),
                           ("shift+ctrl+K", "Ctrl+Shift+K"), ("Alt+F4", "Alt+F4"), ("a", "A"), ("Ctrl++", "Ctrl++"),
                           ("Option+Left", "Alt+Left"), ("Control+Space", "Ctrl+Space")):
            with self.subTest(spec):
                self.assertEqual(tb_run.parse_key(spec)[0], name)

    def test_mistakes_in_a_shortcut_are_named(self):
        for spec, message in (("Hyper+a", "not a modifier"), ("Ctrl+Foo", "not a key"), ("Ctrl+", "not a key")):
            with self.subTest(spec):
                with self.assertRaisesRegex(ValueError, message):
                    tb_run.parse_key(spec)

    def test_a_bad_shortcut_in_a_file_names_the_line(self):
        text = GOOD.replace('I press "Enter"', 'I press "Ctrl+Foo"')
        with self.assertRaisesRegex(tb_run.FeatureError, r"x\.feature:8: .*not a key"):
            tb_run.parse_feature(text, "x.feature")

    def test_modifiers_go_down_first_and_up_last(self):
        (chain,) = tb_run.key_actions("Ctrl+Shift+k")
        kinds = [(a["type"], a["value"]) for a in chain["actions"]]
        self.assertEqual(kinds, [("keyDown", "\ue009"), ("keyDown", "\ue008"), ("keyDown", "k"),
                                 ("keyUp", "k"), ("keyUp", "\ue008"), ("keyUp", "\ue009")])

    def test_a_plain_key_has_no_modifier(self):
        (chain,) = tb_run.key_actions("Enter")
        self.assertEqual([a["type"] for a in chain["actions"]], ["keyDown", "keyUp"])

    def test_a_step_without_an_element_shows_the_top_left(self):
        self.assertEqual(tb_run.crop_around(None, (1280, 800)), {"x": 0, "y": 0, "width": 620, "height": 620})

    def test_a_small_pane_is_centered_in_the_crop(self):
        # A books list 285 px wide: the crop is centered on it, then kept inside the window (#12).
        pane = {"x": 45, "y": 80, "width": 285, "height": 700}
        box = {"x": 100, "y": 100, "width": 100, "height": 30}
        self.assertEqual(tb_run.crop_around(box, (1280, 800), pane=pane), {"x": 0, "y": 80, "width": 620, "height": 620})

    def test_a_box_as_wide_as_the_picture_keeps_the_left_of_the_window(self):
        # The Choose Folder list in Filter Rules (#30): 632 px wide, in a window 880 px wide.
        box = {"x": 197, "y": 369, "width": 632, "height": 28}
        self.assertEqual(tb_run.crop_around(box, (880, 800))["x"], 0)
        pane = {"x": 12, "y": 340, "width": 830, "height": 200}
        self.assertEqual(tb_run.crop_around(box, (880, 800), pane=pane)["x"], 12)

    def test_a_narrow_box_is_still_centered(self):
        box = {"x": 500, "y": 100, "width": 100, "height": 28}
        self.assertEqual(tb_run.crop_around(box, (1280, 800))["x"], 240)

    def test_a_crop_starts_at_the_edge_of_a_big_pane_that_holds_the_box(self):
        # A form 995 px wide: a field near its start must not cut the left side of the form (#12).
        pane = {"x": 285, "y": 80, "width": 995, "height": 700}
        field = {"x": 400, "y": 150, "width": 260, "height": 30}
        self.assertEqual(tb_run.crop_around(field, (1280, 800), pane=pane), {"x": 285, "y": 80, "width": 620, "height": 620})

    def test_a_box_far_from_the_start_of_a_big_pane_keeps_its_outline_and_cuts_the_pane_least(self):
        pane = {"x": 285, "y": 80, "width": 995, "height": 700}
        save = {"x": 1150, "y": 700, "width": 100, "height": 40}
        # The crop ends 8 px (outline and gap) after the box, not at the window edge.
        self.assertEqual(tb_run.crop_around(save, (1280, 800), pane=pane), {"x": 638, "y": 128, "width": 620, "height": 620})

    def test_the_save_button_crop_keeps_the_left_of_the_form(self):
        # Measured on ESR 153: the form starts at x=648 and Save ends at x=1253 (#12).
        pane = {"x": 627, "y": 81, "width": 653, "height": 657.5}
        save = {"x": 1180.4, "y": 682.5, "width": 72.6, "height": 29}
        crop = tb_run.crop_around(save, (1280, 800), pane=pane)
        self.assertLessEqual(crop["x"], 648)
        self.assertGreaterEqual(crop["x"] + crop["width"], 1253 + 8)

    def test_only_the_part_of_a_pane_in_the_window_counts(self):
        pane = {"x": 285, "y": -300, "width": 995, "height": 2000}
        field = {"x": 400, "y": 150, "width": 260, "height": 30}
        self.assertEqual(tb_run.crop_around(field, (1280, 800), pane=pane)["y"], 0)

    def test_the_picture_after_a_removed_element_shows_the_top_of_its_pane(self):
        pane = {"x": 285, "y": 80, "width": 995, "height": 700}
        self.assertEqual(tb_run.crop_pane_top(pane, (1280, 800)), {"x": 285, "y": 80, "width": 620, "height": 620})

    def test_a_shortcut_that_moves_around_is_not_cropped_to_the_field(self):
        # Ctrl+1 shows the mail tab. The picture must show the tab bar, not the old field (#12).
        for spec in ("Ctrl+1", "Cmd+2", "Ctrl+Shift+K", "Alt+Left", "Ctrl+F"):
            self.assertTrue(tb_run.moves_around(spec), spec)

    def test_editing_shortcuts_and_bare_keys_follow_the_field(self):
        for spec in ("Cmd+A", "Cmd+C", "Ctrl+V", "Ctrl+Z", "Enter", "Escape", "F5"):
            self.assertFalse(tb_run.moves_around(spec), spec)

    def test_the_frame_has_a_gap_and_a_line_around_the_box(self):
        box = {"x": 300, "y": 300, "width": 100, "height": 40}
        crop = {"x": 0, "y": 0, "width": 620, "height": 620}
        self.assertEqual(tb_run.frame_around(box, crop), {"x": 292, "y": 292, "width": 116, "height": 56})

    def test_next_to_the_edge_the_gap_gets_smaller_so_the_frame_is_not_cut_off(self):
        # The Address Book icon is 7 px from the left edge of the window (#12).
        crop = {"x": 0, "y": 0, "width": 620, "height": 620}
        frame = tb_run.frame_around({"x": 7, "y": 50, "width": 30, "height": 30}, crop)
        self.assertEqual((frame["x"], frame["width"]), (0, 44))
        self.assertGreaterEqual(frame["x"], 0)
        # The same at the right edge and at the bottom.
        frame = tb_run.frame_around({"x": 583, "y": 584, "width": 30, "height": 30}, crop)
        self.assertLessEqual(frame["x"] + frame["width"], 620)
        self.assertLessEqual(frame["y"] + frame["height"], 620)

    def test_an_element_that_touches_the_edge_is_cut_off_there_and_nowhere_else(self):
        crop = {"x": 0, "y": 0, "width": 620, "height": 620}
        frame = tb_run.frame_around({"x": 0, "y": 100, "width": 30, "height": 30}, crop)
        self.assertEqual(frame["x"], -6)  # the gap is 0, and the line is outside the picture
        self.assertEqual(frame["y"], 94)

    def test_a_crop_stays_inside_the_window(self):
        box = {"x": 1200, "y": 700, "width": 60, "height": 30}
        crop = tb_run.crop_around(box, (1280, 800))
        self.assertEqual((crop["x"] + crop["width"], crop["y"] + crop["height"]), (1280, 800))


class FakeMarionette:
    """Answers the popup question, and takes a window snapshot."""

    def __init__(self, popup):
        self.popup, self.snapshots = popup, 0

    def js(self, script, *args):
        if "innerWidth" in script:
            return [1280, 800]  # the size of the window
        return self.popup

    def js_async(self, script, *args):
        import base64
        import tb_screen
        self.snapshots += 1
        return "data:image/png;base64," + base64.b64encode(tb_screen.write_png(2, 2, 3, [bytearray(6)] * 2)).decode()


class WebButtonTests(unittest.TestCase):
    """A button of a web page: found by its text in the page, pressed with a real mouse click (#8)."""

    WEB = {"x": 887, "y": 333, "width": 178, "height": 56, "matches": 1, "web": True,
           "pane": {"x": 0, "y": 80, "width": 1280, "height": 720}, "id": "https://addons.thunderbird.net/"}

    def runner(self, web, said=None):
        calls = {"cmd": [], "js_async": []}

        def js(script, *args):
            return None  # nothing in the window's own documents

        def js_async(script, *args):
            calls["js_async"].append(args)
            return web

        def cmd(name, params=None):
            calls["cmd"].append((name, params))
        tb = types.SimpleNamespace(m=types.SimpleNamespace(js=js, js_async=js_async, cmd=cmd))
        return tb_run.Runner(tb, {}, {}, "out", say=(said if said is not None else []).append), calls

    def test_a_text_that_is_no_thunderbird_string_is_looked_for_in_the_web_page(self):
        runner, calls = self.runner(self.WEB)
        self.assertEqual(runner.locate("+ Add to Thunderbird"), self.WEB)
        text, script, name = calls["js_async"][0]
        self.assertEqual(text, "+ Add to Thunderbird")
        self.assertIn('"+ Add to Thunderbird"', script)  # the page script gets the text, quoted
        self.assertIn(name, script)

    def test_a_text_in_no_string_and_no_page_says_both(self):
        runner, _ = self.runner(None)
        real_time = tb_run.time
        fake = types.SimpleNamespace(time=iter([0, 0, 11]).__next__, sleep=lambda s: None)
        tb_run.time = fake
        try:
            with self.assertRaisesRegex(LookupError, "no Thunderbird string.*no button or link of the web page"):
                runner.locate("Nope")
        finally:
            tb_run.time = real_time

    def test_more_than_one_match_is_said(self):
        said = []
        runner, _ = self.runner(dict(self.WEB, matches=20), said)
        runner.locate("+ Add to Thunderbird")
        self.assertTrue(any("20 buttons or links" in line for line in said))

    def test_a_panel_that_opens_after_a_web_click_is_waited_for(self):
        answers = iter([None, None, {"x": 0, "y": 0, "scale": 1}])
        asked = []

        def js(script, *args):
            asked.append(script)
            return next(answers)
        tb = types.SimpleNamespace(m=types.SimpleNamespace(js=js))
        runner = tb_run.Runner(tb, {}, {}, "out", say=lambda m: None)
        runner.wait_for_popup()
        self.assertEqual(asked, [tb_run.POPUP_JS] * 3)

    def test_the_add_to_thunderbird_button_is_found_in_any_language_by_its_selector(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        self.assertEqual(tb_run.WEB_BUTTONS["add to thunderbird"], "a.button.add")
        runner, calls = self.runner(self.WEB)
        runner.locate_web("+ Add to Thunderbird")
        script = calls["js_async"][0][1]
        self.assertIn('"a.button.add"', script)  # the selector goes to the page script
        # The page script finds a German button by the selector, not by its text.
        german = tb_run.WEB_FRAME_SCRIPT % {"text": json.dumps("+ Add to Thunderbird"), "name": '"m"',
                                            "known": json.dumps("a.button.add")}
        js = """
const sent = [];
const sendAsyncMessage = (n, d) => sent.push(d);
const row = { localName: 'body' };
const mk = (text, match) => ({ textContent: text, getAttribute: () => null, value: undefined, scrollIntoView() {},
                              matches: (sel) => match && sel == 'a.button.add', parentElement: row,
                              getBoundingClientRect: () => ({ x: 4, y: 5, width: 9, height: 6 }) });
const content = { document: { querySelectorAll: () => [mk('Mehr', false), mk('Zu Thunderbird hinzufügen', true)] }, devicePixelRatio: 2 };
""" + german + """
console.log(JSON.stringify(sent));
"""
        done = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
        got = json.loads(done.stdout)
        self.assertEqual((got[0]["x"], got[0]["matches"]), (4, 1))

    def test_a_row_wider_than_a_picture_zooms_the_page_out_once(self):
        wide = dict(self.WEB, pane={"x": 399, "y": 400, "width": 722, "height": 103})
        fits = dict(self.WEB, pane={"x": 399, "y": 400, "width": 578, "height": 83})
        answers, zooms, said = iter([wide, fits]), [], []
        tb = types.SimpleNamespace(m=types.SimpleNamespace(
            js=lambda script, *args: zooms.append(args) or None,
            js_async=lambda script, *args: next(answers), cmd=lambda *a: None))
        runner = tb_run.Runner(tb, {}, {}, "out", say=said.append)
        self.assertEqual(runner.locate_web("+ Add to Thunderbird"), fits)
        self.assertEqual(zooms, [(0.8,)])
        self.assertTrue(any("80%" in line for line in said))

    def test_the_zoom_that_makes_a_row_fit(self):
        room = tb_run.tb_shot.MAX_PX - 2 * (tb_run.tb_shot.OUTLINE_PX + tb_run.OUTLINE_GAP)
        self.assertEqual(tb_run.web_zoom_for(room), 1)
        self.assertEqual(tb_run.web_zoom_for(722), 0.8)
        self.assertEqual(tb_run.web_zoom_for(5000), 0.5)

    def test_a_mouse_click_goes_to_the_middle_of_the_box(self):
        runner, calls = self.runner(self.WEB)
        runner.mouse_click(self.WEB)
        name, params = calls["cmd"][0]
        self.assertEqual(name, "WebDriver:PerformActions")
        move = params["actions"][0]["actions"][0]
        self.assertEqual((move["x"], move["y"], move["origin"]), (887 + 89, 333 + 28, "viewport"))

    def test_the_page_script_ignores_a_plus_and_case(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        script = tb_run.WEB_FRAME_SCRIPT % {"text": json.dumps("+ Add  to Thunderbird"), "name": '"m"', "known": "null"}
        js = """
const sent = [];
const sendAsyncMessage = (n, d) => sent.push(d);
const row = { localName: 'div', getBoundingClientRect: () => ({ x: 0, y: 1, width: 700, height: 90 }),
              parentElement: { localName: 'body' } };
const mk = (text, w) => ({ textContent: text, getAttribute: () => null, value: undefined, scrollIntoView() {},
                          parentElement: row, getBoundingClientRect: () => ({ x: 1, y: 2, width: w, height: 3 }) });
const content = { document: { querySelectorAll: () => [mk('Other', 5), mk(' Add to\\n Thunderbird ', 0), mk('add to thunderbird', 7)] } };
""" + script + """
console.log(JSON.stringify(sent));
"""
        done = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(done.stdout), [{"x": 1, "y": 2, "width": 7, "height": 3, "matches": 1,
                                                 "row": {"x": 0, "y": 1, "width": 700, "height": 90}}])


class FolderLookupTests(unittest.TestCase):
    """Runner.locate_folder with a fake Marionette."""

    def runner(self, reply, said):
        calls = []

        def js(script, *args):
            calls.append(args)
            return reply
        tb = types.SimpleNamespace(m=types.SimpleNamespace(js=js))
        return tb_run.Runner(tb, {}, {}, "out", say=said.append), calls

    def box(self, **more):
        return dict({"x": 1, "y": 2, "width": 3, "height": 4, "id": "one", "others": ["two"], "matches": 2}, **more)

    def test_account_means_the_first_account_and_says_when_there_are_more(self):
        said = []
        runner, calls = self.runner(self.box(), said)
        self.assertEqual(runner.locate_folder("ACCOUNT")["id"], "one")
        self.assertEqual(calls, [("ACCOUNT", 1, [], [None])])
        self.assertTrue(any("ACCOUNT 2" in line for line in said))

    def test_account_2_is_the_second_and_needs_no_note(self):
        said = []
        runner, calls = self.runner(self.box(), said)
        runner.locate_folder("ACCOUNT 2")
        self.assertEqual(calls, [("ACCOUNT 2", 2, [], [None])])
        self.assertEqual(said, [])

    def test_a_name_is_looked_up_as_text(self):
        said = []
        runner, calls = self.runner(self.box(matches=1), said)
        runner.locate_folder("Local Folders")
        self.assertEqual(calls, [("Local Folders", 0, [], [None])])
        self.assertEqual(said, [])

    def test_a_path_names_the_account_and_the_folders_inside_it(self):
        said = []
        runner, calls = self.runner(self.box(matches=1), said)
        runner.locate_folder("ACCOUNT 2 > Archives > 2026")
        self.assertEqual(calls, [("ACCOUNT 2", 2, ["Archives", "2026"], [None, "archive", None])])
        self.assertEqual(said, [])
        runner, calls = self.runner(self.box(), [])
        runner.locate_folder("Local Folders>Trash")
        self.assertEqual(calls, [("Local Folders", 0, ["Trash"], [None, "trash"])])

    def test_a_standard_folder_is_also_found_by_its_type(self):
        # Thunderbird shows "Posteingang" in German, but the row has the type inbox in every language.
        runner, calls = self.runner(self.box(matches=1), [])
        runner.locate_folder("ACCOUNT 2 > Inbox")
        self.assertEqual(calls[0][3], [None, "inbox"])
        runner.locate_folder("Sent")
        self.assertEqual(calls[1][3], ["sent"])

    def test_a_folder_that_is_not_in_the_account_is_named(self):
        runner, _ = self.runner({"absent": "Inbox", "account": "Local Folders"}, [])
        with self.assertRaises(LookupError) as e:
            runner.locate_folder("ACCOUNT 2 > Inbox")
        self.assertIn('no folder "Inbox" in Local Folders', str(e.exception))

    def test_a_name_that_matches_more_rows_says_how_to_choose(self):
        said = []
        runner, _ = self.runner(self.box(matches=2), said)
        runner.locate_folder("Inbox")
        self.assertTrue(any("ACCOUNT 2 > Inbox" in line for line in said))

    def test_a_missing_account_is_named_with_the_count(self):
        runner, _ = self.runner({"missing": 1}, [])
        with self.assertRaises(LookupError) as e:
            runner.locate_folder("ACCOUNT 2")
        self.assertIn("no account 2", str(e.exception))
        self.assertIn("only 1", str(e.exception))


class MenuClosedTests(unittest.TestCase):
    """A menu that closes between two steps stops the step at once, and the scenario runs again once."""

    def runner(self, menu_was_open, popup):
        calls = []

        def js(script, *args):
            calls.append(script)
            return popup if script == tb_run.POPUP_JS else None
        tb = types.SimpleNamespace(m=types.SimpleNamespace(js=js))
        runner = tb_run.Runner(tb, {}, {}, "out", say=lambda m: None)
        runner.menu_was_open = menu_was_open
        return runner, calls

    def test_a_step_stops_at_once_if_the_menu_of_the_last_step_is_gone(self):
        runner, calls = self.runner(True, None)
        step = tb_run.Step(5, "click", ("View",), "I click {menu View}")
        with self.assertRaises(tb_run.MenuClosed) as e:
            runner.do(step, "a.png", "b.png")
        self.assertIn("front program", str(e.exception))
        self.assertEqual(calls, [tb_run.POPUP_JS])  # it did not search for the element for 10 seconds

    def test_a_menu_that_closes_during_the_search_stops_the_search_at_once(self):
        # The menu was open when the step began, and closed while it looked for its element.
        answers = iter([{"x": 0, "y": 0, "scale": 1}, None])  # open at the start of the step, then gone

        def js(script, *args):
            if script == tb_run.POPUP_JS:
                return next(answers)
            return None  # the element is not there
        tb = types.SimpleNamespace(m=types.SimpleNamespace(js=js, js_async=lambda *a: None, cmd=lambda *a, **k: ["main"]))
        runner = tb_run.Runner(tb, {"Quit": [("quit", None)]}, {}, "out", say=lambda m: None)
        runner.menu_was_open = True
        step = tb_run.Step(5, "click", ("Quit",), "I click {menu Quit}")
        started = time.time()
        with self.assertRaises(tb_run.MenuClosed):
            runner.do(step, "a.png", "b.png")
        self.assertLess(time.time() - started, 3)  # not the 10 seconds of the search

    def test_a_menu_that_is_still_open_is_no_problem(self):
        runner, calls = self.runner(True, {"x": 0, "y": 0, "scale": 1})
        step = tb_run.Step(5, "press", ("Escape",), 'I press "Escape"')
        try:
            runner.do(step, "a.png", "b.png")
        except tb_run.MenuClosed:
            self.fail("the menu was open")
        except Exception:
            pass  # the fake window cannot do the rest of the step

    def test_no_menu_before_means_no_check(self):
        self.assertFalse(tb_run.Runner(None, {}, {}, "out").menu_was_open)

    def feature(self):
        return tb_run.parse_feature("Feature: F\n  Scenario: S\n    Given Thunderbird is started with profile temporary\n"
                                    "    When I click \"A\"\n    And I click \"B\"\n")

    def run_with(self, outcomes):
        tries, said = [], []

        def fake(scenario, path, app, out, locale, say, labels, strings, pack, shots):
            tries.append(list(shots))
            outcome = outcomes[len(tries) - 1]
            if outcome:
                raise tb_run.MenuClosed(outcome)
            return []
        with unittest.mock.patch.object(tb_run, "run_scenario", fake), \
                unittest.mock.patch.object(tb_run, "read_strings", lambda *a: {}), \
                unittest.mock.patch.object(tb_run, "omni_of", lambda app: "omni"):
            try:
                count = tb_run.run_feature(self.feature(), "f.feature", "App.app", "out", say=said.append, labels={"x": 1})
            except tb_run.MenuClosed as e:
                count = e
        return tries, said, count

    def test_the_scenario_runs_again_once_after_a_closed_menu(self):
        tries, said, count = self.run_with(["the menu closed", None])
        self.assertEqual(len(tries), 2)
        self.assertEqual(tries[0], tries[1])  # the same file names, so the pictures are replaced
        self.assertEqual(count, 4)
        self.assertTrue(any("again" in line for line in said))

    def test_a_second_closed_menu_is_an_error(self):
        tries, said, count = self.run_with(["closed", "closed again"])
        self.assertEqual(len(tries), 2)
        self.assertIsInstance(count, tb_run.MenuClosed)


class PopupShotTests(unittest.TestCase):
    def runner(self, popup):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d))
        tb = type("TB", (), {})()
        tb.m = FakeMarionette(popup)
        tb.proc = type("Proc", (), {"pid": 4242})()
        self.fronted = []
        import tb_screen
        for name, replacement in (("require_capture", lambda: None), ("check_front", self.fronted.append)):
            original = getattr(tb_screen, name)
            setattr(tb_screen, name, replacement)
            self.addCleanup(lambda n=name, o=original: setattr(tb_screen, n, o))
        said = []
        runner = tb_run.Runner(tb, {}, {}, d, say=said.append)
        return runner, tb.m, d, said

    CROP = {"x": 400, "y": 0, "width": 620, "height": 620}
    BOX = {"x": 700, "y": 100, "width": 200, "height": 40}
    POPUP = {"x": 0, "y": 31, "scale": 2}

    def with_screen_shot(self, replacement):
        import tb_screen
        original = tb_screen.screen_shot
        tb_screen.screen_shot = replacement
        self.addCleanup(lambda: setattr(tb_screen, "screen_shot", original))

    def test_with_no_popup_the_window_is_photographed(self):
        runner, marionette, d, _ = self.runner(None)
        runner.shot(os.path.join(d, "a.png"), self.CROP, self.BOX)
        self.assertEqual(marionette.snapshots, 1)
        self.assertTrue(os.path.isfile(os.path.join(d, "a.png")))
        self.assertEqual(runner.needs_hand, [])

    def test_with_a_popup_the_screen_is_photographed_with_the_frame_in_place(self):
        calls = []
        self.with_screen_shot(lambda path, rect, scale, outline, color, line, corners=(), keep=None: calls.append((rect, scale, outline, color, line)) or (620, 620))
        runner, marionette, d, _ = self.runner(self.POPUP)
        runner.shot(os.path.join(d, "a.png"), self.CROP, self.BOX)
        self.assertEqual(marionette.snapshots, 0)
        # Thunderbird must be the front program, so that no other window is in the picture.
        self.assertEqual(self.fronted, [4242])
        rect, scale, outline, color, line = calls[0]
        self.assertEqual(rect, (400, 31, 620, 620))  # the window's place on the screen, plus the crop
        self.assertEqual(scale, 2)
        # The box is at x 700, and the crop starts at 400: 300 px in, less the 2 px gap and 6 px line.
        self.assertEqual(outline, {"x": 292, "y": 92, "width": 216, "height": 56})
        self.assertEqual((color, line), (tb_run.tb_shot.OUTLINE_COLOR, tb_run.tb_shot.OUTLINE_PX))

    def test_the_corners_that_the_crop_touches_are_squared(self):
        calls = []
        self.with_screen_shot(lambda path, rect, scale, outline, color, line, corners=(), keep=None: calls.append(list(corners)) or (620, 620))
        runner, _, d, _ = self.runner(self.POPUP)
        runner.shot(os.path.join(d, "a.png"), dict(self.CROP, x=660), self.BOX)  # top right of a 1280 x 800 window
        runner.shot(os.path.join(d, "b.png"), self.CROP, self.BOX)  # touches only the top edge
        self.assertEqual(calls, [["tr"], []])

    def test_a_shot_with_no_element_has_no_frame(self):
        calls = []
        self.with_screen_shot(lambda path, rect, scale, outline, color, line, corners=(), keep=None: calls.append(outline) or (620, 620))
        runner, _, d, _ = self.runner(self.POPUP)
        runner.shot(os.path.join(d, "a.png"), self.CROP, None)
        self.assertEqual(calls, [None])

    def test_where_no_capture_works_the_picture_is_listed_for_a_hand_made_one(self):
        def refuse(*args, **kwargs):
            raise RuntimeError("a screen capture is built only for macOS so far (#13, #14)")
        self.with_screen_shot(refuse)
        runner, marionette, d, said = self.runner(self.POPUP)
        path = os.path.join(d, "a.png")
        runner.shot(path, self.CROP, self.BOX)
        self.assertEqual(marionette.snapshots, 1)  # the picture without the menu is still saved
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(runner.needs_hand, [path])
        self.assertTrue(any("make this screenshot by hand" in line for line in said))

    def test_if_thunderbird_is_not_in_front_no_capture_is_taken(self):
        import tb_screen
        taken = []
        self.with_screen_shot(lambda *args, **kwargs: taken.append(args))
        runner, marionette, d, said = self.runner(self.POPUP)

        def cannot(pid):
            raise RuntimeError("Thunderbird is not the front program, so other windows could be in the picture")
        tb_screen.check_front = cannot  # put back by the cleanup of self.runner
        path = os.path.join(d, "a.png")
        runner.shot(path, self.CROP, self.BOX)
        self.assertEqual(taken, [])  # a picture with another program's window in it is never made
        self.assertEqual(runner.needs_hand, [path])
        self.assertTrue(os.path.isfile(path))

    def test_the_list_is_written_next_to_the_pictures(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d))
        folder = os.path.join(d, "menu", "en-US")
        os.makedirs(folder)
        said = []
        tb_run.write_needs_hand(folder, [os.path.join(folder, "01-then-after-click-appmenu.png")], d, said.append)
        with open(os.path.join(folder, "NEEDS-HAND-MADE.txt"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(os.path.join("menu", "en-US", "01-then-after-click-appmenu.png"), text)
        self.assertEqual(said, [f"1 picture to make by hand: see {os.path.join('menu', 'en-US', 'NEEDS-HAND-MADE.txt')}"])


class CommandTests(unittest.TestCase):
    def test_check_reports_a_bad_file_and_still_reads_the_rest(self):
        import tempfile
        d = tempfile.mkdtemp()
        good, broken = os.path.join(d, "good.feature"), os.path.join(d, "broken.feature")
        with open(good, "w", encoding="utf-8") as f:
            f.write(GOOD)
        with open(broken, "w", encoding="utf-8") as f:
            f.write("Feature: x\nnonsense\n")
        self.addCleanup(lambda: __import__("shutil").rmtree(d))
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tb_run.main(["check", broken, good])
        self.assertEqual(code, 1)
        self.assertIn("broken.feature:2", err.getvalue())
        self.assertIn("10 screenshots", out.getvalue())



class FieldLookupTests(unittest.TestCase):
    """The field part of LOCATE_JS, run in node with small stand-ins for page elements."""

    def field_of(self, label_has_control, sibling, control_is_id=False):
        import json
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        start = tb_run.LOCATE_JS.index("const FIELDS")
        code = tb_run.LOCATE_JS[start:tb_run.LOCATE_JS.index("function target")]
        script = code + """
const mk = (name) => ({ localName: name, matches: () => false });
const next = mk(%s);
const label = { localName: 'label', htmlFor: 'search-addons', control: %s,
                parentElement: { querySelector: () => next } };
const doc = { getElementById: (id) => id == 'filterName' ? mk('input') : null };
const got = fieldOf(label, doc);
console.log(JSON.stringify(got === null ? null : got.localName));
""" % (json.dumps(sibling), "'filterName'" if control_is_id else "mk('input')" if label_has_control else "null")
        done = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    def test_a_label_with_no_matching_id_finds_the_moz_input_search_next_to_it(self):
        self.assertEqual(self.field_of(False, "moz-input-search"), "moz-input-search")

    def test_a_label_that_has_a_control_still_uses_it(self):
        self.assertEqual(self.field_of(True, "moz-input-search"), "input")

    def test_a_xul_label_has_the_id_of_its_field_as_control(self):
        self.assertEqual(self.field_of(True, "button", control_is_id=True), "input")

    def test_a_label_next_to_a_button_is_not_a_field(self):
        self.assertIsNone(self.field_of(False, "button"))


class SecondWindowTests(unittest.TestCase):
    """A step that opens a window: the next steps work in it, and go back when it closes (#29)."""

    def runner(self, handle_lists):
        sent, lists = [], iter(handle_lists)
        last = [handle_lists[0]]

        def cmd(name, params=None):
            sent.append((name, params))
            if name == "WebDriver:GetWindowHandles":
                last[0] = next(lists, last[0])
                return last[0]
        tb = types.SimpleNamespace(m=types.SimpleNamespace(cmd=cmd, js=lambda *a: True),
                                   wait_for=lambda *a, **k: True)
        said = []
        return tb_run.Runner(tb, {}, {}, "out", say=said.append, settle=0), sent, said

    def switches(self, sent):
        return [p["handle"] for n, p in sent if n == "WebDriver:SwitchToWindow"]

    def test_a_new_window_becomes_the_current_window(self):
        runner, sent, said = self.runner([["main"], ["main", "filters"]])
        runner.remember_windows()
        self.assertTrue(runner.follow_windows(timeout=5))
        self.assertEqual(self.switches(sent), ["filters"])
        self.assertTrue(any("opened a window" in line for line in said))

    def test_no_new_window_changes_nothing(self):
        runner, sent, _ = self.runner([["main"]])
        self.assertFalse(runner.follow_windows(timeout=0))
        self.assertEqual(self.switches(sent), [])

    def test_a_closed_window_goes_back_to_the_one_before(self):
        runner, sent, said = self.runner([["main"], ["main", "filters"], ["main"]])
        runner.remember_windows()
        runner.follow_windows(timeout=5)
        self.assertTrue(runner.follow_windows(timeout=0))
        self.assertEqual(self.switches(sent), ["filters", "main"])
        self.assertTrue(any("window closed" in line for line in said))


class WindowPictureTests(unittest.TestCase):
    """The picture after a step that opens or closes a window shows the whole window (#29)."""

    def test_the_whole_window_is_taken_scaled_to_the_picture_size(self):
        import tempfile
        import tb_shot
        asked = []
        fake = FakeMarionette(None)
        original = fake.js_async

        def js_async(script, *args):
            asked.append((script, args))
            return original(script, *args)
        fake.js_async = js_async
        said = []
        with tempfile.TemporaryDirectory() as out:
            runner = tb_run.Runner(types.SimpleNamespace(m=fake), {}, {}, out, say=said.append, settle=0)
            runner.window_shot(os.path.join(out, "a.png"))
            self.assertTrue(os.path.exists(os.path.join(out, "a.png")))
        self.assertEqual(asked, [(tb_shot.WINDOW_SNAPSHOT_JS, (tb_shot.MAX_PX,))])
        self.assertIn("a.png", said[0])

    def test_a_closed_drop_down_list_is_the_target_and_needs_a_real_click(self):
        # The locator names the list, not its shown item, and marks it for a real click.
        self.assertIn("t.closest('menulist')", tb_run.LOCATE_JS)
        self.assertIn("native: role == 'click' && el.localName == 'menulist'", tb_run.LOCATE_JS)
        self.assertIn("el.openMenu(true)", tb_run.CLICK_EL_JS)  # a submenu opens by its own function


class HandsOffTests(unittest.TestCase):
    def test_a_run_tells_the_person_to_keep_hands_off_before_it_starts(self):
        import contextlib
        import io
        said = io.StringIO()
        with unittest.mock.patch.object(tb_run, "run_feature", side_effect=RuntimeError("stop here")), \
                unittest.mock.patch.object(tb_run, "read_labels", return_value={}), \
                unittest.mock.patch.object(tb_run, "omni_of", return_value="omni"), \
                unittest.mock.patch.object(tb_run, "read_feature", return_value=object()), \
                contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            code = tb_run.run_command(["--app", "A", "--out", "O", "x.feature"])
        self.assertEqual(code, 1)
        self.assertIn("Hands off the computer", said.getvalue())
        self.assertIn("in a chat with Claude too", said.getvalue())


class KeepRectsTests(unittest.TestCase):
    def runner(self, answer):
        tb = types.SimpleNamespace(m=types.SimpleNamespace(js=lambda *a: answer))
        return tb_run.Runner(tb, {}, {}, "out", say=lambda m: None)

    def test_the_window_and_the_popups_are_given_from_the_top_left_of_the_picture(self):
        answer = {"window": {"x": 0, "y": 0, "width": 880, "height": 800},
                  "popups": [{"x": 830, "y": 480, "width": 220, "height": 60}]}
        keep = self.runner(answer).keep_rects({"x": 500, "y": 300, "width": 620, "height": 600})
        self.assertEqual(keep, [(-500, -300, 880, 800), (330, 180, 220, 60)])

    def test_a_window_that_does_not_tell_gives_none(self):
        self.assertIsNone(self.runner({"x": 0, "y": 0, "scale": 1}).keep_rects({"x": 0, "y": 0, "width": 1, "height": 1}))


class NthMatchTests(unittest.TestCase):
    """A name with #N is the Nth match on the page, and a field with no label follows a list (#31)."""

    def asked(self, text, role="click"):
        calls = []

        def js(script, *args):
            if script == tb_run.LOCATE_JS:
                calls.append(args)
                return {"x": 1, "y": 1, "width": 1, "height": 1, "matches": 3, "id": "x", "others": []}
            return None
        tb = types.SimpleNamespace(m=types.SimpleNamespace(js=js))
        runner = tb_run.Runner(tb, {"+": [("add", "label")], "contains": [("op", None)]}, {("add", "label"): "+"},
                               "out", say=lambda m: None)
        runner.locate(text, role)
        return calls[0]

    def test_a_number_after_a_hash_picks_the_nth_match(self):
        ids, role, menu_ids, texts, nth = self.asked("+ #2")
        self.assertEqual((texts, nth), (["+"], 2))

    def test_no_number_is_the_first_match(self):
        self.assertEqual(self.asked("+")[4], 1)

    def test_a_label_that_ends_with_a_hash_and_no_number_is_a_label(self):
        # "Item #" has no number: the text stays as it is.
        with self.assertRaises(LookupError):
            self.asked("Item #", "field")

    def test_the_script_finds_a_field_by_the_list_before_it(self):
        self.assertIn("said.has(list.getAttribute('label'))", tb_run.LOCATE_JS)
        self.assertIn("if (nth > 1) found.unshift(...found.splice(nth - 1, 1));", tb_run.LOCATE_JS)

    def test_a_text_link_counts_as_clickable(self):
        self.assertIn(".text-link", tb_run.LOCATE_JS)  # See execution order in Filter Rules (#31)

    def test_a_click_that_opens_nothing_costs_one_and_a_half_seconds(self):
        source = open(tb_run.__file__, encoding="utf-8").read()
        self.assertIn("timeout=1.5 if kind in", source)
        self.assertNotIn("follow_windows(timeout=10)", source)
        self.assertNotIn("follow_windows(timeout=2)", source)

    def test_the_buttons_of_a_dialog_are_asked_of_the_dialog(self):
        self.assertIn("dlg.getButton(kind)", tb_run.LOCATE_JS)

    def test_an_item_of_a_closed_list_counts_only_if_the_list_shows_it(self):
        self.assertIn("return list && list.selectedItem == t ? list : null;", tb_run.LOCATE_JS)


class ClosedWindowTests(unittest.TestCase):
    def runner(self, js):
        return tb_run.Runner(types.SimpleNamespace(m=types.SimpleNamespace(js=js)), {}, {}, "out", say=lambda m: None)

    def test_a_question_to_a_window_that_has_gone_means_no_popup(self):
        def js(script, *args):
            raise RuntimeError("WebDriver:ExecuteScript: Browsing context has been discarded")
        self.assertFalse(self.runner(js).popup_open())

    def test_another_error_is_not_hidden(self):
        def js(script, *args):
            raise RuntimeError("something else")
        with self.assertRaisesRegex(RuntimeError, "something else"):
            self.runner(js).popup_open()

    def test_an_open_popup_is_true(self):
        self.assertTrue(self.runner(lambda *a: {"x": 0, "y": 0, "scale": 1}).popup_open())


class WindowStepTests(unittest.TestCase):
    def test_a_picture_of_the_window_is_a_step(self):
        feature = tb_run.parse_feature(
            "Feature: F\n  Scenario: S\n    Given Thunderbird is started with profile temporary\n"
            "    When I take a picture of the whole window\n    And I take a picture of the window\n")
        kinds = [(s.kind, s.args) for s in feature.scenarios[0].steps]
        self.assertEqual(kinds[1:], [("window", ()), ("window", ())])

    def test_its_pictures_are_named_window(self):
        feature = tb_run.parse_feature(
            "Feature: F\n  Scenario: S\n    Given Thunderbird is started with profile temporary\n"
            "    When I take a picture of the window\n")
        names = [os.path.basename(n) for n, _ in tb_run.shot_plan(feature, "f.feature")]
        self.assertEqual(names, ["01-before-window.png", "01-then-after-window.png"])

    def test_after_a_click_the_windows_are_looked_at_before_any_question_to_the_old_window(self):
        # While a prompt window is open, a question to the old window waits for ever.
        source = open(tb_run.__file__, encoding="utf-8").read()
        body = source[source.index("        changed = self.follow_windows("):source.index("        if changed:")]
        self.assertNotIn("popup_open", body)
        self.assertNotIn("m.js", body)



class InspectTests(unittest.TestCase):
    """`inspect` lists names with how a step finds them (#32)."""

    def runner(self, found):
        class M:
            def js(self, script, *args):
                return found.get(args[3][0]) if len(args) > 3 else None
        class TB:
            m = M()
        class R:
            tb = TB()
        return R()

    def test_found_and_not_found(self):
        items = [
            {"text": "OK", "tag": "button", "id": "", "cls": "", "pointer": True},
            {"text": "See execution order", "tag": "label", "id": "x", "cls": "text-link", "pointer": True},
            {"text": "Plain text", "tag": "label", "id": "", "cls": "", "pointer": False},
        ]
        lines = tb_run.inspect_lines(self.runner({"OK": {"a": 1}}), items)
        self.assertEqual(len(lines), 2)
        self.assertIn("click", lines[0])
        self.assertIn("LOOKS CLICKABLE, NOT FOUND", lines[1])

    def test_inspect_needs_app_and_file(self):
        with self.assertRaises(SystemExit):
            tb_run.inspect_command(["only.feature"])

if __name__ == "__main__":
    unittest.main()
