import { HOST_NAME, TranscriptTransfer, videoId } from "./protocol.js";

const api = globalThis.browser || globalThis.chrome;
const $ = (id) => document.getElementById(id);
const transfer = new TranscriptTransfer();
let port = null;
let connected = false;
let busy = false;
let filename = "prepis.txt";
let pingTimer;
let downloadURL;
let jobSerial = 0;
let resultKind = "transcript";
let jobAction = "";
let results = {};

function status(text, kind = "") {
  $("status").textContent = text;
  $("status").className = `status ${kind}`;
}

function setBusy(value) {
  busy = value;
  $("inputs").disabled = value;
  $("transcribe").disabled = value;
  $("analyze").disabled = value;
  $("list").disabled = value;
  $("cancel").hidden = !value;
  $("reconnect").disabled = value;
  $("output").setAttribute("aria-busy", String(value));
}

function connectionIssue(message) {
  $("connection").textContent = message;
  $("startup-message").textContent = message;
  $("startup-notice").hidden = false;
  $("setup").open = true;
}

function clearResult() {
  transfer.reset();
  results = {};
  $("result-switch").hidden = true;
  $("saved").textContent = "";
  $("saved").hidden = true;
  $("output").value = "";
  $("output").hidden = true;
  $("empty").hidden = false;
  $("copy").disabled = true;
  $("download").disabled = true;
  $("count").textContent = "";
  if (downloadURL) URL.revokeObjectURL(downloadURL);
  downloadURL = null;
}

function showResult(kind) {
  const result = results[kind];
  if (!result) return;
  filename = result.filename;
  $("output").value = result.text;
  $("output").hidden = false;
  $("empty").hidden = true;
  $("copy").disabled = false;
  $("download").disabled = false;
  $("result-title").textContent = kind === "summary" ? "Shrnutí a zpětná vazba" : "Tvůj přepis";
  let characters = 0;
  for (const unused of result.text) characters++;
  $("count").textContent = `${characters.toLocaleString("cs-CZ")} znaků`;
  for (const name of ["transcript", "summary"]) {
    $(`show-${name}`).disabled = !results[name];
    $(`show-${name}`).setAttribute("aria-pressed", String(name === kind));
  }
}

function fail(text) {
  transfer.reset();
  setBusy(false);
  status(text, "error");
}

function disconnect() {
  jobSerial++;
  clearTimeout(pingTimer);
  const previous = port;
  port = null;
  connected = false;
  previous?.disconnect();
}

function connect() {
  disconnect();
  setBusy(false);
  $("connection").textContent = "Připojuji lokální nástroj…";
  try {
    const current = api.runtime.connectNative(HOST_NAME);
    port = current;
    current.onMessage.addListener((message) => {
      if (current !== port) return;
      try {
        if (message.type === "ready") {
          clearTimeout(pingTimer);
          connected = message.ready === true;
          $("connection").textContent = connected ? `Lokální nástroj připojen · ytt ${message.version}` : message.error;
          $("ai-connection").textContent = message.aiAvailable
            ? `AI: ${message.aiModelName || message.aiModel || "Codex"} · effort ${message.aiEffort === "high" ? "vysoký (high)" : (message.aiEffort || "výchozí")}. Přihlášení přes Codex.`
            : "Pro AI shrnutí potřebuješ Codex CLI a přihlášení přes codex login.";
          $("setup").open = !connected;
          $("startup-notice").hidden = connected;
          if (!connected) connectionIssue(message.error || "Lokální nástroj není připravený. Dokonči instalaci podle postupu níže.");
          setBusy(busy);
          return;
        }
        if (!busy) return;
        switch (message.type) {
          case "status": status(message.text, "busy"); break;
          case "saved":
            if (typeof message.folder !== "string" || message.folder.length > 4096) throw new Error("Neplatná cesta k výsledku.");
            $("saved").textContent = `Soubory v počítači: ${message.folder}`;
            $("saved").hidden = false;
            break;
          case "begin":
            resultKind = message.kind || "transcript";
            if (!["transcript", "summary"].includes(resultKind)) throw new Error("Neznámý typ výsledku.");
            transfer.begin(message);
            status(resultKind === "summary" ? "Přenáším odpověď AI…" : "Přenáším hotový přepis…", "busy");
            break;
          case "chunk": transfer.chunk(message); break;
          case "done": {
            const result = transfer.finish(message);
            results[resultKind] = result;
            showResult(resultKind);
            $("result-switch").hidden = jobAction !== "analyze";
            if (message.continuing === true) {
              status("Přepis je uložený. Připravuji AI shrnutí…", "busy");
              break;
            }
            setBusy(false);
            status(resultKind === "summary" ? "Hotovo. Přepis i shrnutí jsou automaticky uložené v počítači." : "Hotovo. Přepis můžeš zkopírovat nebo uložit.");
            break;
          }
          case "error": fail(message.text || "Přepis se nepodařilo získat."); break;
          case "cancelled": transfer.reset(); setBusy(false); status("Zpracování bylo zrušeno."); break;
          default: throw new Error("Lokální nástroj poslal neznámou odpověď.");
        }
      } catch (error) {
        disconnect();
        $("connection").textContent = "Spojení bylo ukončeno. Klikni na Znovu připojit.";
        fail(error.message);
      }
    });
    current.onDisconnect.addListener(() => {
      // Read lastError in its callback scope even for a superseded connection.
      const detail = current.error?.message || api.runtime.lastError?.message || "";
      if (current !== port) return;
      clearTimeout(pingTimer);
      port = null;
      connected = false;
      if (busy) fail(results.transcript ? "Spojení se přerušilo během AI analýzy. Hotový přepis zůstal uložený." : "Spojení s lokálním nástrojem se přerušilo. Přepis není dokončený.");
      setBusy(false);
      connectionIssue(`Lokální nástroj není připojen. Dokonči propojení podle postupu níže a klikni na Znovu připojit. ${detail}`);
    });
    pingTimer = setTimeout(() => {
      if (current !== port) return;
      disconnect();
      connectionIssue("Lokální nástroj neodpovídá. Zkontroluj instalaci podle postupu níže a zkus připojení znovu.");
      setBusy(false);
    }, 10000);
    current.postMessage({ action: "ping" });
  } catch (error) {
    disconnect();
    connectionIssue(`Nepodařilo se připojit lokální nástroj. Zkontroluj instalaci podle postupu níže. ${error.message}`);
    setBusy(false);
  }
}

