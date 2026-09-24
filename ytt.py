#!/usr/bin/env python3
"""ytt - YouTube -> prepis (transcript).

Stahne titulky z YouTube videa a udela z nich citelny prepis
pripraveny k vlozeni do AI chatu (overovani tvrzeni, shrnuti, ...).

Pouziti:
    ./ytt "https://www.youtube.com/watch?v=..."
    ./ytt --list URL              # jake titulky video ma
    ./ytt --format prompt URL     # hotovy text k vlozeni do AI
    ./ytt --whisper URL           # video bez titulku -> lokalni prepis
"""
from __future__ import annotations

import argparse
import glob
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
DEFAULT_LANGS = ["cs", "sk", "en"]
WHISPER_MODELS = ("tiny", "base", "small", "medium",
                  "large-v1", "large-v2", "large-v3", "large-v3-turbo", "turbo")
WATCH = "https://www.youtube.com/watch?v={}"


class YttError(Exception):
    """Ocekavana chyba - vypise se jako hlaska, ne jako traceback."""


@dataclass
class Seg:
    start: float
    dur: float
    text: str

    @property
    def end(self) -> float:
        return self.start + self.dur


@dataclass
class Para:
    start: float
    end: float
    text: str
    i0: int = 0   # index prvniho segmentu, ze ktereho odstavec vznikl
    i1: int = 0   # index za poslednim segmentem


# ---------------------------------------------------------------- utility

def eprint(*a):
    print(*a, file=sys.stderr)


def silence_stdout() -> None:
    """Po zavreni roury zahazuje dalsi vystup, ale zachova stav cele davky."""
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(devnull, sys.stdout.fileno())
    finally:
        os.close(devnull)


def hhmmss(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def slugify(s: str, maxlen: int = 60) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^\w]+", "-", s, flags=re.UNICODE).strip("-").lower()
    return (s[:maxlen].rstrip("-")) or "video"


def fmt_date(d: str | None) -> str:
    if d and re.fullmatch(r"\d{8}", d):
        return f"{d[6:8]}.{d[4:6]}.{d[0:4]}"
    return d or "?"


def find_ytdlp() -> str:
    local = HERE / ".venv" / "bin" / "yt-dlp"
    if local.exists():
        return str(local)
    found = shutil.which("yt-dlp")
    if found:
        return found
    raise YttError(
        "yt-dlp nenalezen.\n"
        "  Spust v adresari projektu:  ./install.sh\n"
        "  Nebo globalne:              pipx install yt-dlp"
    )


# ---------------------------------------------------------------- video ID

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PATH_KEYS = ("shorts", "embed", "live", "v")


def parse_video_id(raw: str) -> str:
    raw = (raw or "").strip().strip('"').strip("'")
    if _ID_RE.fullmatch(raw):
        return raw
    url = raw if "//" in raw else "https://" + raw
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    except ValueError as e:
        raise YttError(f"Neplatna URL: {raw!r}") from e
    if p.scheme not in ("http", "https"):
        raise YttError(f"Nepodporovana URL: {raw!r}")

    if host == "youtu.be":
        seg = p.path.strip("/").split("/")[0]
        if _ID_RE.fullmatch(seg):
            return seg

    if any(host == domain or host.endswith("." + domain)
           for domain in ("youtube.com", "youtube-nocookie.com")):
        v = parse_qs(p.query).get("v", [None])[0]
        if v and _ID_RE.fullmatch(v):
            return v
        parts = [x for x in p.path.split("/") if x]
        for i, part in enumerate(parts[:-1]):
            if part in _PATH_KEYS and _ID_RE.fullmatch(parts[i + 1]):
                return parts[i + 1]
        if "list=" in p.query:
            raise YttError(
                f"{raw!r} je odkaz na playlist, ne na video.\n"
                "  Otevri konkretni video a pouzij jeho URL (ta obsahuje ?v=...)."
            )
    raise YttError(f"Nepodarilo se rozpoznat YouTube video ID v: {raw!r}")


# ---------------------------------------------------------------- yt-dlp

def net_args(a) -> list[str]:
    out: list[str] = []
    if a.cookies_from_browser:
        out += ["--cookies-from-browser", a.cookies_from_browser]
    if a.cookies:
        out += ["--cookies", a.cookies]
    if a.proxy:
        out += ["--proxy", a.proxy]
    return out


def run_ytdlp(ytdlp: str, args: list[str], verbose: bool) -> subprocess.CompletedProcess:
    cmd = [ytdlp, "--no-playlist", "--ignore-config"] + args
    if not verbose:
        cmd += ["--quiet", "--no-warnings", "--no-progress"]
    if verbose:
        eprint("$", " ".join(cmd))
    return subprocess.run(cmd, capture_output=True, text=True)


