# SUMO gallery upload: what the script and the add-on share

`sumo_gallery.py` (Firefox driven with Marionette) and `addon/` (an experimental Firefox add-on) do
the same job. They must behave in the same way. When you change how one talks to SUMO, change the
other in the same commit. `shared/sumo-gallery-cases.json` holds test cases that both test suites
read, so a difference makes a test fail.

## The two programs

| | `sumo_gallery.py` | `addon/` (Firefox, and Chrome through `make_chrome_addon.py`) |
|---|---|---|
| Runs in | A second Firefox that Marionette drives | The browser that the person uses |
| Gets past the Client Challenge by | Being a real browser | Being a real browser |
| Uploads by | Clicking in the Upload dialog | `fetch` to the same two addresses that the dialog uses |
| Picture from | `--image` (URL or file), `--clipboard` (macOS) | The clipboard, read by the prompt window |
| Text from | `--title`, `--description` | The prompt window |
| Markup | Copied to the clipboard (macOS), `--no-clipboard` stops it | Copied to the clipboard, a checkbox stops it |

## What SUMO does (measured on 2026-12-06 and 2026-12-07)

1. The gallery is at `/{locale}/gallery/images`. The Upload link is `a#btn-upload`. It opens a dialog.
   The dialog form is `#gallery-upload-image`.
2. SUMO answers a plain script (curl, Python urllib) with a Client Challenge page that needs
   JavaScript. A `fetch` from a real Firefox, or a Firefox that Marionette drives, gets the real page.
3. Staging asks "Who can see this image" (`knowledge_base`: `public` or a knowledge base ID).
   Production did not on 2026-12-06. Fill in the choice only if the form has it. The default is `public`.
4. The file input has no box of its own. When a file is chosen, SUMO's own script posts it at once to
   `data-post-url` (`/{locale}/gallery/image/upload_async`) with the fields `file`,
   `csrfmiddlewaretoken` and `knowledge_base` (if the form has it). The answer is JSON:
   `{"status": "success", "file": {...}}` or `{"status": "error", "message": ..., "errors": {...}}`.
5. SUMO keeps an unfinished draft for each person and shows it in the dialog (the form then has the
   class `draft`). Delete a leftover draft before a new upload: POST `csrfmiddlewaretoken` to the
   `data-action` of `input[name=cancel]` (`/{locale}/gallery/images/cancel_draft`). In the script,
   click the dialog's "Delete this image" button. `data-file` on the form is not a reliable sign
   that the upload is done. The script waits for a new preview picture instead.
6. The final step posts the form to its `action` (`/{locale}/gallery/images/upload`) with
   `csrfmiddlewaretoken`, `knowledge_base` (if there), `locale`, `title`, `description`, `upload=Upload`.
   On success SUMO goes to the page of the new image, `/{locale}/gallery/image/ID`.
7. The title has 5 to 255 characters. The description must not be empty. A title is unique for each
   locale: SUMO answers "Image with this Locale and Title already exists."
8. SUMO accepts `.png`, `.jpg`, `.jpeg` and `.gif`, under 10485760 bytes (`data-max-image-size`).
9. SUMO checks the `Origin` of a POST (Django CSRF). A request from an add-on page has the origin
   `moz-extension://...` and gets HTTP 403. The add-on sets `Origin` and `Referer` to the site for
   its own requests to SUMO (`addon/background.js`, `webRequestBlocking`).
10. Chrome needs no exception, and its Origin rewrite is a `declarativeNetRequest` rule (`addon/background.chrome.js`).
    A full upload from the Chrome add-on to staging worked in Chromium on 2026-12-07. Production in Chrome is not tested yet.
    The Client Challenge sets a cookie when a normal tab visits SUMO. A Chrome that never visited SUMO
    gets the challenge page from `fetch`, and the add-on tells the person to open SUMO first.
11. Firefox blocks add-ons from `support.mozilla.org`: it is in `extensions.webextensions.restrictedDomains`.
    Every `fetch` from the add-on to production fails with a network error. Staging
    (`support.allizom.org`) is not on the list. The add-on explains this in its error message. The
    script is not affected, because it is not an add-on.

## Which site

The add-on starts a window from a page. If that page is on `support.mozilla.org`, the window starts on production.
From any other page it starts on staging. The person can change it in the window, for that upload only.
`sumo_gallery.py` has no page to start from, so it uses production unless you pass `--staging`.

## The Chrome version

`addon/` holds both. `sumo.js` and the prompt window (`prompt.html`, `prompt.js`, `prompt.css`) are shared. Only
`manifest.json` (Firefox, Manifest V2) and `manifest.chrome.json` with `background.chrome.js` (Chrome, Manifest V3)
differ. `uv run make_chrome_addon.py` copies the files into `addon/dist-chrome/` (not in git). `test_make_chrome_addon.py`
makes sure that the shared files are the same and that both manifests ask for the same sites.

## Keep in step

- Same names: title, description, locale, staging, visibility choice.
- Same steps in the same order: open the gallery, open the dialog, set the visibility choice (if
  there), delete a leftover draft, choose the file, wait for the new picture, fill in the fields, submit.
- Same selectors, each in one place, with a comment that names the other program.
- Same markup, `[[Image:TITLE]]`, and same text checks (`check_text` and `checkText`).
- Same first sentence for the same problem, for example "The SUMO session ended." The fix after it
  differs, because the script tells you to run `login` and the add-on tells you to sign in.
- Same limits: `TITLE_MIN` and `TITLE_MAX`.

## Until the SUMO team gives us a way past the Client Challenge

Both programs need a real Firefox. If the SUMO team gives us an API key or another way in, replace
both with plain HTTP requests. The first version of `sumo_gallery.py` used `urllib` (commit `648a364`).
