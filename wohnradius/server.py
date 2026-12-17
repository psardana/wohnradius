"""A small local web server for the page: static files, saved workplaces and pinned listings.

It listens on this computer only. There is no login, so do not expose it to a network;
phone.py is the way in for phones.
"""

import functools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import areas, asking, commute, core, prepare, routing, site
from .core import Problem

IDLE_STOP_S = 600
_lock = threading.Lock()
_router = threading.Lock()
_job = {"process": None, "about": {}}
_found = {}
_driving = {}
_router_used = 0.0
_port = 8712


# ---------------------------------------------------------------- the router
def _need_router(cid):
    """Start the router for an address lookup; it is stopped again after ten idle minutes."""
    global _router_used
    with _router:
        if job_running():
            raise Problem("A workplace is being worked out; try again when that has finished.")
        _router_used = time.time()
        routing.start_motis(cid)
        _router_used = time.time()


def _stop_when_idle():
    global _router_used
    while True:
        time.sleep(30)
        with _router:
            if _router_used and not job_running() and time.time() - _router_used > IDLE_STOP_S:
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
def _job_file():
    return core.DATA / "job.json"


def job_running():
    return _job["process"] is not None and _job["process"].poll() is None


def status():
    """What the page needs to know: the set-up that runs or just ended, and workplaces that were never finished."""
    out = {"running": job_running(), "job": None, "missing": prepare.missing_tools(), "unfinished": []}
    if _job["process"] is not None:
        out["job"] = {**_job["about"], **(core.load_json(_job_file()) or {}), "ok": None}
        if not out["running"]:
            out["job"]["ok"] = _job["process"].returncode == 0
    for cid in core.city_ids():
        for w in core.workplaces(cid):
            if not core.workplace_dir(cid, w["slug"], "times.json").exists():
                out["unfinished"].append({"city": cid, "slug": w["slug"], "label": w["label"]})
    return out


def _start(cid, w, refresh=False):
    """The work runs in a process of its own, so the page stays quick and memory is freed at the end."""
    with _router:
        if job_running():
            raise Problem("Another workplace is being worked out. Wait until it has finished.")
        _job_file().unlink(missing_ok=True)
        command = [sys.executable, "-m", "wohnradius", "job", cid, w["slug"], *(["--refresh"] if refresh else [])]
        _job["about"] = {"city": cid, "slug": w["slug"], "label": w["label"]}
        log = core.DATA / "job.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as f:
            _job["process"] = subprocess.Popen(
                command, stdout=f, stderr=subprocess.STDOUT, env={**os.environ, "WOHNRADIUS_HOME": str(core.ROOT)}
            )
    return {"city": cid, "slug": w["slug"]}


def find_address(d):
    """Candidates for an address, each with what it would take to set its area up."""
    hits = areas.find(d.get("address"))
    for old in list(_found)[:-40]:  # another tab may still be choosing
        del _found[old]
    named = {uuid.uuid4().hex: hit for hit in hits}
    _found.update(named)
    return {"hits": [{**hit, "id": key} for key, hit in named.items()]}


def look_ahead(d):
    return areas.outlook(_hit(d))


def _hit(d):
    hit = _found.get(str(d.get("id")))
    if not hit:
        raise Problem("Search for the address again.")
    return hit


def add_workplace(d):
    hit = _hit(d)
    if job_running():
        raise Problem("Another workplace is being worked out. Wait until it has finished.")
    gone = prepare.missing_tools()
    if gone:
        raise Problem(f"Install {' and '.join(gone['tools'])} first, then try again.")
    cid = areas.existing(hit["lat"], hit["lon"]) or areas.create(hit)
    if "asking" in d:
        asking.switch(cid, bool(d["asking"]))
    label = str(d.get("label") or "").strip()[:60] or f"{hit['name']}, {hit['town']}"
    return _start(cid, core.add_workplace(cid, label, hit["lat"], hit["lon"]))


def resume_workplace(d):
    cid, slug = str(d.get("city")), str(d.get("slug"))
    core.city(cid)
    return _start(cid, core.workplace(cid, slug))


def refresh_workplace(d):
    cid, slug = str(d.get("city")), str(d.get("slug"))
    core.city(cid)
    return _start(cid, core.workplace(cid, slug), refresh=True)


def remove_workplace(d):
    cid, slug = str(d.get("city")), str(d.get("slug"))
    core.city(cid)
    core.workplace(cid, slug)
    if job_running():
        raise Problem("Wait until the running work has finished.")
    shutil.rmtree(core.workplace_dir(cid, slug))
    with _lock:  # a later workplace may get the same short name
        pins = core.load_json(_pins_path(cid), [])
        for p in pins:
            p.get("times", {}).pop(slug, None)
        if pins:
            core.save_json(pins, _pins_path(cid))
    if core.city_dir(cid, "base.json").exists():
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


def drive_route(d):
    """The way by car from a place to the workplace, or to the station where the car is left."""
    c = core.city(str(d.get("city")))
    w = core.workplace(c["id"], str(d.get("workplace")))
    b = commute.base(c["id"])
    place = next((p for p in b["places"] if p["id"] == d.get("place")), None)
    station = d.get("station")
    end = next((s for s in b["stations"] if s["name"] == station), None) if station else w
    if not place or not end:
        raise Problem("This place is not on the map any more. Load the page again.")
    with _lock:  # the engine answers one question at a time
        if c["id"] not in _driving:
            _driving.clear()
            _driving[c["id"]] = routing.Driving(c["id"])
        return _driving[c["id"]].route((place["lat"], place["lon"]), (end["lat"], end["lon"]))


def switch_phone(d):
    from . import phone

    return phone.switch(d, _port + 1)


ACTIONS = {
    "/api/phone": switch_phone,
    "/api/route": drive_route,
    "/api/find": find_address,
    "/api/outlook": look_ahead,
    "/api/workplaces": add_workplace,
    "/api/workplaces/resume": resume_workplace,
    "/api/workplaces/refresh": refresh_workplace,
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
            return self._json(status())
        if path in ("/api/pins", "/api/phone"):
            try:
                if path == "/api/phone":
                    from . import phone

                    return self._json(phone.state())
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


def serve(port, folder=None, show=False):
    global _port
    _port = port
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        httpd = make_server(port, folder)
    except OSError:
        raise Problem(f"Port {port} is in use; choose another with --port.") from None
    if not folder:
        if not (core.WEB / "data" / "index.json").exists():
            site.index_file(core.WEB / "data")
        threading.Thread(target=_stop_when_idle, daemon=True).start()
        from . import phone

        try:
            phone.resume()
        except Problem as e:
            print(f"Not open for phones: {e}", flush=True)
    print(f"Map on http://localhost:{port}  (Ctrl+C stops it)", flush=True)
    if show:
        webbrowser.open(f"http://localhost:{port}")
    try:
        httpd.serve_forever()
    finally:
        if not folder:
            if job_running():
                _job["process"].terminate()
                _job["process"].wait()
            routing.stop_motis()
