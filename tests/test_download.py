import http.server
import threading

import pytest

from wohnradius import core, prepare

CONTENT = bytes(range(256)) * 4000


@pytest.fixture
def source():
    """A server that breaks off the first answer in the middle."""
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            start = int((self.headers.get("Range") or "bytes=0-").split("=")[1].rstrip("-"))
            seen.append((start, self.headers.get("If-Range")))
            self.send_response(206 if start else 200)
            if self.path != "/no-length":
                self.send_header("Content-Length", str(len(CONTENT) - start))
            self.send_header("ETag", '"v1"')
            self.end_headers()
            self.wfile.write(CONTENT[start : len(CONTENT) // 2 if len(seen) == 1 and self.path == "/file" else None])

        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/file", seen
    httpd.shutdown()


def test_a_broken_download_goes_on_where_it_stopped(source, tmp_path, monkeypatch):
    url, seen = source
    monkeypatch.setattr(prepare.time, "sleep", lambda s: None)
    prepare.download(url, tmp_path / "f")
    assert (tmp_path / "f").read_bytes() == CONTENT
    assert seen[0] == (0, None) and seen[1][0] > 0 and seen[1][1] == '"v1"'
    assert [p.name for p in tmp_path.iterdir()] == ["f"]


def test_no_connection_is_explained(tmp_path, monkeypatch):
    monkeypatch.setattr(prepare.time, "sleep", lambda s: None)
    with pytest.raises(core.Problem, match="continue"):
        prepare.download("http://127.0.0.1:1/x", tmp_path / "f")


def test_a_server_that_does_not_say_the_size(source, tmp_path):
    prepare.download(source[0].replace("/file", "/no-length"), tmp_path / "f")
    assert (tmp_path / "f").read_bytes() == CONTENT
