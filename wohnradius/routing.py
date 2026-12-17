"""The two routing engines, both running on this machine.

MOTIS answers public-transport questions from a published timetable; it runs as a small local server.
Valhalla answers driving questions from OpenStreetMap; it runs inside this process.
"""

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import time

import requests

from . import core
from .core import Problem

SNAP_M = 150
TRANSFER_MARGIN_MIN = 3  # added at every change, because a timetable knows nothing about delays


def motis_binary():
    for name in ("motis", "motis.exe"):
        p = core.TOOLS / "motis" / name
        if p.exists():
            return p
    raise Problem("MOTIS is not installed. Run: wohnradius install-motis")


# ------------------------------------------------------------ MOTIS server
def _pidfile():
    return core.DATA / "motis.pid"


def _url():
    m = core.load_json(_pidfile()) or {}
    return f"http://127.0.0.1:{m.get('port', 8180)}"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _answers():
    try:
        return requests.get(_url() + "/", timeout=3).status_code < 500
    except requests.RequestException:
        return False


def _is_router(pid):
    """Process numbers are reused, after a restart for example, so check that this one still is the router."""
    r = subprocess.run(["ps", "-p", str(pid), "-o", "stat=,command="], capture_output=True, text=True)
    state, _, command = r.stdout.strip().partition(" ")
    return bool(state) and not state.startswith("Z") and "motis" in command and "server" in command


def running_city():
    m = core.load_json(_pidfile())
    return m["city"] if m and _is_router(m["pid"]) else None


