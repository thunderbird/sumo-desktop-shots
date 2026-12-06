# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for tb_run.py (#8). Standard library only, and no Thunderbird.

    python3 test_tb_run.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tb_run  # noqa: E402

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

    def test_the_line_number_is_right(self):
        with self.assertRaisesRegex(tb_run.FeatureError, r"x\.feature:6: "):
            tb_run.parse_feature(GOOD.replace('I click "New Contact"', "I tap"), "x.feature")


class PlanTests(unittest.TestCase):
    def test_each_step_has_a_before_and_an_after(self):
        feature = tb_run.parse_feature(GOOD)
        plan = tb_run.shot_plan(feature, "tests/create-contact.feature")
        names = [name for name, _ in plan]
        self.assertEqual(len(names), 10)  # five steps after the start
        self.assertEqual(names[0], os.path.join("create-contact", "en-US", "01-before-click-address-book.png"))
        self.assertEqual(names[1], os.path.join("create-contact", "en-US", "01-after-click-address-book.png"))
        self.assertEqual(names[-1], os.path.join("create-contact", "en-US", "05-after-choose-settings.png"))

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


if __name__ == "__main__":
    unittest.main()
