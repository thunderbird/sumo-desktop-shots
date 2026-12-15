# CLAUDE.md

Screenshots of Thunderbird desktop settings for SUMO articles, in SUMO's style: square
`#f71701` outline, at most 620 px each way, scale 1. Split from thunderbird/sumo-linter, which
keeps the linter, the web app and the string tools. `README.md` lists the files.

- Python is run with `uv run`. Both scripts are stdlib only, one file each (`walk.py` runs
  `tb_shot.py` as a child process, so `walk.py` stays one file).
- MPL-2.0 header on every new source file.
- Never commit `.auth/` (OAuth tokens) or `screenshots/`. A test checks both are gitignored.
- Never type Roland's credentials. `tb_shot.py login` opens the profile for him to sign in. So does
  `sumo_gallery.py login` (Firefox profile in `.auth/`, `--staging` for support.allizom.org).
- `sumo_gallery.py` drives a real Firefox with Marionette because SUMO (production and staging)
  answers a plain script with a JavaScript Client Challenge page. This is a stopgap. When the SUMO
  team gives us an API key or another way past the challenge, replace Marionette with plain HTTP
  requests (the first version did this and is in git history, commit 648a364).
- `addon/` (experimental Firefox add-on, #17) and `sumo_gallery.py` do the same job. Keep them in
  step, in the same commit: `docs/sumo-gallery-upload.md` lists what they share, and
  `shared/sumo-gallery-cases.json` holds test cases that both test suites read. Firefox blocks
  add-ons from support.mozilla.org, so the add-on works on staging only until a person changes
  `extensions.webextensions.restrictedDomains` in their own Firefox. Never change that setting for them.
- The Chrome add-on is the same folder: `uv run make_chrome_addon.py` writes `addon/dist-chrome/` (gitignored).
  Change shared files in `addon/`, never in `dist-chrome/`.
- File dialogs (`--file-dialogs`) refuse in an admin user or one with iCloud Drive. Run them in
  a separate empty standard user.
- Traps measured in sumo-linter #39, #40, #55, #56:
  - `offline.startup_state` 1 means "ask".
  - `gotoPref` shows a pane asynchronously.
  - If a prompt window is open, every Marionette command in the main window fails. Switch to
    the new window first, and click in a `setTimeout`.
  - Chrome access needs `MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1`.
  - A popup menu is a window of its own. A window snapshot does not show it, so `tb_screen.py` captures the
    screen (macOS and Windows, #13, #22. Linux is #14). On macOS it needs the Screen Recording and Accessibility permissions for the terminal.
    Thunderbird must be the front program, and it is put there once before the first menu opens, because a
    change of the front program closes a menu. If another program is in front, no picture is taken.
  - Windows (#22): give `--app` the path of `thunderbird.exe`, not of its folder. The screen capture is PowerShell
    with `System.Drawing`. `gh` output is read as UTF-8, and `kb_post.py`, `tb_run.py` and `md_to_feature.py` print UTF-8,
    because `{menu ☰}` breaks in the Windows code page. A run copies the signed-in profile without `session.json`, so a
    tab left open at sign-in is not in a picture. Give a Windows run its own `--name`, so that its release does not
    replace the pictures of a macOS run of the same list.
  - Do not bring another program to the front while a run goes, Firefox least of all: a click, a
    notification, or a script that opens Firefox (`sumo_gallery.py`) closes the open menu. There is no
    way to keep a menu open then. The run stops at once when it sees the menu gone, and it starts the
    scenario again, once. If the menu closes again, the run stops. Wait for the run to end, then start the
    next one. Typing in a chat with Claude counts: a key press while a run goes spoiled pictures (2026-12-14).
    `tb_run.py run` prints a notice at the start. Before you start a run for Roland, tell him in the chat to
    keep his hands off the computer until it ends. A picture of a submenu that opens outside the window would show
    the screen behind it, so `tb_screen.py` paints everything outside the window and the open popups white. Run with
    `--hide-others` (macOS) too, and look at a picture with a popup before you share it.
- Tests (they run in CI and need no Thunderbird):
  - `uv run python test_tb_shot.py` (85)
  - `uv run python test_walk.py` (39)
  - `uv run python test_tb_run.py` (121)
  - `uv run python test_tb_record.py` (22)
  - `uv run python test_md_to_feature.py` (25)
  - `uv run python test_tb_screen.py` (40)
  - `uv run python test_kb_post.py` (20)
  - `uv run python test_sumo_gallery.py` (28)
  - `uv run python test_make_chrome_addon.py` (6)
  - `node --test addon/test/*.test.js` (11, the add-on, #17)
