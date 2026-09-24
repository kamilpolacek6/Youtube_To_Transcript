#!/usr/bin/env python3
"""Build loadable Chrome/Firefox directories and ZIPs, without npm dependencies."""
import json
from pathlib import Path
import shutil
import struct
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
FILES = ("app.html", "app.css", "boot.js", "app.js", "protocol.js", "background.js")


def icon_png(size):
    """Small geometric play/transcript icon, generated without image libraries."""
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            u, v = x / size, y / size
            play = .25 < u < .62 and abs(v - .39) < (.62 - u) * .57
            line = .23 < u < .77 and (.67 < v < .73 or .81 < v < .86)
            rows.extend((227, 240, 210) if play or line else (23, 107, 81))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))


def build(destination=None):
    destination = Path(destination) if destination else HERE / "dist"
    for browser in ("chrome", "firefox"):
        folder = destination / browser
        folder.mkdir(parents=True, exist_ok=True)
        icons = {str(size): f"icons/{size}.png" for size in (16, 32, 48, 128)}
        manifest = {
            "manifest_version": 3, "name": "ytt — YouTube → přepis", "version": "0.2.2",
            "description": "Přepis otevřeného YouTube videa a AI shrnutí přes tvůj Codex.",
            "permissions": ["activeTab", "nativeMessaging", "clipboardWrite", "storage"],
            "action": {"default_title": "Přepsat a shrnout video v ytt", "default_icon": icons},
            "icons": icons,
            "content_security_policy": {"extension_pages": "script-src 'self'; object-src 'none'"},
        }
        if browser == "chrome":
            manifest["minimum_chrome_version"] = "109"
            manifest["background"] = {"service_worker": "background.js"}
        else:
            manifest["background"] = {"scripts": ["background.js"]}
            manifest["browser_specific_settings"] = {"gecko": {"id": "ytt@local", "strict_min_version": "115.0"}}
        (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for name in FILES:
            shutil.copyfile(HERE / "extension" / name, folder / name)
        (folder / "icons").mkdir(exist_ok=True)
        for size, name in icons.items():
            (folder / name).write_bytes(icon_png(int(size)))
        archive = destination / f"ytt-{browser}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
            for name in ("manifest.json", *FILES, *icons.values()):
                out.write(folder / name, name)
        print(f"{browser}: {folder}\nZIP: {archive}")


if __name__ == "__main__":
    build()
