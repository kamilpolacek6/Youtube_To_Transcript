#!/usr/bin/env python3
"""Register this project's native host for the current Linux/macOS user."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import sys

ROOT = Path(__file__).resolve().parents[1]
HOST_NAME = "cz.ytt.transcript"
FIREFOX_ID = "ytt@local"


def extension_profile(root, extension_id):
    """Find only this extension; do not report unrelated profile contents."""
    for filename in ("Preferences", "Secure Preferences"):
        for path in root.glob("*/" + filename):
            try:
                settings = json.loads(path.read_text(encoding="utf-8")).get("extensions", {}).get("settings", {})
                if extension_id in settings:
                    return path.parent
            except (OSError, ValueError, AttributeError, TypeError):
                continue
    return None


def check_chromium_packaging(browser, extension_id, platform, home, native_root):
    if browser != "chromium" or platform != "linux":
        return
    snap_profile = extension_profile(home / "snap/chromium/common/chromium", extension_id)
    native_profile = extension_profile(native_root, extension_id)
    if snap_profile and not native_profile:
        raise ValueError(
            f"Rozšíření {extension_id} je načtené v Chromiu ze Snapu ({snap_profile}).\n"
            "  Tento instalátor podporuje přímé propojení s běžným Chromiem, nikoli se Snapem.\n"
            "  Správné ID ani opakovaná registrace v ~/.config/chromium to nevyřeší.\n"
            "  Načti stejnou složku browser/dist/chrome do běžného Google Chrome,\n"
            "  pak spusť: python3 browser/install_host.py chrome ID_Z_CHROMU\n"
            "  Nebo použij běžnou instalaci Chromia mimo Snap a registraci zopakuj."
        )
    if snap_profile:
        print("Upozornění: ytt je načtené také v Chromiu ze Snapu. Tato registrace propojí pouze běžné Chromium.", file=sys.stderr)


def manifest_directory(browser, platform, home, config=None):
    if platform == "linux":
        if browser == "firefox":
            return home / ".mozilla/native-messaging-hosts"
        profiles = {"chrome": "google-chrome", "chromium": "chromium", "edge": "microsoft-edge",
                    "brave": "BraveSoftware/Brave-Browser"}
        return (config or home / ".config") / profiles[browser] / "NativeMessagingHosts"
    if platform == "darwin":
        profiles = {"firefox": "Mozilla", "chrome": "Google/Chrome", "chromium": "Chromium",
                    "edge": "Microsoft Edge", "brave": "BraveSoftware/Brave-Browser"}
        return home / "Library/Application Support" / profiles[browser] / "NativeMessagingHosts"
    raise ValueError("Instalátor podporuje Linux a macOS. Windows zatím není připravený.")


def make_manifest(browser, extension_id, launcher):
    result = {"name": HOST_NAME, "description": "ytt — lokální přepis YouTube",
              "path": str(launcher.resolve()), "type": "stdio"}
    if browser == "firefox":
        result["allowed_extensions"] = [FIREFOX_ID]
    else:
        if not re.fullmatch("[a-p]{32}", extension_id or ""):
            raise ValueError("Za názvem prohlížeče zadej ID rozšíření (32 písmen a–p) ze stránky Rozšíření.")
        result["allowed_origins"] = [f"chrome-extension://{extension_id}/"]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", choices=["firefox", "chrome", "chromium", "edge", "brave"])
    parser.add_argument("extension_id", nargs="?")
    parser.add_argument("--dry-run", action="store_true", help="pouze ukázat změny")
    args = parser.parse_args(argv)
    launcher = ROOT / "browser/ytt-native"
    try:
        config_raw = os.environ.get("XDG_CONFIG_HOME")
        config = Path(config_raw) if config_raw and Path(config_raw).is_absolute() else None
        folder = manifest_directory(args.browser, sys.platform, Path.home(), config)
        manifest = make_manifest(args.browser, args.extension_id, launcher)
        check_chromium_packaging(args.browser, args.extension_id, sys.platform, Path.home(), folder.parent)
        python = ROOT / ".venv/bin/python"
        if not python.is_file():
            raise ValueError("Nejdřív spusť ./install.sh v adresáři projektu.")
        # Absolute interpreter path works even when the browser has a minimal PATH.
        script = "#!/bin/sh\nexec " + shlex.quote(str(python)) + " " + shlex.quote(str(ROOT / "browser/native_host.py")) + ' "$@"\n'
        path = folder / f"{HOST_NAME}.json"
        print(f"Spouštěč: {launcher}\nRegistrace: {path}")
        if args.dry_run:
            print(json.dumps(manifest, ensure_ascii=False, indent=2))
            return 0
        if path.exists():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing.get("path") != manifest["path"]:
                raise ValueError(f"Registrace {path} patří jiné instalaci. Nejdřív ji ručně zkontroluj.")
            if args.browser != "firefox":
                manifest["allowed_origins"] = sorted(set(existing.get("allowed_origins", []) + manifest["allowed_origins"]))
        launcher.write_text(script, encoding="utf-8")
        launcher.chmod(0o755)
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("Hotovo. V rozšíření klikni na Znovu připojit.")
        return 0
    except (ValueError, OSError) as error:
        print(f"Chyba: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
