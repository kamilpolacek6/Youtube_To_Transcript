// Keep the explanation usable even when app.html is opened as a local file.
// ES modules cannot reliably load from file://, so detect the extension first.
(() => {
  const $ = (id) => document.getElementById(id);
  const api = globalThis.browser || globalThis.chrome;
  const notice = $("startup-notice");

  function showUnavailable(message) {
    notice.hidden = false;
    $("startup-message").textContent = message;
    $("connection").textContent = message;
    $("status").textContent = message;
    $("setup").open = true;
    $("reconnect").hidden = true;
    $("transcribe").textContent = "Jak spustit přepis";
    $("analyze").textContent = "Jak spustit přepis a shrnutí";
    for (const id of ["analyze", "transcribe", "list"]) {
      $(id).disabled = false;
      $(id).addEventListener("click", showSetup);
    }
    $("request-form").addEventListener("submit", (event) => { event.preventDefault(); showSetup(); });
  }

  function showSetup() {
    $("setup").open = true;
    $("setup").scrollIntoView({ block: "center" });
    $("setup").querySelector("summary").focus();
  }

  $("setup-link").addEventListener("click", (event) => { event.preventDefault(); showSetup(); });
  if (!api?.runtime?.id || !api.runtime.connectNative) {
    showUnavailable("Toto je náhled stránky, ve kterém přepis nelze spustit. Načti rozšíření do Chromu a otevři ho přes ikonu ytt. Postup je níže.");
    return;
  }
  notice.hidden = true;
  import("./app.js").catch(() => {
    showUnavailable("Rozšíření se nepodařilo spustit. Na stránce Rozšíření v prohlížeči klikni u ytt na Obnovit a otevři ho znovu přes jeho ikonu.");
  });
})();