def yt_hint(stderr: str) -> str:
    """Prelozi typickou chybu od YouTube na radu, co s tim."""
    s = (stderr or "").lower()
    # nejdriv problem s nasim vlastnim souborem cookies - jinak by ho spolkla
    # vetev pro bot-check, ktera take obsahuje slovo "cookies"
    if "unable to load cookies" in s or "could not find cookies" in s \
            or "cookies file" in s:
        return "\n  Soubor s cookies nejde precist - zkontroluj cestu u --cookies."
    if "http error 429" in s or "too many requests" in s:
        return ("\n  YouTube te docasne omezil (prilis mnoho pozadavku).\n"
                "  Pockej par minut, nebo pouzij --cookies-from-browser firefox.")
    if "confirm your age" in s or "age-restricted" in s or "inappropriate for some" in s:
        return ("\n  Video ma vekove omezeni - potrebuje prihlaseny ucet.\n"
                "  Zkus:  --cookies-from-browser firefox")
    if "sign in to confirm you're not a bot" in s or "sign in to confirm that you're not a bot" in s:
        return ("\n  YouTube chce overeni, ze nejsi robot.\n"
                "  Zkus:  --cookies-from-browser firefox   (nebo chrome/brave/edge)")
    if "private video" in s:
        return "\n  Video je soukrome - bez pristupu k uctu ho nestahnes."
    if "members-only" in s or "join this channel" in s:
        return "\n  Video je jen pro cleny kanalu - zkus --cookies-from-browser firefox."
    if "not available in your country" in s or "blocked it in your country" in s:
        return "\n  Video neni dostupne v tvem regionu (zkus --proxy)."
    if "has been removed" in s or "video unavailable" in s or "account associated" in s:
        return "\n  Video uz na YouTube neni (smazane / neverejne)."
    if "sign in" in s:
        return "\n  YouTube chce prihlaseni - zkus --cookies-from-browser firefox."
    return ""


