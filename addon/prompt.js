/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

"use strict";

// Firefox has `browser`, Chrome has `chrome`. Both give promises here.
const api = globalThis.browser || globalThis.chrome;
const $ = id => document.getElementById(id);
let picture = null;

function status(text, isError = false) {
  $("status").textContent = text;
  $("status").className = isError ? "error" : "";
}

function setPicture(blob) {
  picture = blob;
  if ($("preview").src) {
    URL.revokeObjectURL($("preview").src);
  }
  $("preview").src = blob ? URL.createObjectURL(blob) : "";
  $("preview").hidden = !blob;
  $("no-picture").hidden = Boolean(blob);
  $("upload").disabled = !blob;
}

// The picture on the clipboard, or null. Needs the clipboardRead permission.
async function readClipboardPicture() {
  try {
    for (const item of await navigator.clipboard.read()) {
      const type = item.types.find(t => t.startsWith("image/"));
      if (type) {
        return await item.getType(type);
      }
    }
  } catch (e) {
    status(`Cannot read the clipboard: ${e.message}`, true);
  }
  return null;
}

async function readPicture() {
  status("");
  setPicture(await readClipboardPicture());
}

// A paste into this window is the second way to get the picture.
document.addEventListener("paste", event => {
  const file = [...event.clipboardData.files].find(f => f.type.startsWith("image/"));
  if (file) {
    event.preventDefault();
    status("");
    setPicture(file);
  }
});

$("read").addEventListener("click", readPicture);
$("close").addEventListener("click", () => window.close());

$("form").addEventListener("submit", async event => {
  event.preventDefault();
  const title = $("title").value.trim();
  const description = $("description").value.trim();
  const siteName = $("site").value;
  $("upload").disabled = true;
  $("result").hidden = true;
  status("Working.");
  try {
    const url = await SumoGallery.upload({
      fetch: window.fetch.bind(window),
      site: SumoGallery.SITES[siteName],
      locale: $("locale").value.trim() || "en-US",
      blob: picture,
      title,
      description,
      say: status,
    });
    const text = SumoGallery.markup(title);
    $("result-link").href = url;
    $("result-link").textContent = url;
    $("markup").textContent = text;
    $("result").hidden = false;
    let note = "Done.";
    if ($("copy").checked) {
      try {
        await navigator.clipboard.writeText(text);
        note = `Done. Copied to the clipboard: ${text}`;
      } catch (e) {
        note = "Done. The add-on could not write to the clipboard. Copy the markup below by hand.";
      }
    }
    status(note);
  } catch (e) {
    status(e instanceof SumoGallery.Fail ? e.message : `Error: ${e.message}`, true);
  } finally {
    $("upload").disabled = !picture;
  }
});

// The site comes from the page that the person started from, not from the last upload.
$("site").value = SumoGallery.defaultSite(new URLSearchParams(location.search).get("from"));

api.storage.local.get({ locale: "en-US", copy: true }).then(saved => {
  $("locale").value = saved.locale;
  $("copy").checked = saved.copy;
});
for (const id of ["locale", "copy"]) {
  $(id).addEventListener("change", () => {
    api.storage.local.set({
      locale: $("locale").value,
      copy: $("copy").checked,
    });
  });
}

readPicture();
