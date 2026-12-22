"""Reading, writing and formatting SRT / WebVTT subtitles.

Cues are plain dicts: ``{"start": seconds, "end": seconds, "text": str}``.
"""
import re
from pathlib import Path

TIME_RE = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})")
TAG_RE = re.compile(r"<[^>]+>")


def _seconds(match):
    h, m, s, ms = match.groups()
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def format_time(t):
    """Seconds -> ``HH:MM:SS,mmm`` (negative values clamp to zero)."""
    ms = max(0, round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def short_time(t):
    """Seconds -> ``HH:MM:SS``."""
    return format_time(t)[:-4]


def read_text(path):
    """Read a subtitle file: UTF-16 (with or without BOM), UTF-8, then Windows-1252."""
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    if len(raw) > 4 and raw[1::2].count(0) > len(raw) // 4:       # BOM-less UTF-16 LE
        return raw.decode("utf-16-le", errors="replace")
    if len(raw) > 4 and raw[0::2].count(0) > len(raw) // 4:       # BOM-less UTF-16 BE
        return raw.decode("utf-16-be", errors="replace")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


ASS_TIME_RE = re.compile(r"(\d+):(\d\d):(\d\d)[.:](\d{1,3})")
ASS_TAG_RE = re.compile(r"\{[^}]*\}")


def parse_ass(text):
    """Parse the [Events] section of an ASS/SSA file. Styling is dropped."""
    fields, cues = None, []
    for line in text.replace("\r", "").split("\n"):
        line = line.strip()
        if line.lower().startswith("format:") and fields is None and "text" in line.lower():
            fields = [f.strip().lower() for f in line[7:].split(",")]
        elif line.lower().startswith("dialogue:"):
            names = fields or ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]
            parts = line[9:].split(",", len(names) - 1)
            if len(parts) < len(names):
                continue
            row = dict(zip(names, parts))
            a, b = ASS_TIME_RE.search(row["start"]), ASS_TIME_RE.search(row["end"])
            if not (a and b):
                continue
            h, m, s, cs = a.groups()   # ASS uses centiseconds: 0:01:02.50
            start = int(h) * 3600 + int(m) * 60 + int(s) + int(cs) / 10 ** len(cs)
            h, m, s, cs = b.groups()
            end = int(h) * 3600 + int(m) * 60 + int(s) + int(cs) / 10 ** len(cs)
            txt = ASS_TAG_RE.sub("", row["text"]).replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()
            if txt:
                cues.append({"start": start, "end": end, "text": txt})
    cues.sort(key=lambda c: c["start"])
    return cues


def parse(text):
    """Parse SRT, WebVTT or ASS/SSA text into a list of cues."""
    if "[Events]" in text or "\nDialogue:" in text:
        return parse_ass(text)
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = block.split("\n")
        for i, line in enumerate(lines):
            if "-->" not in line:
                continue
            a = TIME_RE.search(line)
            b = TIME_RE.search(line, a.end()) if a else None
            if a and b:
                cues.append({"start": _seconds(a), "end": _seconds(b),
                             "text": "\n".join(lines[i + 1:]).strip()})
            break
    return cues


def load(path):
    return parse(read_text(path))


def dumps(cues):
    """Cues -> SRT text."""
    return "\n".join(f"{i}\n{format_time(c['start'])} --> {format_time(c['end'])}\n{c['text']}\n"
                     for i, c in enumerate(cues, 1))


def save(path, cues):
    Path(path).write_text(dumps(cues), encoding="utf-8")


def shift(cues, seconds):
    return [{**c, "start": c["start"] + seconds, "end": c["end"] + seconds} for c in cues]


def preview(cues, n=60):
    """A slice of cues for display, skipping the opening lines (often credits)."""
    start = min(len(cues) // 10, 20)
    return [{"start": short_time(c["start"]), "text": TAG_RE.sub("", c["text"])}
            for c in cues[start:start + n]]