def fetch_info(ytdlp: str, video_id: str, a) -> dict:
    proc = run_ytdlp(
        ytdlp,
        ["--dump-single-json", "--skip-download"] + net_args(a) + [WATCH.format(video_id)],
        a.verbose,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        err = (proc.stderr or "").strip().splitlines()
        detail = err[-1] if err else "bez detailu"
        raise YttError(
            f"yt-dlp nedokazal nacist video {video_id}: {detail}{yt_hint(proc.stderr)}")
    return json.loads(proc.stdout)


# ------------------------------------------------------- vyber stopy titulku

@dataclass
class Track:
    lang: str
    kind: str  # "manual" | "auto"
    exts: list[str]

    @property
    def kind_cs(self) -> str:
        return "rucni" if self.kind == "manual" else "automaticke"


def list_tracks(info: dict) -> tuple[list[Track], list[Track]]:
    def build(d, kind):
        out = []
        for lang, fmts in (d or {}).items():
            if lang == "live_chat":
                continue
            exts = sorted({f.get("ext", "?") for f in fmts or []})
            out.append(Track(lang, kind, exts))
        return sorted(out, key=lambda t: t.lang)

    return build(info.get("subtitles"), "manual"), build(info.get("automatic_captions"), "auto")


def orig_lang(info: dict, auto: list[Track]) -> str:
    lang = (info.get("language") or "").split("-")[0].lower()
    if lang:
        return lang
    for t in auto:
        if t.lang.endswith("-orig"):
            return t.lang.split("-")[0].lower()
    return ""


def pick_track(info: dict, prefs: list[str], a) -> Track | None:
    """Vybere nejlepsi stopu titulku.

    Rucni titulky: rozhoduje preferovany jazyk (lidsky preklad je kvalitni).
    Automaticke:   rozhoduje puvodni jazyk videa, protoze prelozene auto-titulky
                   jsou degradovane dvakrat (rozpoznani reci + strojovy preklad).
    """
    manual, auto = list_tracks(info)
    orig = orig_lang(info, auto)

    if a.auto_only:
        manual = []
    if a.manual_only:
        auto = []

    if a.lang:
        # poradi v --lang urcuje uzivatel; presny kod (pt-PT) ma prednost pred zakladem (pt)
        pool = manual + auto
        for w in [x.strip().lower() for x in a.lang.split(",") if x.strip()]:
            cand = ([t for t in pool if t.lang.lower() == w]
                    or [t for t in pool if base(t.lang) == base(w)])
            if cand:
                return max(cand, key=lambda t: (t.kind == "manual",
                                                t.lang.endswith("-orig"),
                                                "json3" in t.exts))
        return None

    if manual:
        return max(manual, key=lambda t: score(t, prefs, orig, manual_first=True))
    if auto:
        return max(auto, key=lambda t: score(t, prefs, orig, manual_first=False))
    return None


def base(lang: str) -> str:
    return lang.split("-")[0].lower()


def score(t: Track, prefs: list[str], orig: str, manual_first: bool) -> tuple[int, ...]:
    """Poradi kriterii: jazyk/original, regionalni shoda, format."""
    b = base(t.lang)
    pref = exact = 0
    for i, wanted in enumerate(prefs):
        if b == base(wanted):
            pref = len(prefs) - i
            exact = int(t.lang.lower().removesuffix("-orig") == wanted.lower())
            break
    is_orig = 1 if ((orig and b == orig) or t.lang.endswith("-orig")) else 0
    criteria = (pref, exact, is_orig) if manual_first else (is_orig, pref, exact)
    return (int(t.kind == "manual"), *criteria,
            int(t.lang.endswith("-orig")), int("json3" in t.exts))


# ---------------------------------------------------------------- stazeni

def download_sub(ytdlp: str, video_id: str, track: Track, tmp: Path, a) -> Path:
    flag = "--write-subs" if track.kind == "manual" else "--write-auto-subs"
    args = [
        flag,
        "--skip-download",
        "--sub-langs", track.lang,
        "--sub-format", "json3/srv3/srv1/vtt/best",
        "-o", str(tmp / "sub.%(ext)s"),
    ] + net_args(a) + [WATCH.format(video_id)]
    proc = run_ytdlp(ytdlp, args, a.verbose)
    files = [p for p in tmp.glob("sub.*")
             if p.is_file() and p.suffix.lower() in
             (".json3", ".srv3", ".srv2", ".srv1", ".vtt", ".srt", ".ttml", ".dfxp", ".xml")
             and p.stat().st_size > 0]
    if proc.returncode != 0 or not files:
        detail = (proc.stderr or "").strip().splitlines()
        raise YttError(
            "Titulky se nepodarilo stahnout"
            + (f": {detail[-1]}" if detail else ".")
            + yt_hint(proc.stderr)
        )
    return max(files, key=lambda p: p.stat().st_size)


# ---------------------------------------------------------------- parsery

def parse_json3(text: str) -> list[Seg]:
    data = json.loads(text)
    out: list[Seg] = []
    for ev in data.get("events", []):
        if ev.get("aAppend"):          # rolling-window doplnek u auto-titulku
            continue
        segs = ev.get("segs")
        if not segs:
            continue
        t = "".join(s.get("utf8", "") for s in segs)
        t = re.sub(r"\s+", " ", t).strip()
        if not t:
            continue
        out.append(Seg((ev.get("tStartMs") or 0) / 1000.0,
                       (ev.get("dDurationMs") or 0) / 1000.0, t))
    return out


def parse_srv1(text: str) -> list[Seg]:
    root = ET.fromstring(text)
    out: list[Seg] = []
    for el in root.iter("text"):
        raw = "".join(el.itertext())
        t = re.sub(r"\s+", " ", html.unescape(raw)).strip()
        if not t:
            continue
        out.append(Seg(float(el.get("start", 0) or 0), float(el.get("dur", 0) or 0), t))
    return out


def parse_srv3(text: str) -> list[Seg]:
    root = ET.fromstring(text)
    out: list[Seg] = []
    for p in root.iter("p"):
        raw = "".join(p.itertext())
        t = re.sub(r"\s+", " ", html.unescape(raw)).strip()
        if not t:
            continue
        t0 = float(p.get("t", 0) or 0) / 1000.0
        d = float(p.get("d", 0) or 0) / 1000.0
        out.append(Seg(t0, d, t))
    return out


# Zlomek sekundy je povinny: rozvrh "10:30 --> 11:00 program" je text.
# Tolerujeme chybejici mezery, jednociferne hodiny a 1-3 desetinna mista.
_CUE_TIME = r"(?:\d+:)?[0-5]\d:[0-5]\d[.,]\d{1,3}"
_VTT_TS = re.compile(rf"^[ \t]*({_CUE_TIME})[ \t]*-->[ \t]*({_CUE_TIME})(?:[ \t]+.*)?$")
# Chybu hlasime jen pro dva rozpoznatelne tvary titulkovych casu se zlomkem.
# Pomery "1:1 --> 2:2" ani bezne casy "8:00 --> 9:00" sem nepatri.
_CUE_TIME_LIKE = r"(?:\d+:)?\d{2}:[^ \t:]*[.,][^ \t:]*"
_BAD_CUE_TS = re.compile(rf"^[ \t]*{_CUE_TIME_LIKE}[ \t]*-->[ \t]*{_CUE_TIME_LIKE}(?:[ \t]+.*)?$")


def cue_time(value: str) -> float:
    parts = value.replace(",", ".").split(":")
    seconds = float(parts[-1]) + int(parts[-2]) * 60
    return seconds + (int(parts[0]) * 3600 if len(parts) == 3 else 0)


def cue_overlap(prev: list[str], cur: list[str]) -> int:
    """Kolik uvodnich radku titulku je jen zopakovanim konce predchoziho."""
    for k in range(min(len(prev), len(cur)), 0, -1):
        if prev[-k:] == cur[:k]:
            return k
    return 0


def parse_vtt(text: str, *, rolling: bool = False) -> list[Seg]:
    """Nacte text VTT/SRT bez identifikatoru a poznamek.

    Casove znacky oddeluji titulky i pri bilych radcich uvnitr textu YouTube.
    Rolling-window prekryv odstranujeme jen na zadost u automatickych titulku,
    mezi sousednimi titulky, ktere na sebe casove navazuji.
    """
    cues: list[tuple[float, float, list[str]]] = []
    cur: list | None = None
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    block_start = True
    skip_block = False
    for i, raw in enumerate(lines):
        if not raw.strip():
            block_start = True
            skip_block = False
            continue
        if skip_block:
            continue
        if block_start and re.match(r"^(?:NOTE(?:[ \t]|$)|(?:STYLE|REGION)[ \t]*$)", raw):
            skip_block = True
            continue
        m = _VTT_TS.fullmatch(raw)
        if m:
            if cur is not None:
                cues.append((cur[0], cur[1], cur[2]))
            cur = [cue_time(m[1]), cue_time(m[2]), []]
            block_start = False
            continue
        if block_start and i + 1 < len(lines) and _VTT_TS.fullmatch(lines[i + 1]):
            # Libovolny identifikator VTT nebo poradove cislo SRT.
            block_start = False
            continue
        if _BAD_CUE_TS.fullmatch(raw):
            raise ValueError(f"Neplatna casova znacka: {raw!r}")
        block_start = False
        if cur is None:
            continue                                   # hlavicka WEBVTT
        line = re.sub(r"<[^>]+>", "", raw)            # <00:00:01.500><c> tagy
        line = re.sub(r"\s+", " ", html.unescape(line)).strip()
        if line:
            cur[2].append(line)
    if cur is not None:
        cues.append((cur[0], cur[1], cur[2]))

    out: list[Seg] = []
    prev_lines: list[str] = []      # radky predchoziho titulku PRED orezanim,
    prev_end: float | None = None
    for start, end, lines in cues:
        keep = lines
        if rolling and prev_lines and prev_end is not None and start <= prev_end + 0.01:
            # YouTube vklada i cca 10ms okna slozena POUZE z opakovaneho
            # konce predchoziho titulku. Cela je vynechame, ale jejich radky
            # ponechame jako kontext pro prekryv v nasledujicim titulku.
            keep = lines[cue_overlap(prev_lines, lines):]
        prev_lines = lines
        prev_end = end
        if keep:
            out.append(Seg(start, max(0.0, end - start), " ".join(keep)))
    return out


def parse_ttml(text: str) -> list[Seg]:
    """Pouzije prevodnik TTML z existujici zavislosti yt-dlp."""
    from yt_dlp.utils import dfxp2srt
    return parse_vtt(dfxp2srt(text.encode("utf-8")))


def parse_subfile(path: Path, *, rolling: bool = False) -> list[Seg]:
    text = path.read_text(encoding="utf-8", errors="replace")
    ext = path.suffix.lstrip(".").lower()
    try:
        if ext == "json3":
            return parse_json3(text)
        if ext == "srv1":
            return parse_srv1(text)
        if ext in ("srv2", "srv3"):
            return parse_srv3(text)
        if ext in ("ttml", "dfxp"):
            return parse_ttml(text)
        if ext in ("vtt", "srt"):
            return parse_vtt(text, rolling=rolling)
        # XML a nezname pripony rozlisujeme podle struktury, ne podle vyjimky.
        head = text.lstrip("\ufeff \t\r\n")
        if head.startswith("{"):
            return parse_json3(head)
        if head.startswith("<"):
            root = ET.fromstring(text)
            if root.tag.rsplit("}", 1)[-1] == "tt":
                return parse_ttml(text)
            if any(el.tag == "p" for el in root.iter()):
                return parse_srv3(text)
            return parse_srv1(text)
        return parse_vtt(text, rolling=rolling)
    except Exception as e:
        raise YttError(f"Titulky ({ext}) se nepodarilo rozparsovat: {e}") from e


def clamp(segs: list[Seg], max_dur: float = 15.0) -> list[Seg]:
    """Zkrati segment tak, aby nepresahoval do nasledujiciho.

    Automaticke titulky hlasi delku pres nekolik dalsich segmentu (rolling
    window) - u testovaneho videa se prekryvalo 100 % segmentu. Bez zkraceni
    nevznikne mezi segmenty zadna pauza, takze deleni odstavcu podle pauz
    nefunguje a SRT ma prekryvajici se titulky.
    """
    for i, s in enumerate(segs):
        if i + 1 < len(segs):
            s.dur = min(s.dur, max(0.0, segs[i + 1].start - s.start))
        s.dur = max(0.0, min(s.dur, max_dur))
    return segs


# ---------------------------------------------------------------- odstavce

_SPEAKER = re.compile(r"^\s*(>>+|-\s*>>)")


def to_paragraphs(segs: list[Seg], gap: float = 2.0,
                  max_chars: int = 700, max_secs: float = 60.0) -> list[Para]:
    """Rozdeli segmenty na odstavce.

    Deli se pri zmene mluvciho ('>>' v rucnich titulcich), pri pauze v reci
    a pri prekroceni delky. U automatickych titulku pauzy neexistuji - YouTube
    je v casovani neuvadi - takze tam rozhoduje delka.
    """
    paras: list[Para] = []
    buf: list[str] = []
    p_start = p_end = 0.0
    i0 = 0
    for i, s in enumerate(segs):
        if buf and (
            _SPEAKER.match(s.text)
            or s.start - p_end > gap
            or sum(len(x) + 1 for x in buf) > max_chars
            or s.start - p_start > max_secs
        ):
            paras.append(Para(p_start, p_end, " ".join(buf), i0, i))
            buf = []
        if not buf:
            p_start = s.start
            i0 = i
        buf.append(s.text)
        p_end = max(s.end, s.start)
    if buf:
        paras.append(Para(p_start, p_end, " ".join(buf), i0, len(segs)))
    for p in paras:
        p.text = re.sub(r"\s+", " ", p.text).strip()
    return [p for p in paras if p.text]


# ---------------------------------------------------------------- vystupy

def header(info: dict, track: Track | None, segs: list[Seg],
           part: tuple[int, int, str] | None = None) -> str:
    dur = info.get("duration")
    src = f"{track.lang} ({track.kind_cs})" if track else "Whisper (lokalni prepis zvuku)"
    lines = [
        f"# {info.get('title') or '?'}",
        f"Kanal:    {info.get('uploader') or info.get('channel') or '?'}",
        f"Datum:    {fmt_date(info.get('upload_date'))}",
        f"Delka:    {hhmmss(dur) if dur else '?'}",
        f"URL:      {WATCH.format(info.get('id'))}",
        f"Titulky:  {src}",
    ]
    if part:
        lines.append(f"Cast:     {part[0]}/{part[1]} ({part[2]})")
    elif segs:
        lines.append(f"Pokryti:  do {hhmmss(segs[-1].end)}")
    return "\n".join(lines)


PROMPT_INTRO = (
    "Nize je prepis YouTube videa s casovymi znackami [HH:MM:SS].\n"
    "Prosim: 1) strucne shrn hlavni tvrzeni, 2) u kazdeho vecneho tvrzeni uved,\n"
    "zda je overitelne / sporne / nepresne, a proc, 3) u kazdeho bodu uved casovou\n"
    "znacku, abych si to mohl ve videu najit. Kde si nejsi jisty, rekni to.\n"
)


def render(fmt: str, info: dict, track: Track | None,
           segs: list[Seg], paras: list[Para],
           part: tuple[int, int, str] | None = None) -> str:
    head = header(info, track, segs, part)
    if fmt == "json":
        meta = {
            "id": info.get("id"),
            "title": info.get("title"),
            "uploader": info.get("uploader") or info.get("channel"),
            "channel_url": info.get("channel_url"),
            "upload_date": info.get("upload_date"),
            "duration": info.get("duration"),
            "view_count": info.get("view_count"),
            "url": WATCH.format(info.get("id")),
            "subtitle_lang": track.lang if track else None,
            "subtitle_kind": track.kind if track else "whisper",
            "generator": f"ytt {VERSION}",
        }
        if part:
            meta["part"], meta["parts"], meta["part_range"] = part[0], part[1], part[2]
        return json.dumps({
            "meta": meta,
            "segments": [{"start": round(s.start, 3), "dur": round(s.dur, 3),
                          "text": s.text} for s in segs],
            "paragraphs": [{"start": round(p.start, 3), "end": round(p.end, 3),
                            "text": p.text} for p in paras],
        }, ensure_ascii=False, indent=2)

    if fmt == "srt":
        # Segmenty se shodnym zacatkem jsou soubezne - zadne prirazeni kladne
        # delky je nemuze rozdelit, aniz by se prekryly. V SRT proto patri do
        # jednoho titulku o vice radcich, jak je u soubezne reci zvykem.
        groups: list[list[Seg]] = []
        for seg in segs:
            if groups and abs(seg.start - groups[-1][0].start) < 0.001:
                groups[-1].append(seg)
            else:
                groups.append([seg])

        out = []
        for i, g in enumerate(groups, 1):
            start = g[0].start
            end = max(x.end for x in g)
            if end <= start:
                end = start + 2.0               # titulek bez uvedene delky
            if i < len(groups):
                end = min(end, groups[i][0].start)   # nepretect do dalsiho
            if end <= start:
                end = start + 0.2
                if i < len(groups):
                    end = min(end, groups[i][0].start)
            end = max(end, start + 0.001)       # SRT vyzaduje kladnou delku
            text = "\n".join(x.text for x in g)
            out.append(f"{i}\n{srt_time(start)} --> {srt_time(end)}\n{text}\n")
        return "\n".join(out)

    if fmt == "prose":
        return head + "\n\n" + "\n\n".join(p.text for p in paras) + "\n"

    body = "\n\n".join(f"[{hhmmss(p.start)}] {p.text}" for p in paras)
    if fmt == "prompt":
        return PROMPT_INTRO + "\n" + head + "\n\n---\n\n" + body + "\n"
    return head + "\n\n" + body + "\n"


def chunk_paragraphs(paras: list[Para], size: int) -> list[list[Para]]:
    """Rozseka odstavce do skupin po ~size znacich. Nerenderuje - to dela render()."""
    groups: list[list[Para]] = [[]]
    n = 0
    for p in paras:
        block = len(p.text) + 13   # + "[HH:MM:SS] "
        if groups[-1] and n + block > size:
            groups.append([])
            n = 0
        groups[-1].append(p)
        n += block + 2
    return [g for g in groups if g]


# ---------------------------------------------------------------- whisper

def whisper_segments(ytdlp: str, video_id: str, tmp: Path, a) -> list[Seg]:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise YttError(
            "Pro --whisper chybi balicek faster-whisper.\n"
            f"  Nainstaluj:  {HERE / '.venv/bin/pip'} install -r "
            f"{HERE / 'requirements-whisper.txt'}"
        )
    eprint(f"[ytt] stahuji zvuk ({video_id}) ...")
    args = ["-f", "bestaudio/best", "-x", "--audio-format", "mp3",
            "-o", str(tmp / "audio.%(ext)s")] + net_args(a) + [WATCH.format(video_id)]
    proc = run_ytdlp(ytdlp, args, a.verbose)
    audio = tmp / "audio.mp3"
    if proc.returncode != 0 or not audio.is_file() or not audio.stat().st_size:
        detail = (proc.stderr or "").strip().splitlines()
        raise YttError("Zvuk se nepodarilo stahnout"
                       + (f": {detail[-1]}" if detail else ".") + yt_hint(proc.stderr))
    eprint(f"[ytt] nacitam model '{a.whisper_model}' (pri prvnim pouziti se "
           "stahuje, klidne stovky MB) ...")
    model = WhisperModel(a.whisper_model, device="cpu", compute_type="int8")
    eprint("[ytt] prepisuji zvuk na CPU - u dlouheho videa to trva desitky minut ...")
    it, _ = model.transcribe(str(audio), language=a.whisper_lang,
                             vad_filter=True, beam_size=5)
    return [Seg(s.start, max(0.0, s.end - s.start), s.text.strip())
            for s in it if s.text and s.text.strip()]


# ---------------------------------------------------------------- prikaz

def cmd_list(info: dict, prefs: list[str], a) -> None:
    manual, auto = list_tracks(info)
    orig = orig_lang(info, auto)
    print(header(info, None, []).rsplit("\n", 1)[0])
    print(f"Original: {orig or '?'}")
    print(f"\nRucni titulky ({len(manual)}):")
    print("  " + (", ".join(f"{t.lang}[{'/'.join(t.exts)}]" for t in manual) or "zadne"))
    print(f"\nAutomaticke titulky ({len(auto)}):")
    if auto:
        origs = [t.lang for t in auto if t.lang.endswith("-orig") or base(t.lang) == orig]
        print("  original:  " + (", ".join(origs) or "-"))
        print("  preklady:  " + str(len(auto) - len(origs)) + " dalsich jazyku")
    else:
        print("  zadne")
    chosen = pick_track(info, prefs, a)
    print(f"\nVybralo by:  {chosen.lang} ({chosen.kind_cs})" if chosen
          else "\nVybralo by:  nic - pouzij --whisper")


def no_track_msg(info: dict, a) -> str:
    """Vysvetli, PROC nejsou titulky - vcetne pripadu, kdy si za to uzivatel
    muze vlastnim prepinacem. Doporucovat Whisper na video, ktere titulky ma,
    by ho poslalo na hodinovy prepis kvuli jednomu prepinaci navic."""
    manual, auto = list_tracks(info)
    title = info.get("title") or "?"
    if a.manual_only and not manual and auto:
        return (f"Video '{title}' nema rucni titulky, jen automaticke "
                f"({len(auto)} jazyku).\n  Vynech --manual-only.")
    if a.auto_only and not auto and manual:
        return (f"Video '{title}' nema automaticke titulky, jen rucni "
                f"({len(manual)} jazyku).\n  Vynech --auto-only.")
    allowed = manual if a.manual_only else auto if a.auto_only else manual + auto
    if a.lang and allowed:
        langs = ", ".join(t.lang for t in allowed[:12])
        more = " ..." if len(allowed) > 12 else ""
        kind = "rucnimi" if a.manual_only else "automatickymi" if a.auto_only else "dostupnymi"
        return (f"Video '{title}': mezi {kind} titulky neni jazyk '{a.lang}'.\n"
                f"  Dostupne pri zvolenych filtrech: {langs}{more}\n"
                "  Spust bez --lang (vybere se automaticky), nebo zvol jiny kod.")
    return (f"Video '{title}' nema zadne titulky.\n"
            "  Zkus:  ./ytt --list URL        (co video vlastne ma)\n"
            "  Nebo:  ./ytt --whisper URL     (prepis zvuku lokalne, pomale)")


def process(video_id: str, a, ytdlp: str, prefs: list[str],
            multi: bool = False) -> list[str]:
    info = fetch_info(ytdlp, video_id, a)

    if a.list:
        cmd_list(info, prefs, a)
        return []

    with tempfile.TemporaryDirectory(prefix="ytt-") as td:
        tmp = Path(td)
        track = None
        segs: list[Seg] = []

        if not a.whisper_only:
            track = pick_track(info, prefs, a)
            if track:
                eprint(f"[ytt] titulky: {track.lang} ({track.kind_cs})")
                segs = clamp(parse_subfile(
                    download_sub(ytdlp, video_id, track, tmp, a),
                    rolling=track.kind == "auto"))

        if not segs:
            if a.whisper or a.whisper_only:
                track = None
                segs = clamp(whisper_segments(ytdlp, video_id, tmp, a))
            else:
                if track is not None:
                    raise YttError(
                        "Stazene titulky neobsahuji zadny citelny text.\n"
                        "  Zkus jiny jazyk nebo --whisper (lokalni prepis zvuku).")
                raise YttError(no_track_msg(info, a))

    if not segs:
        raise YttError(
            "Whisper v tomto videu nerozpoznal zadnou rec (hudba? ticho?)."
            if track is None else
            "Prepis vysel prazdny - titulky neobsahovaly zadny text.")

    paras = to_paragraphs(segs, gap=a.gap, max_chars=a.para_chars,
                          max_secs=a.para_secs)

    if a.chunk:
        groups = chunk_paragraphs(paras, a.chunk)
        parts = [
            render(a.format, info, track,
                   segs[g[0].i0:g[-1].i1], g,
                   (i, len(groups), f"{hhmmss(g[0].start)}-{hhmmss(g[-1].end)}"))
            for i, g in enumerate(groups, 1)
        ]
    else:
        parts = [render(a.format, info, track, segs, paras)]

    ext = {"json": "json", "srt": "srt"}.get(a.format, "txt")
    done = (f"[ytt] hotovo: {len(segs)} segmentu, {len(paras)} odstavcu, "
            f"{sum(len(x) for x in parts)} znaku")
    if a.stdout or a.output == "-":
        eprint(done)
        return parts

    outdir = Path(a.outdir).expanduser()
    try:
        outdir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise YttError(f"Nelze vytvorit adresar {outdir}: {e.strerror}")
    if a.output:
        stem = a.output
        if stem.lower().endswith("." + ext):        # -o prepis.txt -> prepis.txt
            stem = stem[: -(len(ext) + 1)]
        if multi:                                   # vic URL a jedno -o = prepis souboru
            stem = f"{stem}.{info.get('id')}"
    else:
        stem = f"{info.get('id')}_{slugify(info.get('title'))}"

    # zbytky z drivejsiho behu se stejnym jmenem by pri `cat *.cast*` zamichaly
    # poradi, takze na ne aspon upozorni (mazat cizi soubory sam nebudu)
    width = max(2, len(str(len(parts))))
    paths = [outdir / (f"{stem}.{ext}" if len(parts) == 1
                      else f"{stem}.cast{i:0{width}d}.{ext}")
             for i in range(1, len(parts) + 1)]
    stale = sorted(set(glob.glob(str(outdir / f"{glob.escape(stem)}.cast*.{ext}")))
                   - {str(path) for path in paths})
    if stale:
        eprint(f"[ytt] pozor: v {outdir} zustavaji casti z drivejsiho behu "
               f"({len(stale)}), napr. {Path(stale[0]).name} - smaz je, "
               "at se ti prepis nesmicha")

    written = []
    for path, part in zip(paths, parts):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise YttError(f"Nelze vytvorit adresar {path.parent}: {e.strerror}")
        try:
            path.write_text(part, encoding="utf-8")
        except OSError as e:
            raise YttError(f"Nelze zapsat {path}: {e.strerror}")
        written.append(path)
    for path in written:
        print(path)
    eprint(f"{done}, {len(written)} soubor(u)")
    return []


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ytt",
        description="Stahne prepis YouTube videa pro dalsi praci s AI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Priklady:\n"
            "  ./ytt https://youtu.be/dQw4w9WgXcQ\n"
            "  ./ytt --list URL\n"
            "  ./ytt --format prompt --stdout URL | xclip -selection clipboard\n"
            "  ./ytt --chunk 12000 URL\n"
            "  ./ytt --whisper --whisper-model small URL\n"
        ),
    )
    p.add_argument("urls", nargs="*", metavar="URL",
                   help="YouTube URL nebo video ID (zacina-li ID pomlckou, "
                        "napis nejdriv --)")
    p.add_argument("--list", action="store_true", help="jen vypis dostupne titulky")
    p.add_argument("-f", "--format", default="txt",
                   choices=["txt", "prose", "prompt", "json", "srt"],
                   help="txt=casove znacky (vychozi), prose=plynuly text, "
                        "prompt=hotovy dotaz pro AI, json, srt")
    p.add_argument("-o", "--output", metavar="JMENO",
                   help="zaklad jmena souboru ('-' = na stdout)")
    p.add_argument("-d", "--outdir", default=str(HERE / "transcripts"),
                   metavar="ADRESAR",
                   help=f"kam ukladat (vychozi: {HERE / 'transcripts'})")
    p.add_argument("--stdout", action="store_true", help="vypsat na obrazovku misto souboru")
    p.add_argument("-l", "--lang", metavar="KODY",
                   help="vynutit jazyk titulku, napr. cs nebo cs,en")
    p.add_argument("--prefer", default=",".join(DEFAULT_LANGS), metavar="KODY",
                   help=f"poradi preferovanych jazyku (vychozi: {','.join(DEFAULT_LANGS)})")
    p.add_argument("--manual-only", action="store_true", help="jen rucni titulky")
    p.add_argument("--auto-only", action="store_true", help="jen automaticke titulky")
    p.add_argument("--chunk", type=int, metavar="ZNAKU",
                   help="rozdelit na casti po ~N znacich prepisu (dlouha videa); "
                        "u --format json/srt jsou soubory vetsi o rezii formatu")
    p.add_argument("--gap", type=float, default=2.0, metavar="S",
                   help="pauza zakladajici novy odstavec (vychozi 2.0 s)")
    p.add_argument("--para-chars", type=int, default=700, metavar="N",
                   help="max. delka odstavce ve znacich (vychozi 700)")
    p.add_argument("--para-secs", type=float, default=60.0, metavar="S",
                   help="max. delka odstavce v sekundach (vychozi 60)")
    p.add_argument("--whisper", action="store_true",
                   help="kdyz nejsou titulky, prepsat zvuk lokalne (pomale)")
    p.add_argument("--whisper-only", action="store_true",
                   help="ignorovat titulky a vzdy prepisovat zvuk")
    p.add_argument("--whisper-model", default="small", metavar="MODEL",
                   help="tiny/base/small/medium/large-v3 (vychozi small)")
    p.add_argument("--whisper-lang", metavar="KOD",
                   help="jazyk pro Whisper (jinak autodetekce)")
    p.add_argument("--cookies-from-browser", metavar="PROHLIZEC",
                   help="firefox/chrome/... - kdyz YouTube chce overeni")
    p.add_argument("--cookies", metavar="SOUBOR", help="cookies.txt")
    p.add_argument("--proxy", metavar="URL", help="proxy pro yt-dlp")
    p.add_argument("-v", "--verbose", action="store_true", help="ukecany rezim")
    p.add_argument("-V", "--version", action="version", version=f"ytt {VERSION}")
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if not a.urls:
        try:
            build_parser().print_help()
        except BrokenPipeError:
            silence_stdout()
        return 2
    if a.manual_only and a.auto_only:
        eprint("chyba: --manual-only a --auto-only nejdou dohromady")
        return 2
    if a.chunk is not None and a.chunk < 500:
        eprint("chyba: --chunk musi byt aspon 500 znaku")
        return 2
    if (not math.isfinite(a.gap) or not math.isfinite(a.para_secs)
            or a.gap < 0 or a.para_chars < 50 or a.para_secs < 5):
        eprint("chyba: --gap >= 0, --para-chars >= 50, --para-secs >= 5; "
               "casove hodnoty musi byt konecna cisla")
        return 2
    if (a.whisper or a.whisper_only) and a.whisper_model not in WHISPER_MODELS:
        eprint(f"chyba: neznamy model '{a.whisper_model}'\n"
               f"  Vyber z: {', '.join(WHISPER_MODELS)}")
        return 2

    prefs = [x.strip().lower() for x in a.prefer.split(",") if x.strip()] or DEFAULT_LANGS
    try:
        ytdlp = find_ytdlp()
    except YttError as e:
        eprint(f"chyba: {e}")
        return 1

    rc = 0
    multi = len(a.urls) > 1
    out_parts: list[str] = []
    for i, raw in enumerate(a.urls):
        if multi:
            eprint(f"\n=== [{i + 1}/{len(a.urls)}] {raw}")
        try:
            out_parts += process(parse_video_id(raw), a, ytdlp, prefs, multi)
        except YttError as e:
            eprint(f"chyba: {e}")
            rc = 1
        except KeyboardInterrupt:
            eprint("\npreruseno")
            return 130
        except BrokenPipeError:
            # Napr. --list muze psat prubezne. Zpracujeme i dalsi URL,
            # aby zavrena roura nezakryla jejich pripadne chyby.
            silence_stdout()
        except Exception as e:  # neocekavane - ukaz typ, ale nesypej traceback
            eprint(f"chyba ({type(e).__name__}): {e}")
            rc = 1

    if out_parts:
        try:
            if a.format == "json":
                # vic casti / vic videi = jedno pole, aby to zustalo platny JSON
                print(out_parts[0] if len(out_parts) == 1
                      else "[\n" + ",\n".join(out_parts) + "\n]")
            elif a.format == "srt":
                if len(out_parts) > 1:
                    eprint("chyba: SRT z vice casti/videi nejde poslat na stdout - "
                           "kazda cast zacina znovu od 00:00:00 a indexu 1.\n"
                           "  Uloz je do souboru (bez --stdout), kazdy bude platny SRT.")
                    return 1
                print(out_parts[0])
            else:
                print(("\n\n" + "=" * 60 + "\n\n").join(out_parts))
        except BrokenPipeError:
            silence_stdout()
    return rc


if __name__ == "__main__":
    code = 0
    try:
        code = main()
        sys.stdout.flush()      # zachyti i chybu odlozenou v bufferu
    except BrokenPipeError:
        # napr. `./ytt --stdout URL | head` - roura se zavrela, neni to chyba
        silence_stdout()
    sys.exit(code)
