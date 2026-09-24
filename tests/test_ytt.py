"""Regressions for transcript content, downloads and CLI output. No network/model downloads."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import ytt


VIDEO = "abcdefghijk"
BASIC = '{"events":[{"tStartMs":0,"dDurationMs":1000,"segs":[{"utf8":"Ahoj."}]}]}'


def json3(rows):
    return json.dumps({"events": [
        {"tStartMs": round(start * 1000), "segs": [{"utf8": text}],
         **({"dDurationMs": round(dur * 1000)} if dur is not None else {})}
        for start, dur, text in rows
    ]}, ensure_ascii=False)


def cues(rows, ext="vtt"):
    text = "WEBVTT\n\n" if ext == "vtt" else ""
    for i, (start, dur, words) in enumerate(rows, 1):
        separator = "." if ext == "vtt" else ","
        if ext == "srt":
            text += f"{i}\n"
        a = ytt.srt_time(start).replace(",", separator)
        b = ytt.srt_time(start + dur).replace(",", separator)
        text += f"{a} --> {b}\n{words}\n\n"
    return text


class CliFixture(unittest.TestCase):
    def run_cli(self, payload=BASIC, ext="json3", options=(), info=None, auto=False,
                download_code=0, partial=False, empty_file=False, missing_file=False,
                whisper_rows=(), stdout=True, urls=None, metadata_code=0):
        if info is None:
            info = {"id": VIDEO, "title": "Zkušební video", "language": "cs", "duration": 100,
                    "automatic_captions" if auto else "subtitles": {"cs": [{"ext": ext}]}}
        calls, models = [], []

        def fake_download(binary, args, verbose):
            calls.append(args)
            if "--dump-single-json" in args:
                metadata = dict(info, id=args[-1].split("v=")[-1])
                return subprocess.CompletedProcess(args, metadata_code, json.dumps(metadata), "ERROR: private video")
            if not missing_file:
                audio = "--audio-format" in args
                filename = args[args.index("-o") + 1].replace("%(ext)s", "mp3" if audio else "cs." + ext)
                path = Path(filename + (".part" if partial else ""))
                path.write_text("" if empty_file else "audio fixture" if audio else payload, encoding="utf-8")
            return subprocess.CompletedProcess(args, download_code, "", "ERROR: transfer interrupted" if download_code else "")

        class Model:
            def __init__(self, *args, **kwargs):
                models.append((args, kwargs))

            def transcribe(self, *args, **kwargs):
                return iter(types.SimpleNamespace(start=s, end=s + d, text=t)
                            for s, d, t in whisper_rows), None

        whisper = types.ModuleType("faster_whisper")
        whisper.WhisperModel = Model
        out, err = io.StringIO(), io.StringIO()
        with (patch.object(ytt, "run_ytdlp", side_effect=fake_download),
              patch.object(ytt, "find_ytdlp", return_value="yt-dlp"),
              patch.dict(sys.modules, {"faster_whisper": whisper}),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            code = ytt.main([*(urls or [VIDEO]), *(["--stdout"] if stdout else []), *options])
        return types.SimpleNamespace(code=code, out=out.getvalue(), err=err.getvalue(), calls=calls, models=models)

    def segments(self, result):
        self.assertEqual(result.code, 0, result.err)
        return json.loads(result.out)["segments"]

    def texts(self, result):
        return [s["text"] for s in self.segments(result)]


class ContentTests(CliFixture):
    def test_separate_repetitions_survive_all_sources(self):
        for gap in (0, 0.01, 0.4, 1, 30):
            rows = [(0, 1, "Ne."), (1 + gap, 1, "Ne.")]
            for ext in ("json3", "vtt", "srt"):
                with self.subTest(gap=gap, ext=ext):
                    payload = json3(rows) if ext == "json3" else cues(rows, ext)
                    self.assertEqual(self.texts(self.run_cli(payload, ext, ["--format", "json"])), ["Ne.", "Ne."])
            with self.subTest(gap=gap, source="whisper"):
                result = self.run_cli(options=["--format", "json", "--whisper-only"], whisper_rows=rows)
                self.assertEqual(self.texts(result), ["Ne.", "Ne."])

    def test_repeated_reply_after_another_reply_survives_auto_vtt(self):
        rows = [(0, 1, "Ano."), (1, 1, "Ne."), (2, 1, "Ano.")]
        result = self.run_cli(cues(rows), "vtt", ["--format", "json"], auto=True)
        self.assertEqual(self.texts(result), ["Ano.", "Ne.", "Ano."])

    def test_rolling_overlap_only_removed_from_automatic_tracks(self):
        rows = [(0, 1, "První řádek"), (1, 1, "První řádek\nDruhý řádek")]
        for ext, auto, expected in [
            ("vtt", True, ["První řádek", "Druhý řádek"]),
            ("vtt", False, ["První řádek", "První řádek Druhý řádek"]),
            ("srt", True, ["První řádek", "Druhý řádek"]),
            ("srt", False, ["První řádek", "První řádek Druhý řádek"]),
        ]:
            with self.subTest(ext=ext, auto=auto):
                self.assertEqual(self.texts(self.run_cli(cues(rows, ext), ext, ["--format", "json"], auto=auto)), expected)

    def test_automatic_vtt_repetition_after_pause_survives(self):
        for gap in (.4, .75, 30):
            rows = [(0, 1, "Ano."), (1 + gap, 1, "Ano.")]
            with self.subTest(gap=gap):
                self.assertEqual(self.texts(self.run_cli(cues(rows), "vtt", ["--format", "json"], auto=True)), ["Ano.", "Ano."])

    def test_complete_rolling_windows_match_reference_json3(self):
        fixtures = Path(__file__).with_name("fixtures")
        reference = self.texts(self.run_cli((fixtures / "rolling.json3").read_text(), options=["--format", "json"]))
        vtt = (fixtures / "rolling.vtt").read_text()
        # A 10 ms cue can repeat the entire previous display window.
        # It must still become the predecessor of the next cue when omitted.
        for ext, payload in (("vtt", vtt), ("srt", vtt.removeprefix("WEBVTT\n\n"))):
            with self.subTest(ext=ext):
                actual = self.texts(self.run_cli(payload, ext, ["--format", "json"], auto=True))
                self.assertEqual(actual, reference)
                self.assertEqual(len(actual), 3)

    def test_arrow_in_spoken_text_is_preserved(self):
        for ext in ("vtt", "srt"):
            sample = cues([(0, 1, "A --> B"), (2, 1, "Čas 00:01 --> 00:02 je příklad."), (4, 1, "--> další krok")], ext)
            with self.subTest(ext=ext):
                self.assertEqual(self.texts(self.run_cli(sample, ext, ["--format", "json"])),
                                 ["A --> B", "Čas 00:01 --> 00:02 je příklad.", "--> další krok"])

    def test_schedule_and_ratio_at_start_of_cue_text_survive(self):
        for words in ("10:30 --> 11:00 program", "8:00 --> 9:00 rozcvicka",
                      "1:1 --> 2:2 pomer", "Vysilame 10:30 --> 11:00 program", "A --> B"):
            for ext in ("vtt", "srt"):
                for indent in ("", " \t"):
                    with self.subTest(words=words, ext=ext, indent=indent):
                        sample = cues([(1, 2, indent + words), (4, 1, "Další věta.")], ext)
                        result = self.run_cli(sample, ext, ["--format", "json"])
                        self.assertEqual(self.segments(result), [
                            {"start": 1, "dur": 2, "text": words},
                            {"start": 4, "dur": 1, "text": "Další věta."},
                        ])

    def test_contiguous_identical_auto_cues_follow_rolling_policy(self):
        rows = [(0, 1, "La la la"), (1, 1, "La la la"), (2, 1, "La la la")]
        for ext in ("vtt", "srt"):
            for auto in (False, True):
                with self.subTest(ext=ext, auto=auto):
                    result = self.run_cli(cues(rows, ext), ext, ["--format", "json"], auto=auto)
                    self.assertEqual(self.texts(result), ["La la la"] * (1 if auto else 3))

    def test_common_timestamp_variations(self):
        for timing, start, dur in [
            ("00:00:01,000-->00:00:02,000", 1, 1),
            ("1:00:01,000 --> 1:00:02,000", 3601, 1),
            ("00:00:01,00 --> 00:00:02,00", 1, 1),
            ("00:01.2-->00:02.35", 1.2, 1.15),
        ]:
            for ext in ("vtt", "srt"):
                with self.subTest(timing=timing, ext=ext):
                    result = self.run_cli(timing + "\nAhoj.\n", ext, ["--format", "json"])
                    self.assertEqual(self.segments(result), [{"start": start, "dur": dur, "text": "Ahoj."}])

    def test_unreadable_timing_reports_timing_error(self):
        for timing in ("00:00:xx,000 --> 00:00:02,000", "00:00:01,0000 --> 00:00:02,0000"):
            for prefix in ("", cues([(0, 1, "Začátek.")])):
                with self.subTest(timing=timing, prefix=prefix):
                    sample = prefix + timing + "\nText.\n"
                    result = self.run_cli(sample, "vtt", ["--format", "json"])
                    self.assertEqual(result.code, 1)
                    self.assertIn("casova znacka", result.err)
                    self.assertEqual(result.out, "")

    def test_vtt_metadata_is_not_speech(self):
        sample = ("\ufeffWEBVTT\r\n\r\nSTYLE \t\r\n::cue { color: red; }\r\n\r\n"
                  "REGION \r\nid:r1\r\n\r\ncue-a\r\n00:01.000 --> 00:02.000 align:start\r\nAhoj.\r\n\r\n"
                  "NOTE Poznámka autora\r\ndalší poznámka\r\n\r\ncue-b\r\n00:03.000 --> 00:04.000\r\nDále.\r\n\r\n"
                  "NOTE konec\r\n")
        result = self.run_cli(sample, "vtt", ["--format", "json"])
        self.assertEqual(self.texts(result), ["Ahoj.", "Dále."])
        self.assertEqual([s["start"] for s in self.segments(result)], [1, 3])

    def test_numbers_and_note_in_actual_cue_text_survive(self):
        for ext in ("vtt", "srt"):
            sample = cues([(0, 1, "NOTE je slovo.\n42"), (3, 1, "7")], ext)
            with self.subTest(ext=ext):
                self.assertEqual(self.texts(self.run_cli(sample, ext, ["--format", "json"])), ["NOTE je slovo. 42", "7"])

    def test_whitespace_inside_vtt_cue_is_preserved(self):
        sample = cues([(0, 1, "První\n \t\nřádek."), (3, 1, "Další.")])
        self.assertEqual(self.texts(self.run_cli(sample, "vtt", ["--format", "json"])), ["První řádek.", "Další."])

    def test_ttml_namespace_timing_and_markup(self):
        samples = [
            ('<tt xmlns="http://www.w3.org/ns/ttml"><body><div><p begin="00:00:01.000" end="00:00:02.500">Ahoj.</p></div></body></tt>', "Ahoj.", 1.5),
            ('<tt xmlns="http://www.w3.org/ns/ttml"><body><div><p begin="1s" dur="2s">První<br/>druhý <span>řádek</span>.</p></div></body></tt>', "První druhý řádek.", 2.0),
        ]
        for ext in ("ttml", "dfxp", "xml"):
            for sample, text, duration in samples:
                with self.subTest(ext=ext, sample=sample):
                    self.assertEqual(self.segments(self.run_cli(sample, ext, ["--format", "json"])),
                                     [{"start": 1.0, "dur": duration, "text": text}])

    def test_srv_formats_and_xml_detection(self):
        for ext, sample in [
            ("srv1", '<transcript><text start="1" dur="2">Ahoj.</text></transcript>'),
            ("srv3", '<timedtext><body><p t="1000" d="2000">Ahoj.</p></body></timedtext>'),
            ("xml", '<timedtext><body><p t="1000" d="2000">Ahoj.</p></body></timedtext>'),
        ]:
            with self.subTest(ext=ext):
                self.assertEqual(self.segments(self.run_cli(sample, ext, ["--format", "json"])),
                                 [{"start": 1.0, "dur": 2.0, "text": "Ahoj."}])

    def test_empty_captions_are_not_reported_as_absent(self):
        result = self.run_cli('{"events":[]}')
        self.assertEqual(result.code, 1)
        self.assertIn("Stazene titulky", result.err)
        self.assertNotIn("nema zadne titulky", result.err)

    def test_malformed_captions_report_parse_error(self):
        result = self.run_cli('{"events":[')
        self.assertEqual(result.code, 1)
        self.assertIn("rozparsovat", result.err)
        self.assertEqual(result.out, "")


class DownloadTests(CliFixture):
    def test_failed_or_incomplete_subtitles_never_succeed(self):
        for options in ({"download_code": 1}, {"download_code": 1, "partial": True},
                        {"partial": True}, {"empty_file": True}, {"missing_file": True}):
            with self.subTest(options=options):
                result = self.run_cli(cues([(0, 1, "Pouze začátek.")]), "vtt", **options)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.out, "")
                self.assertNotIn("hotovo", result.err)

    def test_failed_audio_never_reaches_model(self):
        for options in ({"download_code": 1}, {"partial": True}, {"empty_file": True}, {"missing_file": True}):
            with self.subTest(options=options):
                result = self.run_cli(options=["--whisper-only"], whisper_rows=[(0, 1, "Řeč.")], **options)
                self.assertEqual(result.code, 1)
                self.assertEqual(result.models, [])
                self.assertEqual(result.out, "")

    def test_fallback_to_whisper(self):
        result = self.run_cli(info={"subtitles": {}}, options=["--whisper", "--format", "json"],
                              whisper_rows=[(0, 1, "Řeč.")])
        self.assertEqual(self.texts(result), ["Řeč."])

    def test_whisper_silence_reports_error(self):
        result = self.run_cli(options=["--whisper-only"])
        self.assertEqual(result.code, 1)
        self.assertIn("zadnou rec", result.err)

    def test_metadata_failure_is_not_ignored(self):
        result = self.run_cli(metadata_code=1)
        self.assertEqual(result.code, 1)
        self.assertEqual(len(result.calls), 1)


class OptionsTests(CliFixture):
    def test_supported_urls(self):
        for url in (VIDEO, f"https://youtu.be/{VIDEO}?t=1", f"youtube.com/watch?v={VIDEO}&list=x",
                    f"https://m.youtube.com/live/{VIDEO}", f"https://youtube.com/shorts/{VIDEO}",
                    f"https://www.youtube-nocookie.com/embed/{VIDEO}", "-AbCdEfGhIj"):
            with self.subTest(url=url):
                self.assertEqual(ytt.parse_video_id(url), "-AbCdEfGhIj" if url.startswith("-") else VIDEO)

    def test_invalid_urls_rejected(self):
        for url in ("invalid", f"https://notyoutube.com/watch?v={VIDEO}", f"https://youtube.com/watch?v={VIDEO}X",
                    f"https://youtube.com/watch?v={VIDEO}%0A", f"ftp://youtube.com/watch?v={VIDEO}",
                    "https://[invalid", "https://youtube.com/playlist?list=x"):
            with self.subTest(url=url), self.assertRaises(ytt.YttError):
                ytt.parse_video_id(url)

    def test_track_preferences(self):
        info = {"language": "en", "subtitles": {"cs": [{"ext": "json3"}], "en": [{"ext": "json3"}]},
                "automatic_captions": {"cs": [{"ext": "json3"}], "en-orig": [{"ext": "json3"}]}}
        for options, expected in [((), "cs"), (("--auto-only",), "en-orig"),
                                  (("--auto-only", "--lang", "cs"), "cs"), (("--lang", "en,cs"), "en")]:
            with self.subTest(options=options):
                result = self.run_cli(info=info, options=["--format", "json", *options])
                self.assertEqual(json.loads(result.out)["meta"]["subtitle_lang"], expected)

    def test_regional_language_preference(self):
        info = {"language": "en", "subtitles": {lang: [{"ext": "json3"}] for lang in ("en", "pt-BR", "pt-PT")}}
        for option in ("--prefer", "--lang"):
            with self.subTest(option=option):
                result = self.run_cli(info=info, options=["--format", "json", option, "pt-PT,en"])
                self.assertEqual(json.loads(result.out)["meta"]["subtitle_lang"], "pt-PT")

    def test_invalid_numeric_options(self):
        options = [["--gap", "-1"], ["--para-secs", "4"], ["--para-chars", "49"], ["--chunk", "499"]]
        options += [[name, value] for name in ("--gap", "--para-secs") for value in ("nan", "inf", "-inf")]
        for args in options:
            # The equals form lets argparse parse -inf as an option value.
            with self.subTest(args=args):
                result = self.run_cli(options=["=".join(args)])
                self.assertEqual(result.code, 2)
                self.assertEqual(result.calls, [])

    def test_conflicting_options_and_unknown_model(self):
        for args in (["--manual-only", "--auto-only"], ["--whisper", "--whisper-model", "invalid"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(options=args).code, 2)

    def test_language_error_accounts_for_kind_filter(self):
        info = {"subtitles": {"cs": [{"ext": "json3"}]}, "automatic_captions": {"en": [{"ext": "json3"}]}}
        for kind, absent_claim in (("--manual-only", "nema rucni titulky"), ("--auto-only", "nema automaticke titulky")):
            with self.subTest(kind=kind):
                result = self.run_cli(info=info, options=[kind, "--lang", "de"])
                self.assertEqual(result.code, 1)
                self.assertIn("neni jazyk 'de'", result.err)
                self.assertNotIn(absent_claim, result.err)

    def test_batch_continues_after_bad_url(self):
        result = self.run_cli(options=["--format", "json"], urls=["invalid", VIDEO])
        self.assertEqual(result.code, 1)
        self.assertEqual(json.loads(result.out)["meta"]["id"], VIDEO)


class OutputTests(CliFixture):
    def test_formats_and_chunks_preserve_every_segment(self):
        rows = [(i * 3, 1, f"Veta {i}. " + "Dlouhý obsah. " * 20) for i in range(12)]
        with tempfile.TemporaryDirectory() as directory:
            for fmt in ("txt", "prose", "prompt", "json", "srt"):
                with self.subTest(fmt=fmt):
                    result = self.run_cli(json3(rows), options=["--format", fmt])
                    self.assertEqual(result.code, 0, result.err)
                    for i in range(12):
                        self.assertEqual(result.out.count(f"Veta {i}."), 2 if fmt == "json" else 1)
                    result = self.run_cli(json3(rows), options=["--format", fmt, "--chunk", "500", "-d", directory, "-o", fmt], stdout=False)
                    self.assertEqual(result.code, 0, result.err)
                    paths = [Path(p) for p in result.out.splitlines()]
                    self.assertGreater(len(paths), 1)
                    combined = "\n".join(p.read_text() for p in paths)
                    for i in range(12):
                        self.assertEqual(combined.count(f"Veta {i}."), 2 if fmt == "json" else 1)

    def test_srt_timing(self):
        for rows, expected in [
            ([(0, None, "A"), (1, 1, "B")], [(0, 1000), (1000, 2000)]),
            ([(0, 0, "A"), (1, 0, "B")], [(0, 1000), (1000, 3000)]),
            ([(0, 1, "A"), (0, 1.5, "B"), (2, 1, "C")], [(0, 1500), (2000, 3000)]),
            ([(0, 0, "A"), (.001, 0, "B"), (.002, 0, "C")], [(0, 1), (1, 2), (2, 2002)]),
            ([(0, 8, "A"), (1, 5, "B"), (3, 1, "C")], [(0, 1000), (1000, 3000), (3000, 4000)]),
        ]:
            with self.subTest(rows=rows):
                result = self.run_cli(json3(rows), options=["--format", "srt"])
                self.assertEqual(result.code, 0, result.err)
                def ms(t):
                    h, m, s, milli = map(int, re.split("[:,]", t))
                    return ((h * 60 + m) * 60 + s) * 1000 + milli
                self.assertEqual([(ms(a), ms(b)) for a, b in re.findall(r"([0-9:,]+) --> ([0-9:,]+)", result.out)], expected)

    def test_json_batch_and_chunk_metadata(self):
        result = self.run_cli(options=["--format", "json"], urls=[VIDEO, "12345678901"])
        self.assertEqual([p["meta"]["id"] for p in json.loads(result.out)], [VIDEO, "12345678901"])
        rows = [(i * 3, 1, f"Veta {i}. " + "Obsah. " * 50) for i in range(12)]
        result = self.run_cli(json3(rows), options=["--format", "json", "--chunk", "500"])
        parts = json.loads(result.out)
        self.assertEqual([p["meta"]["part"] for p in parts], list(range(1, len(parts) + 1)))
        self.assertTrue(all(p["meta"]["parts"] == len(parts) for p in parts))
        self.assertEqual(sum(len(p["segments"]) for p in parts), 12)

    def test_multiple_srt_outputs_not_mixed_on_stdout(self):
        result = self.run_cli(options=["--format", "srt"], urls=[VIDEO, "12345678901"])
        self.assertEqual((result.code, result.out), (1, ""))

    def test_custom_names_do_not_overwrite_other_videos(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_cli(options=["-d", directory, "-o", "prepis.json", "--format", "json"],
                                  stdout=False, urls=[VIDEO, "12345678901"])
            self.assertEqual([Path(p).name for p in result.out.splitlines()],
                             [f"prepis.{VIDEO}.json", "prepis.12345678901.json"])

    def test_single_stale_chunk_warns_without_deleting_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "prepis.cast01.txt")
            path.write_text("Původní obsah.")
            result = self.run_cli(options=["-d", directory, "-o", "prepis"], stdout=False)
            self.assertEqual(result.code, 0, result.err)
            self.assertIn("zustavaji casti", result.err)
            self.assertEqual(path.read_text(), "Původní obsah.")

    def test_broken_pipe_exits_cleanly_for_buffered_and_large_output(self):
        fixture = Path(__file__).with_name("pipe_fixture.py")
        for repetitions in (1, 50000):
            with self.subTest(repetitions=repetitions):
                proc = subprocess.Popen([sys.executable, str(fixture), str(repetitions)],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                proc.stdout.close()
                proc.stdout = None
                _, stderr = proc.communicate(timeout=15)
                self.assertEqual(proc.returncode, 0, stderr.decode())
                self.assertNotIn(b"Traceback", stderr)

    def test_broken_pipe_preserves_batch_failure(self):
        fixture = Path(__file__).with_name("pipe_fixture.py")
        for repetitions in (1, 50000):
            for mode in ("invalid-first", "invalid-last", "list-invalid-first", "list-invalid-last"):
                with self.subTest(repetitions=repetitions, mode=mode):
                    proc = subprocess.Popen([sys.executable, str(fixture), str(repetitions), mode],
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                    proc.stdout.close()
                    proc.stdout = None
                    _, stderr = proc.communicate(timeout=15)
                    self.assertEqual(proc.returncode, 1, stderr.decode())
                    self.assertIn(b"invalid", stderr)
                    self.assertNotIn(b"Traceback", stderr)


if __name__ == "__main__":
    unittest.main()
