"""HTTP server: static files, status, safety checks."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from subsync import server


@pytest.fixture(scope="module")
def base():
    srv = server.make_server(0)      # any free port
    port = srv.server_address[1]
    srv.RequestHandlerClass.port = port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


def get(url):
    with urllib.request.urlopen(url) as r:
        return r.status, r.read()


def post(url, body, origin=None):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    if origin:
        req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_serves_the_page(base):
    status, body = get(base + "/")
    assert status == 200 and b"SubSync" in body


def test_status_reports_dependencies(base):
    _, body = get(base + "/api/status")
    assert set(json.loads(body)) == {"ffmpeg", "numpy"}


def test_blocks_path_traversal(base):
    with pytest.raises(urllib.error.HTTPError) as e:
        get(base + "/../server.py")
    assert e.value.code == 404


def test_rejects_other_websites(base):
    status, _ = post(base + "/api/sync", {}, origin="https://evil.example")
    assert status == 403


def test_sync_requires_files(base):
    status, body = post(base + "/api/sync", {"movie": "nope.mkv", "subs": "nope.srt"})
    assert status == 400 and "Pick both files" in body["error"]


def test_nudge_without_job(base):
    status, _ = post(base + "/api/nudge", {"id": "missing", "seconds": 1})
    assert status == 400
