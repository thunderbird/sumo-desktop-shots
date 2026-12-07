/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

"use strict";

const MENU_ID = "upload-clipboard-image-to-sumo";

// The right-click item and the toolbar button open the same small window.
function openPrompt() {
  return browser.windows.create({
    url: browser.runtime.getURL("prompt.html"),
    type: "popup",
    width: 560,
    height: 760,
  });
}

browser.runtime.onInstalled.addListener(() => {
  browser.contextMenus.create({
    id: MENU_ID,
    title: "Upload clipboard image to SUMO",
    contexts: ["all"],
  });
});

browser.contextMenus.onClicked.addListener(info => {
  if (info.menuItemId === MENU_ID) {
    openPrompt();
  }
});

browser.browserAction.onClicked.addListener(openPrompt);

// SUMO checks the Origin of a POST (Django CSRF), and a request from an add-on page has the origin
// moz-extension://... Set Origin and Referer to SUMO's own address, for requests that this add-on
// page sends to SUMO and for no other request.
browser.webRequest.onBeforeSendHeaders.addListener(details => {
  const own = browser.runtime.getURL("");
  if (!(details.originUrl || "").startsWith(own)) {
    return {};
  }
  const origin = new URL(details.url).origin;
  const headers = details.requestHeaders.filter(
    h => !["origin", "referer"].includes(h.name.toLowerCase()));
  headers.push({ name: "Origin", value: origin }, { name: "Referer", value: origin + "/" });
  return { requestHeaders: headers };
}, { urls: ["https://support.mozilla.org/*", "https://support.allizom.org/*"] },
["blocking", "requestHeaders"]);
