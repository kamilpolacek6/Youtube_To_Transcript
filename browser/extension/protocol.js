export const HOST_NAME = "cz.ytt.transcript";
export const MAX_OUTPUT = 64 * 1024 * 1024;

export function videoId(raw) {
  raw = raw.trim().replace(/^["']|["']$/g, "");
  const valid = (id) => /^[A-Za-z0-9_-]{11}$/.test(id || "");
  if (valid(raw)) return raw;
  let url;
  try { url = new URL(raw.includes("://") ? raw : `https://${raw}`); } catch { return null; }
  if (!["http:", "https:"].includes(url.protocol)) return null;
  const host = url.hostname.replace(/^www\./, "").replace(/^m\./, "");
  const parts = url.pathname.split("/").filter(Boolean);
  if (host === "youtu.be") return valid(parts[0]) ? parts[0] : null;
  if (!["youtube.com", "youtube-nocookie.com"].some((name) => host === name || host.endsWith(`.${name}`))) return null;
  const id = url.searchParams.get("v");
  if (valid(id)) return id;
  for (let i = 0; i < parts.length - 1; i++) {
    if (["shorts", "embed", "live", "v"].includes(parts[i]) && valid(parts[i + 1])) return parts[i + 1];
  }
  return null;
}

// A result becomes visible/exportable only after both sequence and byte count
// have been checked. A broken native connection must not produce a partial file.
export class TranscriptTransfer {
  constructor() { this.reset(); }
  reset() { this.parts = []; this.expected = null; this.received = 0; this.filename = ""; }
  begin(message) {
    if (this.expected !== null || !Number.isInteger(message.bytes) || message.bytes <= 0 || message.bytes > MAX_OUTPUT ||
        typeof message.filename !== "string" || !/^[A-Za-z0-9_-]+\.(txt|json|srt|md)$/.test(message.filename)) {
      throw new Error("Neplatná hlavička přepisu.");
    }
    this.expected = message.bytes;
    this.filename = message.filename;
  }
  chunk(message) {
    if (this.expected === null || message.index !== this.parts.length || typeof message.text !== "string" || !message.text) {
      throw new Error("Části přepisu nedorazily ve správném pořadí.");
    }
    this.received += new TextEncoder().encode(message.text).length;
    if (this.received > this.expected) throw new Error("Přepis překročil ohlášenou velikost.");
    this.parts.push(message.text);
  }
  finish(message) {
    if (this.expected === null || message.chunks !== this.parts.length || this.received !== this.expected) {
      throw new Error("Přepis nedorazil celý. Zkus ho načíst znovu.");
    }
    const result = { text: this.parts.join(""), filename: this.filename };
    this.reset();
    return result;
  }
}
