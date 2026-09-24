#!/usr/bin/env python3
"""A small, bounded native-messaging API around the existing CLI.

stdout belongs exclusively to the browser protocol. The CLI runs in a child
process and its output is sent only after successful completion.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ytt
from browser import ai

HOST_NAME = "cz.ytt.transcript"
MAX_REQUEST = 64 * 1024
MAX_MESSAGE = 1024 * 1024
MAX_OUTPUT = 64 * 1024 * 1024
CHUNK_CHARS = 32 * 1024
FORMATS = ("txt", "prose", "prompt", "json", "srt")
BROWSERS = ("", "firefox", "chrome", "chromium", "brave", "edge", "vivaldi", "opera", "safari")


def read_exact(stream, size):
    result = bytearray()
    while len(result) < size:
        part = stream.read(size - len(result))
        if not part:
            if not result:
                return None
            raise ValueError("Neúplná zpráva z prohlížeče.")
        result.extend(part)
    return bytes(result)


def read_message(stream):
    header = read_exact(stream, 4)
    if header is None:
        return None
    size = struct.unpack("=I", header)[0]
    if not 0 < size <= MAX_REQUEST:
        raise ValueError("Nepovolená délka požadavku.")
    body = read_exact(stream, size)
    if body is None:
        raise ValueError("Chybí obsah požadavku.")
    message = json.loads(body.decode("utf-8"))
    if not isinstance(message, dict):
        raise ValueError("Požadavek musí být JSON objekt.")
    return message


def write_message(stream, message):
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) >= MAX_MESSAGE:
        raise ValueError("Odpověď překračuje limit prohlížeče.")
    stream.write(struct.pack("=I", len(body)))
    stream.write(body)
    stream.flush()


def make_command(message):
    """Accept values, never arbitrary CLI flags, paths, profiles or commands."""
    if message.get("action") not in ("transcribe", "list", "analyze"):
        raise ValueError("Neznámá akce.")
    if message["action"] == "analyze":
        ai.validate_description(message.get("description", ""))
    raw = message.get("url", "")
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError("Neplatný odkaz na video.")
    video_id = ytt.parse_video_id(raw)
    fmt = message.get("format", "prompt")
    if fmt not in FORMATS:
        raise ValueError("Neznámý formát.")
    if message["action"] == "analyze":
        fmt = "txt"
    lang = message.get("lang", "")
    if not isinstance(lang, str) or (lang and not re.fullmatch(r"[A-Za-z0-9-]{1,32}(,[A-Za-z0-9-]{1,32}){0,7}", lang)):
        raise ValueError("Jazyk zadej jako kód, například cs nebo cs,en.")
    cookies = message.get("cookiesBrowser", "")
    if cookies not in BROWSERS:
        raise ValueError("Neznámý prohlížeč pro cookies.")
    whisper = message.get("whisper", False)
    if not isinstance(whisper, bool):
        raise ValueError("Neplatná volba Whisperu.")
    model = message.get("model", "small")
    if model not in ytt.WHISPER_MODELS:
        raise ValueError("Neznámý model Whisperu.")
    python = ROOT / ".venv/bin/python"
    if not python.is_file():
        raise ValueError("Chybí lokální instalace. V adresáři projektu spusť ./install.sh.")
    command = [str(python), "-u", str(ROOT / "ytt.py"), "--stdout", "--format", fmt]
    if message["action"] == "list":
        command.append("--list")
    if lang:
        command.extend(["--lang", lang])
    if cookies:
        command.extend(["--cookies-from-browser", cookies])
    if whisper and message["action"] != "list":
        command.extend(["--whisper", "--whisper-model", model])
    command.extend(["--", ytt.WATCH.format(video_id)])
    ext = fmt if fmt in ("srt", "json") else "txt"
    filename = f"{video_id}_{'titulky' if message['action'] == 'list' else 'prepis'}.{ext if message['action'] != 'list' else 'txt'}"
    return command, filename


def stop_process(proc):
    """Terminate yt-dlp/ffmpeg too, not just the Python CLI parent."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    # A grandchild may remain even when the CLI has already exited.
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()


def send_output(path, filename, send, cancel, *, kind=None, continuing=False):
    header = {"type": "begin", "filename": filename, "bytes": path.stat().st_size}
    if kind:
        header["kind"] = kind
    send(header)
    count = 0
    with path.open(encoding="utf-8", newline="") as output:
        while text := output.read(CHUNK_CHARS):
            if cancel.is_set():
                return
            send({"type": "chunk", "index": count, "text": text})
            count += 1
    done = {"type": "done", "chunks": count}
    if continuing:
        done["continuing"] = True
    send(done)


def save_transcript(output, video_id, filename):
    destination = ROOT / "transcripts"
    destination.mkdir(exist_ok=True)
    # Unique private directory: repeated clicks never overwrite earlier results.
    folder = Path(tempfile.mkdtemp(prefix=f"{video_id}_", dir=destination))
    shutil.copyfile(output, folder / filename)
    return folder


