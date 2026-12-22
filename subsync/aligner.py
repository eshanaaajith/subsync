"""Section-aware subtitle alignment.

A subtitle file made for a different release of a film (a TV cut, extra logos
or notices, removed scenes, an intermission) is often right for one part of the
film and wrong for the rest, so a single shift cannot fix it. This module lets
the correction change partway through the film, but only where the audio
clearly supports it.

Pipeline
1. Speech score (``speech_map``). ffmpeg decodes the audio in parallel chunks.
   For every 20 ms frame we measure *syllable rhythm*: how much the voice-band
   (300-3400 Hz) loudness rises and falls over about 0.4 s. Speech pulses 4-5
   times a second, while background music is much steadier, so this separates
   dialogue from score far better than a generic voice detector. The value is
   normalised against the surrounding minute so loud and quiet scenes count
   equally.
2. Global fit (``global_fit``). For each common frame-rate ratio, slide the
   subtitles over the speech score with an FFT cross-correlation and keep the
   best speed and offset. A non-1.0 ratio must win clearly to be used.
3. Section fit (``section_fit``). Dynamic programming gives each line its own
   extra offset within +/- ``MAX_LOCAL_S`` of the global fit. A line scores the
   total speech under it. Changing offset between neighbouring lines costs
   ``SPLIT_PENALTY`` and must keep lines in order, so a split only happens
   where a whole run of lines fits better elsewhere.
4. Clean-up (``align``). Very short sections (titles, songs, credits, lines at
   a cut) take the shift of whichever neighbour fits them better; lines are
   kept in order without overlaps.
"""
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

FRAME_S = 0.02            # resolution: 20 ms
SR = 16000
HOP = int(SR * FRAME_S)   # 320 samples per frame
STEP = 5                  # local offsets tried every 5 frames = 0.1 s
MAX_LOCAL_S = 120         # a section may move up to 2 minutes from the global fit
SPLIT_PENALTY = 400       # cost of starting a new section (about 15-30 lines of evidence)
RATIOS = [1.0, 25 / 23.976, 23.976 / 25, 24 / 23.976, 23.976 / 24, 25 / 24, 24 / 25]
WORKERS = max(2, min(8, os.cpu_count() or 4))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def duration(movie):
    probe = shutil.which("ffprobe")
    if not probe:
        return None
    out = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", movie],
                         capture_output=True, text=True, creationflags=NO_WINDOW).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return None


