"""Local web app: a small HTTP server on 127.0.0.1 serving the UI and a JSON API.

API
  GET  /api/status          dependency check
  POST /api/pick            open the native file picker  {kind: "movie"|"subs"}
  POST /api/sync            start a sync job             {movie, subs} -> {id}
  GET  /api/events/<id>     server-sent events: stage, progress, done, error
  POST /api/nudge           shift the synced file        {id, seconds}
  POST /api/open            play in VLC or show folder   {id, what: "movie"|"folder"}
"""
import json
import os
import subprocess
import sys
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import subtitles, tools
from .sync import default_output, sync_file

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
STATIC = Path(__file__).with_name("static")
VIDEO_EXT = "*.mkv *.mp4 *.avi *.mov *.webm *.m4v *.ts *.wmv"
SUB_EXT = "*.srt *.vtt *.ass *.ssa"
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".txt": "text/plain"}


class Job:
    """One sync run; events are kept so the browser can stream them."""

    def __init__(self, movie, subs):
        self.id = uuid.uuid4().hex[:8]
        self.movie, self.subs = movie, subs
        self.out = default_output(movie)
        self.events, self.cond, self.done = [], threading.Condition(), False

    def emit(self, **event):
        with self.cond:
            self.events.append(event)
            self.cond.notify_all()

    def run(self):
        try:
            r = sync_file(self.movie, self.subs, self.out,
                          on_stage=lambda s: self.emit(type="stage", stage=s),
                          on_progress=lambda p: self.emit(type="progress", value=p))
            sections = [{"from": subtitles.short_time(s["from"]), "to": subtitles.short_time(s["to"]),
                         "shift": round(s["shift"], 2), "lines": s["lines"]} for s in r["sections"]]
            self.emit(type="done", out=r["out"], outName=Path(r["out"]).name, offset=r["offset"],
                      scale=r["ratio"], sections=sections, count=len(r["cues"]),
                      preview=subtitles.preview(r["cues"]))
        except Exception as e:   # report anything unexpected to the UI
            self.emit(type="error", message=str(e))
        finally:
            with self.cond:
                self.done = True
                self.cond.notify_all()


JOBS = {}
PICK_LOCK = threading.Lock()


def pick_file(kind):
    import tkinter as tk
    from tkinter import filedialog
    with PICK_LOCK:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        types = [("Movies", VIDEO_EXT)] if kind == "movie" else [("Subtitles", SUB_EXT)]
        path = filedialog.askopenfilename(
            parent=root, title="Choose the movie" if kind == "movie" else "Choose the subtitle file",
            filetypes=types + [("All files", "*.*")])
        root.destroy()
    if not path:
        return None
    p = Path(path)
    return {"path": str(p), "name": p.name, "size": p.stat().st_size}


def open_player(movie, subs_path):
    vlc = tools.find_vlc()
    if vlc:
        subprocess.Popen([vlc, "--sub-file", subs_path, movie])
    elif hasattr(os, "startfile"):
        os.startfile(movie)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", movie])
    return "VLC" if vlc else "default player"


def reveal(path):
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", path])
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(Path(path).parent)])


class Handler(BaseHTTPRequestHandler):
    port = DEFAULT_PORT

    def log_message(self, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _same_origin(self):
        """Refuse POSTs from other websites (browsers always send their Origin)."""
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{HOST}:{self.port}":
            self._json({"error": "forbidden"}, 403)
            return False
        return True

    def do_GET(self):
        if self.path.startswith("/api/status"):
            return self._json(tools.status())
        if self.path.startswith("/api/events/"):
            return self._events(self.path.rsplit("/", 1)[-1])
        name = "index.html" if self.path in ("/", "") else self.path.lstrip("/").split("?")[0]
        f = (STATIC / name).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._json({"error": "not found"}, 404)
        data = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(f.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self._same_origin():
            return
        body = self._body()
        job = JOBS.get(body.get("id"))
        if self.path == "/api/pick":
            return self._json({"file": pick_file(body.get("kind"))})
        if self.path == "/api/sync":
            movie, subs = body.get("movie"), body.get("subs")
            if not (movie and subs and os.path.isfile(movie) and os.path.isfile(subs)):
                return self._json({"error": "Pick both files first."}, 400)
            missing = [k for k, ok in tools.status().items() if not ok]
            if missing:
                return self._json({"error": f"Not installed: {', '.join(missing)}"}, 400)
            job = Job(movie, subs)
            JOBS[job.id] = job
            threading.Thread(target=job.run, daemon=True).start()
            return self._json({"id": job.id})
        if self.path == "/api/nudge":
            if not job or not Path(job.out).exists():
                return self._json({"error": "Nothing to adjust yet."}, 400)
            cues = subtitles.shift(subtitles.load(job.out), float(body.get("seconds", 0)))
            subtitles.save(job.out, cues)
            return self._json({"preview": subtitles.preview(cues)})
        if self.path == "/api/open":
            if not job:
                return self._json({"error": "Unknown job."}, 400)
            if body.get("what") == "folder":
                reveal(job.out)
                return self._json({"ok": True})
            return self._json({"ok": True, "player": open_player(job.movie, job.out)})
        self._json({"error": "not found"}, 404)

    def _events(self, job_id):
        job = JOBS.get(job_id)
        if not job:
            return self._json({"error": "unknown job"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        i = 0
        try:
            while True:
                with job.cond:
                    while i >= len(job.events) and not job.done:
                        job.cond.wait(15)
                    batch, i = job.events[i:], len(job.events)
                    finished = job.done and i >= len(job.events)
                for ev in batch:
                    self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                self.wfile.flush()
                if finished:
                    break
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


def make_server(port=DEFAULT_PORT):
    # On Windows "reuse address" lets a second copy silently share the port; turn it off.
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    handler = type("BoundHandler", (Handler,), {"port": port})
    return ThreadingHTTPServer((HOST, port), handler)


def serve(port=None, open_browser=True):
    tools.refresh_path()
    port = port or int(os.environ.get("SUBSYNC_PORT", DEFAULT_PORT))
    url = f"http://{HOST}:{port}"
    try:
        server = make_server(port)
    except OSError:
        print(f"SubSync is already running: {url}")
        if open_browser:
            webbrowser.open(url)
        return
    print(f"SubSync is running at {url}  (press Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
