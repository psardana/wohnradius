"""Opening the map on a phone in the same network.

Off until somebody switches it on. It then listens on a second port, and answers only browsers that opened the link
with the code once. A phone sees everything and can save listings; set-ups stay on the computer.
"""

import functools
import hmac
import io
import secrets
import socket
import threading
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

import segno

from . import core
from .core import Problem
from .server import App

COOKIE = "wohnradius"
ALLOWED = {"/api/pins", "/api/pins/times", "/api/pins/remove", "/api/route"}
CLOSED = """<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Wohnradius</title>
<body style="font:17px/1.5 system-ui;margin:40px 24px"><h1 style="font-size:24px">Scan the code again</h1>
<p>On the computer, open Wohnradius, choose Workplaces
and then "Open on my phone". Scan the code shown there.</p>"""

_lock = threading.Lock()
_server = None


def _file():
    return core.DATA / "phone.json"


def _address():
    """This computer's address in the home network. Nothing is sent: the system only picks the way out."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            raise Problem("This computer is not connected to a network.") from None


class Phone(App):
    def _trusted(self):
        saved = core.load_json(_file())
        origin = self.headers.get("Origin")
        if not saved or (origin is not None and origin != f"http://{self.headers.get('Host')}"):
            return False
        try:
            sent = SimpleCookie(self.headers.get("Cookie") or "").get(COOKIE)
        except CookieError:
            return False
        return bool(sent) and hmac.compare_digest(sent.value.encode(), saved["code"].encode())

    def do_GET(self):
        path, _, query = self.path.partition("?")
        saved, code = core.load_json(_file()), parse_qs(query).get("code", [""])[0]
        if path == "/" and saved and code and hmac.compare_digest(code.encode(), saved["code"].encode()):
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header(
                "Set-Cookie", f"{COOKIE}={saved['code']}; Path=/; HttpOnly; SameSite=Lax; Max-Age={400 * 86400}"
            )
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if not self._trusted():
            body = CLOSED.encode()
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if path == "/api/status":
            return self._json({"phone": True, "running": False, "job": None, "missing": None, "unfinished": []})
        if path == "/api/phone":
            return self._json({"error": "not allowed"}, 403)
        return super().do_GET()

    def do_HEAD(self):
        self.send_error(405)

    def do_POST(self):
        if self.path not in ALLOWED:
            self.close_connection = True  # the body stays unread
            return self._json({"error": "This can only be done on the computer."}, 403)
        return super().do_POST()


def _listen(wanted):
    """The same port as last time if it is free, so that a link saved on the phone keeps working."""
    handler = functools.partial(Phone, directory=str(core.WEB))
    for port in (wanted, 0):
        try:
            return ThreadingHTTPServer(("0.0.0.0", port), handler)
        except OSError:
            continue
    raise Problem("No port is free for the phone.")


def start(port):
    global _server
    with _lock:
        if _server is None:
            saved = core.load_json(_file()) or {"code": secrets.token_urlsafe(16), "port": port}
            _server = _listen(saved["port"])
            core.save_json({**saved, "port": _server.server_address[1]}, _file())
            _file().chmod(0o600)
            threading.Thread(target=_server.serve_forever, daemon=True).start()


def resume():
    """Open it again after a restart, if it was left on."""
    if _file().exists():
        start(0)


def stop():
    """Close it and forget the code, so every phone has to scan a new one."""
    global _server
    with _lock:
        _file().unlink(missing_ok=True)
        if _server is not None:
            _server.shutdown()
            _server.server_close()
            _server = None


def state():
    saved = core.load_json(_file())
    if not saved or _server is None:
        return {"on": False}
    base = f"http://{_address()}:{saved['port']}/"
    out = io.BytesIO()
    segno.make(f"{base}?code={saved['code']}", error="m").save(
        out, kind="svg", scale=5, border=2, xmldecl=False, svgns=True, light="#fff", title="Code for the phone"
    )
    return {"on": True, "address": base, "svg": out.getvalue().decode()}


def switch(d, port):
    if d.get("on"):
        _address()  # says so if there is no network
        start(port)
    else:
        stop()
    return state()
