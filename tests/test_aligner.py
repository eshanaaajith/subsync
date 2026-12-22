"""Alignment tests on synthetic speech scores (no audio decoding needed)."""
import numpy as np
import pytest

from subsync import aligner

F = aligner.FRAME_S


def make_movie(n_lines=90, seed=0):
    """True cue times plus a speech score that is high exactly where people talk."""
    rng = np.random.default_rng(seed)
    t, cues = 5.0, []
    for _ in range(n_lines):
        t += rng.uniform(1.5, 6.0)
        d = rng.uniform(1.0, 3.5)
        cues.append({"start": t, "end": t + d, "text": ""})
        t += d
    n = int((t + 30) / F)
    score = rng.normal(-0.6, 0.3, n).astype(np.float32)       # music / silence
    for c in cues:
        score[int(c["start"] / F):int(c["end"] / F)] += 1.4    # speech
    return cues, score


def broken(cues, fn):
    return [{"start": fn(i, c["start"]), "end": fn(i, c["end"]), "text": c["text"]} for i, c in enumerate(cues)]


def max_error(result, truth):
    return max(abs(a["start"] - b["start"]) for a, b in zip(result, truth))


@pytest.mark.parametrize("name,fn,parts", [
    ("constant delay", lambda i, x: x + 3.5, 1),
    ("early subtitles", lambda i, x: x - 7.0, 1),
    ("two parts", lambda i, x: x + (2 if i < 45 else 9), 2),
    ("three parts", lambda i, x: x + (-4 if i < 30 else 3 if i < 60 else 20), 3),
])
def test_offsets_and_sections(name, fn, parts):
    truth, score = make_movie()
    result, info = aligner.align(score, broken(truth, fn))
    assert max_error(result, truth) < 0.15, name
    assert len(info["sections"]) == parts
    assert abs(info["ratio"] - 1) < 1e-9


def test_frame_rate_mismatch():
    truth, score = make_movie(n_lines=150)
    result, info = aligner.align(score, broken(truth, lambda i, x: x * 25 / 23.976 + 1))
    assert info["ratio"] == pytest.approx(23.976 / 25)
    assert max_error(result, truth) < 0.15


def test_split_lands_on_the_right_line():
    truth, score = make_movie()
    _, info = aligner.align(score, broken(truth, lambda i, x: x + (2 if i < 45 else 9)))
    assert [s["lines"] for s in info["sections"]] == [45, 45]


def test_tiny_section_joins_the_neighbour_that_fits():
    truth, score = make_movie()
    # lines 40-44 belong with the second part; a size-only rule would pick wrong
    result, info = aligner.align(score, broken(truth, lambda i, x: x + (2 if i < 40 else 30)))
    assert max_error(result[38:46], truth[38:46]) < 0.15


def test_output_is_ordered_and_non_overlapping():
    truth, score = make_movie()
    result, _ = aligner.align(score, broken(truth, lambda i, x: x + (5 if i < 45 else -5)))
    for a, b in zip(result, result[1:]):
        assert a["start"] <= b["start"] and a["end"] <= b["start"] + 1e-6
