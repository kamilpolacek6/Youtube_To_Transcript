"use strict";
const extension = globalThis.browser || globalThis.chrome;
extension.action.onClicked.addListener((tab) => {
  const params = new URLSearchParams();
  if (tab.url) params.set("url", tab.url);
  extension.tabs.create({ url: extension.runtime.getURL("app.html") + "?" + params });
});
