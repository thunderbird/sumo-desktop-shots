# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for md_to_feature.py. They need no Thunderbird, no GitHub and no clipboard."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import md_to_feature as m  # noqa: E402
import tb_run  # noqa: E402

LIST = """\
Steps for the article:

1. Click {button Address Book}.
2. Click {button New Contact}.
3. Type "Jane" in the {pref First name} field.
4. Press {key Ctrl}+{key 2}.
5. Choose {menu Settings} from the {menu Tools} menu.
6. Click {menu ☰}, then {menu Settings}.

Some words after the list.
"""


class Conversion(unittest.TestCase):
    def steps(self, text):
        return m.steps_of(m.items(f"1. {text}")[0])

    def test_each_kind_of_step(self):
        self.assertEqual(self.steps("Click {button Save}."), ["I click {button Save}"])
        self.assertEqual(self.steps('Type "Jane" in the {pref First name} field.'), ['I type "Jane" into {pref First name}'])
        self.assertEqual(self.steps("Press {key Ctrl}+{key 2}."), ["I press {key Ctrl}+{key 2}"])
        self.assertEqual(self.steps("Press {key Ctrl+2}"), ["I press {key Ctrl+2}"])
        self.assertEqual(self.steps("Choose {menu Settings} from the {menu Tools} menu."),
                         ["I choose {menu Settings} from the {menu Tools} menu"])

    def test_a_folder_or_account_click(self):
        self.assertEqual(self.steps("Click {folder ACCOUNT}."), ["I click {folder ACCOUNT}"])
        self.assertEqual(self.steps("Click {folder ACCOUNT 2}"), ["I click {folder ACCOUNT 2}"])
        self.assertEqual(self.steps("{folder Local Folders}"), ["I click {folder Local Folders}"])

    def test_a_chain_of_clicks_is_one_step_each(self):
        self.assertEqual(self.steps("Click {menu ☰}, then {menu Settings}."), ["I click {menu ☰}", "I click {menu Settings}"])
        self.assertEqual(self.steps("Click {menu ☰} > {menu Settings}"), ["I click {menu ☰}", "I click {menu Settings}"])
        self.assertEqual(self.steps("Click {menu ☰} and then {menu Settings}"), ["I click {menu ☰}", "I click {menu Settings}"])

    def test_small_words_and_markdown_do_not_matter(self):
        self.assertEqual(self.steps("Click the {button Save} button."), ["I click {button Save}"])
        self.assertEqual(self.steps("Then **click** `{button Save}`."), ["I click {button Save}"])
        self.assertEqual(self.steps("click {button Save}"), ["I click {button Save}"])

    def test_quoted_labels_work(self):
        self.assertEqual(self.steps('Click "Address Book".'), ['I click "Address Book"'])

    def test_a_sentence_that_is_not_a_step_gives_nothing(self):
        for text in ("Thunderbird opens the editor.", "Click Save.", "Click {button Save} to finish the contact.",
                     "Type Jane in {pref First name}."):
            self.assertEqual(self.steps(text), [], text)

    def test_only_numbered_items_count(self):
        self.assertEqual(len(m.items(LIST)), 6)
        self.assertEqual(m.items("- Click {button A}\n* Click {button B}\nClick {button C}\n"), [])

    def test_numbers_with_a_bracket_and_indent_work(self):
        self.assertEqual(m.items("  1) Click {button A}\n  2. Click {button B}"), ["Click {button A}", "Click {button B}"])


