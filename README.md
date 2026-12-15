# sumo-desktop-shots

Screenshots of Thunderbird desktop settings for SUMO (support.mozilla.org) articles.
Moved out of [thunderbird/sumo-linter](https://github.com/thunderbird/sumo-linter),
where `tools/checklist/` held it. History is kept.

| File | What it does |
|---|---|
| `tb_shot.py` | Starts a second Thunderbird (temp profile, Marionette). `shot` and `session` outline one setting, `tour` clicks through every Settings and Account Settings pane, `dump` and `diff` compare the text of two versions (#21), `publish` zips a tour into a GitHub release, `wiki` writes the side-by-side index page. Standard library only. |
| `dumps/` | Text dumps of Settings and Account Settings (`tb_shot.py dump`, #21), one JSON file per version and locale, for `tb_shot.py diff`. Committed, unlike the screenshots: they are small text with no personal data. |
| `walk.py` | Walks the unchecked items of a GitHub checklist. With `--shots` it runs `tb_shot.py session` as a child. |
| `tb_run.py` | Reads Gherkin `.feature` files of screenshot steps (#8). `check` validates a file and lists its screenshots. `run` does the steps in Thunderbird and saves a before and after shot of each. A step that opens a window, such as Message Filters, makes it the current window (#29). `--hide-others` (macOS) hides the other programs during a run and shows them again at the end, so that a picture of a submenu outside the window shows no other work. A picture with a popup menu has everything outside the window and the popups painted white (#30). `--locale de` downloads the language pack into `.cache/` (gitignored). Standard library only. `I press "Ctrl+2"` presses a shortcut (modifiers Ctrl, Alt, Cmd, Shift, written as pressed, not changed per platform). A value can use SUMO markup instead of quotes: `{button Save}`, `{menu Settings}`, `{pref First name}`, `{key Ctrl+2}` (or `{key Ctrl}+{key 2}`), and `{menu ☰}` for the App Menu button. `{folder ACCOUNT}` clicks the first account in the folder pane, `{folder ACCOUNT 2}` the second, `{folder Local Folders}` a row by its name, and `{folder ACCOUNT 2 > Inbox}` a folder inside an account. This markup is only for these tools. It is not in the SUMO markup guide. Start with `Press {key Ctrl+1}` so that the Mail tab is the current tab. On macOS a change of the front program closes a popup menu. If a menu closes between two steps, the run says so at once and starts the scenario again, once. Do not use the computer while a run goes, and do not start another program (Firefox, for example, or `sumo_gallery.py`, which opens one): any program that comes to the front closes the menu, and a run can start again only once. `Take a picture of the whole window` makes a picture of all of the current window, scaled to fit 620 pixels. `{button + #2}` is the second match on the page (#31). `examples/create-contact.feature` is a sample. |
| `tb_record.py` | **On hold (2026-12-06):** the converter below is the usual way to make a `.feature` file, so the recorder gets no new work. It still works and its tests still run. Records a person using Thunderbird and writes the `.feature` file (#9). Closing Thunderbird stops it. `--replay DIR` runs the new file once through `tb_run.py`. Standard library only. |
| `md_to_feature.py` | Writes a `.feature` file from a numbered list of steps with SUMO markup (#8). The list comes from a markdown file (`--file`), a GitHub issue or one comment (`--issue`, through `gh`), or the clipboard (`--clipboard`). An item that is not a step becomes a `TODO` comment. Standard library only. |
| `kb_post.py` | One command from a numbered list in a GitHub issue or comment to screenshots in a new comment (#8). It writes the `.feature` file, runs it in Thunderbird for each locale (default `en-US` and `de`), makes one release for each locale here with the pictures and the file, and posts a comment with the file, the release links and the last step's before and after pictures. `--dry-run` runs everything but makes no release and posts nothing. `--app` and `--profile` (or `TB_APP` and `TB_PROFILE`) name the build and the signed-in profile. Standard library only. |
| `sumo_gallery.py` | Uploads one image to the SUMO image gallery, signed in as you. `login` opens Firefox with its own profile in `.auth/` for you to sign in (the script never types a password). `upload --title T --description D` with `--image URL-OR-FILE` or `--clipboard` (macOS) starts Firefox on that profile, drives the Upload dialog with Marionette (SUMO blocks plain scripts with a JavaScript challenge, so this stays until the SUMO team gives us another way in), and prints the new page and copies its SUMO markup, `[[Image:TITLE]]`, to the clipboard on macOS (`--no-clipboard` stops that). It picks "public" for the visibility choice only if the site asks (staging does, production did not on 2026-12-06). `--staging` uses support.allizom.org and its own profile. `--dry-run` posts nothing. Standard library only. |
| `addon/` | An experimental Firefox add-on that uploads the clipboard picture to the SUMO gallery from the right-click menu (#17). Same job as `sumo_gallery.py`, kept in step with it (`docs/sumo-gallery-upload.md`). Works on staging at once. Firefox blocks add-ons from support.mozilla.org, see `addon/README.md`. Plain JavaScript. |
| `make_chrome_addon.py` | Builds the Chrome version of the add-on in `addon/dist-chrome/` from `addon/` (#17). The Chrome version has no restricted list, so it works on production. Standard library only. |
| `tb_screen.py` | A screenshot of the screen, for a popup menu, which a window snapshot does not show (#8, #13, #14). macOS only so far. Draws the red outline on the saved picture. The runner leaves a picture that it cannot take in `NEEDS-HAND-MADE.txt`. Standard library only. |
| `tour-items-*.tsv` | The items whose label ends with an ellipsis, per Thunderbird major version, by element ID. |
| `test_tb_shot.py`, `test_walk.py`, `test_tb_run.py`, `test_tb_record.py`, `test_md_to_feature.py`, `test_tb_screen.py`, `test_kb_post.py`, `test_sumo_gallery.py`, `test_make_chrome_addon.py`, `addon/test/sumo.test.js` | Tests with a fake Marionette server and a fake GitHub. No Thunderbird needed. |
| `docs/gherkin-vs-markdown.md` | A table: each step as a markdown list item and as a Gherkin step. |
| `docs/firefox-mcp-screenshot-test.md` | Why firefox-mcp is only for exploring, not for tours (sumo-linter #63). |

To upload the picture on the clipboard to the SUMO gallery (macOS), copy the picture, then run

```
uv run sumo_gallery.py upload --title tb162-macos-signature-switch-add-on \
  --description "permission dialog for uploading an addon in TB 162 for macOS" --clipboard
```

It prints the address of the new page, for example `https://support.mozilla.org/en-US/gallery/image/60302`,
and copies `[[Image:tb162-macos-signature-switch-add-on]]` to the clipboard. `--clipboard` reads the
picture itself.

Run any script with `uv run`, for example
`uv run tb_shot.py tour --app /Applications/Thunderbird.app --out screenshots`, and the tests
with `uv run python test_tb_shot.py`.

`walk.py --web` serves the web app from a sumo-linter checkout. Put that checkout next to
this one, or set `SUMO_LINTER_WEB` to its `web/` folder.

`RELEASE_REPO` in `tb_shot.py` points here, so new `publish` runs make releases here. The two
existing releases (`screenshots-153.6.0`, `screenshots-160.0`) and the wiki index page are still
in sumo-linter. Regenerating the wiki page now links to releases here, which do not exist until
those two are recreated here. Issues sumo-linter #39, #40 and #55 to #59
were transferred here on 2026-12-05 as #1 to #7 (#39 is #1, #40 is #2, #55 to #59 are #3 to #7).
Old numbers in code comments and docstrings mean the sumo-linter numbers; GitHub redirects the links.
`.auth/` (the signed-in test profile) and `screenshots/` are gitignored. Never commit them.
