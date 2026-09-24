"""Run the actual __main__ handler with local fixtures for pipe regression tests."""
import json
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

repetitions = int(sys.argv[1])
mode = sys.argv[2] if len(sys.argv) > 2 else "success"
project = Path(__file__).resolve().parents[1]


def fake_run(cmd, **kwargs):
    if "--dump-single-json" in cmd:
        info = {"id": "abcdefghijk", "title": "Fixture " * repetitions, "language": "cs",
                "subtitles": {"cs": [{"ext": "json3"}]}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(info), "")
    path = Path(cmd[cmd.index("-o") + 1].replace("%(ext)s", "cs.json3"))
    path.write_text(json.dumps({"events": [{"tStartMs": 0, "dDurationMs": 1000,
                                         "segs": [{"utf8": "Dlouhá věta. " * repetitions}]}]}))
    return subprocess.CompletedProcess(cmd, 0, "", "")


urls = ["abcdefghijk"]
if mode.endswith("invalid-first"):
    urls.insert(0, "invalid")
elif mode.endswith("invalid-last"):
    urls.append("invalid")
sys.argv = ["ytt", "--list" if mode.startswith("list-") else "--stdout", *urls]
with patch("subprocess.run", side_effect=fake_run):
    runpy.run_path(str(project / "ytt.py"), run_name="__main__")