def _smooth(v, k):
    """Centered moving average of width k (same length as v)."""
    c = np.cumsum(np.concatenate([[0.0], v]))
    lo = np.clip(np.arange(len(v)) - k // 2, 0, len(v))
    hi = np.clip(np.arange(len(v)) + (k - k // 2), 0, len(v))
    return (c[hi] - c[lo]) / np.maximum(hi - lo, 1)


_WIN = np.hanning(HOP).astype(np.float32)
_FREQ = np.arange(257) * SR / 512
_BAND = (_FREQ >= 300) & (_FREQ <= 3400)


def _voice_energy(pcm):
    """Log voice-band energy per 20 ms frame."""
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
    n = len(x) // HOP
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    spec = np.abs(np.fft.rfft(x[:n * HOP].reshape(n, HOP) * _WIN, n=512, axis=1)) ** 2
    return np.log(spec[:, _BAND].sum(1) + 1e-9).astype(np.float32)


def _decode_chunk(movie, start, length):
    cmd = [shutil.which("ffmpeg"), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", movie,
           "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    pcm = subprocess.run(cmd, capture_output=True, creationflags=NO_WINDOW).stdout
    return _voice_energy(pcm)   # numpy FFT releases the GIL, so threads run in parallel


def speech_map(movie, on_progress=lambda p: None):
    """Return a float32 speech score per 20 ms frame (mean 0, std 1 locally)."""
    total = duration(movie)
    if not total:
        raise RuntimeError("Couldn't read the movie's length. Is it a video file?")
    n_chunks = WORKERS * 2
    size = total / n_chunks
    parts = [None] * n_chunks
    done = 0
    with ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(_decode_chunk, movie, i * size, size): i for i in range(n_chunks)}
        for f in as_completed(futs):
            parts[futs[f]] = f.result()
            done += 1
            on_progress(int(done / n_chunks * 95))
    # stitch chunks at exact frame positions so timing stays exact
    n = int(total / FRAME_S)
    loge = np.zeros(n, dtype=np.float32)
    for i, p in enumerate(parts):
        a = int(round(i * size / FRAME_S))
        b = min(n, a + len(p))
        loge[a:b] = p[:b - a]
    if not loge.any():
        raise RuntimeError("This video has no audio track that ffmpeg can read, so there is no speech to match.")
    # syllable rhythm: how far loudness strays from its 0.4 s average, averaged over 0.4 s
    mod = _smooth(np.abs(loge - _smooth(loge, 20)), 20)
    # normalise against the surrounding minute
    m = _smooth(mod, 3000)
    s = np.sqrt(_smooth((mod - m) ** 2, 3000)) + 1e-6
    return ((mod - m) / s).astype(np.float32)


def _sub_mask(starts, ends, n):
    a = np.clip((starts / FRAME_S).astype(int), 0, n)
    b = np.clip((ends / FRAME_S).astype(int), 0, n)
    diff = np.zeros(n + 1, dtype=np.float32)
    np.add.at(diff, a, 1)
    np.add.at(diff, b, -1)
    return (np.cumsum(diff)[:n] > 0).astype(np.float32)


def global_fit(score, starts, ends):
    """Best (ratio, offset seconds) using FFT cross-correlation."""
    v = score.astype(np.float32)
    best = base = None
    for r in RATIOS:
        n = max(len(v), int(ends.max() * r / FRAME_S) + 1)
        s = _sub_mask(starts * r, ends * r, n)
        size = 1 << int(np.ceil(np.log2(len(v) + n)))
        corr = np.fft.irfft(np.fft.rfft(v, size) * np.conj(np.fft.rfft(s, size)), size)
        k = int(np.argmax(corr))   # shift subtitles later by k frames (negative k wraps around)
        val = corr[k]
        if k > size // 2:
            k -= size
        cand = (val, r, k * FRAME_S)
        if r == 1.0:
            base = cand
        if best is None or val > best[0]:
            best = cand
    # Only change speed when it fits clearly better than normal speed.
    if best[1] != 1.0 and best[0] < base[0] * 1.05:
        best = base
    return best[1], best[2]


def section_fit(score, starts, ends):
    """Per-line extra offsets (seconds) via Viterbi with a split penalty and an ordering rule."""
    n = len(score)
    pre = np.concatenate([[0.0], np.cumsum(score, dtype=np.float64)])
    offs = np.arange(-int(MAX_LOCAL_S / FRAME_S), int(MAX_LOCAL_S / FRAME_S) + 1, STEP)
    a = (starts / FRAME_S).astype(np.int64)
    b = np.maximum((ends / FRAME_S).astype(np.int64), a + 1)
    A = np.clip(a[:, None] + offs[None, :], 0, n)
    B = np.clip(b[:, None] + offs[None, :], 0, n)
    sc = (pre[B] - pre[A]).astype(np.float32)
    sc[A == B] = -50                      # off the end of the movie
    N, K = sc.shape
    ar = np.arange(K)
    back = np.zeros((N, K), dtype=np.int32)
    cur = sc[0].copy()
    for i in range(1, N):
        # line i (offset o) may follow line i-1 (offset p) only if p <= o + gap
        gap = a[i] - b[i - 1]
        lim = np.clip(np.searchsorted(offs, offs + gap, side="right") - 1, -1, K - 1)
        best = np.maximum.accumulate(cur)
        changed = np.concatenate([[True], best[1:] > best[:-1]])
        arg = np.maximum.accumulate(np.where(changed, ar, 0))
        li = np.clip(lim, 0, K - 1)
        jump = np.where(lim >= 0, best[li] - SPLIT_PENALTY, -np.inf)
        stay = cur >= jump
        back[i] = np.where(stay, ar, arg[li])
        cur = np.where(stay, cur, jump) + sc[i]
    path = np.empty(N, dtype=np.int64)
    path[-1] = int(np.argmax(cur))
    for i in range(N - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    return offs[path] * FRAME_S


MIN_SECTION_LINES = 10


def _runs(v):
    runs, i = [], 0
    while i < len(v):
        j = i
        while j + 1 < len(v) and v[j + 1] == v[i]:
            j += 1
        runs.append([i, j])
        i = j + 1
    return runs


def _absorb_tiny(local, fit):
    """Very short sections are usually titles, songs or credits, or lines right at a
    cut. Give them the shift of whichever neighbouring section fits them better
    (fit(i, j, shift) scores lines i..j at that shift)."""
    local = local.copy()
    while True:
        runs = _runs(local)
        tiny = [r for r in runs if r[1] - r[0] + 1 < MIN_SECTION_LINES]
        if not tiny or len(runs) == 1:
            return local
        k = runs.index(tiny[0])
        r = tiny[0]
        cands = [runs[j] for j in (k - 1, k + 1) if 0 <= j < len(runs)]
        src = max(cands, key=lambda c: fit(r[0], r[1], local[c[0]]))
        local[r[0]:r[1] + 1] = local[src[0]]


def align(score, cues):
    """Return (new cues, info dict). cues: list of {start, end, text} in seconds."""
    starts = np.array([c["start"] for c in cues])
    ends = np.array([c["end"] for c in cues])
    ratio, offset = global_fit(score, starts, ends)
    g_starts, g_ends = starts * ratio + offset, ends * ratio + offset
    local = section_fit(score, g_starts, g_ends)
    pre = np.concatenate([[0.0], np.cumsum(score, dtype=np.float64)])
    n = len(score)

    def fit(i, j, sh):
        a = np.clip(((g_starts[i:j + 1] + sh) / FRAME_S).astype(np.int64), 0, n)
        b = np.clip(((g_ends[i:j + 1] + sh) / FRAME_S).astype(np.int64), 0, n)
        return float((pre[b] - pre[a]).sum())

    local = _absorb_tiny(local, fit)
    new_s, new_e = g_starts + local, g_ends + local

    for i in range(1, len(new_s)):
        if new_s[i] < new_s[i - 1]:
            new_s[i] = new_s[i - 1] + 0.01
            new_e[i] = max(new_e[i], new_s[i] + 0.3)
        if new_e[i - 1] > new_s[i]:
            new_e[i - 1] = max(new_s[i - 1] + 0.1, new_s[i] - 0.01)

    total = offset + local
    sections, i = [], 0
    while i < len(total):
        j = i
        while j + 1 < len(total) and abs(total[j + 1] - total[i]) < 1e-6:
            j += 1
        sections.append({"from": float(new_s[i]), "to": float(new_e[j]), "shift": float(total[i]),
                         "lines": j - i + 1})
        i = j + 1
    out = [{"start": float(s), "end": float(e), "text": c["text"]} for s, e, c in zip(new_s, new_e, cues)]
    return out, {"ratio": float(ratio), "offset": float(offset), "sections": sections}
