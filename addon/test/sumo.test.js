/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

"use strict";

// Run with: node --test addon/test/*.test.js   (no Firefox, no SUMO, no packages)

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const S = require("../sumo.js");

const cases = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "..", "shared", "sumo-gallery-cases.json"), "utf8"));
const titleOf = c => (c.title_repeat ? c.title_repeat.char.repeat(c.title_repeat.count) : c.title);

test("the shared cases: sites, gallery addresses, markup, and text checks", () => {
  assert.deepEqual(S.SITES, cases.sites);
  for (const c of cases.gallery_url) {
    assert.equal(S.galleryUrl(c.locale, S.SITES[c.site]), c.url);
  }
  for (const c of cases.default_site) {
    assert.equal(S.defaultSite(c.from), c.site, String(c.from));
  }
  for (const c of cases.markup) {
    assert.equal(S.markup(c.title), c.markup);
  }
  for (const c of cases.text) {
    assert.equal(S.checkText(titleOf(c), c.description), c.error);
  }
});

// What the gallery page looks like (shortened). SUMO writes the token with single quotes.
function galleryPage({ draft = false, choice = true, link = true, token = true } = {}) {
  return `<html><head><title>Image Gallery | Mozilla Support</title></head><body>
    ${link ? '<a id="btn-upload" href="#">Upload</a>' : ""}
    <div id="gallery-upload-modal" data-max-image-size="10485760">
    <form id="gallery-upload-image" class="upload-form${draft ? " draft" : ""}"
      data-post-url="/en-US/gallery/image/upload_async" method="post"
      action="/en-US/gallery/images/upload" data-file="0">
      ${token ? "<input type='hidden' name='csrfmiddlewaretoken' value='tok123' />" : ""}
      ${choice ? '<select name="knowledge_base" id="id_knowledge_base"><option value="public">Everyone</option></select>' : ""}
      <input type="submit" name="cancel" data-name="file" data-action="/en-US/gallery/images/cancel_draft" value="Delete this image">
    </form></div></body></html>`;
}

test("the gallery page is read: token, choice, draft, paths", () => {
  const p = S.parseGalleryPage(galleryPage({ draft: true }));
  assert.deepEqual(
    [p.challenge, p.hasUploadLink, p.hasForm, p.csrf, p.hasChoice, p.hasDraft],
    [false, true, true, "tok123", true, true]);
  assert.equal(p.asyncPath, "/en-US/gallery/image/upload_async");
  assert.equal(p.actionPath, "/en-US/gallery/images/upload");
  assert.equal(p.cancelPath, "/en-US/gallery/images/cancel_draft");
  assert.equal(p.maxSize, 10485760);
  const plain = S.parseGalleryPage(galleryPage({ choice: false }));
  assert.equal(plain.hasChoice, false);
  assert.equal(plain.hasDraft, false);
});

test("a Client Challenge page is recognized", () => {
  assert.equal(S.parseGalleryPage("<html><title>Client Challenge</title></html>").challenge, true);
});

test("a filename comes from the picture type", () => {
  assert.equal(S.filenameFor(new Blob([], { type: "image/png" })), "clipboard.png");
  assert.equal(S.filenameFor(new Blob([], { type: "image/jpeg" })), "clipboard.jpg");
  assert.throws(() => S.filenameFor(new Blob([], { type: "image/webp" })), S.Fail);
});

// A fake SUMO. `mode` changes one answer.
function fakeSumo(mode = "ok", page = galleryPage()) {
  const calls = [];
  const fetch = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || "GET", body: opts.body, credentials: opts.credentials });
    const reply = (text, { status = 200, finalUrl = url } = {}) =>
      ({ ok: status < 400, status, url: finalUrl, text: async () => text });
    if (url.endsWith("/gallery/images") && !opts.method) {
      return mode === "signed-out"
        ? reply("<html>login</html>", { finalUrl: "https://x/en-US/users/login?next=/" })
        : reply(mode === "challenge" ? "<title>Client Challenge</title>" : page);
    }
    if (url.endsWith("/cancel_draft")) {
      return reply("{}", { status: mode === "cancel-fails" ? 500 : 200 });
    }
    if (url.endsWith("/upload_async")) {
      return mode === "refused"
        ? reply(JSON.stringify({ status: "error", message: "Could not upload your image.",
                                  errors: { file: ["Upload a valid image."] } }), { status: 400 })
        : reply(JSON.stringify({ status: "success", file: { name: "clipboard.png" } }));
    }
    if (url.endsWith("/images/upload")) {
      return mode === "duplicate"
        ? reply('<ul class="errorlist"><li>Image with this Locale and Title already exists.</li></ul>')
        : reply("<html>image page</html>", { finalUrl: "https://x/en-US/gallery/image/7" });
    }
    throw new Error("unexpected " + url);
  };
  return { fetch, calls };
}

