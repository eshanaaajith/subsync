"""High-level sync: movie + subtitle file in, synced SRT out."""
import os
import shutil
from pathlib import Path

from . import aligner, cache, subtitles


def default_output(movie):
    """``Movie.mkv`` -> ``Movie.srt``, so players load it automatically."""
    return str(Path(movie).with_suffix(".srt"))


def sync_file(movie, subs, out=None, on_stage=lambda stage: None, on_progress=lambda pct: None):
    """Sync ``subs`` to ``movie`` and write the result to ``out``.

    Returns a summary dict: output path, speed ratio, global offset, the list of
    sections (start/end seconds, shift, line count) and the synced cues.
    """
    out = out or default_output(movie)
    if os.path.abspath(subs) == os.path.abspath(out):
        backup = subs + ".orig"            # never overwrite the only copy of the input
        shutil.copyfile(subs, backup)
        subs = backup
    cues = subtitles.load(subs)
    if not cues:
        raise ValueError("No subtitle lines found. Use a text subtitle file: .srt, .vtt, .ass or .ssa.")
    on_stage("listen")
    score = cache.speech_score(movie, on_progress)
    on_stage("align")
    synced, info = aligner.align(score, cues)
    subtitles.save(out, synced)
    return {"out": out, "ratio": info["ratio"], "offset": info["offset"],
            "sections": info["sections"], "cues": synced}
