# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Tests for kb_post.py. They need no Thunderbird and no GitHub: a fake runner makes the
pictures, and a fake `gh` answers."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stderr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kb_post as k  # noqa: E402
import tb_run  # noqa: E402
import tb_screen  # noqa: E402

COMMENT = """Folder Pane Views screenshot steps:
1. Click {menu ☰}
2. Click {menu View}
3. Click {menu Folders}
"""
URL = "https://github.com/thunderbird/knowledgebase-issues/issues/275#issuecomment-1"


def png(value):
    return tb_screen.write_png(2, 2, 3, [bytearray([value] * 6)] * 2)


class Names(unittest.TestCase):
    def test_the_title_is_the_first_line_that_is_not_an_item(self):
        self.assertEqual(k.feature_title(COMMENT), "Folder Pane Views screenshot steps")
        self.assertEqual(k.feature_title("## **Open Settings**:\n1. Click {menu ☰}"), "Open Settings")
        self.assertEqual(k.feature_title("1. Click {menu ☰}\n"), "Steps from a list")

    def test_a_closing_screenshot_steps_is_dropped_from_names(self):
        self.assertEqual(k.short_title("Folder Pane Views screenshot steps"), "Folder Pane Views")
        self.assertEqual(k.short_title("Create a contact steps"), "Create a contact")
        self.assertEqual(k.short_title("Steps"), "Steps")

    def test_an_issue_or_a_comment_link_gives_the_issue(self):
        self.assertEqual(k.source_issue(URL), ("thunderbird/knowledgebase-issues", 275))
        self.assertEqual(k.source_issue("thunderbird/knowledgebase-issues#9"), ("thunderbird/knowledgebase-issues", 9))
        with self.assertRaises(ValueError):
            k.source_issue("nonsense")

    def test_release_tags_name_the_repo_the_issue_the_title_and_the_locale(self):
        self.assertEqual(k.release_tag("thunderbird/knowledgebase-issues", 275, "Folder Pane Views screenshot steps", "en-US"),
                         "knowledgebase-issues-275-folder-pane-views")
        self.assertEqual(k.release_tag("thunderbird/knowledgebase-issues", 275, "Folder Pane Views screenshot steps", "de"),
                         "knowledgebase-issues-275-folder-pane-views-de")

    def test_a_picture_name_ends_in_a_hash_of_the_picture(self):
        a = k.asset_name("de", "x/03-before-click-folders.png", png(1))
        self.assertTrue(a.startswith("de-03-before-click-folders-") and a.endswith(".png"))
        self.assertEqual(a, k.asset_name("de", "03-before-click-folders.png", png(1)))
        self.assertNotEqual(a, k.asset_name("de", "03-before-click-folders.png", png(2)))


class CommentText(unittest.TestCase):
    def test_the_comment_has_the_file_the_releases_and_the_last_pictures(self):
        results = [{"locale": "en-US", "tag": "t-1", "before": "en-US-03-b-aaaa1111.png", "after": "en-US-03-a-bbbb2222.png",
                    "command": "uv run tb_run.py run --app Thunderbird.app --out shots x.feature"},
                   {"locale": "de", "tag": "t-1-de", "before": "de-03-b-cccc3333.png", "after": "de-03-a-dddd4444.png",
                    "command": "uv run tb_run.py run --app Thunderbird.app --out shots --locale de x.feature"}]
        text = k.comment_text(URL, "Folder Pane Views", "Feature: F\n", "161.0", results, "Click {menu Folders}")
        self.assertIn(URL, text)
        self.assertIn("```gherkin\nFeature: F\n```", text)
        self.assertIn("Thunderbird 161.0, in en-US and de", text)
        self.assertIn("releases/tag/t-1\n", text)
        self.assertIn("releases/tag/t-1-de\n", text)
        self.assertIn("releases/download/t-1/en-US-03-b-aaaa1111.png", text)
        self.assertIn("releases/download/t-1-de/de-03-a-dddd4444.png", text)
        self.assertIn("Last step, **Click {menu Folders}**", text)
        self.assertIn("--locale de x.feature", text)

    def test_the_last_step_has_no_i_and_keeps_its_markup_case(self):
        feature = tb_run.parse_feature("Feature: F\n  Scenario: S\n    Given Thunderbird is started with profile temporary\n"
                                       "    When I click {menu ☰}\n    And I click {menu Folders}\n")
        self.assertEqual(k.last_step_text(feature), "Click {menu Folders}")