async function start(action) {
  if (busy) return;
  if (!connected || !port) {
    const message = "Nejdřív propoj rozšíření s lokálním nástrojem podle postupu První spuštění a instalace. Potom klikni na Znovu připojit.";
    connectionIssue(message);
    status(message, "error");
    $("setup").scrollIntoView({ block: "center" });
    $("setup").querySelector("summary").focus();
    return;
  }
  const id = videoId($("url").value);
  if (!id) { status("Vlož platný odkaz na konkrétní YouTube video nebo jeho 11znakové ID.", "error"); $("url").focus(); return; }
  const lang = $("lang").value.trim();
  if (lang && !/^[A-Za-z0-9-]{1,32}(,[A-Za-z0-9-]{1,32}){0,7}$/.test(lang)) {
    status("Jazyk napiš jako kód, například cs nebo cs,en.", "error"); $("lang").focus(); return;
  }
  const preferences = { format: $("format").value, lang, cookiesBrowser: $("cookies").value,
    whisper: $("whisper").checked, model: $("model").value };
  const description = action === "analyze" ? $("description").value.trim() : "";
  if (description.length > 4000 || description.includes("\0")) {
    status("Popis musí být text do 4 000 znaků bez nulových znaků.", "error"); $("description").focus(); return;
  }
  clearResult();
  jobAction = action;
  const serial = ++jobSerial;
  const current = port;
  setBusy(true);
  status("Spouštím zpracování… Tuto kartu nech otevřenou.", "busy");
  // Browser storage holds preferences only. Analyze saves files via the host.
  try { await api.storage.local.set({ preferences }); } catch { /* Saving settings is optional. */ }
  if (!busy || current !== port || serial !== jobSerial) return;
  try { current.postMessage({ action, url: `https://www.youtube.com/watch?v=${id}`, ...preferences, description }); }
  catch (error) { fail(error.message); }
}

$("request-form").addEventListener("submit", (event) => { event.preventDefault(); start("analyze"); });
$("transcribe").addEventListener("click", () => start("transcribe"));
$("show-transcript").addEventListener("click", () => showResult("transcript"));
$("show-summary").addEventListener("click", () => showResult("summary"));
$("list").addEventListener("click", () => start("list"));
$("cancel").addEventListener("click", () => {
  // Reconnecting also discards any already queued chunks from the old job.
  try { port?.postMessage({ action: "cancel" }); } catch { /* The host may already be gone. */ }
  disconnect();
  transfer.reset();
  setBusy(false);
  status(results.transcript ? "Zpracování bylo zrušeno. Hotový přepis zůstal uložený." : "Zpracování bylo zrušeno.");
  connect();
});
$("reconnect").addEventListener("click", connect);
$("copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("output").value); status("Text je zkopírovaný do schránky."); }
  catch { $("output").focus(); $("output").select(); status("Automatické kopírování není dostupné. Text je označený; stiskni Ctrl+C (na Macu Cmd+C)."); }
});
$("download").addEventListener("click", () => {
  if (downloadURL) URL.revokeObjectURL(downloadURL);
  const type = filename.endsWith(".json") ? "application/json" : filename.endsWith(".srt") ? "application/x-subrip" : "text/plain";
  downloadURL = URL.createObjectURL(new Blob([$("output").value], { type: `${type};charset=utf-8` }));
  const link = document.createElement("a");
  link.href = downloadURL;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
});
window.addEventListener("pagehide", disconnect);

async function init() {
  if (!api?.runtime?.connectNative) {
    $("connection").textContent = "Tuto stránku otevři přes ikonu nainstalovaného rozšíření ytt.";
    $("reconnect").disabled = true;
    return;
  }
  const raw = new URLSearchParams(location.search).get("url") || "";
  if (videoId(raw)) $("url").value = raw;
  const id = api.runtime.id;
  $("install-command").textContent = id === "ytt@local"
    ? "python3 browser/install_host.py firefox"
    : `python3 browser/install_host.py chrome ${id}`;
  try {
    const { preferences: p } = await api.storage.local.get("preferences");
    if (p) {
      for (const [element, key] of [["format", "format"], ["cookies", "cookiesBrowser"], ["model", "model"]]) {
        if ([...$(element).options].some((option) => option.value === p[key])) $(element).value = p[key];
      }
      $("lang").value = typeof p.lang === "string" ? p.lang : "";
      $("whisper").checked = p.whisper === true;
    }
  } catch { /* First use and unavailable storage use the defaults. */ }
  connect();
}
init();
