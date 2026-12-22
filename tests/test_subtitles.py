from subsync import subtitles

SRT = """1
00:00:01,000 --> 00:00:02,500
Hello

2
00:01:05,250 --> 00:01:07,000
<i>Two</i>
lines
"""

VTT = """WEBVTT

00:00:01.000 --> 00:00:02.500 align:start
Hello
"""


def test_parse_srt():
    cues = subtitles.parse(SRT)
    assert len(cues) == 2
    assert cues[0] == {"start": 1.0, "end": 2.5, "text": "Hello"}
    assert cues[1]["start"] == 65.25
    assert cues[1]["text"] == "<i>Two</i>\nlines"


def test_parse_vtt_and_crlf():
    assert subtitles.parse(VTT) == [{"start": 1.0, "end": 2.5, "text": "Hello"}]
    assert len(subtitles.parse(SRT.replace("\n", "\r\n"))) == 2


def test_round_trip(tmp_path):
    cues = subtitles.parse(SRT)
    path = tmp_path / "out.srt"
    subtitles.save(path, cues)
    assert subtitles.load(path) == cues


def test_format_time_clamps_negative():
    assert subtitles.format_time(3723.456) == "01:02:03,456"
    assert subtitles.format_time(-5) == "00:00:00,000"


def test_shift():
    cues = subtitles.shift(subtitles.parse(SRT), -0.5)
    assert cues[0]["start"] == 0.5 and cues[0]["end"] == 2.0


def test_read_text_falls_back_to_cp1252(tmp_path):
    path = tmp_path / "latin.srt"
    path.write_bytes("1\n00:00:01,000 --> 00:00:02,000\ncafé\n".encode("cp1252"))
    assert subtitles.load(path)[0]["text"] == "café"


def test_preview_strips_tags():
    rows = subtitles.preview(subtitles.parse(SRT))
    assert rows[1]["text"] == "Two\nlines"


ASS = r"""[Script Info]
ScriptType: v4.00+

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:05.50,0:00:07.00,Default,,0,0,0,,{\i1}Second{\i0}, with a comma
Dialogue: 0,0:00:01.00,0:00:02.25,Default,,0,0,0,,First\Nline two
"""


def test_parse_ass_strips_styling_and_sorts():
    cues = subtitles.parse(ASS)
    assert cues == [{"start": 1.0, "end": 2.25, "text": "First\nline two"},
                    {"start": 5.5, "end": 7.0, "text": "Second, with a comma"}]


def test_read_text_utf16(tmp_path):
    for enc in ("utf-16", "utf-16-le"):
        path = tmp_path / f"{enc}.srt"
        path.write_bytes(SRT.encode(enc))
        assert len(subtitles.load(path)) == 2
