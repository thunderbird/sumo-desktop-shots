# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for tb_record.py (#9). Standard library only, and no Thunderbird.

    python3 test_tb_record.py

Watching a person use the real window was tested by hand against Thunderbird
153.6.0; see #9. This file tests what turns events into a .feature file, the
loop that collects them, and the command's refusals.
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tb_record  # noqa: E402
import tb_run  # noqa: E402

LABELS = {"Address Book": [("addressbook-label", None)], "New Contact": [("books-pane-create-contact-button", None)],
          "First name": [("vcard-n-firstname", None)], "Save": [("save", None)], "Spaces Toolbar": [("spaces", "aria-label")]}
STRINGS = {("books-pane-create-contact-button", None): "New Contact", ("vcard-n-firstname", None): "First name",
           ("spaces", "aria-label"): "Spaces Toolbar", ("addressbook-label", None): "Address Book"}


def click(words=(), ids=(), parents=(), tag="button"):
    return {"kind": "click", "words": list(words), "ids": list(ids), "parents": list(parents), "tag": tag}


def typed(value, field="first", words=(), ids=(), secret=False):
    return {"kind": "type", "value": value, "secret": secret, "key": field,
            "labels": [{"words": list(words), "ids": list(ids), "parents": [], "tag": "label"}]}


class StepTests(unittest.TestCase):
    def steps(self, events):
        return tb_record.build_steps(events, LABELS, STRINGS)

    def test_a_click_uses_the_english_text(self):
        self.assertEqual(self.steps([click(words=["Address Book"])]), [([], 'I click "Address Book"')])

    def test_a_string_id_gives_the_english_text_in_any_language(self):
        event = click(words=["Neuer Kontakt"], ids=["books-pane-create-contact-button"])
        self.assertEqual(self.steps([event])[0][1], 'I click "New Contact"')

    def test_a_parent_id_is_used_only_when_the_element_has_no_text(self):
        self.assertEqual(self.steps([click(words=["Address Book"], parents=["spaces"])])[0][1], 'I click "Address Book"')
        self.assertEqual(self.steps([click(parents=["spaces"])])[0][1], 'I click "Spaces Toolbar"')

    def test_an_unknown_label_gets_a_todo(self):
        comments, text = self.steps([click(words=["Neuer Kontakt"])])[0]
        self.assertEqual(text, 'I click "Neuer Kontakt"')
        self.assertTrue(comments[0].startswith("TODO"))

    def test_keystrokes_in_one_field_become_one_step(self):
        events = [typed("J", words=["First name"]), typed("Ja", words=["First name"]), typed("Jane", words=["First name"])]
        self.assertEqual(self.steps(events), [([], 'I type "Jane" into "First name"')])

    def test_two_fields_are_two_steps(self):
        events = [typed("Jane", "a", ["First name"]), typed("Doe", "b", ["Save"])]
        self.assertEqual(len(self.steps(events)), 2)

    def test_a_password_is_never_written(self):
        comments, text = self.steps([typed("hunter2", words=["First name"], secret=True)])[0]
        self.assertEqual(text, 'I type "<redacted>" into "First name"')
        self.assertNotIn("hunter2", text + "".join(comments))
        self.assertTrue(any("password" in c for c in comments))

    def test_a_field_that_was_cleared_again_is_dropped(self):
        self.assertEqual(self.steps([typed("J", words=["First name"]), typed("", words=["First name"])]), [])

    def test_keys(self):
        self.assertEqual(self.steps([{"kind": "key", "key": "Enter"}]), [([], 'I press "Enter"')])

    def test_shortcuts_use_the_key_not_the_character(self):
        cases = ({"key": "2", "code": "Digit2", "ctrl": True}, "Ctrl+2"), ({"key": "K", "code": "KeyK", "meta": True, "shift": True}, "Cmd+Shift+K"), \
            ({"key": "å", "code": "KeyA", "alt": True}, "Alt+A"), ({"key": "ArrowUp", "ctrl": True}, "Ctrl+Up"), \
            ({"key": "F5"}, "F5"), ({"key": " ", "ctrl": True}, "Ctrl+Space")
        for event, spec in cases:
            with self.subTest(spec):
                self.assertEqual(tb_record.key_spec(dict(event, kind="key")), spec)
                self.assertEqual(self.steps([dict(event, kind="key")]), [([], f'I press "{spec}"')])

    def test_a_key_that_is_no_step_is_dropped(self):
        self.assertEqual(self.steps([{"kind": "key", "key": "Hyper", "ctrl": True, "code": ""}]), [])

    def test_quotes_are_escaped(self):
        self.assertEqual(tb_record.quote('Say "hi" \\'), '"Say \\"hi\\" \\\\"')
        text = tb_record.feature_text("A", "temporary", [([], 'I click ' + tb_record.quote('A "b" c'))])
        self.assertEqual(tb_run.parse_feature(text).scenarios[0].steps[1].args, ('A "b" c',))


