"""Native protocol, validation, subprocess and packaging regressions (offline)."""
import io
import json
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zipfile

from browser import build, install_host, native_host as host


class FramingTests(unittest.TestCase):
    def test_unicode_roundtrip_and_clean_eof(self):
        stream = io.BytesIO()
        host.write_message(stream, {"text": "Příliš žluťoučký 🐎\n\x00"})
        stream.seek(0)
        self.assertEqual(host.read_message(stream), {"text": "Příliš žluťoučký 🐎\n\x00"})
        self.assertIsNone(host.read_message(stream))

    def test_partial_reads_are_accumulated(self):
        class Slow(io.BytesIO):
            def read(self, size=-1):
                return super().read(min(2, size))
        stream = io.BytesIO()
        host.write_message(stream, {"action": "ping"})
        self.assertEqual(host.read_message(Slow(stream.getvalue())), {"action": "ping"})

    def test_invalid_frames_are_rejected(self):
        for body in (b"a", struct.pack("=I", 8), struct.pack("=I", 8) + b"{}",
                     struct.pack("=I", 0), struct.pack("=I", host.MAX_REQUEST + 1),
                     struct.pack("=I", 2) + b"[]", struct.pack("=I", 1) + b"\xff"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                host.read_message(io.BytesIO(body))

    def test_real_host_ping_and_invalid_request(self):
        proc = subprocess.Popen([sys.executable, str(host.ROOT / "browser/native_host.py")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            host.write_message(proc.stdin, {"action": "ping"})
            self.assertEqual(host.read_message(proc.stdout)["type"], "ready")
            host.write_message(proc.stdin, {"action": "transcribe", "url": "https://evil.example/a"})
            self.assertEqual(host.read_message(proc.stdout)["type"], "error")
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertEqual(proc.stdout.read(), b"")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
            proc.stderr.close()


class RequestTests(unittest.TestCase):
    def test_url_is_canonicalized_and_flags_are_explicit(self):
        command, name = host.make_command({"action": "transcribe", "url": "https://youtu.be/-AbCdEfGhIj?t=3",
                                          "format": "srt", "lang": "cs,en", "cookiesBrowser": "firefox",
                                          "whisper": True, "model": "tiny", "output": "/tmp/ignored"})
        self.assertEqual(command[-2:], ["--", "https://www.youtube.com/watch?v=-AbCdEfGhIj"])
        self.assertIn("--whisper", command)
        self.assertIn("--cookies-from-browser", command)
        self.assertNotIn("/tmp/ignored", command)
        self.assertEqual(name, "-AbCdEfGhIj_prepis.srt")

    def test_rejects_command_and_path_injection(self):
        for options in ({"url": "https://youtube.com.evil.test/watch?v=abcdefghijk"},
                        {"url": "file:///etc/passwd"}, {"url": ["abcdefghijk"]},
                        {"format": "--exec"}, {"lang": "cs --exec id"}, {"lang": "cs.*"},
                        {"cookiesBrowser": "firefox:/private/profile"}, {"model": "../model"},
                        {"whisper": "yes"}, {"action": "execute"}):
            with self.subTest(options=options), self.assertRaises((ValueError, host.ytt.YttError)):
                host.make_command({"action": "transcribe", "url": "abcdefghijk", **options})

    def test_listing_has_txt_name_and_no_whisper(self):
        command, name = host.make_command({"action": "list", "url": "abcdefghijk", "format": "json", "whisper": True})
        self.assertIn("--list", command)
        self.assertNotIn("--whisper", command)
        self.assertTrue(name.endswith("_titulky.txt"))


class ExecutionTests(unittest.TestCase):
    def run_script(self, script, cancel=None):
        messages = []
        with patch.object(host, "make_command", return_value=([sys.executable, "-u", "-c", script], "abcdefghijk_prepis.txt")):
            host.run_job({}, messages.append, cancel or threading.Event())
        return messages

    def test_large_unicode_output_is_complete_and_frames_fit(self):
        text = "Český přepis 🐎\\\"\n" * 50000
        messages = self.run_script("import sys; sys.stdout.write(" + repr("Český přepis 🐎\\\"\n") + " * 50000)")
        chunks = [m for m in messages if m["type"] == "chunk"]
        self.assertGreater(len(chunks), 1)
        self.assertEqual("".join(m["text"] for m in chunks), text)
        self.assertEqual([m["index"] for m in chunks], list(range(len(chunks))))
        self.assertEqual(next(m["bytes"] for m in messages if m["type"] == "begin"), len(text.encode()))
        self.assertEqual(messages[-1], {"type": "done", "chunks": len(chunks)})
        for message in messages:
            stream = io.BytesIO()
            host.write_message(stream, message)
            self.assertLess(len(stream.getvalue()), host.MAX_MESSAGE)

    def test_failure_never_sends_partial_transcript(self):
        messages = []
        command = [sys.executable, "-c", "import sys; print('partial'); print('download failed', file=sys.stderr); sys.exit(1)"]
        with patch.object(host, "make_command", return_value=(command, "video.txt")):
            with self.assertRaisesRegex(ValueError, "download failed"):
                host.run_job({}, messages.append, threading.Event())
        self.assertFalse(any(m["type"] in ("begin", "chunk", "done") for m in messages))

    def test_cancellation_stops_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "pid"
            script = f"import os, pathlib, time; pathlib.Path({str(marker)!r}).write_text(str(os.getpid())); time.sleep(30)"
            cancel = threading.Event()
            messages = []
            with patch.object(host, "make_command", return_value=([sys.executable, "-c", script], "video.txt")):
                thread = threading.Thread(target=host.run_job, args=({}, messages.append, cancel))
                thread.start()
                try:
                    deadline = time.monotonic() + 5
                    while not marker.exists() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(marker.exists())
                    cancel.set()
                    thread.join(timeout=5)
                    self.assertFalse(thread.is_alive())
                    import os
                    with self.assertRaises(ProcessLookupError):
                        os.kill(int(marker.read_text()), 0)
                    self.assertFalse(any(m["type"] == "done" for m in messages))
                finally:
                    cancel.set()
                    thread.join(timeout=5)


class PackagingTests(unittest.TestCase):
    def test_builds_valid_separate_manifests_and_archives(self):
        with tempfile.TemporaryDirectory() as folder:
            build.build(folder)
            for browser in ("chrome", "firefox"):
                manifest = json.loads((Path(folder) / browser / "manifest.json").read_text())
                self.assertEqual(manifest["manifest_version"], 3)
                self.assertNotIn("host_permissions", manifest)
                self.assertIn("nativeMessaging", manifest["permissions"])
                expected = {"service_worker": "background.js"} if browser == "chrome" else {"scripts": ["background.js"]}
                self.assertEqual(manifest["background"], expected)
                with zipfile.ZipFile(Path(folder) / f"ytt-{browser}.zip") as archive:
                    self.assertEqual(archive.testzip(), None)
                    self.assertIn("manifest.json", archive.namelist())
                    self.assertNotIn("ytt-native", archive.namelist())

    def test_native_manifests_have_exact_origins(self):
        path = Path("/tmp/host")
        self.assertEqual(install_host.make_manifest("firefox", None, path)["allowed_extensions"], ["ytt@local"])
        manifest = install_host.make_manifest("chrome", "a" * 32, path)
        self.assertEqual(manifest["allowed_origins"], ["chrome-extension://" + "a" * 32 + "/"])
        for bad in (None, "*", "a" * 31, "z" * 32, "chrome-extension://bad"):
            with self.assertRaises(ValueError):
                install_host.make_manifest("chrome", bad, path)

    def test_install_paths(self):
        home = Path("/users/test")
        self.assertEqual(install_host.manifest_directory("firefox", "linux", home), home / ".mozilla/native-messaging-hosts")
        self.assertEqual(install_host.manifest_directory("chrome", "linux", home, Path("/tmp/config")), Path("/tmp/config/google-chrome/NativeMessagingHosts"))
        self.assertEqual(install_host.manifest_directory("firefox", "darwin", home), home / "Library/Application Support/Mozilla/NativeMessagingHosts")
        with self.assertRaises(ValueError):
            install_host.manifest_directory("chrome", "win32", home)

    def test_snap_only_chromium_is_not_reported_as_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            snap = home / "snap/chromium/common/chromium/Default"
            snap.mkdir(parents=True)
            (snap / "Preferences").write_text(json.dumps({"extensions": {"settings": {"a" * 32: {"path": "ytt"}}}}))
            with self.assertRaisesRegex(ValueError, "Chromiu ze Snapu"):
                install_host.check_chromium_packaging("chromium", "a" * 32, "linux", home, home / ".config/chromium")
            # Google Chrome and unrelated extension IDs are unaffected.
            install_host.check_chromium_packaging("chrome", "a" * 32, "linux", home, home / ".config/google-chrome")
            install_host.check_chromium_packaging("chromium", "b" * 32, "linux", home, home / ".config/chromium")

    def test_native_chromium_can_coexist_with_snap(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for profile in (home / "snap/chromium/common/chromium/Default", home / ".config/chromium/Profile 1"):
                profile.mkdir(parents=True)
                (profile / "Secure Preferences").write_text(json.dumps({"extensions": {"settings": {"a" * 32: {}}}}))
            with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                install_host.check_chromium_packaging("chromium", "a" * 32, "linux", home, home / ".config/chromium")
            self.assertIn("pouze běžné Chromium", stderr.getvalue())

    def test_profile_detection_tolerates_unreadable_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "Default"
            profile.mkdir()
            (profile / "Preferences").write_text("{broken")
            self.assertIsNone(install_host.extension_profile(Path(tmp), "a" * 32))


if __name__ == "__main__":
    unittest.main()