class FakeGh:
    """Records the gh commands. `existing` is the assets of a release that already exists, or None."""

    def __init__(self, comment=COMMENT, existing=None):
        self.calls, self.comment, self.existing = [], comment, existing

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        if command[:2] == ["gh", "api"]:
            return subprocess.CompletedProcess(command, 0, self.comment, "")
        if command[:3] == ["gh", "release", "view"]:
            if self.existing is None:
                return subprocess.CompletedProcess(command, 1, "", "release not found")
            return subprocess.CompletedProcess(command, 0, "\n".join(self.existing), "")
        if command[:3] == ["gh", "issue", "comment"]:
            return subprocess.CompletedProcess(command, 0, "https://example.test/comment\n", "")
        return subprocess.CompletedProcess(command, 0, "", "")

    def of(self, *prefix):
        return [c for c in self.calls if c[:len(prefix)] == list(prefix)]


class Publish(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.dir))
        self.files = []
        for name in ("de-01-a-11111111.png", "x.feature"):
            path = os.path.join(self.dir, name)
            with open(path, "wb") as f:
                f.write(b"x")
            self.files.append((path, name))

    def test_a_new_release_is_created_with_the_files(self):
        gh = FakeGh()
        k.publish_release("tag-1", "Title", self.files, gh, notes="n")
        create = gh.of("gh", "release", "create")[0]
        self.assertEqual(create[3], "tag-1")
        self.assertTrue(all(path in create for path, _ in self.files))
        self.assertIn("--title", create)

    def test_an_existing_release_loses_the_old_pictures_and_gets_the_new_files(self):
        gh = FakeGh(existing=["de-01-a-00000000.png", "de-01-a-11111111.png", "x.feature"])
        k.publish_release("tag-1", "Title", self.files, gh)
        deleted = [c[4] for c in gh.of("gh", "release", "delete-asset")]
        self.assertEqual(deleted, ["de-01-a-00000000.png"])  # the new name stays, the .feature file stays
        self.assertEqual(len(gh.of("gh", "release", "upload")), 1)
        self.assertIn("--clobber", gh.of("gh", "release", "upload")[0])
        self.assertEqual(gh.of("gh", "release", "create"), [])

    def test_a_gh_error_is_reported(self):
        def failing(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "no way")
        with self.assertRaises(RuntimeError) as e:
            k.publish_release("tag-1", "Title", self.files, failing)
        self.assertIn("no way", str(e.exception))