def start_motis(cid, wait=180):
    folder = core.city_dir(cid, "motis")
    if not (folder / "imported.json").exists():
        raise Problem(f"{cid} has no timetable yet. Run: wohnradius prepare {cid}")
    if running_city() == cid and _answers():
        return
    stop_motis()
    port = _free_port()
    for config in (folder / "config.yml", folder / "data" / "config.yml"):  # the server reads the copy its import made
        if config.exists():
            config.write_text(re.sub(r"(?m)^  port: \d+$", f"  port: {port}", config.read_text()))
    with open(folder / "server.log", "w") as log:
        p = subprocess.Popen(
            [motis_binary(), "server"], cwd=folder, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
    core.save_json({"pid": p.pid, "city": cid, "port": port}, _pidfile())
    for _ in range(wait):
        if p.poll() is not None:
            raise Problem(f"The timetable router stopped while starting; see {folder / 'server.log'}")
        if _answers():
            return
        time.sleep(1)
    stop_motis()
    raise Problem("The timetable router did not come up in time.")


def stop_motis():
    m = core.load_json(_pidfile())
    if not m:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for n in range(40):
            with contextlib.suppress(OSError):  # collects our own child once it has ended
                os.waitpid(m["pid"], os.WNOHANG)
            if not _is_router(m["pid"]):
                break
            if n == 0:
                with contextlib.suppress(OSError):
                    os.kill(m["pid"], sig)
            time.sleep(0.25)
    _pidfile().unlink(missing_ok=True)


@contextlib.contextmanager
def motis(cid):
    """Run the router for one city; stops it again unless it was already running."""
    already = running_city() == cid
    start_motis(cid)
    try:
        yield
    finally:
        if not already:
            stop_motis()


# ------------------------------------------------------------ MOTIS queries
_session = requests.Session()
_session.mount("http://", requests.adapters.HTTPAdapter(pool_maxsize=32))


_failed = []


def failures():
    """How many questions the router has left unanswered so far. 'No connection' is an answer."""
    return len(_failed)


def _get(path, **params):
    url = _url()
    for attempt in range(3):
        try:
            r = _session.get(url + path, params=params, timeout=60)
            if r.status_code == 200:
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(attempt)
    _failed.append(path)
    return None


def plan(origin, target, when, arrive_by, window_min=60, max_walk_min=20, count=6):
    """Public-transport trips between two points, as MOTIS returns them."""
    r = _get(
        "/api/v6/plan",
        fromPlace=f"{origin[0]},{origin[1]}",
        toPlace=f"{target[0]},{target[1]}",
        time=when,
        arriveBy="true" if arrive_by else "false",
        searchWindow=window_min * 60,
        numItineraries=count,
        maxPreTransitTime=max_walk_min * 60,
        maxPostTransitTime=20 * 60,
        directModes="WALK",
        maxDirectTime=2400,
        detailedTransfers="false",
        maxTravelTime=150,
        additionalTransferTime=TRANSFER_MARGIN_MIN,
    )
    if r is None:
        return []
    return r.get("itineraries", []) + r.get("direct", [])


def _words(text):
    text = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return re.findall(r"[a-z0-9]+", text)


_NUMBER = re.compile(r"\b\d{1,4}\s?[a-zA-Z]?(?:\s?[-–/]\s?\d{1,4}\s?[a-zA-Z]?)?\b(?!\.\s?\w)")


def _numbers(text):
    return {n.lower() for n in re.findall(r"\d+[a-zA-Z]?", text.replace(" ", ""))}


def pick(text, hits, near):
    """The hit that really is the address asked for, or None.

    The search is fuzzy and always returns something, so what was typed has to be found again in the answer:
    the house number, the postcode and the town. Lower scores are better; above zero hardly anything matched.
    """
    postcode = re.search(r"\b\d{5}\b", text)
    # the last number is the house number: "Straße des 17. Juni 135"; one with a full stop belongs to a name
    found = _NUMBER.findall(re.sub(r"\b\d{5}\b", " ", text))
    number = _numbers(found[-1]) if found else set()
    typed = set(_words(text))
    after_comma = [w for w in _words(text.rsplit(",", 1)[1]) if not w[0].isdigit()] if "," in text else []
    best = None
    for hit in hits:
        away = core.km(hit["lat"], hit["lon"], *near)
        if hit.get("score", 0) > 0 or away > 90:
            continue
        # without the number it would be the middle of the street, which can be kilometres off
        if number != _numbers(hit.get("houseNumber") or "") and not number & _numbers(hit.get("houseNumber") or ""):
            if hit.get("houseNumber") or not number <= set(_words(hit["name"])):
                continue
        if postcode and hit.get("zip") and hit["zip"] != postcode[0]:
            continue
        areas = {w for a in hit.get("areas", []) for w in _words(a["name"])}
        if after_comma and not areas & set(after_comma):
            continue
        town = next((a["name"] for a in hit.get("areas", []) if a.get("default")), "")
        other_town = not (town and _words(town)[0] in typed)
        rank = (other_town, hit.get("score", 0) + away / 10)
        if best is None or rank < best[0]:
            name = hit["name"] if town and town in hit["name"] else ", ".join(x for x in (hit["name"], town) if x)
            best = (rank, {"lat": round(hit["lat"], 5), "lon": round(hit["lon"], 5), "name": name})
    return best[1] if best else None


def geocode(text, near):
    """Position and full name of an address or a well-known place; None if it is not clearly found."""
    hits = _get("/api/v1/geocode", text=text)
    if hits is None:
        raise Problem("The timetable router did not answer. Try again in a minute.")
    return pick(text, hits, near)


# --------------------------------------------------------- reading a trip
def summarise(trip):
    """The parts of a trip the map shows. Minutes are rounded; times are local."""
    legs = []
    for leg in trip["legs"]:
        minutes = round(leg["duration"] / 60)
        if leg["mode"] == "WALK":
            if minutes:
                legs.append({"m": "WALK", "min": minutes})
            continue
        legs.append(
            {
                "m": leg["mode"],
                "line": (leg.get("routeShortName") or leg.get("displayName") or "").strip(),
                "from": leg["from"]["name"],
                "to": leg["to"]["name"],
                "min": minutes,
            }
        )
    return {
        "t": round(trip["duration"] / 60),
        "dep": core.local_hm(trip["startTime"]),
        "arr": core.local_hm(trip["endTime"]),
        "ch": trip.get("transfers", 0),
        "legs": legs,
    }


def best_trip(trips):
    return min(trips, key=lambda i: (i["duration"], i.get("transfers", 0))) if trips else None


def morning(origin, target, day, max_walk_min=20):
    """Fastest trip that arrives between 8:00 and 9:00; an earlier arrival only if there is none."""
    limit = core.utc_iso(day, "09:00")
    trips = [i for i in plan(origin, target, limit, True, max_walk_min=max_walk_min) if i["endTime"][:19] <= limit[:19]]
    early = core.utc_iso(day, "08:00")[:19]
    best = best_trip([i for i in trips if i["endTime"][:19] >= early] or trips)
    return summarise(best) if best else None


def evening(origin, target, day, max_walk_min=20):
    """Fastest trip home for someone leaving work from 17:30."""
    best = best_trip(plan(target, origin, core.utc_iso(day, "17:30"), False, max_walk_min=max_walk_min))
    return round(best["duration"] / 60) if best else None


def last_home(origin, target, day, max_walk_min=20):
    """Departure of the last trip home that arrives by 3:30 at night."""
    trips = plan(
        target,
        origin,
        core.utc_iso(day, "03:30", plus_days=1),
        True,
        window_min=240,
        count=3,
        max_walk_min=max_walk_min,
    )
    trips = [i for i in trips if any(leg["mode"] != "WALK" for leg in i["legs"])]
    return core.local_hm(max(i["startTime"] for i in trips)) if trips else None


# ---------------------------------------------------------------- Valhalla
class Driving:
    """Drive times on empty roads between points of one city."""

    def __init__(self, cid):
        import valhalla

        config = core.city_dir(cid, "valhalla", "valhalla.json")
        if not config.exists():
            raise Problem(f"{cid} has no road data yet. Run: wohnradius prepare {cid}")
        self.actor = valhalla.Actor(str(config))

    def times(self, origin, targets):
        """[(minutes, km) or None] from one point to each target."""
        if not targets:
            return []
        # several roads near each point are tried, because the nearest one can be a closed-off yard or a garage
        near = {"radius": SNAP_M, "minimum_reachability": 50}
        q = {
            "sources": [{"lat": origin[0], "lon": origin[1], **near}],
            "targets": [{"lat": t[0], "lon": t[1], **near} for t in targets],
            "costing": "auto",
            "units": "kilometers",
        }
        try:
            r = self.actor.matrix(json.dumps(q))
        except Exception:  # noqa: BLE001 - the engine raises its own types when a point is off the road network
            return [None] * len(targets)
        r = json.loads(r) if isinstance(r, str) else r
        cells = r["sources_to_targets"][0]
        return [(c["time"] / 60, c["distance"]) if c.get("time") is not None else None for c in cells]

    def route(self, origin, target):
        """The fastest way on empty roads: its line and the main roads it uses, in order."""
        near = {"radius": SNAP_M, "minimum_reachability": 50}
        q = {
            "locations": [{"lat": p[0], "lon": p[1], **near} for p in (origin, target)],
            "costing": "auto",
            "units": "kilometers",
        }
        try:
            r = self.actor.route(json.dumps(q))
        except Exception:  # noqa: BLE001 - as above
            raise Problem("No way by road was found.") from None
        leg = (json.loads(r) if isinstance(r, str) else r)["trip"]["legs"][0]
        return {"line": decode(leg["shape"]), "roads": main_roads(leg["maneuvers"])}


def main_roads(maneuvers):
    """[[name, km]] for motorways and federal roads, in the order they are first used; short bits are left out."""
    length = {}
    for m in maneuvers:
        for name in m.get("street_names", []):
            if re.fullmatch(r"[AB] ?\d+[a-z]?", name):
                length[name] = length.get(name, 0) + m["length"]
                break
    return [[name, round(n)] for name, n in length.items() if n >= 1]


def decode(shape):
    """Valhalla's packed line, as [lon, lat] points."""
    out, value, shift, at, n = [], 0, 0, [0, 0], 0
    for ch in shape:
        b = ord(ch) - 63
        value |= (b & 31) << shift
        shift += 5
        if b < 32:
            at[n % 2] += ~(value >> 1) if value & 1 else value >> 1
            value, shift, n = 0, 0, n + 1
            if n % 2 == 0:
                out.append([round(at[1] / 1e6, 5), round(at[0] / 1e6, 5)])
    return out