class FileTests(unittest.TestCase):
    def test_the_file_reads_back_through_the_runner(self):
        steps = [([], 'I click "Address Book"'), (["TODO: check"], 'I type "Jane" into "First name"'), ([], 'I press "Enter"')]
        text = tb_record.feature_text("Create a contact", "temporary", steps, today="2026-12-05")
        feature = tb_run.parse_feature(text)
        self.assertEqual([s.kind for s in feature.scenarios[0].steps], ["start", "click", "type", "press"])
        self.assertIn("When I click", text)
        self.assertIn("And I type", text)

    def test_a_profile_name_with_a_space_is_quoted(self):
        text = tb_record.feature_text("A", "my profile", [([], 'I click "x"')])
        self.assertEqual(tb_run.parse_feature(text).scenarios[0].steps[0].args, ("my profile",))

    def test_nothing_recorded_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "nothing was recorded"):
            tb_record.feature_text("A", "temporary", [])


class FakeTb:
    """A Thunderbird whose window answers from a list of batches or errors."""

    def __init__(self, answers, alive=True):
        self.answers = list(answers)
        self.m = self
        self.proc = type("P", (), {"poll": lambda s: None if alive else 0})()

    def js(self, script):
        answer = self.answers.pop(0) if self.answers else OSError("closed")
        if isinstance(answer, Exception):
            raise answer
        return answer


class LoopTests(unittest.TestCase):
    def test_events_are_collected_until_the_window_closes(self):
        tb = FakeTb([[{"kind": "key", "key": "Enter"}], [], [{"kind": "key", "key": "Escape"}]])
        events = tb_record.record(tb, poll=0, say=lambda m: None)
        self.assertEqual([e["key"] for e in events], ["Enter", "Escape"])

    def test_the_deadline_ends_the_recording(self):
        tb = FakeTb([[] for _ in range(1000)])
        self.assertEqual(tb_record.record(tb, poll=0, deadline=0, say=lambda m: None), [])

    def test_a_window_that_stops_answering_ends_it_when_the_program_exited(self):
        tb = FakeTb([RuntimeError("gone")], alive=False)
        self.assertEqual(tb_record.record(tb, poll=0, say=lambda m: None), [])

    def test_a_script_error_that_repeats_is_raised(self):
        tb = FakeTb([RuntimeError("bug")] * 5)
        with self.assertRaisesRegex(RuntimeError, "bug"):
            tb_record.record(tb, poll=0, say=lambda m: None)

    def test_one_script_error_is_survived(self):
        tb = FakeTb([RuntimeError("once"), [{"kind": "key", "key": "Enter"}]])
        self.assertEqual(len(tb_record.record(tb, poll=0, say=lambda m: None)), 1)


class CommandTests(unittest.TestCase):
    def test_an_existing_file_is_not_replaced(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d))
        path = os.path.join(d, "a.feature")
        with open(path, "w") as f:
            f.write("keep me")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = tb_record.main(["--app", "/nowhere", "--out", path])
        self.assertEqual(code, 1)
        self.assertIn("use --force", err.getvalue())
        with open(path) as f:
            self.assertEqual(f.read(), "keep me")

    def test_missing_options_print_the_help(self):
        with self.assertRaises(SystemExit):
            tb_record.main(["--out", "x.feature"])


if __name__ == "__main__":
    unittest.main()
