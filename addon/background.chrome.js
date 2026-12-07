/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */

/* The Chrome twin of background.js (Firefox). Keep the two in step: same menu item, same window,
 * same Origin and Referer rewrite. Chrome has no blocking webRequest in Manifest V3, so the rewrite
 * is a declarativeNetRequest rule. */

"use strict";

const MENU_ID = "upload-clipboard-image-to-sumo";
const SITES = ["https://support.mozilla.org", "https://support.allizom.org"];

// `from` is the page that the person started from. The window picks production or staging from it.
function openPrompt(from) {
  const query = from ? "?from=" + encodeURIComponent(from) : "";
  return chrome.windows.create({
    url: chrome.runtime.getURL("prompt.html") + query,
    type: "popup",
    width: 560,
    height: 760,
  });
}

// SUMO checks the Origin of a POST (Django CSRF), and a request from an add-on page has the origin
// chrome-extension://... Set Origin and Referer to SUMO's own address, for requests that this
// add-on sends to SUMO and for no other request.
async function setOriginRules() {
  const rules = SITES.map((site, i) => ({
    id: i + 1,
    priority: 1,
    action: {
      type: "modifyHeaders",
      requestHeaders: [
        { header: "origin", operation: "set", value: site },
        { header: "referer", operation: "set", value: site + "/" },
      ],
    },
    condition: {
      requestDomains: [new URL(site).hostname],
      initiatorDomains: [chrome.runtime.id],
      resourceTypes: ["xmlhttprequest"],
    },
  }));
  await chrome.declarativeNetRequest.updateDynamicRules({
    removeRuleIds: rules.map(r => r.id),
    addRules: rules,
  });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: MENU_ID,
    title: "Upload clipboard image to SUMO",
    contexts: ["all"],
  });
  setOriginRules();
});

chrome.runtime.onStartup.addListener(setOriginRules);

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === MENU_ID) {
    openPrompt(info.pageUrl || (tab && tab.url));
  }
});

chrome.action.onClicked.addListener(tab => openPrompt(tab && tab.url));
