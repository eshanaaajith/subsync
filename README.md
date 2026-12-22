# SubSync

**Automatically sync subtitles to a movie by listening to its audio.**

Downloaded subtitles often don't match your copy of a film. Sometimes they're early or late by
a fixed amount. Sometimes they drift because of a frame-rate difference. And sometimes, when the
subtitles were made for a different release (a TV cut, a DVD with an intermission, a version with
extra notices), they're right for the first half and wrong for the second.

SubSync fixes all three. It finds where people are speaking in the movie and moves the subtitle
lines to match. When the timing changes partway through, it fixes each part separately and shows
you where the parts are.

- **Automatic:** pick a movie and a subtitle file, then click *Sync now*.
- **Section-aware:** handles subtitles that are right for one part of the film and wrong for the rest.
- **Fast:** about 5–10 seconds for a 2½-hour film, and under a second when you sync the same movie again.
- **Local:** runs on your computer and uploads nothing.
- **Player-friendly:** saves `Movie.srt` next to `Movie.mkv`, so VLC and most players load it automatically.

## Quick start

**Requirements:** Python 3.9+ and [ffmpeg](https://ffmpeg.org/) on your `PATH`.

```powershell
# Windows: install ffmpeg once
winget install Gyan.FFmpeg
```

```bash
git clone https://github.com/<your-username>/subsync.git
cd subsync
pip install -r requirements.txt
python -m subsync
```

Your browser opens at <http://127.0.0.1:8765>. On Windows you can also double-click `run.bat`.

### Using the app

1. Click **Movie** and choose the video file.
2. Click **Subtitles** and choose the subtitle file (`.srt`, `.vtt`, `.ass` or `.ssa`).
3. Click **Sync now**.

The timeline shows each part that was fixed and how far it moved. A preview shows the synced
lines. If the result is still slightly off, use the nudge buttons (±0.25 s, ±1 s). **Play in
VLC** opens the movie with the synced subtitles loaded.

### Command line

```bash
python -m subsync sync "Movie.mkv" "Movie.en.srt"            # writes Movie.srt next to the movie
python -m subsync sync "Movie.mkv" "Movie.en.srt" -o out.srt
python -m subsync --port 9000 --no-browser                    # web app on another port
```

Example output:

```
Saved Movie.srt
  00:04:20 - 00:44:49    -23.94 s  (745 lines)
  00:44:53 - 01:20:24    -22.84 s  (677 lines)
  01:20:25 - 01:40:07    -39.94 s  (304 lines)
  01:43:28 - 02:26:50    +12.86 s  (531 lines)
```

## Supported formats

| | Tested and working |
|---|---|
| **Video** | `.mkv` `.mp4` `.m4v` `.mov` `.avi` `.webm` `.ts` `.wmv` `.flv`: anything ffmpeg can decode, including HEVC video, 5.1 audio and files with several audio tracks (the default track is used) |
| **Subtitles in** | `.srt` (UTF-8, UTF-8 with BOM, UTF-16, Windows-1252, any line endings), `.vtt`, `.ass` / `.ssa` (styling is dropped) |
| **Subtitles out** | `.srt` (UTF-8) |

Not supported: videos without an audio track (there's no speech to match), picture-based subtitles
(`.sup`, `.sub`/`.idx`), and subtitles embedded inside the video file. Extract embedded subtitles
first, for example with `ffmpeg -i Movie.mkv Movie.en.srt`.

## How it works

The method is in [`subsync/aligner.py`](subsync/aligner.py).

1. **Speech score.** ffmpeg decodes the audio in parallel chunks. For every 20 ms frame, SubSync
   measures *syllable rhythm*: how much the loudness of the voice band (300–3400 Hz) rises and falls
   over about 0.4 s. Speech pulses 4–5 times a second, while background music is much steadier.
   This matters: a generic voice detector marked 85% of one test film as speech because of its
   background score, which made matching impossible. Each score is compared with the surrounding
   minute, so loud and quiet scenes count equally.
2. **Global fit.** For each common frame-rate ratio (23.976 / 24 / 25 fps), the subtitles are slid
   along the speech score using FFT cross-correlation. SubSync keeps the best speed and offset.
3. **Section fit.** Dynamic programming gives each line its own extra offset, up to ±2 minutes. A
   line scores well when it lands on speech. Starting a new section has a cost, and lines must stay
   in order, so a split only happens where a whole run of lines clearly fits better somewhere else.
4. **Clean-up.** Very short sections (titles, songs, credits, lines right at a cut) take the shift of
   whichever neighbouring section fits them better. Lines never overlap.

Each movie's speech score is cached in your local app-data folder (about 2 MB per movie; the 30 most
recent are kept). Set `SUBSYNC_CACHE` to use another folder.

## Project layout

```
subsync/
├── subsync/
│   ├── aligner.py      speech score + alignment
│   ├── subtitles.py    SRT / WebVTT parsing and writing
│   ├── sync.py         movie + subtitles in, synced file out
│   ├── cache.py        per-movie speech-score cache
│   ├── tools.py        locating ffmpeg and VLC
│   ├── server.py       local web app (standard library HTTP server)
│   ├── cli.py          command line
│   └── static/         the interface (single HTML file + font)
├── tests/              pytest suite
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
└── run.bat             Windows launcher
```

## Development

```bash
pip install -r requirements-dev.txt
pytest
```

The tests cover subtitle parsing, alignment on synthetic speech data (constant offsets,
two- and three-part splits, frame-rate drift, split placement), the HTTP API's safety checks, and
an end-to-end sync through ffmpeg on a generated audio file. The end-to-end test is skipped if
ffmpeg isn't installed.

## Limitations

- A section can move at most **2 minutes** away from the overall shift.
- Very long stretches with no dialogue give the matcher nothing to work with. Lines there take the
  shift of the nearest part that has dialogue.
- The file pickers use Tk, which comes with the standard Python installers.

## License

[MIT](LICENSE). The bundled Figtree font is under the SIL Open Font License ([OFL.txt](subsync/static/OFL.txt)).
