"""The two routing engines, both running on this machine.

MOTIS answers public-transport questions from a published timetable; it runs as a small local server.
Valhalla answers driving questions from OpenStreetMap; it runs inside this process.
"""

import contextlib
import json
import os
import re
import signal
import subprocess
import time

import requests

from . import core
from .core import Problem

PORT = int(os.environ.get("WOHNRADIUS_MOTIS_PORT", "8180"))
URL = f"http://127.0.0.1:{PORT}"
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


def _answers():
    try:
        return requests.get(URL + "/", timeout=3).status_code < 500
    except requests.RequestException:
        return False


def running_city():
    m = core.load_json(_pidfile())
    if not m:
        return None
    try:
        os.kill(m["pid"], 0)
    except OSError:
        return None
    return m["city"]


def start_motis(cid, wait=180):
    folder = core.city_dir(cid, "motis")
    if not (folder / "imported.json").exists():
        raise Problem(f"{cid} has no timetable yet. Run: wohnradius prepare {cid}")
    if running_city() == cid and _answers():
        return
    stop_motis()
    if _answers():
        raise Problem(f"Port {PORT} is in use by another program. Set WOHNRADIUS_MOTIS_PORT to a free one.")
    with open(folder / "server.log", "w") as log:
        p = subprocess.Popen(
            [motis_binary(), "server"], cwd=folder, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
    core.save_json({"pid": p.pid, "city": cid}, _pidfile())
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
    with contextlib.suppress(OSError):
        os.kill(m["pid"], signal.SIGTERM)
        for _ in range(40):
            with contextlib.suppress(ChildProcessError):
                os.waitpid(m["pid"], os.WNOHANG)
            os.kill(m["pid"], 0)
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


def _get(path, **params):
    for attempt in range(3):
        try:
            r = _session.get(URL + path, params=params, timeout=60)
            if r.status_code == 200:
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(attempt)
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


def pick(text, hits, near):
    """The hit that really is the address asked for, or None.

    The search is fuzzy and always returns something, so what was typed has to be found again in the answer:
    the house number, the postcode and the town. Lower scores are better; above zero hardly anything matched.
    """
    postcode = re.search(r"\b\d{5}\b", text)
    number = re.search(r"\b(\d{1,4}\s?[a-zA-Z]?)\b(?!\d)", re.sub(r"\b\d{5}\b", " ", text))
    number = number and number[1].replace(" ", "").lower()
    typed = set(_words(text))
    after_comma = [w for w in _words(text.rsplit(",", 1)[1]) if not w[0].isdigit()] if "," in text else []
    best = None
    for hit in hits:
        away = core.km(hit["lat"], hit["lon"], *near)
        found_number = (hit.get("houseNumber") or "").replace(" ", "").lower()
        if hit.get("score", 0) > 0 or away > 90 or (found_number and found_number != number):
            continue
        if postcode and hit.get("zip") and hit["zip"] != postcode[0]:
            continue
        areas = {w for a in hit.get("areas", []) for w in _words(a["name"])}
        if after_comma and not areas & set(after_comma):
            continue
        town = next((a["name"] for a in hit.get("areas", []) if a.get("default")), "")
        other_town = not (town and _words(town)[0] in typed)
        rank = (other_town, bool(number) and not found_number, hit.get("score", 0) + away / 10)
        if best is None or rank < best[0]:
            name = hit["name"] if town and town in hit["name"] else ", ".join(x for x in (hit["name"], town) if x)
            best = (rank, {"lat": round(hit["lat"], 5), "lon": round(hit["lon"], 5), "name": name})
    return best[1] if best else None


def geocode(text, near):
    """Position and full name of an address or a well-known place; None if it is not clearly found."""
    return pick(text, _get("/api/v1/geocode", text=text) or [], near)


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