class Main(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.work))
        self.said, self.runs = [], []
        patcher = unittest.mock.patch.object(k.tb_shot, "version_of", lambda app: "161.0")
        patcher.start()
        self.addCleanup(patcher.stop)

    def runner(self, feature, path, app, out, locale="en-US", say=print, labels=None):
        """Makes the pictures that the real runner would make, with a different picture for each locale."""
        self.runs.append(locale)
        for name, _ in tb_run.shot_plan(feature, path, locale):
            full = os.path.join(out, name)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(png(len(self.runs) * 10 + len(name) % 7))

    def main(self, gh, *extra, comment=None):
        argv = ["--from", URL, "--app", "App.app", "--profile", "nemo-monthly", "--work", self.work, *extra]
        return k.main(argv, run=gh, say=self.said.append, runner=self.runner)

    def test_one_command_runs_both_locales_makes_two_releases_and_posts_one_comment(self):
        gh = FakeGh()
        self.assertEqual(self.main(gh), 0)
        self.assertEqual(self.runs, ["en-US", "de"])
        creates = gh.of("gh", "release", "create")
        self.assertEqual([c[3] for c in creates], ["knowledgebase-issues-275-folder-pane-views",
                                                   "knowledgebase-issues-275-folder-pane-views-de"])
        # Each release has 6 pictures and the .feature file.
        self.assertEqual(sum(1 for a in creates[0] if a.endswith(".png")), 6)
        self.assertTrue(any(a.endswith("folder-pane-views.feature") for a in creates[0]))
        comments = gh.of("gh", "issue", "comment")
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0][3:5], ["275", "--repo"])
        self.assertEqual(comments[0][5], "thunderbird/knowledgebase-issues")
        body = comments[0][comments[0].index("--body") + 1]
        self.assertIn("03-before-click-folders", body)
        self.assertIn("releases/tag/knowledgebase-issues-275-folder-pane-views-de", body)
        self.assertIn('Given Thunderbird is started with profile "nemo-monthly"', body)
        self.assertTrue(any("comment: https://example.test/comment" in line for line in self.said))

    def test_to_posts_on_another_issue(self):
        gh = FakeGh()
        self.assertEqual(self.main(gh, "--to", "thunderbird/sumo-desktop-shots#8"), 0)
        comment = gh.of("gh", "issue", "comment")[0]
        self.assertEqual(comment[3], "8")
        self.assertEqual(comment[5], "thunderbird/sumo-desktop-shots")

    def test_a_dry_run_makes_no_release_and_posts_nothing(self):
        gh = FakeGh()
        self.assertEqual(self.main(gh, "--dry-run"), 0)
        self.assertEqual(self.runs, ["en-US", "de"])  # Thunderbird still runs
        self.assertEqual(gh.of("gh", "release"), [])
        self.assertEqual(gh.of("gh", "issue"), [])
        self.assertTrue(any("Last step, **Click {menu Folders}**" in line for line in self.said))

    def test_one_locale_can_be_chosen(self):
        gh = FakeGh()
        self.assertEqual(self.main(gh, "--locales", "de"), 0)
        self.assertEqual(self.runs, ["de"])
        self.assertEqual(len(gh.of("gh", "release", "create")), 1)

    def test_an_item_that_is_not_a_step_stops_everything_before_thunderbird_starts(self):
        gh = FakeGh(comment="Title:\n1. Click {menu ☰}\n2. Click on nemo\n")
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.main(gh), 1)
        self.assertEqual(self.runs, [])
        self.assertIn("TODO", err.getvalue())
        self.assertIn("--allow-todo", err.getvalue())
        self.assertEqual(gh.of("gh", "release"), [])

    def test_allow_todo_runs_the_other_steps(self):
        gh = FakeGh(comment="Title:\n1. Click {menu ☰}\n2. Click on nemo\n3. Click {menu View}\n")
        self.assertEqual(self.main(gh, "--allow-todo", "--dry-run"), 0)
        self.assertEqual(self.runs, ["en-US", "de"])

    def test_a_failed_run_posts_nothing(self):
        def failing(*args, **kwargs):
            raise RuntimeError("the menu closed twice")
        gh = FakeGh()
        err = io.StringIO()
        with redirect_stderr(err):
            code = k.main(["--from", URL, "--app", "App.app", "--profile", "p", "--work", self.work],
                          run=gh, say=self.said.append, runner=failing)
        self.assertEqual(code, 1)
        self.assertIn("the menu closed twice", err.getvalue())
        self.assertEqual(gh.of("gh", "release"), [])
        self.assertEqual(gh.of("gh", "issue"), [])

    def test_missing_options_are_reported(self):
        err = io.StringIO()
        with redirect_stderr(err), unittest.mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(k.main(["--from", URL], run=FakeGh(), say=self.said.append, runner=self.runner), 1)
        self.assertIn("--app", err.getvalue())

    def test_the_app_and_the_profile_can_come_from_the_environment(self):
        gh = FakeGh()
        with unittest.mock.patch.dict(os.environ, {"TB_APP": "App.app", "TB_PROFILE": "nemo-monthly"}):
            code = k.main(["--from", URL, "--work", self.work, "--dry-run"], run=gh, say=self.said.append, runner=self.runner)
        self.assertEqual(code, 0)

    def test_an_unknown_option_is_reported(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(k.main(["--nope"], run=FakeGh(), say=self.said.append, runner=self.runner), 1)
        self.assertIn("not an option", err.getvalue())


if __name__ == "__main__":
    unittest.main()
