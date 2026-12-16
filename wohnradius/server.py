"""A small local web server for the page: static files, saved workplaces and pinned listings.

It listens on this computer only. There is no login, so do not expose it to a network.
"""

import functools
import json
import re
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import commute, core, routing, site
from .core import Problem

IDLE_STOP_S = 600
_lock = threading.Lock()
_router = threading.Lock()
_status = {"running": False, "step": "", "ok": None, "message": ""}
_router_used = 0.0


# ---------------------------------------------------------------- the router
def _need_router(cid):
    """Start the router for an address lookup; it is stopped again after ten idle minutes."""
    global _router_used
    with _router:
        if _status["running"]:
            raise Problem("A workplace is being computed; try again when that has finished.")
        _router_used = time.time()
        routing.start_motis(cid)
        _router_used = time.time()


def _stop_when_idle():
    global _router_used
    while True:
        time.sleep(30)
        with _router:
            if _router_used and not _status["running"] and time.time() - _router_used > IDLE_STOP_S:
                routing.stop_motis()
                _router_used = 0.0


def _find(c, address):
    address = str(address or "").strip()[:200]
    if not address:
        raise Problem("Enter an address: street, number and town.")
    _need_router(c["id"])
    hit = routing.geocode(address, c["centre"])
    if not hit:
        raise Problem("That address was not found. Try street, number and town.")
    if core.km(hit["lat"], hit["lon"], *c["centre"]) > c["radius_km"]:
        raise Problem(f"{hit['name']} is too far from {c['name']}.")
    return hit


# ---------------------------------------------------------------- workplaces
def _compute(cid, w, found):
    def tell(text):
        _status["step"] = text

    try:
        commute.compute(cid, w["slug"], progress=tell)
        site.update(cid)
        _status.update(ok=True, message=f"{w['label']} is ready. Address used: {found}.")
    except Exception as e:  # noqa: BLE001 - whatever went wrong belongs on the page, not in a dead thread
        _status.update(ok=False, message=str(e) or type(e).__name__)
    _status.update(running=False, step="")


def add_workplace(d):
    c = core.city(str(d.get("city")))
    hit = _find(c, d.get("address"))
    with _router:
        if _status["running"]:
            raise Problem("Another workplace is being computed.")
        _status.update(running=True, step="starting", ok=None, message="")
    try:
        w = core.add_workplace(c["id"], str(d.get("label") or "").strip()[:60] or hit["name"], hit["lat"], hit["lon"])
        threading.Thread(target=_compute, args=(c["id"], w, hit["name"]), daemon=True).start()
    except Exception:
        _status.update(running=False, step="")
        raise
    return {"slug": w["slug"], "found": hit["name"]}


def remove_workplace(d):
    import shutil

    cid, slug = str(d.get("city")), str(d.get("slug"))
    core.city(cid)
    core.workplace(cid, slug)
    if _status["running"]:
        raise Problem("Wait until the running computation has finished.")
    shutil.rmtree(core.workplace_dir(cid, slug))
    site.update(cid)
    return {"ok": True}


# ---------------------------------------------------------------------- pins
def _pins_path(cid):
    return core.city_dir(cid, "pins.json")


def pins(cid):
    core.city(cid)
    return core.load_json(_pins_path(cid), [])


def _pin_time(c, pin, w):
    trip = commute.to_point(c, (w["lat"], w["lon"]), (pin["lat"], pin["lon"]), core.travel_day(c))
    pin.setdefault("times", {})[w["slug"]] = trip


def add_pin(d):
    c = core.city(str(d.get("city")))
    w = core.workplace(c["id"], str(d.get("workplace")))
    hit = _find(c, d.get("address"))
    link = str(d.get("link") or "").strip()[:500]
    if link and not re.match(r"https?://", link):
        link = "https://" + link
    # 1.450 and 1,450 are thousands, 1450,50 and 1450.50 have cents
    digits = re.sub(r"\D", "", re.sub(r"[.,]\d{1,2}\s*€?\s*$", "", str(d.get("price") or "")))
    pin = {
        "id": time.time_ns() // 1_000_000,
        "name": str(d.get("name") or "").strip()[:80] or hit["name"],
        "address": hit["name"],
        "lat": hit["lat"],
        "lon": hit["lon"],
        "link": link,
        "price": int(digits) if digits else None,
        "kind": "buy" if d.get("kind") == "buy" else "rent",
    }
    _pin_time(c, pin, w)
    with _lock:
        core.save_json([*pins(c["id"]), pin], _pins_path(c["id"]), indent=1)
    return pin


