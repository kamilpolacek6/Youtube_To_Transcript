/* Optional offline integration test. Requires Playwright and its Chromium.
 * Uses only a temporary browser profile and native-host registration.
 */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const shellQuote = (text) => "'" + text.replaceAll("'", "'\\''") + "'";

async function until(check, description) {
  for (let i = 0; i < 100; i++) {
    if (await check()) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error(`Timeout: ${description}`);
}

(async () => {
  const tmp = await fs.mkdtemp(path.join(os.tmpdir(), "ytt-browser-smoke-"));
  const profile = path.join(tmp, "profile");
  const extensionPath = path.join(root, "browser/dist/chrome");
  const marker = path.join(tmp, "child.pid");
  const errors = [];
  let context;
  try {
    context = await chromium.launchPersistentContext(profile, {
      headless: true, executablePath: process.env.YTT_BROWSER_PATH || undefined,
      ignoreDefaultArgs: ["--disable-extensions"],
      args: [`--disable-extensions-except=${extensionPath}`, `--load-extension=${extensionPath}`],
      env: { ...process.env, YTT_TEST_PID_FILE: marker, YTT_TEST_OUTPUT_DIR: tmp },
      viewport: { width: 1360, height: 1000 }, acceptDownloads: true,
    });
    const worker = context.serviceWorkers()[0] || await context.waitForEvent("serviceworker", { timeout: 15000 });
    const id = new URL(worker.url()).host;
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(`chrome-extension://${id}/app.html?url=https%3A%2F%2Fyoutu.be%2Fabcdefghijk`);
    await until(async () => (await page.locator("#connection").textContent()).includes("není připojen"), "missing native host is explained");
    assert.equal(await page.locator("#startup-notice").isVisible(), true);
    assert.equal(await page.locator("#transcribe").isEnabled(), true);
    assert.equal(await page.locator("#analyze").isEnabled(), true);
    await page.locator("#transcribe").click();
    assert.match(await page.locator("#status").textContent(), /Nejdřív propoj/);
    assert.equal(await page.locator("#setup").getAttribute("open"), "");
    const hostDir = path.join(profile, "NativeMessagingHosts");
    await fs.mkdir(hostDir, { recursive: true });
    const launcher = path.join(tmp, "host");
    await fs.writeFile(launcher, `#!/bin/sh\nexec ${shellQuote(path.join(root, ".venv/bin/python"))} ${shellQuote(path.join(root, "tests/browser_fixture.py"))} --native\n`, { mode: 0o755 });
    await fs.writeFile(path.join(hostDir, "cz.ytt.transcript.json"), JSON.stringify({
      name: "cz.ytt.transcript", description: "ytt offline integration fixture", path: launcher,
      type: "stdio", allowed_origins: [`chrome-extension://${id}/`],
    }));
    await page.locator("#reconnect").click();
    await until(async () => (await page.locator("#connection").textContent()).includes("Lokální nástroj připojen"), "native host connection");
    assert.equal(await page.locator("#startup-notice").isVisible(), false);
    assert.match(await page.locator("#ai-connection").textContent(), /GPT-6 Astra.*vysoký \(high\)/);
    assert.equal(await page.locator("#url").inputValue(), "https://youtu.be/abcdefghijk");
    await page.screenshot({ path: path.join(root, "browser/dist/preview.png"), fullPage: true });
    await page.locator("#transcribe").click();
    await until(async () => await page.locator("#copy").isEnabled(), "completed transcript");
    const output = await page.locator("#output").inputValue();
    assert.ok(output.includes("Jak číst svět kolem nás"));
    assert.ok(output.includes("[00:00:00]"));
    assert.equal((output.match(/🐎/gu) || []).length, 200);
    await page.screenshot({ path: path.join(root, "browser/dist/preview-result.png"), fullPage: true });
    const downloadEvent = page.waitForEvent("download");
    await page.locator("#download").click();
    const download = await downloadEvent;
    assert.equal(download.suggestedFilename(), "abcdefghijk_prepis.txt");
    assert.equal(await fs.readFile(await download.path(), "utf8"), output);
    await page.locator("#copy").click();
    await until(async () => /zkopírovaný|označený/.test(await page.locator("#status").textContent()), "asynchronous clipboard write");
    await page.getByText("Další možnosti", { exact: true }).click();
    await page.locator("#format").selectOption("json");
    await page.locator("#transcribe").click();
    await until(async () => await page.locator("#copy").isEnabled(), "JSON export");
    assert.equal(JSON.parse(await page.locator("#output").inputValue()).segments.length, 200);
    await page.locator("#list").click();
    await until(async () => await page.locator("#copy").isEnabled(), "subtitle list");
    assert.match(await page.locator("#output").inputValue(), /Rucni titulky/);
    // A single main-button click generates, saves, sends to AI and shows its answer.
    await page.getByText("Další možnosti", { exact: true }).click();
    assert.equal(await page.locator("#description").inputValue(), "");
    await page.locator("#analyze").click();
    await until(async () => /Přepis i shrnutí/.test(await page.locator("#status").textContent()), "automatic AI summary");
    assert.match(await page.locator("#output").inputValue(), /Zpětná vazba/);
    assert.equal(await page.locator("#show-summary").getAttribute("aria-pressed"), "true");
    const savedFolder = (await page.locator("#saved").textContent()).replace("Soubory v počítači: ", "");
    const summary = await page.locator("#output").inputValue();
    assert.equal(await fs.readFile(path.join(savedFolder, "abcdefghijk_shrnuti.md"), "utf8"), summary);
    await page.screenshot({ path: path.join(root, "browser/dist/preview-ai.png"), fullPage: true });
    await page.locator("#show-transcript").click();
    assert.equal((await page.locator("#output").inputValue()).match(/🐎/gu).length, 200);
    assert.equal(await fs.readFile(path.join(savedFolder, "abcdefghijk_prepis.txt"), "utf8"), await page.locator("#output").inputValue());
    await page.locator("#show-summary").click();
    const summaryDownloadEvent = page.waitForEvent("download");
    await page.locator("#download").click();
    const summaryDownload = await summaryDownloadEvent;
    assert.equal(summaryDownload.suggestedFilename(), "abcdefghijk_shrnuti.md");
    assert.equal(await fs.readFile(await summaryDownload.path(), "utf8"), summary);
    // Description travels through the native host into the AI input, without
    // persisting as a default for another video or changing transcript exports.
    const description = 'Jen pět bodů.\nZaměř se na "zdroje" a rizika 🐎.';
    await page.locator("#description").fill(description);
    await page.locator("#analyze").click();
    await until(async () => /Přepis i shrnutí/.test(await page.locator("#status").textContent()), "custom description summary");
    assert.ok((await page.locator("#output").inputValue()).includes(description));
    await page.screenshot({ path: path.join(root, "browser/dist/preview-description.png"), fullPage: true });
    const storage = await page.evaluate(() => chrome.storage.local.get(null));
    assert.ok(!JSON.stringify(storage).includes(description));
    await page.reload();
    await until(async () => (await page.locator("#connection").textContent()).includes("Lokální nástroj připojen"), "connection after reload");
    assert.equal(await page.locator("#description").inputValue(), "");
    // AI failure preserves the completed transcript and enables exports.
    await page.locator("#url").fill("ddddddddddd");
    await page.locator("#analyze").click();
    await until(async () => /limitu účtu/.test(await page.locator("#status").textContent()), "AI failure");
    assert.equal(await page.locator("#copy").isEnabled(), true);
    assert.equal(await page.locator("#show-summary").isDisabled(), true);
    assert.equal((await page.locator("#output").inputValue()).match(/🐎/gu).length, 200);
    const failedFolder = (await page.locator("#saved").textContent()).replace("Soubory v počítači: ", "");
    assert.equal(await fs.readFile(path.join(failedFolder, "ddddddddddd_prepis.txt"), "utf8"), await page.locator("#output").inputValue());
    // Cancel while AI is running must kill that child, too.
    await page.locator("#url").fill("eeeeeeeeeee");
    await page.locator("#analyze").click();
    await until(async () => fs.stat(marker).then(() => true, () => false), "AI subprocess start");
    const aiPid = Number(await fs.readFile(marker, "utf8"));
    await page.locator("#cancel").click();
    await until(async () => { try { process.kill(aiPid, 0); return false; } catch (error) { return error.code === "ESRCH"; } }, "cancel kills AI subprocess");
    await until(async () => (await page.locator("#connection").textContent()).includes("Lokální nástroj připojen"), "reconnection after AI cancel");
    assert.match(await page.locator("#status").textContent(), /přepis zůstal uložený/);
    assert.equal(await page.locator("#download").isEnabled(), true);
    await fs.unlink(marker);
    await page.locator("#url").fill("https://youtube.com.evil.example/watch?v=abcdefghijk");
    await page.locator("#transcribe").click();
    assert.match(await page.locator("#status").textContent(), /platný odkaz/);
    await page.locator("#url").fill("bbbbbbbbbbb");
    await page.locator("#transcribe").click();
    await until(async () => (await page.locator("#status").getAttribute("class")).includes("error"), "failed download");
    assert.equal(await page.locator("#copy").isDisabled(), true);
    assert.equal(await page.locator("#output").inputValue(), "");
    await page.locator("#url").fill("ccccccccccc");
    await page.locator("#transcribe").click();
    await until(async () => fs.stat(marker).then(() => true, () => false), "slow subprocess start");
    const pid = Number(await fs.readFile(marker, "utf8"));
    await page.locator("#cancel").click();
    await until(async () => { try { process.kill(pid, 0); return false; } catch (error) { return error.code === "ESRCH"; } }, "cancel kills subprocess");
    await until(async () => (await page.locator("#connection").textContent()).includes("Lokální nástroj připojen"), "reconnection after cancel");
    assert.match(await page.locator("#status").textContent(), /zrušeno/);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: path.join(root, "browser/dist/preview-mobile.png"), fullPage: true });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
    // Closing the extension tab must also kill its running CLI process.
    await fs.unlink(marker);
    await page.locator("#transcribe").click();
    await until(async () => fs.stat(marker).then(() => true, () => false), "second slow subprocess");
    const closePid = Number(await fs.readFile(marker, "utf8"));
    await page.close();
    await until(async () => { try { process.kill(closePid, 0); return false; } catch (error) { return error.code === "ESRCH"; } }, "tab close kills subprocess");
    assert.deepEqual(errors, []);
    console.log("PASS: Chromium/native protocol, automatic transcript+AI files, summary switching/download, AI failure+cancel, TXT+JSON, copy, list, validation, missing host, cancel, tab close, mobile layout.");
  } catch (error) {
    if (context) {
      for (const page of context.pages()) {
        console.error("Page:", page.url(), await page.locator("body").innerText().catch(() => "unavailable"));
      }
    }
    throw error;
  } finally {
    await context?.close();
    await fs.rm(tmp, { recursive: true, force: true });
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