class FeatureText(unittest.TestCase):
    def test_the_whole_example_makes_a_valid_feature(self):
        text, count, todo = m.feature_text(LIST)
        self.assertEqual((count, todo), (7, 0))
        feature = tb_run.parse_feature(text)
        steps = feature.scenarios[0].steps
        self.assertEqual([s.kind for s in steps],
                         ["start", "click", "click", "type", "press", "choose", "click", "click"])
        self.assertEqual(steps[4].args, ("Ctrl+2",))
        self.assertEqual(steps[6].args, ("AppMenu",))

    def test_the_first_step_is_when_and_the_others_are_and(self):
        text, _, _ = m.feature_text(LIST)
        lines = [l.strip() for l in text.splitlines()]
        self.assertTrue(lines[3].startswith("When "))
        self.assertTrue(all(l.startswith("And ") for l in lines[4:]))

    def test_an_item_that_is_not_a_step_becomes_a_todo_comment_in_place(self):
        text, count, todo = m.feature_text("1. Click {button A}.\n2. Wait a little.\n3. Click {button B}.\n")
        self.assertEqual((count, todo), (2, 1))
        self.assertIn("    # TODO: item 2 is not a step like these: Wait a little", text)
        self.assertLess(text.index("button A"), text.index("TODO"))
        self.assertLess(text.index("TODO"), text.index("button B"))
        tb_run.parse_feature(text)  # a comment does not break the file

    def test_the_profile_and_name(self):
        text, _, _ = m.feature_text("1. Click {button A}.\n", profile="nemo-esr", name="Contacts")
        self.assertIn("Feature: Contacts", text)
        self.assertIn('Given Thunderbird is started with profile "nemo-esr"', text)
        self.assertEqual(tb_run.parse_feature(text).scenarios[0].steps[0].args, ("nemo-esr",))
        self.assertIn("with profile temporary\n", m.feature_text("1. Click {button A}.\n")[0])


class WindowPicture(unittest.TestCase):
    def test_take_a_picture_of_the_window_is_a_step(self):
        for text in ("Take a picture of the whole window", "Take a screenshot of the window."):
            self.assertEqual(m.steps_of(m.items(f"1. {text}")[0]),
                             ["I take a picture of the window"])

    def test_the_file_checks_with_the_runner(self):
        text, count, todo = m.feature_text("1. Click {button OK}\n2. Take a picture of the whole window\n")
        self.assertEqual((count, todo), (2, 0))
        tb_run.parse_feature(text)


class Sources(unittest.TestCase):
    def test_issue_references(self):
        self.assertEqual(m.issue_api_path("thunderbird/sumo-desktop-shots#12"), "repos/thunderbird/sumo-desktop-shots/issues/12")
        self.assertEqual(m.issue_api_path("https://github.com/thunderbird/sumo-desktop-shots/issues/12"),
                         "repos/thunderbird/sumo-desktop-shots/issues/12")
        self.assertEqual(m.issue_api_path("https://github.com/thunderbird/sumo-desktop-shots/issues/12#issuecomment-7466726273"),
                         "repos/thunderbird/sumo-desktop-shots/issues/comments/7466726273")
        with self.assertRaisesRegex(ValueError, "not an issue"):
            m.issue_api_path("12")

    def test_the_clipboard_command_for_each_system(self):
        self.assertEqual(m.clipboard_command("darwin"), ["pbpaste"])
        self.assertEqual(m.clipboard_command("win32")[0], "powershell")
        self.assertEqual(m.clipboard_command("linux")[0], "wl-paste")

    def fake(self, out="", code=0, err=""):
        calls = []

        def run(command, **kw):
            calls.append(command)
            return subprocess.CompletedProcess(command, code, out, err)
        return run, calls

    def test_an_issue_comment_is_read_with_gh(self):
        run, calls = self.fake("1. Click {button A}.\n")
        text = m.read_source({"--issue": "https://github.com/o/r/issues/3#issuecomment-9"}, run)
        self.assertEqual(text, "1. Click {button A}.\n")
        self.assertEqual(calls, [["gh", "api", "repos/o/r/issues/comments/9", "--jq", ".body"]])

    def test_the_clipboard_is_read(self):
        run, calls = self.fake("1. Click {button A}.\n")
        self.assertEqual(m.read_source({"--clipboard": True}, run), "1. Click {button A}.\n")
        self.assertEqual(calls, [m.clipboard_command()])

    def test_a_failed_command_says_why(self):
        run, _ = self.fake(code=1, err="not logged in")
        with self.assertRaisesRegex(ValueError, "gh could not read the issue: not logged in"):
            m.read_source({"--issue": "o/r#3"}, run)

    def test_one_source_only(self):
        for options in ({}, {"--file": "a", "--clipboard": True}):
            with self.assertRaisesRegex(ValueError, "give one of"):
                m.read_source(options)