def time_pins(d):
    """Work out the pins that have no time to this workplace yet."""
    c = core.city(str(d.get("city")))
    w = core.workplace(c["id"], str(d.get("workplace")))
    _need_router(c["id"])
    with _lock:
        saved = pins(c["id"])
        for p in saved:
            if w["slug"] not in p.get("times", {}):
                _pin_time(c, p, w)
        core.save_json(saved, _pins_path(c["id"]), indent=1)
    return saved


def remove_pin(d):
    cid = str(d.get("city"))
    with _lock:
        core.save_json([p for p in pins(cid) if p["id"] != d.get("id")], _pins_path(cid), indent=1)
    return {"ok": True}


ACTIONS = {
    "/api/workplaces": add_workplace,
    "/api/workplaces/remove": remove_workplace,
    "/api/pins": add_pin,
    "/api/pins/times": time_pins,
    "/api/pins/remove": remove_pin,
}


# ---------------------------------------------------------------------- http
class Static(SimpleHTTPRequestHandler):
    """Static files with byte ranges, which the base map needs."""

    protocol_version = "HTTP/1.1"

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Accept-Ranges", "bytes")
        super().end_headers()

    def do_GET(self):
        wanted = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
        path = Path(self.translate_path(self.path))
        if not wanted or not path.is_file():
            return super().do_GET()
        size = path.stat().st_size
        start, end = int(wanted[1]), min(int(wanted[2] or size - 1), size - 1)
        if start > end:
            return self.send_error(416)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            self.wfile.write(f.read(end - start + 1))

    def log_message(self, *args):
        pass


class App(Static):
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _trusted(self):
        """Only this computer's own page may talk to the server, whatever name a website resolves to."""
        host = self.headers.get("Host") or ""
        origin = self.headers.get("Origin")
        local = re.fullmatch(r"(localhost|127\.0\.0\.1)(:\d+)?", host)
        return bool(local) and (origin is None or origin == f"http://{host}")

    def do_GET(self):
        if not self._trusted():
            return self._json({"error": "not allowed"}, 403)
        path, _, query = self.path.partition("?")
        if path == "/api/status":
            return self._json(_status)
        if path == "/api/pins":
            try:
                return self._json(pins(query.removeprefix("city=")))
            except Problem as e:
                return self._json({"error": str(e)}, 400)
        return super().do_GET()

    def do_POST(self):
        length = self.headers.get("Content-Length") or "0"
        if not length.isdecimal() or int(length) > 20000:
            self.close_connection = True  # the unread body must not be taken for the next request
            return self._json({"error": "too large"}, 413)
        body = self.rfile.read(int(length))
        if not self._trusted() or not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json({"error": "not allowed"}, 403)
        action = ACTIONS.get(self.path)
        if not action:
            return self._json({"error": "not found"}, 404)
        try:
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError
            return self._json(action(data))
        except Problem as e:
            return self._json({"error": str(e)}, 400)
        except ValueError:
            return self._json({"error": "bad request"}, 400)


def make_server(port, folder=None):
    handler = (
        functools.partial(Static, directory=str(core.ROOT / folder))
        if folder
        else functools.partial(App, directory=str(core.WEB))
    )
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def serve(port, folder=None):
    try:
        httpd = make_server(port, folder)
    except OSError:
        raise Problem(f"Port {port} is in use; choose another with --port.") from None
    if not folder:
        threading.Thread(target=_stop_when_idle, daemon=True).start()
    print(f"Map on http://localhost:{port}  (Ctrl+C stops it)", flush=True)
    try:
        httpd.serve_forever()
    finally:
        if not folder and not _status["running"]:
            routing.stop_motis()
