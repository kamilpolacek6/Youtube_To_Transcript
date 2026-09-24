"""Offline fixture used only by the optional real-browser integration test."""
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ytt


def fake_download(binary, args, verbose):
    video_id = args[-1].split("v=")[-1]
    if video_id == "bbbbbbbbbbb":
        return subprocess.CompletedProcess(args, 1, "", "ERROR: private video")
    if video_id == "ccccccccccc":
        marker = os.environ.get("YTT_TEST_PID_FILE")
        if marker:
            Path(marker).write_text(str(os.getpid()))
        time.sleep(60)
    if "--dump-single-json" in args:
        return subprocess.CompletedProcess(args, 0, json.dumps({
            "id": video_id, "title": "Jak číst svět kolem nás — zkušební video",
            "uploader": "Ukázkový kanál", "upload_date": "20260912", "duration": 1200,
            "language": "cs", "subtitles": {"cs": [{"ext": "json3"}]}}, ensure_ascii=False), "")
    filename = args[args.index("-o") + 1].replace("%(ext)s", "cs.json3")
    text = "Každé tvrzení má svůj kontext. Ptejme se, odkud informace pochází a co nám skutečně říká. 🐎"
    Path(filename).write_text(json.dumps({"events": [
        {"tStartMs": i * 6000, "dDurationMs": 5000, "segs": [{"utf8": text}]} for i in range(200)
    ]}, ensure_ascii=False), encoding="utf-8")
    return subprocess.CompletedProcess(args, 0, "", "")


if __name__ == "__main__":
    if "--fake-codex" in sys.argv:
        payload = json.load(sys.stdin)
        assert isinstance(payload["requirements"], str)
        assert "Ptejme se" in payload["text"]
        assert payload["text"].count("🐎") == 200
        if "ddddddddddd" in payload["source"]:
            print("usage limit reached", file=sys.stderr)
            raise SystemExit(1)
        if "eeeeeeeeeee" in payload["source"]:
            Path(os.environ["YTT_TEST_PID_FILE"]).write_text(str(os.getpid()))
            time.sleep(60)
        target = Path(sys.argv[sys.argv.index("--output-last-message") + 1])
        target.write_text("## Hlavní myšlenky\n\n[00:00:00] Informace mají kontext.\n\n## Zpětná vazba\n\nPtej se po zdrojích. Tvrzení nejsou nezávisle ověřena. 🐎\n", encoding="utf-8")
        if payload["requirements"]:
            with target.open("a", encoding="utf-8") as out:
                out.write("\nPožadavek uživatele: " + payload["requirements"] + "\n")
    elif "--native" in sys.argv:
        from browser import native_host
        from browser import ai
        original = native_host.make_command
        original_ai = ai.make_command

        def fixture_command(message):
            command, filename = original(message)
            command[2] = str(Path(__file__).resolve())
            return command, filename

        def fixture_ai(executable, folder, answer):
            command = original_ai(executable, folder, answer)
            return [sys.executable, str(Path(__file__).resolve()), "--fake-codex", *command[1:]]

        def fixture_save(output, video_id, filename):
            folder = Path(tempfile.mkdtemp(prefix=video_id + "_", dir=os.environ["YTT_TEST_OUTPUT_DIR"]))
            shutil.copyfile(output, folder / filename)
            return folder

        with patch.object(native_host, "make_command", side_effect=fixture_command), \
                patch.object(native_host, "save_transcript", side_effect=fixture_save), \
                patch.object(ai, "find_codex", return_value=sys.executable), \
                patch.object(ai, "make_command", side_effect=fixture_ai):
            native_host.serve(sys.stdin.buffer, sys.stdout.buffer)
    else:
        with patch.object(ytt, "run_ytdlp", side_effect=fake_download):
            raise SystemExit(ytt.main())