class Main(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.dir))
        self.md = os.path.join(self.dir, "steps.md")
        with open(self.md, "w", encoding="utf-8") as f:
            f.write(LIST)
        self.out = os.path.join(self.dir, "out.feature")

    def run_main(self, *args):
        said = []
        m.main(list(args), say=said.append)
        return said

    def test_a_file_becomes_a_feature_file(self):
        said = self.run_main("--file", self.md, "--out", self.out, "--profile", "nemo-esr")
        self.assertEqual(said, [f"wrote {self.out}: 7 steps"])
        feature = tb_run.read_feature(self.out)
        self.assertEqual(feature.scenarios[0].steps[0].args, ("nemo-esr",))

    def test_an_existing_file_is_not_replaced_without_force(self):
        self.run_main("--file", self.md, "--out", self.out)
        with self.assertRaises(SystemExit) as e:
            self.run_main("--file", self.md, "--out", self.out)
        self.assertIn("use --force", str(e.exception))
        self.run_main("--file", self.md, "--out", self.out, "--force")

    def test_a_list_with_no_step_writes_nothing(self):
        with open(self.md, "w", encoding="utf-8") as f:
            f.write("1. Wait.\n")
        with self.assertRaises(SystemExit) as e:
            self.run_main("--file", self.md, "--out", self.out)
        self.assertIn("nothing to write", str(e.exception))
        self.assertFalse(os.path.exists(self.out))

    def test_a_bad_shortcut_is_reported_and_nothing_is_written(self):
        with open(self.md, "w", encoding="utf-8") as f:
            f.write("1. Click {button A}.\n2. Press {key Ctrl+Hello}.\n")
        with self.assertRaises(SystemExit) as e:
            self.run_main("--file", self.md, "--out", self.out)
        self.assertIn("Hello", str(e.exception))
        self.assertFalse(os.path.exists(self.out))

    def test_todo_items_are_counted_in_the_message(self):
        with open(self.md, "w", encoding="utf-8") as f:
            f.write("1. Click {button A}.\n2. Wait.\n")
        said = self.run_main("--file", self.md, "--out", self.out)
        self.assertEqual(said, [f"wrote {self.out}: 1 steps, 1 items to fix by hand (search for TODO)"])



class EscapedHashTests(unittest.TestCase):
    """A backslash before # keeps GitHub from linking #2 as an issue (#32)."""

    def test_escaped_hash_is_read_as_hash(self):
        self.assertEqual(m.items("1. Click {menu Subject \\#2}, then {menu From}\n2. Type \"a\" in the \"contains \\#2\" field\n"),
                         ["Click {menu Subject #2}, then {menu From}", 'Type "a" in the "contains #2" field'])

class OneListTests(unittest.TestCase):
    """One list in one file or comment, not more (#32)."""

    def test_two_lists_are_an_error(self):
        with self.assertRaises(ValueError) as e:
            m.items("Filter 1\n1. Click {button A}\n2. Click {button B}\n\nFilter 2\n1. Click {button C}\n")
        self.assertIn("more than one", str(e.exception))

    def test_one_list_is_fine(self):
        self.assertEqual(m.items("Title\n1. Click {button A}\n2. Click {button B}\n"),
                         ["Click {button A}", "Click {button B}"])

if __name__ == "__main__":
    unittest.main()
