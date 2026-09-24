"""Offline regressions for automatic file saving and the bounded AI subprocess."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from browser import ai, native_host as host


class SummaryTests(unittest.TestCase):
    def test_optional_description_reaches_every_ai_call_separately_from_transcript(self):
        for description in ("", " \n\t ", 'Jen 3 body.\nZaměř se na "rizika" 🐎; $(příkaz) je text.'):
            for chunk_size in (60, 60000):
                with self.subTest(description=description, chunk_size=chunk_size):
                    calls = []
                    def answer(exe, payload, cancel, stop):
                        calls.append(payload)
                        return "Poznámky"
                    with patch.object(ai, "CHUNK_SIZE", chunk_size), \
                            patch.object(ai, "find_codex", return_value="codex"), \
                            patch.object(ai, "run_once", side_effect=answer):
                        ai.summarize("Přepis videa.\n" * 10, "source", lambda t: None,
                                     threading.Event(), host.stop_process, description=description)
                    self.assertTrue(calls)
                    self.assertTrue(all(call["requirements"] == description.strip() for call in calls))
                    self.assertTrue(all(call["text"] != description for call in calls))

    def test_invalid_description_is_rejected_before_transcription(self):
        for description in (None, {}, ["text"], "x" * (ai.MAX_DESCRIPTION + 1), "bad\x00text"):
            with self.subTest(description=type(description)), self.assertRaisesRegex(ValueError, "Popis"):
                host.make_command({"action": "analyze", "url": "abcdefghijk", "description": description})

    def test_chunking_respects_maximum_calls_even_at_awkward_line_breaks(self):
        for text in ("x" * ai.MAX_INPUT, ("a" * 30001 + "\n") * 7, "🐎\n" * 100000):
            parts = ai.split_text(text)
            self.assertEqual("".join(parts), text)
            self.assertLessEqual(len(parts), 4)
            self.assertTrue(all(len(part) <= ai.CHUNK_SIZE for part in parts))

    def test_all_parts_are_used_and_original_text_is_not_cut(self):
        source = "https://www.youtube.com/watch?v=abcdefghijk"
        text = "[00:00:00] První 🐎 věta.\n" * 10 + "POSLEDNÍ TVRZENÍ"
        calls = []

        def answer(executable, payload, cancel, stop):
            calls.append(payload)
            return "Poznámky " + str(len(calls))

        with patch.object(ai, "CHUNK_SIZE", 80), patch.object(ai, "find_codex", return_value="codex"), \
                patch.object(ai, "run_once", side_effect=answer):
            result = ai.summarize(text, source, lambda t: None, threading.Event(), host.stop_process)
        self.assertEqual("".join(call["text"] for call in calls[:-1]), text)
        self.assertEqual(calls[-1]["text"], [f"Poznámky {i}" for i in range(1, len(calls))])
        self.assertIn(source, result)
        self.assertIn("nebyla nezávisle ověřena", result)
        self.assertIn("gpt-6-astra", result)
        self.assertIn("reasoning effort: high", result)

    def test_oversized_input_is_rejected_before_calling_ai(self):
        with patch.object(ai, "MAX_INPUT", 10), patch.object(ai, "run_once") as run:
            with self.assertRaisesRegex(ValueError, "Celý přepis zůstal uložený"):
                ai.summarize("x" * 11, "source", lambda t: None, threading.Event(), host.stop_process)
            run.assert_not_called()

    def test_analyst_cannot_enable_tools_or_inject_cli_flags(self):
        command = ai.make_command("/trusted/codex", Path("/tmp/ai"), Path("/tmp/ai/answer.md"))
        self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
        self.assertEqual(command[command.index("--model") + 1], "gpt-6-astra")
        self.assertIn('model_reasoning_effort="high"', command)
        self.assertIn('approval_policy="never"', command)
        self.assertIn('web_search="disabled"', command)
        self.assertIn("--ignore-user-config", command)
        self.assertIn("--ephemeral", command)
        for feature in ("shell_tool", "unified_exec", "apps", "plugins", "browser_use", "multi_agent"):
            self.assertIn(f"features.{feature}=false", command)
        self.assertNotIn("--ignore-rules", command)
        self.assertFalse(any("dangerously" in arg for arg in command))

    def test_ai_cli_receives_only_explicit_json_and_returns_final_file(self):
        payload = {"task": "Shrň", "text": "Český přepis 🐎 $(touch /tmp/no) --exec\nPoslední věta."}
        script = ("import json,sys; from pathlib import Path; p=json.load(sys.stdin); "
                  "assert p == " + repr(payload) + "; Path(sys.argv[1]).write_text('Shrnutí 🐎', encoding='utf-8')")
        with patch.object(ai, "make_command", side_effect=lambda exe, folder, out: [sys.executable, "-c", script, str(out)]):
            result = ai.run_once("unused", payload, threading.Event(), host.stop_process)
        self.assertEqual(result, "Shrnutí 🐎")

    def test_cli_failure_does_not_publish_partial_answer_or_raw_log(self):
        script = ("import sys; from pathlib import Path; Path(sys.argv[1]).write_text('partial'); "
                  "print('usage limit reached SECRET_TOKEN',file=sys.stderr); sys.exit(1)")
        with patch.object(ai, "make_command", side_effect=lambda exe, folder, out: [sys.executable, "-c", script, str(out)]):
            with self.assertRaisesRegex(ValueError, "limitu účtu") as error:
                ai.run_once("unused", {}, threading.Event(), host.stop_process)
        self.assertNotIn("SECRET_TOKEN", str(error.exception))

    def test_cancel_during_ai_kills_process_and_returns_no_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "pid"
            script = f"import os,time; from pathlib import Path; Path({str(marker)!r}).write_text(str(os.getpid())); time.sleep(30)"
            cancel = threading.Event()
            errors = []

            def run():
                try:
                    ai.run_once("unused", {}, cancel, host.stop_process)
                except Exception as error:
                    errors.append(error)

            with patch.object(ai, "make_command", return_value=[sys.executable, "-c", script]):
                worker = threading.Thread(target=run)
                worker.start()
                try:
                    deadline = time.monotonic() + 5
                    while not marker.exists() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(marker.exists())
                    cancel.set()
                    worker.join(timeout=5)
                    self.assertFalse(worker.is_alive())
                    with self.assertRaises(ProcessLookupError):
                        os.kill(int(marker.read_text()), 0)
                    self.assertEqual(len(errors), 1)
                    self.assertIsInstance(errors[0], ai.Cancelled)
                finally:
                    cancel.set()
                    worker.join(timeout=5)


class AnalyzeJobTests(unittest.TestCase):
    def test_analyze_uses_plain_timestamped_text_and_whisper_setting(self):
        command, filename = host.make_command({"action": "analyze", "url": "abcdefghijk", "format": "json", "whisper": True})
        self.assertEqual(command[command.index("--format") + 1], "txt")
        self.assertIn("--whisper", command)
        self.assertEqual(filename, "abcdefghijk_prepis.txt")

    def run_job(self, folder, summarize, description=""):
        messages = []
        transcript = "[00:00:00] Úplný přepis 🐎\n[00:10:00] Poslední věta.\n"
        command = [sys.executable, "-c", "import sys;sys.stdout.write(" + repr(transcript) + ")"]
        with patch.object(host, "ROOT", Path(folder)), \
                patch.object(host, "make_command", return_value=(command, "abcdefghijk_prepis.txt")), \
                patch.object(ai, "summarize", side_effect=summarize):
            try:
                host.run_job({"action": "analyze", "url": "abcdefghijk", "description": description}, messages.append, threading.Event())
            except ValueError as error:
                messages.append({"type": "error", "text": str(error)})
        return messages, transcript

    def test_transcript_is_saved_before_ai_and_both_results_are_sent(self):
        with tempfile.TemporaryDirectory() as tmp:
            def summarize(text, source, status, cancel, stop, description=""):
                self.assertEqual(description, "Zaměř se na závěr.")
                saved = list((Path(tmp) / "transcripts").glob("*/*_prepis.txt"))
                self.assertEqual(len(saved), 1)
                self.assertEqual(saved[0].read_text(), text)
                return "# Shrnutí\nZpětná vazba 🐎\n"

            messages, transcript = self.run_job(tmp, summarize, description="Zaměř se na závěr.")
            folder = Path(next(m["folder"] for m in messages if m["type"] == "saved"))
            self.assertEqual((folder / "abcdefghijk_prepis.txt").read_text(), transcript)
            self.assertEqual((folder / "abcdefghijk_shrnuti.md").read_text(), "# Shrnutí\nZpětná vazba 🐎\n")
            self.assertEqual([m.get("kind") for m in messages if m["type"] == "begin"], ["transcript", "summary"])
            done = [m for m in messages if m["type"] == "done"]
            self.assertTrue(done[0]["continuing"])
            self.assertNotIn("continuing", done[1])

    def test_failure_keeps_transcript_and_repeated_runs_never_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            for unused in range(2):
                messages, transcript = self.run_job(tmp, ValueError("AI je nedostupná"))
                self.assertEqual(messages[-1]["type"], "error")
                self.assertTrue(any(m.get("continuing") for m in messages))
            folders = list((Path(tmp) / "transcripts").iterdir())
            self.assertEqual(len(folders), 2)
            for folder in folders:
                self.assertEqual((folder / "abcdefghijk_prepis.txt").read_text(), transcript)
                self.assertFalse((folder / "abcdefghijk_shrnuti.md").exists())


if __name__ == "__main__":
    unittest.main()
