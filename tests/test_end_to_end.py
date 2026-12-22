"""Full pipeline through ffmpeg on a generated movie. Skipped if ffmpeg is missing."""
import shutil
import wave

import numpy as np
import pytest

from subsync import subtitles, tools
from subsync.sync import sync_file

tools.refresh_path()
pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg not installed")

SR = 16000


def speechlike(seconds, rng):
    """Voice-band noise pulsing at a syllable rate (~4.5 Hz), like speech."""
    t = np.arange(int(seconds * SR)) / SR
    env = 0.5 + 0.5 * np.sin(2 * np.pi * rng.uniform(4, 5.5) * t) ** 2
    noise = rng.normal(0, 1, len(t))
    spec = np.fft.rfft(noise)
    f = np.fft.rfftfreq(len(t), 1 / SR)
    spec[(f < 300) | (f > 3400)] = 0
    return np.fft.irfft(spec, len(t)) * env


def test_sync_file_fixes_two_part_offset(tmp_path):
    rng = np.random.default_rng(1)
    audio, cues, t = [], [], 0.0
    for _ in range(40):
        gap, d = rng.uniform(1.5, 5), rng.uniform(1.2, 3)
        hum = 0.05 * np.sin(2 * np.pi * 220 * np.arange(int(gap * SR)) / SR)   # steady "music"
        audio += [hum, speechlike(d, rng)]
        t += gap
        cues.append({"start": t, "end": t + d, "text": f"line {len(cues)}"})
        t += d
    pcm = np.concatenate(audio + [np.zeros(SR * 5)])
    pcm = (pcm / np.abs(pcm).max() * 20000).astype(np.int16)
    wav = tmp_path / "movie.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm.tobytes())

    late = [{**c, "start": c["start"] + (3 if i < 20 else 11), "end": c["end"] + (3 if i < 20 else 11)}
            for i, c in enumerate(cues)]
    subs = tmp_path / "subs.srt"
    subtitles.save(subs, late)

    import os
    os.environ["SUBSYNC_CACHE"] = str(tmp_path / "cache")
    r = sync_file(str(wav), str(subs))
    out = subtitles.load(r["out"])
    err = max(abs(a["start"] - b["start"]) for a, b in zip(out, cues))
    assert err < 0.3
    assert [s["lines"] for s in r["sections"]] == [20, 20]
    assert r["out"].endswith("movie.srt")
