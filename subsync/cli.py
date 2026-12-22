"""Command line.

  python -m subsync                         start the web app
  python -m subsync sync MOVIE SUBS [-o OUT]  sync from the terminal
"""
import argparse
import sys

from . import __version__, subtitles, tools


def _cmd_sync(args):
    from .sync import sync_file
    tools.refresh_path()
    missing = [k for k, ok in tools.status().items() if not ok]
    if missing:
        sys.exit(f"Missing: {', '.join(missing)}. See README for setup.")

    def progress(p):
        print(f"\r  reading audio {p:3d}%", end="", flush=True)

    r = sync_file(args.movie, args.subs, args.output,
                  on_stage=lambda s: print("\n  lining up subtitles" if s == "align" else "  listening for speech"),
                  on_progress=progress)
    print(f"\nSaved {r['out']}")
    if abs(r["ratio"] - 1) > 1e-4:
        print(f"  speed fix x{r['ratio']:.4f}")
    for s in r["sections"]:
        print(f"  {subtitles.short_time(s['from'])} - {subtitles.short_time(s['to'])}  "
              f"{s['shift']:+8.2f} s  ({s['lines']} lines)")


def main(argv=None):
    p = argparse.ArgumentParser(prog="subsync", description="Sync subtitles to a movie by listening to its audio.")
    p.add_argument("--version", action="version", version=f"subsync {__version__}")
    p.add_argument("--port", type=int, help="port for the web app (default 8765)")
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("sync", help="sync from the terminal")
    s.add_argument("movie")
    s.add_argument("subs")
    s.add_argument("-o", "--output", help="output path (default: next to the movie, same name, .srt)")
    args = p.parse_args(argv)
    if args.cmd == "sync":
        _cmd_sync(args)
    else:
        from .server import serve
        serve(args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
