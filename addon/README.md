# Upload to SUMO (experimental Firefox add-on)

Uploads the picture on the clipboard to the SUMO image gallery, signed in as you. It is the twin of
`sumo_gallery.py`: see `docs/sumo-gallery-upload.md`. Issue: #17.

Plain JavaScript, no build step, no packages.

## Load it

1. In Firefox, open `about:debugging#/runtime/this-firefox`.
2. Click "Load Temporary Add-on" and pick `addon/manifest.json`.
3. Sign in to SUMO in this Firefox. For staging, sign in at https://support.allizom.org.
4. Copy a picture. Right-click any page and pick "Upload clipboard image to SUMO" (or click the
   toolbar button).
5. Check the title, the description, the site and the locale, then click Upload.

The window starts on production if you started from a `support.mozilla.org` page. From any other page it starts
on staging. You can change the site in the window.

The add-on stays loaded until you quit Firefox. It never asks for a password and never stores one.
When the upload is done, the window shows the address of the new image and copies `[[Image:TITLE]]` to
the clipboard (a checkbox stops that).

## Chrome

```
uv run make_chrome_addon.py
```

Then open `chrome://extensions`, turn on Developer mode, click "Load unpacked", and pick `addon/dist-chrome/`.
The window and the upload code are the same as in Firefox. Chrome has no restricted list, so production
should work. A full upload to staging worked in Chromium (2026-12-07). Production in Chrome is not tested yet.
Visit SUMO once in that Chrome and sign in first. A Chrome that never visited SUMO gets SUMO's Client Challenge
page, and the add-on says so.

## Production (Firefox)

Firefox blocks add-ons from `support.mozilla.org`. Staging works at once. For production, open
`about:config` and take `support.mozilla.org` out of `extensions.webextensions.restrictedDomains`.
Firefox sets this limit to protect Mozilla's own sites, so change it only in a Firefox that you use for
this add-on.

## Tests

```
node --test addon/test/*.test.js
```

They need no Firefox and no SUMO. They read `shared/sumo-gallery-cases.json`, as `test_sumo_gallery.py` does.

## Manual test list

Run it on staging first.

- Copy a picture, then open the window from the right-click menu. The picture shows. Upload works.
- Open the window with no picture on the clipboard. It says so. Paste with Cmd+V (Ctrl+V) and it shows.
- Use a title with 4 characters. The form refuses it.
- Upload the same title twice. The second time the window shows "Image with this Locale and Title already exists."
- Close the window in the middle of an upload, then upload again. The leftover draft is deleted.
- Sign out of SUMO. The window says "The SUMO session ended."
