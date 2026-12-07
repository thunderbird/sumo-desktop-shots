/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/* The SUMO gallery upload. It is the twin of sumo_gallery.py: same steps, same names, same
 * messages. docs/sumo-gallery-upload.md lists what the two share. When you change SUMO handling
 * here, change sumo_gallery.py in the same commit. It runs in Firefox (a script tag) and in Node
 * (require), and it takes `fetch` as a parameter so that tests can fake SUMO. */

"use strict";

(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  } else {
    root.SumoGallery = api;
  }
})(typeof self !== "undefined" ? self : globalThis, function () {
  // Shared with sumo_gallery.py (SITE, STAGE_SITE).
  const SITES = {
    production: "https://support.mozilla.org",
    staging: "https://support.allizom.org",
  };
  const TITLE_MIN = 5; // the form's minlength and maxlength
  const TITLE_MAX = 255;
  const DEFAULT_MAX_SIZE = 10485760; // data-max-image-size of the dialog
  const EXTENSIONS = ["gif", "jpeg", "jpg", "png"];
  const MIME_EXTENSION = { "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif" };
  const SESSION_ENDED = "The SUMO session ended.";

  class Fail extends Error {
    constructor(message) {
      super(message);
      this.name = "Fail";
    }
  }

  // The SUMO markup that shows the image in an article (markup() in sumo_gallery.py).
  function markup(title) {
    return `[[Image:${title}]]`;
  }

  // The problem with the text, or null (check_text() in sumo_gallery.py).
  function checkText(title, description) {
    if (title.length < TITLE_MIN) {
      return `The title must have at least ${TITLE_MIN} characters.`;
    }
    if (title.length > TITLE_MAX) {
      return `The title must have at most ${TITLE_MAX} characters.`;
    }
    if (!description.trim()) {
      return "The description must not be empty.";
    }
    return null;
  }

  // Firefox stops add-ons from reaching some Mozilla sites, support.mozilla.org among them
  // (the extensions.webextensions.restrictedDomains setting). Staging is not on that list.
  function isFirefox() {
    return typeof navigator !== "undefined" && /Firefox\//.test(navigator.userAgent);
  }

  function unreachable(site, firefox = isFirefox()) {
    if (firefox && new URL(site).hostname === "support.mozilla.org") {
      return "Firefox blocks add-ons from support.mozilla.org. To allow it in your own Firefox, " +
             "open about:config and take support.mozilla.org out of the list in " +
             "extensions.webextensions.restrictedDomains, then try again. Firefox sets this limit " +
             "to protect Mozilla's own sites, so change it only in a Firefox that you use for this " +
             "add-on. Staging (support.allizom.org) works without the change.";
    }
    return `The browser could not reach ${site}.`;
  }

  // The site that the window starts with: production when the person starts the add-on from a
  // support.mozilla.org page, staging from any other page. The person can change it in the window.
  // (sumo_gallery.py has no page to start from. It uses production unless you pass --staging.)
  function defaultSite(pageUrl) {
    try {
      return new URL(pageUrl).hostname === "support.mozilla.org" ? "production" : "staging";
    } catch (e) {
      return "staging";
    }
  }

  function galleryUrl(locale, site) {
    return `${site}/${locale}/gallery/images`;
  }

  function signedOut(url) {
    return ["/users/login", "/users/auth", "accounts.firefox.com"].some(p => url.includes(p));
  }

  function textOfTags(html) {
    return html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  }

  function attr(tag, name) {
    // SUMO writes some attributes with double quotes and some with single quotes.
    const m = new RegExp(`\\s${name}=(?:"([^"]*)"|'([^']*)')`).exec(tag);
    return m ? (m[1] !== undefined ? m[1] : m[2]) : null;
  }

  // What the gallery page tells us. The selectors are the ones of sumo_gallery.py:
  // #gallery-upload-image, a#btn-upload, input[name=cancel][data-action].
  function parseGalleryPage(html) {
    if (/<title>\s*Client Challenge\s*<\/title>/i.test(html)) {
      return { challenge: true };
    }
    const formTag = /<form\b[^>]*id=["']gallery-upload-image["'][^>]*>/.exec(html);
    const start = formTag ? formTag.index : -1;
    const end = start >= 0 ? html.indexOf("</form>", start) : -1;
    const body = start >= 0 ? html.slice(start, end < 0 ? undefined : end) : "";
    const inputs = body.match(/<input\b[^>]*>/g) || [];
    const token = inputs.find(t => attr(t, "name") === "csrfmiddlewaretoken");
    const cancel = inputs.find(t => attr(t, "name") === "cancel" && attr(t, "data-action"));
    const max = /data-max-image-size=["'](\d+)["']/.exec(html);
    return {
      challenge: false,
      hasUploadLink: /id=["']btn-upload["']/.test(html),
      hasForm: Boolean(formTag),
      csrf: token ? attr(token, "value") : null,
      // Staging asks "Who can see this image". Production did not on 2026-12-06.
      hasChoice: /name=["']knowledge_base["']/.test(body),
      // SUMO keeps an unfinished draft and shows it in the dialog.
      hasDraft: formTag ? (attr(formTag[0], "class") || "").split(/\s+/).includes("draft") : false,
      asyncPath: formTag ? attr(formTag[0], "data-post-url") : null,
      actionPath: formTag ? attr(formTag[0], "action") : null,
      cancelPath: cancel ? attr(cancel, "data-action") : null,
      maxSize: max ? Number(max[1]) : DEFAULT_MAX_SIZE,
    };
  }

  function errorsOf(html) {
    const lists = html.match(/<[a-z]+\b[^>]*class="[^"]*\b(?:errorlist|errors?)\b[^"]*"[^>]*>[\s\S]*?<\/[a-z]+>/g);
    return lists ? textOfTags(lists.join(" ")) : "";
  }

  function extensionOf(name) {
    return (name.split(".").pop() || "").toLowerCase();
  }

  // The name for a clipboard picture: SUMO accepts .png, .jpg, .jpeg and .gif only.
  function filenameFor(blob) {
    const ext = MIME_EXTENSION[blob.type];
    if (!ext) {
      throw new Fail(`SUMO takes PNG, JPG and GIF pictures, not ${blob.type || "this kind of file"}.`);
    }
    return `clipboard.${ext}`;
  }

  // Upload one picture. `fetch` is the browser's, with the person's SUMO session.
  async function upload({ fetch, site, locale = "en-US", blob, filename, title, description,
                          visibleTo = "public", say = () => {}, firefox = isFirefox() }) {
    const problem = checkText(title, description);
    if (problem) {
      throw new Fail(problem);
    }
    filename = filename || filenameFor(blob);
    if (!EXTENSIONS.includes(extensionOf(filename))) {
      throw new Fail(`SUMO takes ${EXTENSIONS.join(", ")} files, not ${filename}.`);
    }
    const url = galleryUrl(locale, site);
    say("Opening the gallery.");
    let gallery;
    try {
      gallery = await fetch(url, { credentials: "include" });
    } catch (e) {
      throw new Fail(unreachable(site, firefox));
    }
    const page = parseGalleryPage(await gallery.text());
    if (page.challenge) {
      throw new Fail("SUMO shows its Client Challenge page. Open " + site +
                     " in this browser, wait for the page to load, then try again.");
    }
    if (signedOut(gallery.url)) {
      throw new Fail(SESSION_ENDED + " Sign in to SUMO in this browser, then try again.");
    }
    if (!page.hasUploadLink || !page.hasForm || !page.csrf) {
      throw new Fail("The gallery page has no Upload link. SUMO may have changed the page, " +
                     "or you may not be signed in.");
    }
    if (blob.size >= page.maxSize) {
      throw new Fail(`SUMO takes pictures under ${page.maxSize} bytes, not ${blob.size}.`);
    }
    if (page.hasDraft) {
      say("Deleting an unfinished draft.");
      const gone = await fetch(site + (page.cancelPath || `/${locale}/gallery/images/cancel_draft`), {
        method: "POST",
        credentials: "include",
        body: new URLSearchParams({ csrfmiddlewaretoken: page.csrf }),
      });
      if (!gone.ok) {
        throw new Fail("SUMO did not delete the draft image that was in the Upload dialog.");
      }
    }
    say("Sending the picture.");
    const file = new FormData();
    file.append("file", blob, filename);
    file.append("csrfmiddlewaretoken", page.csrf);
    if (page.hasChoice) {
      file.append("knowledge_base", visibleTo);
    }
    const sent = await fetch(site + (page.asyncPath || `/${locale}/gallery/image/upload_async`),
                             { method: "POST", credentials: "include", body: file });
    const text = await sent.text();
    let answer;
    try {
      answer = JSON.parse(text);
    } catch (e) {
      throw new Fail("SUMO did not take the file" + (sent.ok ? "." : ` (HTTP ${sent.status}).`));
    }
    if (answer.status !== "success") {
      const why = answer.message || (answer.errors ? JSON.stringify(answer.errors) : "");
      throw new Fail("SUMO did not take the file" + (why ? `: ${why}` : "."));
    }
    say("Saving the title and the description.");
    const form = new FormData();
    form.append("csrfmiddlewaretoken", page.csrf);
    if (page.hasChoice) {
      form.append("knowledge_base", visibleTo);
    }
    form.append("locale", locale);
    form.append("title", title);
    form.append("description", description);
    form.append("upload", "Upload");
    const done = await fetch(site + (page.actionPath || `/${locale}/gallery/images/upload`),
                             { method: "POST", credentials: "include", body: form });
    const result = await done.text();
    if (!done.url.includes("/gallery/image/")) {
      const why = errorsOf(result);
      throw new Fail("SUMO did not accept the image" + (why ? `: ${why}` : "."));
    }
    return done.url;
  }

  return { SITES, TITLE_MIN, TITLE_MAX, Fail, markup, checkText, defaultSite, galleryUrl, unreachable, signedOut,
           parseGalleryPage, filenameFor, upload };
});
