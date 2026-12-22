"""On-disk cache of each movie's speech score.

The speech score depends only on the movie, so syncing the same movie again
(another subtitle file, a retry) can skip decoding its audio.
"""
import hashlib
import os
from pathlib import Path

import numpy as np

from . import aligner

KEEP = 30          # most recent movies to keep (about 2 MB each)
VERSION = "v2"     # bump when the speech score changes


def cache_dir():
    """``$SUBSYNC_CACHE`` if set, otherwise a folder in the user's local app data."""
    if os.environ.get("SUBSYNC_CACHE"):
        return Path(os.environ["SUBSYNC_CACHE"])
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".cache"
    return Path(base) / "SubSync" / "speech-cache"


def _key(movie):
    st = os.stat(movie)
    raw = f"{os.path.abspath(movie)}|{st.st_size}|{st.st_mtime_ns}|{VERSION}"
    return hashlib.sha1(raw.encode()).hexdigest()


def speech_score(movie, on_progress=lambda p: None):
    folder = cache_dir()
    path = folder / f"{_key(movie)}.npy"
    if path.exists():
        on_progress(100)
        return np.load(path)
    score = aligner.speech_map(movie, on_progress)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        np.save(path, score)
        old = sorted(folder.glob("*.npy"), key=lambda p: p.stat().st_mtime)
        for p in old[:-KEEP]:
            p.unlink(missing_ok=True)
    except OSError:
        pass   # caching is an optimisation only
    return score
