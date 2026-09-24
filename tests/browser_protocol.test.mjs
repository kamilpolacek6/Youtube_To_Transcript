import assert from "node:assert/strict";
import test from "node:test";
import { TranscriptTransfer, videoId } from "../browser/extension/protocol.js";

test("recognizes supported YouTube links and rejects lookalikes and non-web URLs", () => {
  for (const raw of ["-AbCdEfGhIj", "https://youtu.be/-AbCdEfGhIj?t=1", "https://www.youtube.com/watch?v=-AbCdEfGhIj&list=abc",
    "youtube.com/shorts/-AbCdEfGhIj", "https://m.youtube.com/live/-AbCdEfGhIj", "https://www.youtube-nocookie.com/embed/-AbCdEfGhIj"]) {
    assert.equal(videoId(raw), "-AbCdEfGhIj", raw);
  }
  for (const raw of ["", "https://youtube.com.evil.com/watch?v=abcdefghijk", "https://example.org/youtube.com/watch?v=abcdefghijk",
    "file:///youtube.com/watch?v=abcdefghijk", "https://youtube.com/playlist?list=abc", "javascript:alert(1)"]) {
    assert.equal(videoId(raw), null, raw);
  }
});

test("reassembles UTF-8 chunks including emoji and resets after completion", () => {
  const transfer = new TranscriptTransfer();
  const parts = ["Příliš žluťoučký ", "🐎\n", "Text."], text = parts.join("");
  transfer.begin({ filename: "abcdefghijk_prepis.txt", bytes: new TextEncoder().encode(text).length });
  parts.forEach((text, index) => transfer.chunk({ index, text }));
  assert.deepEqual(transfer.finish({ chunks: parts.length }), { text, filename: "abcdefghijk_prepis.txt" });
  assert.equal(transfer.expected, null);
});

test("never accepts incomplete, reordered, oversized or malformed transfers", () => {
  const transfer = new TranscriptTransfer();
  assert.throws(() => transfer.chunk({ index: 0, text: "a" }));
  assert.throws(() => transfer.begin({ filename: "../secret.txt", bytes: 1 }));
  assert.throws(() => transfer.begin({ filename: "video.txt", bytes: 100 * 1024 * 1024 }));
  transfer.begin({ filename: "video.txt", bytes: 3 });
  assert.throws(() => transfer.begin({ filename: "video.txt", bytes: 3 }));
  assert.throws(() => transfer.chunk({ index: 1, text: "a" }));
  transfer.chunk({ index: 0, text: "a" });
  assert.throws(() => transfer.finish({ chunks: 1 }));
  assert.throws(() => transfer.chunk({ index: 1, text: "abcd" }));
});
