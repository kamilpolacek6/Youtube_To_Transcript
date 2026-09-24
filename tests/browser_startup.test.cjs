const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const boot = fs.readFileSync(path.join(__dirname, "../browser/extension/boot.js"), "utf8");

function preview(chrome) {
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      hidden: false, disabled: false, open: false, textContent: "", listeners: {},
      addEventListener(event, listener) { this.listeners[event] = listener; },
      scrollIntoView() { this.scrolled = true; },
      querySelector() { return { focus: () => { this.focused = true; } }; },
    });
    return elements.get(id);
  }
  let imports = 0;
  vm.runInNewContext(boot, { chrome, document: { getElementById: element } }, {
    importModuleDynamically() { imports++; throw new Error("Preview must not import extension modules"); },
  });
  return { element, imports };
}

test("a plain HTML preview explains the limitation without importing modules", () => {
  for (const chrome of [undefined, {}, { runtime: {} }, { runtime: { connectNative() {} } }]) {
    const { element, imports } = preview(chrome);
    assert.equal(imports, 0);
    assert.match(element("startup-message").textContent, /náhled stránky/);
    assert.match(element("status").textContent, /Načti rozšíření do Chromu/);
    assert.equal(element("startup-notice").hidden, false);
    assert.equal(element("setup").open, true);
    assert.equal(element("reconnect").hidden, true);
    assert.equal(element("transcribe").disabled, false);
    assert.equal(element("transcribe").textContent, "Jak spustit přepis");
  }
});

test("preview buttons and keyboard submission lead to installation instead of doing nothing", () => {
  const { element } = preview(undefined);
  for (const id of ["analyze", "transcribe", "list", "setup-link", "request-form"]) {
    element("setup").open = false;
    let prevented = false;
    element(id).listeners[id === "request-form" ? "submit" : "click"]({ preventDefault() { prevented = true; } });
    assert.equal(element("setup").open, true);
    assert.equal(element("setup").scrolled, true);
    assert.equal(element("setup").focused, true);
    if (["request-form", "setup-link"].includes(id)) assert.equal(prevented, true);
  }
});

test("HTML includes readable instructions even before scripts can load", () => {
  const html = fs.readFileSync(path.join(__dirname, "../browser/extension/app.html"), "utf8");
  assert.match(html, /<script src="boot.js" defer><\/script>/);
  assert.match(html, /Samotný soubor app.html ani náhled v Codexu přepis spustit neumí/);
  assert.match(html, /chrome:\/\/extensions/);
  assert.match(html, /browser\/dist\/chrome/);
  assert.doesNotMatch(html, /id="transcribe"[^>]*disabled/);
});