const args = (fetch, extra = {}) => ({
  fetch, site: "https://x", locale: "de", blob: new Blob(["PNG"], { type: "image/png" }),
  title: "tb161-folder-pane", description: "Text", ...extra,
});

test("a good upload sends the file, then the form, and returns the new page", async () => {
  const { fetch, calls } = fakeSumo();
  const steps = [];
  const url = await S.upload(args(fetch, { say: s => steps.push(s) }));
  assert.equal(url, "https://x/en-US/gallery/image/7");
  assert.deepEqual(calls.map(c => c.method + " " + c.url.replace("https://x", "")), [
    "GET /de/gallery/images",
    "POST /en-US/gallery/image/upload_async",
    "POST /en-US/gallery/images/upload",
  ]);
  assert.ok(calls.every(c => c.credentials === "include" || c.method === "POST"));
  const file = calls[1].body;
  assert.equal(file.get("csrfmiddlewaretoken"), "tok123");
  assert.equal(file.get("knowledge_base"), "public");
  assert.equal(file.get("file").name, "clipboard.png");
  const form = calls[2].body;
  assert.deepEqual(
    ["csrfmiddlewaretoken", "knowledge_base", "locale", "title", "description", "upload"].map(k => form.get(k)),
    ["tok123", "public", "de", "tb161-folder-pane", "Text", "Upload"]);
  assert.ok(steps.length >= 3);
});

test("a form without the visibility choice is sent without it", async () => {
  const { fetch, calls } = fakeSumo("ok", galleryPage({ choice: false }));
  await S.upload(args(fetch));
  assert.equal(calls[1].body.has("knowledge_base"), false);
  assert.equal(calls[2].body.has("knowledge_base"), false);
});

test("a draft from an earlier visit is deleted first", async () => {
  const { fetch, calls } = fakeSumo("ok", galleryPage({ draft: true }));
  await S.upload(args(fetch));
  assert.equal(calls[1].url, "https://x/en-US/gallery/images/cancel_draft");
  assert.equal(calls[1].body.get("csrfmiddlewaretoken"), "tok123");
  assert.equal(calls.length, 4);
});

test("each problem has its own message", async () => {
  const run = (mode, extra) => S.upload(args(fakeSumo(mode).fetch, extra));
  await assert.rejects(run("signed-out"), /^Fail: The SUMO session ended\./);
  await assert.rejects(run("challenge"), /Client Challenge/);
  await assert.rejects(run("refused"), /^Fail: SUMO did not take the file: Could not upload your image\./);
  await assert.rejects(run("duplicate"), /^Fail: SUMO did not accept the image: Image with this Locale and Title already exists\./);
  await assert.rejects(S.upload(args(fakeSumo("ok", galleryPage({ link: false })).fetch)),
                       /^Fail: The gallery page has no Upload link\./);
  await assert.rejects(run("ok", { title: "abc" }), /^Fail: The title must have at least 5 characters\./);
  await assert.rejects(run("ok", { filename: "x.webp" }), /SUMO takes gif, jpeg, jpg, png files/);
});

test("a blocked site is explained: production is on Firefox's restricted list", async () => {
  const blocked = async () => { throw new TypeError("NetworkError when attempting to fetch resource."); };
  await assert.rejects(S.upload(args(blocked, { site: "https://support.mozilla.org", firefox: true })),
                       /Firefox blocks add-ons from support\.mozilla\.org.*restrictedDomains/);
  await assert.rejects(S.upload(args(blocked, { site: "https://support.allizom.org", firefox: true })),
                       /^Fail: The browser could not reach https:\/\/support\.allizom\.org\./);
  // Chrome has no such list, so a network error there is an ordinary network error.
  await assert.rejects(S.upload(args(blocked, { site: "https://support.mozilla.org", firefox: false })),
                       /^Fail: The browser could not reach https:\/\/support\.mozilla\.org\./);
});

test("a failed draft delete stops the upload", async () => {
  const { fetch } = fakeSumo("cancel-fails", galleryPage({ draft: true }));
  await assert.rejects(S.upload(args(fetch)), /did not delete the draft image/);
});

test("nothing is sent when the text is wrong", async () => {
  const { fetch, calls } = fakeSumo();
  await assert.rejects(S.upload(args(fetch, { description: " " })), S.Fail);
  assert.equal(calls.length, 0);
});