def run_job(message, send, cancel):
    command, filename = make_command(message)
    timeout = 6 * 3600 if message.get("whisper") else 5 * 60
    send({"type": "status", "text": "Načítám video a dostupné titulky…"})
    with tempfile.TemporaryDirectory(prefix="ytt-browser-") as folder:
        output_path = Path(folder) / "output"
        log_path = Path(folder) / "log"
        with output_path.open("wb") as output, log_path.open("wb") as log:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output, stderr=log,
                                    cwd=ROOT, start_new_session=True)
            deadline = time.monotonic() + timeout
            log_offset = 0
            try:
                while proc.poll() is None:
                    if cancel.wait(0.2):
                        return
                    if time.monotonic() > deadline:
                        raise ValueError("Zpracování překročilo časový limit. Zkus video znovu nebo použij CLI.")
                    if output_path.stat().st_size > MAX_OUTPUT or log_path.stat().st_size > MAX_OUTPUT:
                        raise ValueError("Výsledek je příliš velký. Použij CLI s --chunk.")
                    with log_path.open("rb") as progress:
                        progress.seek(log_offset)
                        recent = progress.read(8192)
                        log_offset = progress.tell()
                    if recent.strip():
                        send({"type": "status", "text": recent.decode("utf-8", errors="replace").strip()[-2000:]})
                if cancel.is_set():
                    return
                if proc.returncode:
                    with log_path.open("rb") as errors:
                        errors.seek(max(0, log_path.stat().st_size - 6000))
                        detail = errors.read().decode("utf-8", errors="replace").strip()
                    raise ValueError(detail or "Přepis se nepodařilo získat.")
            finally:
                stop_process(proc)
        size = output_path.stat().st_size
        if not 0 < size <= MAX_OUTPUT:
            raise ValueError("Přepis je prázdný nebo příliš velký. Použij CLI s --chunk.")
        if message.get("action") != "analyze":
            send_output(output_path, filename, send, cancel)
            return
        video_id = ytt.parse_video_id(message["url"])
        saved = save_transcript(output_path, video_id, filename)
        send({"type": "saved", "folder": str(saved)})
        send_output(output_path, filename, send, cancel, kind="transcript", continuing=True)
        if cancel.is_set():
            return
        try:
            summary = ai.summarize(output_path.read_text(encoding="utf-8"), ytt.WATCH.format(video_id),
                                   lambda text: send({"type": "status", "text": text}), cancel, stop_process,
                                   description=message.get("description", ""))
        except ai.Cancelled:
            return
        if cancel.is_set():
            return
        summary_name = f"{video_id}_shrnuti.md"
        staging = saved / ".shrnuti.tmp"
        staging.write_text(summary, encoding="utf-8")
        staging.replace(saved / summary_name)
        send_output(saved / summary_name, summary_name, send, cancel, kind="summary")


def serve(source, sink):
    lock = threading.Lock()
    cancel = threading.Event()
    worker = None

    def send(message):
        with lock:
            write_message(sink, message)

    def work(message):
        try:
            run_job(message, send, cancel)
        except BrokenPipeError:
            cancel.set()
        except Exception as error:
            try:
                send({"type": "error", "text": str(error)[:6000]})
            except OSError:
                cancel.set()

    def terminate(signum, frame):
        raise SystemExit(0)

    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, terminate)
    try:
        while (message := read_message(source)) is not None:
            action = message.get("action")
            if action == "ping":
                try:
                    if not (ROOT / ".venv/bin/python").is_file():
                        raise ytt.YttError("Chybí lokální instalace. V adresáři projektu spusť ./install.sh.")
                    ytt.find_ytdlp()
                    ready, error = True, ""
                except ytt.YttError as exc:
                    ready, error = False, str(exc)
                try:
                    ai.find_codex()
                    ai_available = True
                except ValueError:
                    ai_available = False
                send({"type": "ready", "version": ytt.VERSION, "ready": ready, "error": error,
                      "aiAvailable": ai_available, "aiModel": ai.MODEL,
                      "aiModelName": ai.MODEL_NAME, "aiEffort": ai.REASONING_EFFORT})
            elif action == "cancel":
                cancel.set()
                if worker:
                    worker.join(timeout=4)
                send({"type": "cancelled"})
            elif worker and worker.is_alive():
                send({"type": "error", "text": "Předchozí přepis ještě běží."})
            else:
                cancel.clear()
                worker = threading.Thread(target=work, args=(message,), daemon=True)
                worker.start()
    except (ValueError, UnicodeError) as error:
        send({"type": "error", "text": str(error)[:6000]})
    except (BrokenPipeError, OSError):
        pass
    finally:
        cancel.set()
        if worker:
            worker.join(timeout=4)
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    serve(sys.stdin.buffer, sys.stdout.buffer)
